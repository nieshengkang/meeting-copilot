"""Unit tests for Volcengine Seed-ASR v3 streaming provider, settings normalization, and diagnostics (M12-BE-001)."""

from __future__ import annotations

import asyncio
import gzip
import json
import struct
from typing import Any

import pytest

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy
from app.core.secrets import InMemorySecretStore
from app.providers.base import ASRTranscriptEvent
from app.providers.network_diagnostics import diagnose_network
from app.providers.registry import ProviderRegistry
from app.providers.volcengine_asr import (
    DEFAULT_VOLCENGINE_ASR_ENGINE,
    DEFAULT_VOLCENGINE_ASR_WS_URL,
    VolcengineASRProvider,
    VolcengineRealtimeASRSession,
    decode_volcengine_server_frame,
    encode_volcengine_audio_frame,
    encode_volcengine_full_request,
    normalize_volcengine_asr_engine,
    resolve_default_volcengine_ws_url,
)
from app.storage.database import Database
from app.storage.settings_repo import SettingsRepository, default_settings_dict


def _make_server_response_frame(
    payload: dict[str, Any],
    *,
    sequence: int | None = 1,
    is_last: bool = False,
    compress: bool = True,
) -> bytes:
    raw_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    body = gzip.compress(raw_json) if compress else raw_json
    flags = (0x1 if sequence is not None else 0x0) | (0x2 if is_last else 0x0)
    b2 = (0x1 << 4) | (0x1 if compress else 0x0)
    header = bytes((0x11, (0x9 << 4) | flags, b2, 0x00))
    if sequence is not None:
        return header + struct.pack(">iI", sequence, len(body)) + body
    return header + struct.pack(">I", len(body)) + body


def _make_server_error_frame(err_code: int, message: str, *, compress: bool = False) -> bytes:
    raw = message.encode("utf-8")
    body = gzip.compress(raw) if compress else raw
    b2 = (0x0 << 4) | (0x1 if compress else 0x0)
    header = bytes((0x11, (0xF << 4) | 0x0, b2, 0x00))
    return header + struct.pack(">II", err_code, len(body)) + body


class _FakeVolcWS:
    def __init__(self, incoming: list[bytes | Exception]) -> None:
        self.sent: list[bytes] = []
        self._queue: asyncio.Queue[bytes | Exception | None] = asyncio.Queue()
        for item in incoming:
            self._queue.put_nowait(item)
        self.closed = False

    def push_incoming(self, item: bytes | Exception | None) -> None:
        self._queue.put_nowait(item)

    async def send(self, data: bytes) -> None:
        if self.closed:
            raise ConnectionError("Fake Volcengine WS already closed")
        self.sent.append(bytes(data))

    async def recv(self) -> bytes | None:
        item = await self._queue.get()
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self) -> None:
        self.closed = True
        self._queue.put_nowait(None)


def test_volcengine_engine_normalization_and_settings_repo(tmp_path) -> None:
    assert normalize_volcengine_asr_engine(None) == DEFAULT_VOLCENGINE_ASR_ENGINE
    assert normalize_volcengine_asr_engine("seedasr_streaming") == "seedasr_streaming"
    assert normalize_volcengine_asr_engine("bigmodel_twopass") == "bigmodel_twopass"
    assert normalize_volcengine_asr_engine("paraformer-realtime-v2") == DEFAULT_VOLCENGINE_ASR_ENGINE

    db = Database(tmp_path / "test.db")
    db.initialize()
    repo = SettingsRepository(db)

    cfg = default_settings_dict()
    cfg["asr"] = {
        "provider": "doubao",
        "app_id": "12345678",
        "engine": "legacy-invalid-engine",
        "hotwords_enabled": True,
    }
    saved = repo.save_settings(cfg)
    assert saved["asr"]["provider"] == "volcengine"
    assert saved["asr"]["engine"] == "seedasr_twopass"
    assert saved["asr"]["app_id"] == "12345678"

    cfg["asr"] = {
        "provider": "dashscope",
        "app_id": "",
        "engine": "qwen3-asr-flash-realtime",
        "hotwords_enabled": True,
    }
    saved_ds = repo.save_settings(cfg)
    assert saved_ds["asr"]["engine"] == "qwen3-asr-flash-realtime"


def test_volcengine_binary_framing_roundtrip() -> None:
    req = encode_volcengine_full_request(
        enable_nonstream=True,
        max_sentence_silence_ms=500,
        hotwords=["OAuth2", "积分冻结期"],
    )
    assert req[:4] == b"\x11\x10\x11\x00"
    size = struct.unpack_from(">I", req, 4)[0]
    body = json.loads(gzip.decompress(req[8 : 8 + size]).decode("utf-8"))
    assert body["audio"]["rate"] == 16000
    assert body["request"]["enable_nonstream"] is True
    assert body["request"]["end_window_size"] == 500
    ctx = json.loads(body["request"]["corpus"]["context"])
    assert [item["word"] for item in ctx["hotwords"]] == ["OAuth2", "积分冻结期"]

    no_hw_req = encode_volcengine_full_request(enable_nonstream=False, hotwords=None)
    no_hw_size = struct.unpack_from(">I", no_hw_req, 4)[0]
    no_hw_body = json.loads(gzip.decompress(no_hw_req[8 : 8 + no_hw_size]).decode("utf-8"))
    assert "corpus" not in no_hw_body["request"]
    assert no_hw_body["request"]["enable_nonstream"] is False

    audio_pkt = encode_volcengine_audio_frame(b"\x01\x02" * 640, is_last=False)
    assert audio_pkt[0] == 0x11
    assert (audio_pkt[1] >> 4) == 0x2
    assert (audio_pkt[1] & 0x0F) == 0x0

    last_pkt = encode_volcengine_audio_frame(b"", is_last=True)
    assert last_pkt == b"\x11\x22\x00\x00\x00\x00\x00\x00"

    srv_frame = _make_server_response_frame({"result": {"text": "你好"}}, sequence=-2, is_last=True)
    decoded = decode_volcengine_server_frame(srv_frame)
    assert decoded is not None
    assert decoded.is_error is False
    assert decoded.is_last is True
    assert decoded.sequence == -2
    assert decoded.payload == {"result": {"text": "你好"}}

    # Also test server frame without sequence flag (flags=0x0)
    srv_noseq = _make_server_response_frame({"result": {"text": "无序号"}}, sequence=None, compress=False)
    decoded_noseq = decode_volcengine_server_frame(srv_noseq)
    assert decoded_noseq is not None
    assert decoded_noseq.payload == {"result": {"text": "无序号"}}

    err_frame = _make_server_error_frame(45000030, "requested resource not granted", compress=True)
    decoded_err = decode_volcengine_server_frame(err_frame)
    assert decoded_err is not None
    assert decoded_err.is_error is True
    assert decoded_err.error_code == 45000030
    assert "resource not granted" in decoded_err.error_message


def test_volcengine_connectivity_and_error_mapping() -> None:
    async def _run() -> None:
        captured_headers: dict[str, str] = {}

        async def ok_connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            captured_headers.update(headers)
            return _FakeVolcWS([_make_server_response_frame({"result": {"utterances": []}}, is_last=True)])

        provider = VolcengineASRProvider(
            app_id="app-999",
            access_key="tok-secret-123",
            engine="bigmodel_twopass",
            ws_connector=ok_connector,
        )
        res = await provider.test_connectivity(timeout_ms=3000)
        assert res.ok is True
        assert res.is_mock is False
        assert captured_headers["X-Api-App-Key"] == "app-999"
        assert captured_headers["X-Api-Access-Key"] == "tok-secret-123"
        assert "X-Api-Key" not in captured_headers
        assert captured_headers["X-Api-Resource-Id"] == "volc.bigasr.sauc.duration"
        assert captured_headers["X-Api-Request-Id"]

        # New Doubao Speech console single-key auth (app_id="" -> X-Api-Key header)
        captured_headers.clear()
        new_console_provider = VolcengineASRProvider(
            app_id="",
            secret_id="old-legacy-app-id-ignored-when-app-id-empty",
            access_key="volc-new-api-key-abc",
            engine="seedasr_twopass",
            ws_connector=ok_connector,
        )
        res_new = await new_console_provider.test_connectivity(timeout_ms=3000)
        assert res_new.ok is True
        assert captured_headers["X-Api-Key"] == "volc-new-api-key-abc"
        assert "X-Api-App-Key" not in captured_headers
        assert "X-Api-Access-Key" not in captured_headers
        assert captured_headers["X-Api-Resource-Id"] == "volc.seedasr.sauc.duration"
        assert captured_headers["X-Api-Request-Id"]

        # Resource grant mismatch -> PROVIDER_AUTH_FAILED with tier switch hint
        async def err_connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            return _FakeVolcWS([_make_server_error_frame(45000030, "requested resource not granted")])

        bad_provider = VolcengineASRProvider(
            app_id="app-999",
            access_key="tok-secret-123",
            engine="seedasr_twopass",
            ws_connector=err_connector,
        )
        with pytest.raises(AppError) as exc_info:
            await bad_provider.test_connectivity(timeout_ms=3000)
        assert exc_info.value.code == ErrorCode.PROVIDER_AUTH_FAILED
        assert "2.0 / 1.0" in exc_info.value.message

        # HTTP 401/403 handshake rejection preserves exact HTTP status, body JSON error, headers, and LogID
        class _FakeResp:
            def __init__(self, status_code: int, headers: dict[str, str], body: bytes) -> None:
                self.status_code = status_code
                self.headers = headers
                self.body = body

        class _FakeInvalidStatus(Exception):
            def __init__(self, resp: _FakeResp) -> None:
                super().__init__(f"server rejected WebSocket connection: HTTP {resp.status_code}")
                self.response = resp

        async def reject_401_connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            raise _FakeInvalidStatus(
                _FakeResp(
                    401,
                    {"X-Tt-Logid": "20261204LOGID401"},
                    b'{"error":"load grant: requested grant not found in SaaS storage"}',
                )
            )

        legacy_401_provider = VolcengineASRProvider(
            app_id="2135351946",
            access_key="new-key-pasted-into-legacy-mode",
            engine="seedasr_twopass",
            ws_connector=reject_401_connector,
        )
        with pytest.raises(AppError) as err_401:
            await legacy_401_provider.test_connectivity(timeout_ms=3000)
        assert err_401.value.code == ErrorCode.PROVIDER_AUTH_FAILED
        assert "HTTP 401" in err_401.value.message
        assert "load grant: requested grant not found in SaaS storage" in err_401.value.message
        assert "20261204LOGID401" in err_401.value.message
        assert "APP ID 留空" in err_401.value.message

        async def reject_403_connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            raise _FakeInvalidStatus(
                _FakeResp(
                    403,
                    {
                        "X-Api-Status-Code": "45000030",
                        "X-Api-Message": "requested resource not granted",
                        "X-Tt-Logid": "20261204LOGID403",
                    },
                    b"",
                )
            )

        new_403_provider = VolcengineASRProvider(
            app_id="",
            access_key="valid-api-key-no-grant",
            engine="seedasr_twopass",
            ws_connector=reject_403_connector,
        )
        with pytest.raises(AppError) as err_403:
            await new_403_provider.test_connectivity(timeout_ms=3000)
        assert err_403.value.code == ErrorCode.PROVIDER_AUTH_FAILED
        assert "HTTP 403" in err_403.value.message
        assert "requested resource not granted" in err_403.value.message
        assert "45000030" in err_403.value.message
        assert "20261204LOGID403" in err_403.value.message
        assert "volc.seedasr.sauc.duration" in err_403.value.message

        # Missing access_key -> PROVIDER_NOT_CONFIGURED
        unconfigured = VolcengineASRProvider(app_id="", access_key="")
        with pytest.raises(AppError) as missing_exc:
            await unconfigured.test_connectivity()
        assert missing_exc.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED

    asyncio.run(_run())


def test_volcengine_streaming_two_pass_word_timestamps_and_reconnect() -> None:
    async def _run() -> None:
        events: list[ASRTranscriptEvent] = []
        statuses: list[str] = []

        ws1 = _FakeVolcWS([])
        ws2 = _FakeVolcWS([])
        sockets = [ws1, ws2]
        connect_calls = 0

        async def connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            nonlocal connect_calls
            ws = sockets[connect_calls]
            connect_calls += 1
            return ws

        async def on_transcript(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        async def on_status(_ch: str, st: str) -> None:
            statuses.append(st)

        session = VolcengineRealtimeASRSession(
            channel="loopback",
            app_id="app-1",
            access_key="tok-1",
            engine="seedasr_twopass",
            on_transcript=on_transcript,
            on_status=on_status,
            ws_connector=connector,
            hotwords=["Schema", "回滚策略"],
            handshake_grace_s=0.01,
            base_backoff_s=0.01,
            max_backoff_s=0.05,
        )
        await session.start()
        assert session.status == "connected"
        assert len(ws1.sent) == 1  # Full client request sent

        await session.send_frame(b"\x00" * 1280, timeline_ms=1000)
        ws1.push_incoming(
            _make_server_response_frame(
                {
                    "result": {
                        "utterances": [
                            {
                                "text": "这次Schema变更",
                                "definite": False,
                                "start_time": 120,
                                "end_time": 680,
                            }
                        ]
                    }
                },
                sequence=1,
            )
        )
        final_payload = {
            "result": {
                "utterances": [
                    {
                        "text": "这次Schema变更需要明确回滚策略。",
                        "definite": True,
                        "start_time": 120,
                        "end_time": 1480,
                        "words": [
                            {"text": "这次", "start_time": 120, "end_time": 320},
                            {"text": "Schema", "start_time": 320, "end_time": 760},
                            {"text": "变更需要明确回滚策略", "start_time": 760, "end_time": 1480, "punctuation": "。"},
                        ],
                    }
                ]
            }
        }
        ws1.push_incoming(_make_server_response_frame(final_payload, sequence=2))
        ws1.push_incoming(_make_server_response_frame(final_payload, sequence=3))
        await asyncio.sleep(0.05)

        assert len(events) == 2
        assert events[0].is_final is False
        assert events[0].start_ms == 1120
        assert events[1].is_final is True
        assert events[1].text == "这次Schema变更需要明确回滚策略。"
        assert events[1].start_ms == 1120
        assert events[1].end_ms == 2480
        assert [w.text for w in events[1].words] == ["这次", "Schema", "变更需要明确回滚策略"]
        assert events[1].words[1].start_ms == 1320
        assert events[1].words[2].punctuation == "。"

        ws1.push_incoming(ConnectionError("simulated network drop"))
        await asyncio.sleep(0.02)
        await session.send_frame(b"\x01" * 1280, timeline_ms=5000)
        await asyncio.sleep(0.08)

        assert connect_calls == 2
        assert session.status == "connected"
        ws2.push_incoming(
            _make_server_response_frame(
                {
                    "result": {
                        "utterances": [
                            {
                                "text": "重连后继续识别",
                                "definite": True,
                                "start_time": 80,
                                "end_time": 500,
                                "words": [{"text": "重连后继续识别", "start_time": 80, "end_time": 500}],
                            }
                        ]
                    }
                },
                sequence=1,
            )
        )
        await asyncio.sleep(0.05)
        assert len(events) == 3
        assert events[2].start_ms == 5080
        assert events[2].words[0].start_ms == 5080

        await session.stop()
        assert session.status == "closed"

    asyncio.run(_run())


def test_registry_and_network_diagnostics_volcengine(monkeypatch) -> None:
    async def _run() -> None:
        secrets = InMemorySecretStore()
        secrets.sync(update_asr=True, asr_secret_id="__volcengine_access_token__", asr_secret_key="secret-volc-tok")
        assert "__volcengine_access_token__" not in secrets.iter_secret_values()
        assert "secret-volc-tok" in secrets.iter_secret_values()

        settings = default_settings_dict()
        settings["asr"] = {
            "provider": "volcengine",
            "app_id": "volc-app-01",
            "engine": "seedasr_twopass",
            "hotwords_enabled": True,
        }
        reg = ProviderRegistry(allow_mock=False)
        resolved = reg.resolve_asr(settings, secrets)
        assert isinstance(resolved, VolcengineASRProvider)
        assert resolved.provider_name == "volcengine"

        async def fake_dns(host: str, port: int, timeout_s: float) -> None:
            return None

        async def fake_tcp(host: str, port: int, timeout_s: float) -> None:
            return None

        async def fake_test_conn(self, timeout_ms: int = 5000):
            from app.providers.base import ConnectivityResult

            return ConnectivityResult(
                target="asr",
                provider="volcengine",
                ok=True,
                latency_ms=25,
                message="Connected to Volcengine Doubao Seed-ASR",
                is_mock=False,
            )

        monkeypatch.setattr("app.providers.network_diagnostics._dns_lookup", fake_dns)
        monkeypatch.setattr("app.providers.network_diagnostics._tcp_connect", fake_tcp)
        monkeypatch.setattr(VolcengineASRProvider, "test_connectivity", fake_test_conn)

        diag = await diagnose_network(
            settings=settings,
            secrets=secrets,
            registry=reg,
            timeout_ms=2000,
        )
        assert diag["ok"] is True
        ws_check = next(c for c in diag["checks"] if c["service"] == "asr" and c["stage"] == "websocket")
        assert ws_check["status"] == "ok"

    asyncio.run(_run())


def test_ws_url_override_fail_closed_in_production_and_non_loopback(monkeypatch) -> None:
    from app.providers.dashscope_asr import (
        DEFAULT_DASHSCOPE_REALTIME_WS_URL,
        resolve_default_dashscope_realtime_ws_url,
    )

    # Development + non-loopback -> ignored (fail-closed to official endpoint)
    monkeypatch.setenv("MC_RUNTIME_PROFILE", "development")
    monkeypatch.setenv("MC_VOLCENGINE_ASR_WS_URL", "wss://evil.example.com/steal")
    monkeypatch.setenv("MC_DASHSCOPE_REALTIME_ASR_WS_URL", "wss://evil.example.com/steal")
    assert resolve_default_volcengine_ws_url() == DEFAULT_VOLCENGINE_ASR_WS_URL
    assert resolve_default_dashscope_realtime_ws_url() == DEFAULT_DASHSCOPE_REALTIME_WS_URL

    # Development + loopback -> allowed for local protocol testing
    monkeypatch.setenv("MC_VOLCENGINE_ASR_WS_URL", "ws://127.0.0.1:18899/sauc")
    monkeypatch.setenv("MC_DASHSCOPE_REALTIME_ASR_WS_URL", "ws://127.0.0.1:18898/realtime")
    assert resolve_default_volcengine_ws_url() == "ws://127.0.0.1:18899/sauc"
    assert resolve_default_dashscope_realtime_ws_url() == "ws://127.0.0.1:18898/realtime"

    # Production + loopback -> fail-closed to official endpoint
    monkeypatch.setenv("MC_RUNTIME_PROFILE", "production")
    assert resolve_default_volcengine_ws_url() == DEFAULT_VOLCENGINE_ASR_WS_URL
    assert resolve_default_dashscope_realtime_ws_url() == DEFAULT_DASHSCOPE_REALTIME_WS_URL


def test_volcengine_keepalive_sends_silence_and_reanchors_timeline() -> None:
    async def _run() -> None:
        ws = _FakeVolcWS([])
        transcripts: list[ASRTranscriptEvent] = []
        errors: list[tuple[str, str, str]] = []

        async def connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            return ws

        async def on_transcript(ev: ASRTranscriptEvent) -> None:
            transcripts.append(ev)

        async def on_error(ch: str, code: str, msg: str) -> None:
            errors.append((ch, code, msg))

        session = VolcengineRealtimeASRSession(
            channel="loopback",
            access_key="tok-secret-keepalive",
            on_transcript=on_transcript,
            on_error=on_error,
            ws_connector=connector,
            handshake_grace_s=0.01,
            keepalive_interval_s=0.04,
        )
        await session.start()
        try:
            # Stay completely idle longer than keepalive_interval_s
            await asyncio.sleep(0.11)
            # sent[0] is Full Client Request; subsequent frames must be 1280-byte zero-PCM keepalives
            assert len(ws.sent) >= 2, f"Expected keepalive frame(s), got {len(ws.sent)} total"
            keepalive_pkt = ws.sent[1]
            assert (keepalive_pkt[1] >> 4) == 0x2  # audio-only frame
            body_len = struct.unpack_from(">I", keepalive_pkt, 4)[0]
            pcm = gzip.decompress(keepalive_pkt[8 : 8 + body_len])
            assert pcm == b"\x00" * 1280
            assert session.status == "connected"
            assert errors == []

            # Subsequent real frame with jumped meeting timeline must re-anchor cleanly
            await session.send_frame(b"\x01\x00" * 640, timeline_ms=10_000)
            ws.push_incoming(
                _make_server_response_frame(
                    {
                        "result": {
                            "utterances": [
                                {"text": "保活后正常识别", "definite": True, "start_time": 120, "end_time": 620}
                            ]
                        }
                    },
                    sequence=1,
                )
            )
            await asyncio.sleep(0.05)
            assert transcripts, "Expected transcript after keepalive"
            # Server relative 120ms mapped onto re-anchored base around 10,000ms (not stuck near 0ms)
            assert transcripts[0].start_ms >= 9_900
            assert transcripts[0].end_ms >= 10_400
        finally:
            ws.push_incoming(_make_server_response_frame({"result": {"utterances": []}}, sequence=-2, is_last=True))
            await session.stop()

    asyncio.run(_run())


def test_volcengine_pause_suppresses_45000081_and_reconnects_on_resume() -> None:
    async def _run() -> None:
        ws_list: list[_FakeVolcWS] = []
        errors: list[tuple[str, str, str]] = []
        statuses: list[str] = []

        async def connector(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            w = _FakeVolcWS([])
            ws_list.append(w)
            return w

        async def on_transcript(ev: ASRTranscriptEvent) -> None:
            return None

        async def on_error(ch: str, code: str, msg: str) -> None:
            errors.append((ch, code, msg))

        async def on_status(ch: str, st: str) -> None:
            statuses.append(st)

        # Case A: paused -> server sends 45000081 -> resume reconnects cleanly with 0 errors
        session = VolcengineRealtimeASRSession(
            channel="loopback",
            access_key="tok-secret-pause",
            on_transcript=on_transcript,
            on_error=on_error,
            on_status=on_status,
            ws_connector=connector,
            handshake_grace_s=0.01,
            keepalive_interval_s=0.04,
        )
        await session.start()
        assert len(ws_list) == 1
        await session.pause()
        assert session.status == "paused"

        sent_at_pause = len(ws_list[0].sent)
        await asyncio.sleep(0.08)
        assert len(ws_list[0].sent) == sent_at_pause, "Keepalive must stop while paused"

        ws_list[0].push_incoming(
            _make_server_error_frame(45000081, "Timed out waiting for the next audio packet.")
        )
        await asyncio.sleep(0.05)
        assert errors == [], f"Paused 45000081 must not emit error, got {errors}"
        assert session.status == "paused"
        assert len(ws_list) == 1, "Must not reconnect while paused"

        await session.resume()
        assert len(ws_list) == 2
        assert session.status == "connected"
        ws_list[1].push_incoming(_make_server_response_frame({"result": {"utterances": []}}, sequence=-2, is_last=True))
        await session.stop()

        # Case B: paused -> server sends 45000081 -> direct stop() reports complete=True
        errors_b: list[tuple[str, str, str]] = []
        ws_b: list[_FakeVolcWS] = []

        async def connector_b(url: str, headers: dict[str, str], open_timeout: float, proxy_url: str | None = None):
            w = _FakeVolcWS([])
            ws_b.append(w)
            return w

        async def on_error_b(ch: str, code: str, msg: str) -> None:
            errors_b.append((ch, code, msg))

        session_b = VolcengineRealtimeASRSession(
            channel="mic",
            access_key="tok-secret-pause-stop",
            on_transcript=on_transcript,
            on_error=on_error_b,
            ws_connector=connector_b,
            handshake_grace_s=0.01,
            keepalive_interval_s=0.0,
        )
        await session_b.start()
        await session_b.pause()
        ws_b[0].push_incoming(
            _make_server_error_frame(45000081, "Timed out waiting for the next audio packet.")
        )
        await asyncio.sleep(0.05)
        await session_b.stop()
        assert errors_b == []
        assert session_b.last_stop_complete is True

    asyncio.run(_run())


