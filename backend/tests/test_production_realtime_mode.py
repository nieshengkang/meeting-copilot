"""Production runtime profile, zero-silent-mock-fallback, WASAPI device probing, and DashScope live session tests."""

from __future__ import annotations

import asyncio
from dataclasses import fields
import json
from pathlib import Path
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigError, RuntimeConfig
from app.core.errors import AppError, ErrorCode
from app.core.feature_flags import FeatureFlags
from app.main import create_app
from app.providers.audio_resampler import synthesize_test_wave_frames
from app.providers.audio_wasapi import WasapiAudioCaptureProvider, _OpenedAudioStream
from app.providers.base import AudioDeviceInfo, AudioDeviceInventory
from app.providers.dashscope_asr import (
    DEFAULT_DASHSCOPE_ASR_MODEL,
    DashScopeASRProvider,
    normalize_dashscope_asr_model,
)
from app.providers.mock import MockAudioCaptureProvider
from app.storage.database import Database
from app.storage.settings_repo import SettingsRepository, default_settings_dict


class _FakePyAudioWithDevices:
    """Deterministic fake pyaudiowpatch module exposing real WASAPI loopback + mic devices."""

    paWASAPI = 13
    paInt16 = 8

    def __init__(
        self,
        *,
        fail_open_indices: set[int] | None = None,
        has_loopback: bool = True,
        has_mic: bool = True,
    ) -> None:
        self._fail_open_indices = fail_open_indices or set()
        self._devices: list[dict[str, Any]] = [
            {
                "index": 0,
                "name": "扬声器 (Realtek Audio)",
                "hostApi": 13,
                "maxInputChannels": 0,
                "defaultSampleRate": 48000.0,
                "isLoopbackDevice": False,
            },
        ]
        if has_mic:
            self._devices.append(
                {
                    "index": 1,
                    "name": "麦克风阵列 (Realtek Audio)",
                    "hostApi": 13,
                    "maxInputChannels": 2,
                    "defaultSampleRate": 48000.0,
                    "isLoopbackDevice": False,
                }
            )
        if has_loopback:
            self._devices.append(
                {
                    "index": 2,
                    "name": "扬声器 (Realtek Audio) [Loopback]",
                    "hostApi": 13,
                    "maxInputChannels": 2,
                    "defaultSampleRate": 48000.0,
                    "isLoopbackDevice": True,
                }
            )

    def PyAudio(self) -> Any:
        parent = self
        pcm_frames = synthesize_test_wave_frames(
            120,
            amplitude=0.35,
            source_sample_rate=48000,
            source_channels=2,
        )
        raw_chunk = b"".join(pcm_frames)

        class _Instance:
            def get_host_api_info_by_type(self, api_type: int) -> dict[str, Any]:
                assert api_type == parent.paWASAPI
                return {
                    "index": 13,
                    "defaultOutputDevice": 0,
                    "defaultInputDevice": 1 if any(d["index"] == 1 for d in parent._devices) else -1,
                }

            def get_device_count(self) -> int:
                return len(parent._devices)

            def get_device_info_by_index(self, idx: int) -> dict[str, Any]:
                for d in parent._devices:
                    if d["index"] == idx:
                        return dict(d)
                raise OSError(f"Device index {idx} out of range")

            def get_default_wasapi_loopback(self) -> dict[str, Any]:
                for d in parent._devices:
                    if d.get("isLoopbackDevice"):
                        return dict(d)
                raise OSError("No default WASAPI loopback device")

            def open(self, **kwargs: Any) -> Any:
                dev_idx = int(kwargs["input_device_index"])
                if dev_idx in parent._fail_open_indices:
                    raise OSError(f"Device {dev_idx} is busy in exclusive mode")
                served = False
                closed = threading.Event()

                class _Stream:
                    def read(self, _frames: int, exception_on_overflow: bool = False) -> bytes:
                        nonlocal served
                        _ = exception_on_overflow
                        if not served:
                            served = True
                            return raw_chunk
                        closed.wait(0.05)
                        return b""

                    def stop_stream(self) -> None:
                        closed.set()
                        return None

                    def close(self) -> None:
                        closed.set()
                        return None

                return _Stream()

            def terminate(self) -> None:
                return None

        return _Instance()


class _FakeLiveDashScopeWS:
    """In-memory DashScope duplex WS server supporting run-task, PCM ingestion, and transcript push."""

    def __init__(self, *, fail_code: str | None = None, fail_msg: str = "") -> None:
        self.sent_frames: list[bytes] = []
        self.sent_json: list[dict[str, Any]] = []
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self._fail_code = fail_code
        self._fail_msg = fail_msg
        self.task_id = ""
        self.closed = False

    async def send(self, payload: Any) -> None:
        if isinstance(payload, bytes):
            self.sent_frames.append(payload)
            return
        msg = json.loads(str(payload))
        self.sent_json.append(msg)
        action = msg.get("header", {}).get("action")
        self.task_id = str(msg.get("header", {}).get("task_id", "task_1"))
        if action == "run-task":
            if self._fail_code:
                await self._incoming.put(
                    json.dumps(
                        {
                            "header": {
                                "task_id": self.task_id,
                                "event": "task-failed",
                                "error_code": self._fail_code,
                                "error_message": self._fail_msg or "Rejected",
                            },
                            "payload": {},
                        }
                    )
                )
            else:
                await self._incoming.put(
                    json.dumps(
                        {
                            "header": {"task_id": self.task_id, "event": "task-started"},
                            "payload": {},
                        }
                    )
                )
        elif action == "finish-task":
            await self._incoming.put(
                json.dumps(
                    {
                        "header": {"task_id": self.task_id, "event": "task-finished"},
                        "payload": {},
                    }
                )
            )

    async def emit_final(self, text: str, start_ms: int = 200, end_ms: int = 1200) -> None:
        await self._incoming.put(
            json.dumps(
                {
                    "header": {"task_id": self.task_id or "t1", "event": "result-generated"},
                    "payload": {
                        "output": {
                            "sentence": {
                                "text": text,
                                "sentence_end": True,
                                "begin_time": start_ms,
                                "end_time": end_ms,
                            }
                        }
                    },
                }
            )
        )

    async def recv(self) -> str | None:
        return await self._incoming.get()

    async def close(self) -> None:
        self.closed = True
        await self._incoming.put(None)


def _make_prod_config(
    tmp_path: Path,
    *,
    real_capture_override: bool | None = None,
) -> RuntimeConfig:
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token="prod-auth-token-0123456789abcdef0123456789abcdef",
        data_dir=tmp_path / "prod-data",
        log_level="INFO",
        runtime_profile="production",
        real_audio_capture_override=real_capture_override,
    )


def test_runtime_config_and_feature_flags_clean_separation(tmp_path: Path) -> None:
    prod_cfg = RuntimeConfig.from_env(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": "a" * 40,
            "MC_DATA_DIR": str(tmp_path / "p"),
            "MC_RUNTIME_PROFILE": "production",
        }
    )
    assert prod_cfg.runtime_profile == "production"
    assert prod_cfg.is_production is True

    prod_flags = FeatureFlags.from_runtime_config(prod_cfg)
    assert prod_flags.real_audio_capture is True
    assert prod_flags.mock_providers is False

    # Semantic overlap cleanup: dead flags must no longer exist on FeatureFlags
    flag_names = {f.name for f in fields(FeatureFlags)}
    assert "real_asr_streaming" not in flag_names
    assert "auto_reconnect_upload" not in flag_names

    # Explicit override for testing REAL_CAPTURE_DISABLED
    disabled_cfg = RuntimeConfig.from_env(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": "a" * 40,
            "MC_DATA_DIR": str(tmp_path / "p2"),
            "MC_RUNTIME_PROFILE": "production",
            "MC_REAL_AUDIO_CAPTURE": "false",
        }
    )
    assert FeatureFlags.from_runtime_config(disabled_cfg).real_audio_capture is False

    with pytest.raises(ConfigError):
        RuntimeConfig.from_env(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": "a" * 40,
                "MC_DATA_DIR": str(tmp_path / "bad"),
                "MC_RUNTIME_PROFILE": "staging-unknown",
            }
        )

    proxy_cfg = RuntimeConfig.from_env(
        {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": "a" * 40,
            "MC_DATA_DIR": str(tmp_path / "proxy"),
            "MC_SYSTEM_PROXY_STATE": "proxy",
            "MC_SYSTEM_PROXY_URL": "http://127.0.0.1:7890",
        }
    )
    assert proxy_cfg.system_proxy_state == "proxy"
    assert proxy_cfg.system_proxy_url == "http://127.0.0.1:7890"

    for bad_env in (
        {
            "MC_SYSTEM_PROXY_STATE": "proxy",
        },
        {
            "MC_SYSTEM_PROXY_STATE": "proxy",
            "MC_SYSTEM_PROXY_URL": "http://user:pass@127.0.0.1:7890",
        },
        {
            "MC_SYSTEM_PROXY_STATE": "direct",
            "MC_SYSTEM_PROXY_URL": "http://127.0.0.1:7890",
        },
    ):
        env = {
            "MC_HOST": "127.0.0.1",
            "MC_PORT": "0",
            "MC_AUTH_TOKEN": "a" * 40,
            "MC_DATA_DIR": str(tmp_path / "bad-proxy"),
            **bad_env,
        }
        with pytest.raises(ConfigError):
            RuntimeConfig.from_env(env)


def test_legacy_invalid_dashscope_asr_engine_normalized_cleanly(tmp_path: Path) -> None:
    assert normalize_dashscope_asr_model("qwen-audio-3.1-asr-flash") == DEFAULT_DASHSCOPE_ASR_MODEL
    assert normalize_dashscope_asr_model("paraformer-realtime-v2") == "paraformer-realtime-v2"
    assert normalize_dashscope_asr_model("fun-asr-realtime") == "fun-asr-realtime"

    db = Database(tmp_path / "legacy.db")
    db.initialize()
    repo = SettingsRepository(db)
    dirty = default_settings_dict()
    dirty["asr"]["provider"] = "dashscope"
    dirty["asr"]["engine"] = "qwen-audio-3.1-asr-flash"
    saved = repo.save_settings(dirty)
    assert saved["asr"]["engine"] == "paraformer-realtime-v2"
    assert repo.get_settings()["asr"]["engine"] == "paraformer-realtime-v2"


def test_production_cold_start_reads_succeed_but_mock_execution_rejected(tmp_path: Path) -> None:
    cfg = _make_prod_config(tmp_path)
    app = create_app(cfg, audio_provider=MockAudioCaptureProvider())
    headers = {"X-MC-Token": cfg.auth_token}

    with TestClient(app) as client:
        # Cold-start read endpoints must NOT crash on unconfigured fresh install
        assert client.get("/api/v1/settings", headers=headers).status_code == 200
        assert client.get("/api/v1/kbs", headers=headers).status_code == 200

        # Executing connectivity or KB vector upload with mock providers in production MUST fail fast
        for target in ("asr", "llm", "embedding"):
            resp = client.post(
                "/api/v1/connectivity/test",
                headers=headers,
                json={"target": target},
            )
            assert resp.status_code == 400
            assert resp.json()["error"]["code"] == ErrorCode.PROVIDER_NOT_CONFIGURED.value

        up_resp = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=headers,
            files={"file": ("prd.md", "# 标题\n\n内容测试".encode("utf-8"), "text/markdown")},
        )
        assert up_resp.status_code == 400
        assert up_resp.json()["error"]["code"] == ErrorCode.PROVIDER_NOT_CONFIGURED.value


def test_production_start_rejects_missing_asr_disabled_capture_and_bad_devices_without_creating_mock_meeting(
    tmp_path: Path,
) -> None:
    # 1. REAL_CAPTURE_DISABLED -> error, 0 meetings persisted
    cfg_disabled = _make_prod_config(tmp_path / "case1", real_capture_override=False)
    app_disabled = create_app(
        cfg_disabled,
        audio_provider=WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: _FakePyAudioWithDevices()),
    )
    with TestClient(app_disabled) as client:
        with client.websocket_connect(f"/ws/events?token={cfg_disabled.auth_token}") as ws:
            init = ws.receive_json()
            assert init["payload"]["runtime_profile"] == "production"
            assert init["payload"]["is_mock"] is False
            ws.send_json({"type": "control", "payload": {"action": "start", "source_mode": "live"}})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["payload"]["code"] == "REAL_CAPTURE_DISABLED"
        assert app_disabled.state.meeting_repo.get_current_or_latest_meeting() is None

    # 2. Missing ASR config (default mock) & explicit source_mode="mock" -> rejected, 0 meetings
    cfg_prod = _make_prod_config(tmp_path / "case2")
    wasapi_ok = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: _FakePyAudioWithDevices())
    app_prod = create_app(cfg_prod, audio_provider=wasapi_ok)
    headers = {"X-MC-Token": cfg_prod.auth_token}

    with TestClient(app_prod) as client:
        with client.websocket_connect(f"/ws/events?token={cfg_prod.auth_token}") as ws:
            ws.receive_json()  # initial status

            # Explicit mock mode rejected in production
            ws.send_json({"type": "control", "payload": {"action": "start", "source_mode": "mock"}})
            err_mock = ws.receive_json()
            assert err_mock["type"] == "error"
            assert err_mock["payload"]["code"] == "VALIDATION_ERROR"

            # Unconfigured ASR rejected with PROVIDER_NOT_CONFIGURED
            ws.send_json({"type": "control", "payload": {"action": "start", "source_mode": "live"}})
            err_asr = ws.receive_json()
            assert err_asr["type"] == "error"
            assert err_asr["payload"]["code"] == "PROVIDER_NOT_CONFIGURED"

        assert app_prod.state.meeting_repo.get_current_or_latest_meeting() is None

        # Configure DashScope ASR without saving API key -> still PROVIDER_NOT_CONFIGURED
        s = default_settings_dict()
        s["asr"]["provider"] = "dashscope"
        s["asr"]["engine"] = "paraformer-realtime-v2"
        client.put("/api/v1/settings", headers=headers, json=s)

        with client.websocket_connect(f"/ws/events?token={cfg_prod.auth_token}") as ws:
            ws.receive_json()
            ws.send_json({"type": "control", "payload": {"action": "start", "source_mode": "live"}})
            err_nokey = ws.receive_json()
            assert err_nokey["type"] == "error"
            assert err_nokey["payload"]["code"] == "PROVIDER_NOT_CONFIGURED"
        assert app_prod.state.meeting_repo.get_current_or_latest_meeting() is None

        # Sync ASR secret, but set non-existent output_device_id -> AUDIO_DEVICE_UNAVAILABLE (no silent fallback to default!)
        client.put(
            "/api/v1/runtime/secrets",
            headers=headers,
            json={"asr": {"secret_id": "__dashscope_api_key__", "secret_key": "sk-test-key"}},
        )
        s["audio"]["output_device_id"] = "wasapi-loopback-999"
        client.put("/api/v1/settings", headers=headers, json=s)

        with client.websocket_connect(f"/ws/events?token={cfg_prod.auth_token}") as ws:
            ws.receive_json()
            ws.send_json({"type": "control", "payload": {"action": "start", "source_mode": "live"}})
            err_dev = ws.receive_json()
            assert err_dev["type"] == "error"
            assert err_dev["payload"]["code"] == "AUDIO_DEVICE_UNAVAILABLE"
        assert app_prod.state.meeting_repo.get_current_or_latest_meeting() is None


def test_production_live_dashscope_handshake_failure_and_full_dual_channel_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.providers.dashscope_asr as dashscope_mod

    # 1. ASR cloud rejects key with InvalidApiKey -> PROVIDER_AUTH_FAILED & 0 meetings created
    async def _rejecting_connector(_url: str, _headers: dict[str, str], _timeout: float) -> Any:
        return _FakeLiveDashScopeWS(fail_code="InvalidApiKey", fail_msg="Invalid API-key provided")

    monkeypatch.setattr(dashscope_mod, "_default_dashscope_ws_connector", _rejecting_connector)

    cfg = _make_prod_config(tmp_path / "live")
    wasapi = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: _FakePyAudioWithDevices())
    app = create_app(cfg, audio_provider=wasapi)
    headers = {"X-MC-Token": cfg.auth_token}

    with TestClient(app) as client:
        s = default_settings_dict()
        s["asr"]["provider"] = "dashscope"
        s["asr"]["engine"] = "paraformer-realtime-v2"
        s["audio"]["output_device_id"] = "wasapi-loopback-2"
        s["audio"]["input_device_id"] = "wasapi-mic-1"
        s["audio"]["mic_enabled"] = True
        client.put("/api/v1/settings", headers=headers, json=s)
        client.put(
            "/api/v1/runtime/secrets",
            headers=headers,
            json={"asr": {"secret_id": "__dashscope_api_key__", "secret_key": "sk-bad-live-key"}},
        )

        with client.websocket_connect(f"/ws/events?token={cfg.auth_token}") as ws:
            ws.receive_json()
            ws.send_json(
                {
                    "type": "control",
                    "payload": {
                        "action": "start",
                        "meeting_title": "鉴权失败不落库测试",
                        "source_mode": "live",
                    },
                }
            )
            frames = [ws.receive_json(), ws.receive_json()]
            err_frames = [f for f in frames if f["type"] == "error"]
            assert any(f["payload"]["code"] == "PROVIDER_AUTH_FAILED" for f in err_frames)

        assert app.state.meeting_repo.get_current_or_latest_meeting() is None
        assert app.state.realtime_service.status_payload()["state"] == "idle"

        # 2. Valid DashScope WS + WASAPI dual-channel live session -> source_mode=live, is_mock=False,
        #    loopback ("他人") & mic ("我") final transcripts persisted, pause/resume/stop -> ended!
        opened_sockets: list[_FakeLiveDashScopeWS] = []

        async def _live_connector(_url: str, _headers: dict[str, str], _timeout: float) -> Any:
            sock = _FakeLiveDashScopeWS()
            opened_sockets.append(sock)
            return sock

        monkeypatch.setattr(dashscope_mod, "_default_dashscope_ws_connector", _live_connector)

        with client.websocket_connect(f"/ws/events?token={cfg.auth_token}") as ws:
            ws.receive_json()
            ws.send_json(
                {
                    "type": "control",
                    "payload": {
                        "action": "start",
                        "meeting_title": "腾讯会议真链路联调测试",
                        "source_mode": "live",
                    },
                }
            )

            started_status = None
            for _ in range(10):
                msg = ws.receive_json()
                if msg["type"] == "status" and msg["payload"]["state"] == "listening":
                    started_status = msg["payload"]
                    break

            assert started_status is not None
            assert started_status["source_mode"] == "live"
            assert started_status["is_mock"] is False
            assert started_status["audio_backend"] == "wasapi"
            assert started_status["asr_provider"] == "dashscope"
            assert started_status["asr_status"]["loopback"] == "connected"
            assert started_status["asr_status"]["mic"] == "connected"
            meeting_id = started_status["meeting_id"]
            assert meeting_id is not None
            assert len(opened_sockets) == 2

            # Emit real ASR transcripts on loopback ("他人") and mic ("我")
            loop = app.state.realtime_service._loop
            assert loop is not None
            asyncio.run_coroutine_threadsafe(
                opened_sockets[0].emit_final("这个需求把积分有效期改成滚动12个月", 500, 2100),
                loop,
            ).result(timeout=5.0)
            asyncio.run_coroutine_threadsafe(
                opened_sockets[1].emit_final("明白，那存量老用户的积分怎么迁移？", 2400, 4100),
                loop,
            ).result(timeout=5.0)

            finals: list[dict[str, Any]] = []
            for _ in range(50):
                evt = ws.receive_json()
                if evt["type"] == "transcript.final":
                    finals.append(evt["payload"])
                    if len(finals) >= 2:
                        break

            assert len(finals) == 2
            by_ch = {f["channel"]: f for f in finals}
            assert by_ch["loopback"]["speaker_name"] == "他人"
            assert by_ch["loopback"]["is_mock"] is False
            assert by_ch["mic"]["speaker_name"] == "我"
            assert by_ch["mic"]["is_mock"] is False

            # Pause -> Resume -> Stop -> persisted as ended with source_mode="live"
            ws.send_json({"type": "control", "payload": {"action": "pause"}})
            while True:
                p_msg = ws.receive_json()
                if p_msg["type"] == "status" and p_msg["payload"]["state"] == "paused":
                    assert p_msg["payload"]["asr_status"]["loopback"] == "paused"
                    break

            ws.send_json({"type": "control", "payload": {"action": "resume"}})
            while True:
                r_msg = ws.receive_json()
                if r_msg["type"] == "status" and r_msg["payload"]["state"] == "listening":
                    assert r_msg["payload"]["asr_status"]["loopback"] == "connected"
                    break

            ws.send_json({"type": "control", "payload": {"action": "stop"}})
            while True:
                s_msg = ws.receive_json()
                if s_msg["type"] == "status" and s_msg["payload"]["state"] == "idle":
                    break

        persisted = app.state.meeting_repo.get_meeting(meeting_id)
        assert persisted is not None
        assert persisted.source_mode == "live"
        assert persisted.status == "ended"
        saved_utts = app.state.meeting_repo.list_utterances(meeting_id)
        assert len(saved_utts) == 2
