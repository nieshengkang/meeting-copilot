"""M3 integration tests: REST endpoints, SQLite v3 migration, WAV/JSON replay WS stream, echo dedup, AC-7 to_thread."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.providers.mock import MockAudioCaptureProvider
from app.storage.database import (
    DEFAULT_SPEAKER_OTHER_COLOR,
    DEFAULT_SPEAKER_OTHER_ID,
    DEFAULT_SPEAKER_OTHER_NAME,
    DEFAULT_SPEAKER_SELF_COLOR,
    DEFAULT_SPEAKER_SELF_ID,
    DEFAULT_SPEAKER_SELF_NAME,
    SCHEMA_VERSION,
    Database,
)
from app.storage.settings_repo import default_settings_dict


def _make_wav_bytes(
    *,
    sample_rate: int = 48000,
    channels: int = 2,
    duration_ms: int = 2000,
    freq_hz: float = 440.0,
    amplitude: float = 0.4,
) -> bytes:
    n_samples = int(round(sample_rate * duration_ms / 1000.0))
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)
    mono = (amplitude * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    interleaved = np.repeat(mono[:, None], channels, axis=1).reshape(-1) if channels > 1 else mono
    raw = np.rint(np.clip(interleaved, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)
    return buf.getvalue()


def _collect_ws_until_idle(ws: Any, *, max_events: int = 80) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    saw_listening = False
    for _ in range(max_events):
        msg = ws.receive_json()
        events.append(msg)
        if msg["type"] == "status":
            state = msg["payload"]["state"]
            if state == "listening":
                saw_listening = True
            elif state == "idle" and saw_listening:
                break
    return events


# ---------------------------------------------------------------------------
# Auth & Error Codes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("GET", "/api/v1/audio/devices", {}),
        ("GET", "/api/v1/meetings/current", {}),
        ("GET", "/api/v1/meetings/mtg_nonexistent/utterances", {}),
        ("PATCH", "/api/v1/speakers/spk_other", {"json": {"name": "产品"}}),
        ("POST", "/api/v1/meetings/replay", {"files": {"file": ("a.json", b"[]", "application/json")}}),
    ],
)
def test_m3_rest_endpoints_require_auth_token(
    client: TestClient,
    method: str,
    path: str,
    kwargs: dict[str, Any],
) -> None:
    resp = client.request(method, path, **kwargs)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"

    resp_bad = client.request(method, path, headers={"X-MC-Token": "wrong"}, **kwargs)
    assert resp_bad.status_code == 401
    assert resp_bad.json()["error"]["code"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# AC-2: settings.asr.app_id Backward Compatibility & Device Enumeration
# ---------------------------------------------------------------------------


def test_settings_asr_app_id_backward_compat_and_persistence(
    app_factory: Callable[..., FastAPI],
    runtime_config: RuntimeConfig,
    auth_headers: dict[str, str],
) -> None:
    app1 = app_factory(config=runtime_config)
    with TestClient(app1) as c1:
        # 1. Default app_id is ""
        init = c1.get("/api/v1/settings", headers=auth_headers).json()
        assert init["asr"]["app_id"] == ""

        # 2. M1-style PUT without app_id remains valid
        legacy = default_settings_dict()
        legacy["asr"].pop("app_id", None)
        put_legacy = c1.put("/api/v1/settings", headers=auth_headers, json=legacy)
        assert put_legacy.status_code == 200
        assert put_legacy.json()["asr"]["app_id"] == ""

        # 3. Updating app_id persists across restart
        updated = default_settings_dict()
        updated["asr"]["provider"] = "tencent"
        updated["asr"]["app_id"] = "1300987654"
        put_new = c1.put("/api/v1/settings", headers=auth_headers, json=updated)
        assert put_new.status_code == 200
        assert put_new.json()["asr"]["app_id"] == "1300987654"

    app2 = app_factory(config=runtime_config)
    with TestClient(app2) as c2:
        reloaded = c2.get("/api/v1/settings", headers=auth_headers).json()
        assert reloaded["asr"]["app_id"] == "1300987654"
        assert reloaded["asr"]["provider"] == "tencent"


def test_audio_devices_endpoint_mock_and_real_shape(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    # Mock fallback provider
    app_mock = app_factory(audio_provider=MockAudioCaptureProvider())
    with TestClient(app_mock) as client_mock:
        resp = client_mock.get("/api/v1/audio/devices", headers=auth_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["backend"] == "mock"
        assert body["is_mock"] is True
        assert body["outputs"][0]["id"] == "default"
        assert body["outputs"][0]["is_loopback"] is True
        assert body["inputs"][0]["id"] == "default"
        assert body["inputs"][0]["is_loopback"] is False

    # Default app provider (real WASAPI on Windows with audio devices, or mock fallback on headless CI)
    app_default = app_factory()
    with TestClient(app_default) as client_def:
        resp = client_def.get("/api/v1/audio/devices", headers=auth_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["backend"] in {"wasapi", "mock"}
        assert isinstance(body["is_mock"], bool)
        assert (body["backend"] == "mock") == body["is_mock"]
        assert len(body["outputs"]) >= 1
        assert len(body["inputs"]) >= 1


# ---------------------------------------------------------------------------
# AC-5: SQLite Schema v2 -> v3 Smooth Migration & Speakers/Meetings/Utterances
# ---------------------------------------------------------------------------


def test_sqlite_smooth_migration_from_v2_to_v3_and_default_speakers(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v2.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at_ms INTEGER NOT NULL)")
    conn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_migrations VALUES (1, 1000), (2, 2000)")
    conn.execute("INSERT INTO app_settings VALUES ('app_settings_v1', '{\"asr\":{\"provider\":\"mock\"}}', 2000)")
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.initialize()

    with db.connection() as conn:
        versions = {int(row["version"]) for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        assert {1, 2, 3, SCHEMA_VERSION}.issubset(versions)
        assert SCHEMA_VERSION >= 3

        # Existing settings preserved
        row = conn.execute("SELECT value_json FROM app_settings WHERE key = 'app_settings_v1'").fetchone()
        assert row is not None and "mock" in row["value_json"]

        # Default speakers seeded
        speakers = {
            row["id"]: (row["name"], row["role"], row["color"])
            for row in conn.execute("SELECT id, name, role, color FROM speakers").fetchall()
        }
        assert speakers[DEFAULT_SPEAKER_SELF_ID] == (
            DEFAULT_SPEAKER_SELF_NAME,
            "self",
            DEFAULT_SPEAKER_SELF_COLOR,
        )
        assert speakers[DEFAULT_SPEAKER_OTHER_ID] == (
            DEFAULT_SPEAKER_OTHER_NAME,
            "other",
            DEFAULT_SPEAKER_OTHER_COLOR,
        )


def test_meetings_current_empty_and_404_errors(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.get("/api/v1/meetings/current", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == {"meeting": None}

    missing_utt = client.get("/api/v1/meetings/mtg_missing/utterances", headers=auth_headers)
    assert missing_utt.status_code == 404
    assert missing_utt.json()["error"]["code"] == "MEETING_NOT_FOUND"

    missing_spk = client.patch(
        "/api/v1/speakers/spk_unknown",
        headers=auth_headers,
        json={"name": "测试"},
    )
    assert missing_spk.status_code == 404
    assert missing_spk.json()["error"]["code"] == "SPEAKER_NOT_FOUND"


# ---------------------------------------------------------------------------
# AC-6: JSON Script Replay (Object & Array), WS Streaming, Echo Dedup & Speaker Rename
# ---------------------------------------------------------------------------


def test_json_object_replay_full_ws_pipeline_echo_dedup_persistence_and_rename(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    script = {
        "title": "会员积分 V3 需求评审",
        "utterances": [
            {
                "channel": "loopback",
                "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                "start_ms": 0,
                "end_ms": 1200,
                "partials": ["这次积分过期改成滚动"],
            },
            {
                "channel": "mic",
                "text": "收到，那退款扣减积分的优先级还是按最先过期先扣吗？",
                "start_ms": 1400,
                "end_ms": 2600,
                # Omit partials -> backend must auto-generate at least 1 prefix partial
            },
            {
                # Echo duplicate of previous mic utterance within 3000ms -> must be dropped!
                "channel": "loopback",
                "text": "收到那退款扣减积分的优先级还是按最先过期先扣吗",
                "start_ms": 2700,
                "end_ms": 3400,
            },
        ],
    }

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        init = ws.receive_json()
        assert init["type"] == "status"
        assert init["payload"]["state"] == "idle"

        resp = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={
                "file": (
                    "review_script.json",
                    json.dumps(script, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"speed": "20.0"},
        )
        assert resp.status_code == 202, resp.text
        accepted = resp.json()
        meeting_id = accepted["meeting_id"]
        assert accepted["source_mode"] == "replay"
        assert accepted["is_mock"] is True
        assert accepted["frame_count"] > 0
        assert accepted["duration_ms"] >= 3400

        events = _collect_ws_until_idle(ws)

    status_events = [e for e in events if e["type"] == "status"]
    partial_events = [e for e in events if e["type"] == "transcript.partial"]
    final_events = [e for e in events if e["type"] == "transcript.final"]

    # Audio levels must bounce > 0 during replay!
    assert any(
        e["payload"]["audio_levels"]["loopback"] > 0.0
        or e["payload"]["audio_levels"]["mic"] > 0.0
        for e in status_events
    ), f"Expected non-zero audio_levels in status events: {status_events}"

    # Final status must transition back to idle
    assert status_events[-1]["payload"]["state"] == "idle"

    # Partials received for both explicit and auto-generated entries
    assert len(partial_events) >= 2
    assert any(p["payload"]["text"] == "这次积分过期改成滚动" for p in partial_events)
    assert any(
        p["payload"]["channel"] == "mic" and p["payload"]["text"].startswith("收到")
        for p in partial_events
    )

    # Echo duplicate loopback final must be dropped -> exactly 2 finals persisted & emitted
    assert len(final_events) == 2
    assert final_events[0]["payload"]["channel"] == "loopback"
    assert final_events[0]["payload"]["speaker_id"] == "spk_other"
    assert final_events[0]["payload"]["speaker_name"] == "他人"
    assert final_events[0]["payload"]["speaker_color"] == "#2563eb"
    assert final_events[0]["payload"]["is_mock"] is True

    assert final_events[1]["payload"]["channel"] == "mic"
    assert final_events[1]["payload"]["speaker_id"] == "spk_self"
    assert final_events[1]["payload"]["speaker_name"] == "我"
    assert final_events[1]["payload"]["speaker_color"] == "#059669"

    # Meeting persisted with ended_at and duration_s
    cur_resp = client.get("/api/v1/meetings/current", headers=auth_headers)
    assert cur_resp.status_code == 200
    meeting = cur_resp.json()["meeting"]
    assert meeting["id"] == meeting_id
    assert meeting["title"] == "会员积分 V3 需求评审"
    assert meeting["status"] == "ended"
    assert meeting["source_mode"] == "replay"
    assert meeting["ended_at"] is not None
    assert meeting["duration_s"] >= 3

    # Utterances query matches persisted finals
    utt_resp = client.get(f"/api/v1/meetings/{meeting_id}/utterances", headers=auth_headers)
    assert utt_resp.status_code == 200
    items = utt_resp.json()["items"]
    assert len(items) == 2
    assert items[0]["start_ms"] <= items[1]["start_ms"]
    assert items[0]["speaker_name"] == "他人"

    # Rename speaker spk_other -> reflects immediately in utterance list
    rename_resp = client.patch(
        "/api/v1/speakers/spk_other",
        headers=auth_headers,
        json={"name": "产品-张三"},
    )
    assert rename_resp.status_code == 200
    assert rename_resp.json()["name"] == "产品-张三"

    utt_after = client.get(f"/api/v1/meetings/{meeting_id}/utterances", headers=auth_headers).json()["items"]
    assert utt_after[0]["speaker_name"] == "产品-张三"


def test_json_bare_array_replay_compatibility(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    bare_array = [
        {"text": "数组格式第一条会议内容", "start_ms": 0, "end_ms": 800},
        {"channel": "mic", "text": "数组格式第二条我方回复", "start_ms": 1000, "end_ms": 1800},
    ]

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        resp = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={
                "file": (
                    "bare_script.json",
                    json.dumps(bare_array, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"meeting_title": "裸数组剧本测试", "speed": "20.0"},
        )
        assert resp.status_code == 202
        meeting_id = resp.json()["meeting_id"]
        events = _collect_ws_until_idle(ws)

    finals = [e for e in events if e["type"] == "transcript.final"]
    assert len(finals) == 2
    assert finals[0]["payload"]["channel"] == "loopback"
    assert finals[1]["payload"]["channel"] == "mic"
    assert any(e["type"] == "transcript.partial" for e in events)

    meeting = client.get("/api/v1/meetings/current", headers=auth_headers).json()["meeting"]
    assert meeting["id"] == meeting_id
    assert meeting["title"] == "裸数组剧本测试"
    assert meeting["status"] == "ended"


# ---------------------------------------------------------------------------
# AC-6: Real WAV Resampling Replay + Zero Raw Audio Left on Disk + Error Codes
# ---------------------------------------------------------------------------


def test_wav_replay_soxr_resampling_ws_events_and_zero_audio_on_disk(
    client: TestClient,
    runtime_config: RuntimeConfig,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    wav_bytes = _make_wav_bytes(sample_rate=48000, channels=2, duration_ms=2000, amplitude=0.4)

    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        resp = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={"file": ("demo_48k_stereo.wav", wav_bytes, "audio/wav")},
            data={"meeting_title": "WAV 真实重采样测试", "channel": "loopback", "speed": "20.0"},
        )
        assert resp.status_code == 202, resp.text
        accepted = resp.json()
        assert accepted["source_mode"] == "replay"
        assert accepted["is_mock"] is True
        assert accepted["frame_count"] == 50
        assert accepted["duration_ms"] == 2000

        events = _collect_ws_until_idle(ws, max_events=120)

    status_events = [e for e in events if e["type"] == "status"]
    partials = [e for e in events if e["type"] == "transcript.partial"]
    finals = [e for e in events if e["type"] == "transcript.final"]

    assert any(e["payload"]["audio_levels"]["loopback"] > 0.1 for e in status_events)
    assert status_events[-1]["payload"]["state"] == "idle"
    assert len(partials) >= 1 and all(p["payload"]["is_mock"] is True for p in partials)
    assert len(finals) >= 1 and all(f["payload"]["is_mock"] is True for f in finals)

    # Privacy red line: ZERO .wav or .pcm files left anywhere under MC_DATA_DIR
    audio_files = [
        p
        for p in runtime_config.data_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in {".wav", ".pcm"}
    ]
    assert audio_files == [], f"Raw audio files persisted on disk: {audio_files}"


def test_replay_conflict_409_and_unsupported_format_400(
    client: TestClient,
    auth_token: str,
    auth_headers: dict[str, str],
) -> None:
    # 1. Unsupported extension -> 400 UNSUPPORTED_AUDIO_FORMAT
    bad_ext = client.post(
        "/api/v1/meetings/replay",
        headers=auth_headers,
        files={"file": ("audio.mp3", b"ID3fake", "audio/mpeg")},
    )
    assert bad_ext.status_code == 400
    assert bad_ext.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"

    # 2. Corrupted WAV -> 400 UNSUPPORTED_AUDIO_FORMAT
    bad_wav = client.post(
        "/api/v1/meetings/replay",
        headers=auth_headers,
        files={"file": ("broken.wav", b"not-a-valid-wav-header" * 4, "audio/wav")},
    )
    assert bad_wav.status_code == 400
    assert bad_wav.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"

    # 3. Invalid speed -> 422 VALIDATION_ERROR
    bad_speed = client.post(
        "/api/v1/meetings/replay",
        headers=auth_headers,
        files={"file": ("ok.json", b'[{"text":"hello"}]', "application/json")},
        data={"speed": "99.0"},
    )
    assert bad_speed.status_code == 422
    assert bad_speed.json()["error"]["code"] == "VALIDATION_ERROR"

    # 4. Active session conflict -> 409 MEETING_ALREADY_ACTIVE
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        assert ws.receive_json()["type"] == "status"
        ws.send_json({"type": "control", "payload": {"action": "start", "meeting_title": "活跃会议"}})
        started = ws.receive_json()
        assert started["payload"]["state"] == "listening"

        conflict = client.post(
            "/api/v1/meetings/replay",
            headers=auth_headers,
            files={"file": ("ok.json", b'[{"text":"hello"}]', "application/json")},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"

        ws.send_json({"type": "control", "payload": {"action": "stop"}})
        stopped = ws.receive_json()
        assert stopped["payload"]["state"] == "idle"


# ---------------------------------------------------------------------------
# WS Control: resume & toggle_mic
# ---------------------------------------------------------------------------


def test_ws_control_resume_and_toggle_mic(client: TestClient, auth_token: str) -> None:
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        init = ws.receive_json()
        assert init["payload"]["state"] == "idle"

        # start with mic_enabled=False -> mic ASR disabled
        ws.send_json(
            {
                "type": "control",
                "payload": {"action": "start", "meeting_title": "Mic Toggle Test", "mic_enabled": False},
            }
        )
        st1 = ws.receive_json()
        assert st1["payload"]["state"] == "listening"
        assert st1["payload"]["mic_enabled"] is False
        assert st1["payload"]["asr_status"]["loopback"] == "connected"
        assert st1["payload"]["asr_status"]["mic"] == "disabled"
        assert st1["payload"]["meeting_id"] is not None

        # toggle_mic -> True dynamically enables mic ASR session
        ws.send_json({"type": "control", "payload": {"action": "toggle_mic", "mic_enabled": True}})
        st2 = ws.receive_json()
        assert st2["payload"]["mic_enabled"] is True
        assert st2["payload"]["asr_status"]["mic"] == "connected"

        # pause -> paused
        ws.send_json({"type": "control", "payload": {"action": "pause"}})
        st3 = ws.receive_json()
        assert st3["payload"]["state"] == "paused"

        # resume -> listening (same meeting_id)
        ws.send_json({"type": "control", "payload": {"action": "resume"}})
        st4 = ws.receive_json()
        assert st4["payload"]["state"] == "listening"
        assert st4["payload"]["meeting_id"] == st1["payload"]["meeting_id"]

        # toggle_mic -> False disables mic channel cleanly
        ws.send_json({"type": "control", "payload": {"action": "toggle_mic", "mic_enabled": False}})
        st5 = ws.receive_json()
        assert st5["payload"]["mic_enabled"] is False
        assert st5["payload"]["asr_status"]["mic"] == "disabled"

        # stop -> idle
        ws.send_json({"type": "control", "payload": {"action": "stop"}})
        st6 = ws.receive_json()
        assert st6["payload"]["state"] == "idle"


# ---------------------------------------------------------------------------
# AC-7: KBService Offloads Synchronous Parse & Jieba/BM25 via asyncio.to_thread
# ---------------------------------------------------------------------------


def test_kb_service_offloads_parse_and_bm25_to_worker_thread(
    app_factory: Callable[..., FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.domain.kb.service as kb_service_mod

    app = app_factory()
    kb_service = app.state.kb_service

    parse_threads: list[int] = []
    bm25_threads: list[int] = []
    orig_parse = kb_service_mod.parse_document_bytes
    orig_bm25 = kb_service_mod.score_bm25_entry

    def _wrapped_parse(*args: Any, **kwargs: Any) -> Any:
        parse_threads.append(threading.get_ident())
        return orig_parse(*args, **kwargs)

    def _wrapped_bm25(*args: Any, **kwargs: Any) -> Any:
        bm25_threads.append(threading.get_ident())
        return orig_bm25(*args, **kwargs)

    monkeypatch.setattr(kb_service_mod, "parse_document_bytes", _wrapped_parse)
    monkeypatch.setattr(kb_service_mod, "score_bm25_entry", _wrapped_bm25)

    async def _run() -> None:
        loop_thread = threading.get_ident()
        await kb_service.upload_document(
            kb_id="default",
            raw_filename="积分规则-V1.0.md",
            file_bytes="# 积分规则 V1.0\n\n积分有效期为滚动12个月，支持到期前提醒。".encode("utf-8"),
        )
        res = await kb_service.search(query="积分有效期")
        assert len(res.hits) >= 1
        assert len(parse_threads) == 1 and parse_threads[0] != loop_thread
        assert len(bm25_threads) == 1 and bm25_threads[0] != loop_thread

    asyncio.run(_run())


def test_realtime_service_emits_silence_warning_and_recovers(
    app_factory: Callable[..., FastAPI],
) -> None:
    app = app_factory()
    realtime = app.state.realtime_service
    # Inject fast 120ms (3 x 40ms frames) silence window for deterministic integration test
    realtime._silence_monitor = type(realtime._silence_monitor)(
        rms_threshold=0.005,
        silence_duration_ms=120,
    )
    emitted: list[tuple[str, dict[str, Any]]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        emitted.append((event_type, payload))

    realtime.set_event_sink(_sink)

    async def _run() -> None:
        await realtime.handle_control(action="start", meeting_title="静音告警测试")
        silent_frame = b"\x00" * 1280
        await realtime.ingest_pcm_frame("loopback", silent_frame)
        await realtime.ingest_pcm_frame("loopback", silent_frame)
        assert realtime.status_payload()["silence_warning"] is False

        # 3rd silent frame reaches 120ms -> silence_warning flips True and emits status
        await realtime.ingest_pcm_frame("loopback", silent_frame)
        assert realtime.status_payload()["silence_warning"] is True
        assert any(
            t == "status" and p["silence_warning"] is True for t, p in emitted
        )

        # Loud frame restores audio -> silence_warning flips back to False
        loud_frame = (np.full(640, 8000, dtype="<i2")).tobytes()
        await realtime.ingest_pcm_frame("loopback", loud_frame)
        assert realtime.status_payload()["silence_warning"] is False
        assert emitted[-1][0] == "status" and emitted[-1][1]["silence_warning"] is False

        await realtime.handle_control(action="stop")

    asyncio.run(_run())
