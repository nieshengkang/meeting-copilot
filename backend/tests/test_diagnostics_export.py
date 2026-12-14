"""M18-BE-001 API tests: redacted diagnostics bundle export (AC-2 / AC-3 / AC-4).

The bundle is assembled from a whitelist; these tests inject fake secrets, transcript text,
knowledge-base text, voiceprint vectors, and audio bytes, then assert none of them appear
in any file of the exported zip.
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import APP_VERSION
from app.core.config import RuntimeConfig
from app.core.logging import DailyRotatingFileHandler, configure_logging
from app.domain.diagnostics.export import (
    build_diagnostics_zip,
    build_settings_snapshot,
    collect_log_files,
    load_log_file,
)
from app.domain.diagnostics.ws_counter import WSEventCounter
from app.storage.database import SCHEMA_VERSION

EXPORT_PATH = "/api/v1/diagnostics/export"

FAKE_ASR_SECRET_ID = "FAKE_ASR_SECRET_ID_0001"
FAKE_ASR_SECRET_KEY = "FAKE_ASR_SECRET_KEY_0002"
FAKE_LLM_KEY = "sk-fake-llm-key-0003abcdef"
FAKE_EMBEDDING_KEY = "FAKE_EMBEDDING_KEY_0004"
FAKE_PROXY_PASSWORD = "FAKE_PROXY_PASSWORD_0005"
FAKE_VALUES = (
    FAKE_ASR_SECRET_ID,
    FAKE_ASR_SECRET_KEY,
    FAKE_LLM_KEY,
    FAKE_EMBEDDING_KEY,
    FAKE_PROXY_PASSWORD,
)

TRANSCRIPT_MARKER = "DIAG_TRANSCRIPT_MARKER_7f3a9c"
KB_MARKER = "DIAG_KB_BODY_MARKER_4b2e1d"
VOICEPRINT_MARKER = b"DIAG_VOICEPRINT_VECTOR_MARKER_9f8e"
AUDIO_MARKER = b"RIFF_DIAG_AUDIO_MARKER_5a6b"

_COUNTED_TABLES = (
    "meetings",
    "utterances",
    "segments",
    "speakers",
    "kb_documents",
    "kb_chunks",
    "app_settings",
)


@pytest.fixture()
def restore_logging() -> Iterator[None]:
    """Restore root logger state after tests that call `configure_logging`."""
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    yield
    for handler in root.handlers:
        if isinstance(handler, DailyRotatingFileHandler):
            handler.close()
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def _zip_members(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {
            name: archive.read(name).decode("utf-8", errors="replace")
            for name in archive.namelist()
        }


def _export(client: TestClient, headers: dict[str, str]) -> dict[str, str]:
    resp = client.get(EXPORT_PATH, headers=headers)
    assert resp.status_code == 200
    return _zip_members(resp.content)


def _enable_file_logging(client: TestClient, config: RuntimeConfig) -> None:
    configure_logging(
        level="INFO",
        secret_filter=client.app.state.secret_filter,
        file_enabled=True,
        log_dir=config.logs_dir,
        extra_handlers=[client.app.state.error_buffer],
    )


def _seed_content(client: TestClient, config: RuntimeConfig) -> None:
    """Seed transcript / KB / voiceprint / audio markers through the storage layer."""
    now = "2026-12-14T00:00:00Z"
    kb_file = config.kb_files_dir / "diag.txt"
    kb_file.parent.mkdir(parents=True, exist_ok=True)
    kb_file.write_text(KB_MARKER, encoding="utf-8")
    audio_file = config.data_dir / "audio" / "loopback.wav"
    audio_file.parent.mkdir(parents=True, exist_ok=True)
    audio_file.write_bytes(AUDIO_MARKER + bytes(1024))

    database = client.app.state.database
    with database.connection() as conn:
        conn.execute(
            """
            INSERT INTO meetings (id, title, kb_ids_json, status, source_mode, started_at, created_at)
            VALUES (?, ?, '["default"]', 'ended', 'mock', ?, ?)
            """,
            ("mtg_diag", "诊断包测试会议", now, now),
        )
        conn.execute(
            """
            INSERT INTO speakers (
                id, name, role, color, meeting_id, is_persistent,
                embedding_blob, sample_duration_ms, created_at, updated_at
            )
            VALUES (?, ?, 'other', '#123456', ?, 1, ?, 1000, ?, ?)
            """,
            ("spk_diag", "说话人", "mtg_diag", VOICEPRINT_MARKER + bytes(192 * 4), now, now),
        )
        conn.execute(
            """
            INSERT INTO utterances (
                id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at
            )
            VALUES (?, ?, ?, 'loopback', ?, 0, 1000, ?)
            """,
            ("utt_diag", "mtg_diag", "spk_diag", TRANSCRIPT_MARKER, now),
        )
        conn.execute(
            """
            INSERT INTO segments (
                id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color,
                start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at
            )
            VALUES (?, ?, 1, ?, ?, '#123456', 0, 1000, ?, '["utt_diag"]', 0, 'done', ?)
            """,
            ("seg_diag", "mtg_diag", "spk_diag", "说话人", TRANSCRIPT_MARKER, now),
        )
        conn.execute(
            """
            INSERT INTO kb_documents (
                id, kb_id, filename, version, file_ext, file_size, file_path,
                content_md, status, chunk_count, created_at, updated_at
            )
            VALUES (?, 'default', 'diag.txt', 'v1', '.txt', ?, ?, ?, 'ready', 1, ?, ?)
            """,
            ("doc_diag", len(KB_MARKER), str(kb_file), KB_MARKER, now, now),
        )
        conn.execute(
            """
            INSERT INTO kb_chunks (
                id, kb_id, doc_id, chunk_index, heading_path, content, char_count, created_at
            )
            VALUES (?, 'default', ?, 0, '第一章', ?, ?, ?)
            """,
            ("chk_diag", "doc_diag", KB_MARKER, len(KB_MARKER), now),
        )


# ---------------------------------------------------------------------------
# AC-4: authentication
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_headers",
    [{}, {"X-MC-Token": ""}, {"X-MC-Token": "wrong-token"}],
)
def test_export_requires_token(client: TestClient, bad_headers: dict[str, str]) -> None:
    resp = client.get(EXPORT_PATH, headers=bad_headers)
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["error"]["code"] == "UNAUTHORIZED"
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert body["error"]["details"] == {}


# ---------------------------------------------------------------------------
# AC-2: zip structure, whitelist, and secret redaction
# ---------------------------------------------------------------------------


def test_export_zip_structure_headers_and_whitelist(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    resp = client.get(EXPORT_PATH, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert resp.headers["cache-control"] == "no-store"
    assert re.fullmatch(
        r'attachment; filename="meeting-copilot-diagnostics-\d{4}-\d{2}-\d{2}\.zip"',
        resp.headers["content-disposition"],
    )

    members = _zip_members(resp.content)
    # No file logging is configured for TestClient apps, so there is no logs/ entry.
    assert sorted(members) == ["diagnostics.json", "settings.json"]

    diagnostics = json.loads(members["diagnostics.json"])
    assert diagnostics["app"] == {"version": APP_VERSION, "schema_version": SCHEMA_VERSION}
    environment = diagnostics["environment"]
    assert environment["runtime_profile"] == "development"
    assert environment["system"] and environment["os"] and environment["python_version"]
    assert diagnostics["runtime"]["log_file_enabled"] is True
    assert diagnostics["runtime"]["logs_included"] is True
    assert diagnostics["runtime"]["log_retention_days"] == 7
    assert diagnostics["runtime"]["log_max_total_bytes"] == 50 * 1024 * 1024
    assert set(diagnostics["feature_flags"]) == {
        "health",
        "settings",
        "connectivity_test",
        "ws_gateway",
        "mock_providers",
        "real_audio_capture",
    }
    assert diagnostics["providers"]["asr"] == {
        "provider": "mock",
        "model": "16k_zh",
        "hotwords_enabled": False,
    }
    assert diagnostics["providers"]["llm"]["primary"]["model"] == "mock-gpt"
    assert diagnostics["providers"]["llm"]["fallback"] is None
    assert diagnostics["providers"]["embedding"]["model"] == "mock-embed"
    assert diagnostics["ws_events"] == {"total": 0, "counts": {}}
    assert diagnostics["recent_errors"] == []
    assert diagnostics["logs"] == {
        "included": True,
        "files": [],
        "count": 0,
        "total_bytes": 0,
    }

    settings = json.loads(members["settings.json"])
    assert set(settings) == {"audio", "asr", "llm", "embedding", "explain", "network"}
    assert settings["llm"]["profiles"][0]["name"] == "Mock LLM (本地演示)"
    flat = json.dumps(settings, ensure_ascii=False)
    for forbidden in ("api_key", "secret", "password", "token", "has_"):
        assert forbidden not in flat


def test_export_never_contains_injected_secrets(
    client: TestClient,
    auth_headers: dict[str, str],
    auth_token: str,
    runtime_config: RuntimeConfig,
    restore_logging: None,
) -> None:
    synced = client.put(
        "/api/v1/runtime/secrets",
        json={
            "asr": {"secret_id": FAKE_ASR_SECRET_ID, "secret_key": FAKE_ASR_SECRET_KEY},
            "llm_keys": {"default-mock": FAKE_LLM_KEY},
            "embedding_api_key": FAKE_EMBEDDING_KEY,
            "proxy_password": FAKE_PROXY_PASSWORD,
        },
        headers=auth_headers,
    )
    assert synced.status_code == 200
    assert synced.json()["proxy_configured"] is True

    _enable_file_logging(client, runtime_config)
    log = logging.getLogger("app.diagnostics.test")
    log.warning("sync probe api_key=%s secret_key=%s", FAKE_LLM_KEY, FAKE_ASR_SECRET_KEY)
    log.error(
        "raw values: %s | %s | %s | %s",
        FAKE_ASR_SECRET_ID,
        FAKE_ASR_SECRET_KEY,
        FAKE_EMBEDDING_KEY,
        FAKE_PROXY_PASSWORD,
    )
    log.info("ws url ws://127.0.0.1:9000/ws/events?token=%s", auth_token)

    # Simulate a line written before the secret was synced (raw on disk) and a foreign file.
    logs_dir = runtime_config.logs_dir
    today = datetime.now().date()
    yesterday = today - timedelta(days=1)
    today_name = f"backend-{today.isoformat()}.log"
    yesterday_name = f"backend-{yesterday.isoformat()}.log"
    (logs_dir / yesterday_name).write_text(
        f"old raw leak {FAKE_PROXY_PASSWORD} {FAKE_LLM_KEY} {auth_token}\n",
        encoding="utf-8",
    )
    (logs_dir / "notes.txt").write_text(f"foreign {FAKE_PROXY_PASSWORD}\n", encoding="utf-8")

    members = _export(client, auth_headers)

    assert sorted(members) == sorted(
        ["diagnostics.json", "settings.json", f"logs/{today_name}", f"logs/{yesterday_name}"]
    )
    for name, text in members.items():
        for secret in (*FAKE_VALUES, auth_token):
            assert secret not in text, f"secret leaked into {name}"
    assert "***" in members[f"logs/{today_name}"]
    assert "***" in members[f"logs/{yesterday_name}"]

    # Write-time redaction: the on-disk file is already clean.
    on_disk = (logs_dir / today_name).read_text(encoding="utf-8")
    for secret in (*FAKE_VALUES, auth_token):
        assert secret not in on_disk
    assert "token=***" in on_disk
    # The foreign file is not part of the whitelist.
    assert not any("notes" in name for name in members)


def test_settings_snapshot_whitelists_keys_and_strips_url_credentials() -> None:
    raw = {
        "asr": {
            "provider": "volcengine",
            "app_id": "app-1",
            "engine": "seedasr_twopass",
            "hotwords_enabled": True,
            "api_key": "LEAK_ASR_KEY",
            "secret_key": "LEAK_ASR_SECRET",
            "has_credentials": True,
        },
        "llm": {
            "primary_profile_id": "p1",
            "fallback_profile_id": None,
            "profiles": [
                {
                    "id": "p1",
                    "name": "DeepSeek",
                    "provider": "openai_compat",
                    "base_url": "https://mc-user:LEAK_BASEURL_PW@api.example.com/v1",
                    "model": "deepseek-chat",
                    "api_key": "LEAK_LLM_KEY",
                }
            ],
            "llm_keys": {"p1": "LEAK_LLM_KEY"},
        },
        "network": {
            "mode": "custom",
            "proxy_url": "http://proxy-user:LEAK_PROXY_PW@127.0.0.1:7890",
            "proxy_username": "proxy-user",
            "proxy_password": "LEAK_PROXY_PW",
            "no_proxy": "localhost,127.0.0.1",
        },
        "unknown_section": {"foo": "bar"},
    }
    snapshot = build_settings_snapshot(raw, runtime_secrets=["app-1"])
    serialized = json.dumps(snapshot, ensure_ascii=False)

    assert "LEAK" not in serialized
    assert "unknown_section" not in snapshot
    assert snapshot["asr"] == {
        "provider": "volcengine",
        "app_id": "***",  # registered as a runtime secret value
        "engine": "seedasr_twopass",
        "hotwords_enabled": True,
    }
    assert snapshot["llm"]["profiles"] == [
        {
            "id": "p1",
            "name": "DeepSeek",
            "provider": "openai_compat",
            "base_url": "https://api.example.com/v1",
            "model": "deepseek-chat",
        }
    ]
    assert snapshot["network"] == {
        "mode": "custom",
        "proxy_url": "http://127.0.0.1:7890",
        "proxy_username": "proxy-user",
        "no_proxy": "localhost,127.0.0.1",
    }


def test_export_settings_snapshot_reflects_saved_settings_without_credentials(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    settings = client.get("/api/v1/settings", headers=auth_headers).json()
    settings["asr"] = {
        "provider": "dashscope",
        "app_id": "",
        "engine": "paraformer-realtime-v2",
        "hotwords_enabled": True,
    }
    settings["llm"]["profiles"][0]["base_url"] = "https://mc-user:FAKE_BASEURL_PW@api.example.com/v1"
    settings["llm"]["profiles"][0]["model"] = "qwen-plus"
    settings["embedding"] = {
        "provider": "openai_compat",
        "base_url": "https://api.example.com/v1",
        "model": "text-embedding-v3",
    }
    settings["network"] = {
        "mode": "custom",
        "proxy_url": "http://127.0.0.1:7890",
        "proxy_username": "mc-proxy-user",
        "no_proxy": "localhost,127.0.0.1",
    }
    saved = client.put("/api/v1/settings", json=settings, headers=auth_headers)
    assert saved.status_code == 200

    members = _export(client, auth_headers)
    snapshot = json.loads(members["settings.json"])
    diagnostics = json.loads(members["diagnostics.json"])

    assert snapshot["llm"]["profiles"][0]["base_url"] == "https://api.example.com/v1"
    assert snapshot["network"]["proxy_url"] == "http://127.0.0.1:7890"
    assert snapshot["network"]["proxy_username"] == "mc-proxy-user"
    assert "FAKE_BASEURL_PW" not in members["settings.json"]
    assert diagnostics["providers"]["asr"] == {
        "provider": "dashscope",
        "model": "paraformer-realtime-v2",
        "hotwords_enabled": True,
    }
    assert diagnostics["providers"]["llm"]["primary"]["model"] == "qwen-plus"
    assert diagnostics["providers"]["embedding"] == {
        "provider": "openai_compat",
        "model": "text-embedding-v3",
        "base_url": "https://api.example.com/v1",
    }


# ---------------------------------------------------------------------------
# AC-3: no audio / transcript / knowledge-base text / voiceprint vectors
# ---------------------------------------------------------------------------


def test_export_excludes_transcript_kb_voiceprint_and_audio_content(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    _seed_content(client, runtime_config)

    members = _export(client, auth_headers)
    blob = "\n".join(members.values())

    for marker in (
        TRANSCRIPT_MARKER,
        KB_MARKER,
        VOICEPRINT_MARKER.decode("ascii"),
        AUDIO_MARKER.decode("ascii"),
        "诊断包测试会议",
    ):
        assert marker not in blob
    assert sorted(members) == ["diagnostics.json", "settings.json"]
    assert all(
        not name.lower().endswith((".wav", ".pcm", ".mp3", ".m4a", ".bin", ".txt", ".md"))
        for name in members
    )

    # The markers really exist in the database / data directory (the test is meaningful).
    database = client.app.state.database
    with database.connection() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM utterances WHERE text = ?", (TRANSCRIPT_MARKER,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM segments WHERE raw_text = ?", (TRANSCRIPT_MARKER,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM kb_chunks WHERE content = ?", (KB_MARKER,)
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM speakers WHERE embedding_blob = ?",
                (VOICEPRINT_MARKER + bytes(192 * 4),),
            ).fetchone()[0]
            == 1
        )
    assert (runtime_config.kb_files_dir / "diag.txt").read_text(encoding="utf-8") == KB_MARKER
    assert (runtime_config.data_dir / "audio" / "loopback.wav").exists()


# ---------------------------------------------------------------------------
# Logs window, read-only guarantee, counters, and error summary
# ---------------------------------------------------------------------------


def test_export_includes_only_last_7_days_of_backend_logs(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    logs_dir = runtime_config.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().date()
    for offset in range(0, 10):
        (logs_dir / f"backend-{(today - timedelta(days=offset)).isoformat()}.log").write_text(
            f"day-{offset}\n", encoding="utf-8"
        )
    (logs_dir / f"main-{today.isoformat()}.log").write_text("electron log\n", encoding="utf-8")

    members = _export(client, auth_headers)

    expected = [f"logs/backend-{(today - timedelta(days=offset)).isoformat()}.log" for offset in range(0, 7)]
    assert sorted(name for name in members if name.startswith("logs/")) == sorted(expected)
    assert "day-6" in members[expected[-1]]
    assert "day-7" not in "\n".join(members.values())
    assert "electron log" not in "\n".join(members.values())

    diagnostics = json.loads(members["diagnostics.json"])
    assert diagnostics["logs"]["count"] == 7
    assert diagnostics["logs"]["total_bytes"] == sum(
        (logs_dir / Path(name).name).stat().st_size for name in expected
    )


def test_export_is_read_only(
    client: TestClient,
    auth_headers: dict[str, str],
    runtime_config: RuntimeConfig,
) -> None:
    _seed_content(client, runtime_config)

    def _snapshot() -> tuple[Any, ...]:
        database = client.app.state.database
        with database.connection() as conn:
            counts = {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in _COUNTED_TABLES
            }
        return (
            counts,
            client.get("/api/v1/settings", headers=auth_headers).json(),
            client.get("/api/v1/meetings", headers=auth_headers).json(),
            client.get("/api/v1/kbs", headers=auth_headers).json(),
        )

    before = _snapshot()
    assert client.get(EXPORT_PATH, headers=auth_headers).status_code == 200
    assert client.get(EXPORT_PATH, headers=auth_headers).status_code == 200
    assert _snapshot() == before


def test_export_reports_ws_event_counts_by_name(
    client: TestClient,
    auth_headers: dict[str, str],
    auth_token: str,
) -> None:
    with client.websocket_connect(f"/ws/events?token={auth_token}") as ws:
        first = json.loads(ws.receive_text())
        assert first["type"] == "status"
        ws.send_text(json.dumps({"type": "ping", "payload": {"client_ts_ms": 123}}))
        pong = json.loads(ws.receive_text())
        assert pong["type"] == "pong"

    members = _export(client, auth_headers)
    diagnostics = json.loads(members["diagnostics.json"])
    counts = diagnostics["ws_events"]["counts"]
    assert counts["status"] >= 1
    assert counts["pong"] >= 1
    assert diagnostics["ws_events"]["total"] == sum(counts.values())
    assert auth_token not in members["diagnostics.json"]


def test_export_recent_errors_are_redacted(client: TestClient, auth_headers: dict[str, str]) -> None:
    client.app.state.secret_store.sync(
        update_embedding_key=True, embedding_api_key="embed-secret-value-123"
    )
    log = logging.getLogger("app.diagnostics.errors")
    log.warning("warn noise")
    log.error(
        "probe failed api_key=%s raw=%s",
        "sk-proj-abcdefgh12345",
        "embed-secret-value-123",
    )

    members = _export(client, auth_headers)
    errors = json.loads(members["diagnostics.json"])["recent_errors"]

    assert errors
    last = errors[-1]
    assert last["level"] == "ERROR"
    assert last["logger"] == "app.diagnostics.errors"
    assert "sk-proj-abcdefgh12345" not in last["message"]
    assert "embed-secret-value-123" not in last["message"]
    assert "***" in last["message"]
    assert "sk-proj-abcdefgh12345" not in members["diagnostics.json"]


def test_export_when_file_logging_disabled(
    app_factory: Any,
    auth_token: str,
    auth_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    config = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=auth_token,
        data_dir=tmp_path / "disabled",
        log_file_enabled=False,
    )
    with TestClient(app_factory(config=config)) as client:
        members = _export(client, auth_headers)

    assert sorted(members) == ["diagnostics.json", "settings.json"]
    diagnostics = json.loads(members["diagnostics.json"])
    assert diagnostics["runtime"]["log_file_enabled"] is False
    assert diagnostics["runtime"]["logs_included"] is False
    assert diagnostics["logs"] == {
        "included": False,
        "files": [],
        "count": 0,
        "total_bytes": 0,
    }
    assert not (tmp_path / "disabled" / "logs").exists()


def test_export_omits_historical_logs_when_file_logging_disabled(
    app_factory: Any,
    auth_token: str,
    auth_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    """Fail-closed: log files left on disk are not exported once the switch is off."""
    config = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=auth_token,
        data_dir=tmp_path / "disabled",
        log_file_enabled=False,
    )
    today = datetime.now().date()
    logs_dir = config.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    for offset in (0, 1, 6):
        (logs_dir / f"backend-{(today - timedelta(days=offset)).isoformat()}.log").write_text(
            f"historical day-{offset}\n", encoding="utf-8"
        )

    with TestClient(app_factory(config=config)) as client:
        members = _export(client, auth_headers)

    assert sorted(members) == ["diagnostics.json", "settings.json"]
    assert not any(name.startswith("logs/") for name in members)
    assert "historical" not in "\n".join(members.values())
    diagnostics = json.loads(members["diagnostics.json"])
    assert diagnostics["runtime"]["log_file_enabled"] is False
    assert diagnostics["runtime"]["logs_included"] is False
    assert diagnostics["logs"] == {
        "included": False,
        "files": [],
        "count": 0,
        "total_bytes": 0,
    }
    # The files stay on disk; only the export is fail-closed.
    assert len(list(logs_dir.glob("backend-*.log"))) == 3


# ---------------------------------------------------------------------------
# Domain helpers
# ---------------------------------------------------------------------------


def test_ws_event_counter_counts_names_only() -> None:
    counter = WSEventCounter()
    counter.increment("status")
    counter.increment("status")
    counter.increment("transcript.final")
    counter.increment("")  # never raises; counted as "unknown"

    assert counter.snapshot() == {"status": 2, "transcript.final": 1, "unknown": 1}
    assert counter.total() == 4
    counter.reset()
    assert counter.snapshot() == {}


def test_collect_log_files_and_zip_whitelist(tmp_path: Path) -> None:
    today = datetime.now().date()
    for offset in range(0, 9):
        (tmp_path / f"backend-{(today - timedelta(days=offset)).isoformat()}.log").write_bytes(b"x")
    (tmp_path / "main-2026-12-14.log").write_bytes(b"x")
    (tmp_path / "backend-2026-12-14.log.bak").write_bytes(b"x")
    (tmp_path / f"electron-{today.isoformat()}.log").write_bytes(b"x")

    files = collect_log_files(tmp_path)
    assert len(files) == 8
    assert {path.name.split("-")[0] for path in files} == {"backend", "electron"}

    content = build_diagnostics_zip(
        diagnostics={"app": {"version": "1.0.0"}},
        settings_snapshot={"asr": {"provider": "mock"}},
        log_files=[
            ("backend-2026-12-14.log", b"ok"),
            ("electron-2026-12-14.log", b"ok"),
            ("../../evil.txt", b"evil"),
            ("audio.wav", b"evil"),
            ("main-2026-12-14.log", b"evil"),
        ],
    )
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert sorted(archive.namelist()) == [
            "diagnostics.json",
            "logs/backend-2026-12-14.log",
            "logs/electron-2026-12-14.log",
            "settings.json",
        ]
        assert archive.read("logs/backend-2026-12-14.log") == b"ok"
        assert archive.read("logs/electron-2026-12-14.log") == b"ok"
        assert json.loads(archive.read("diagnostics.json")) == {"app": {"version": "1.0.0"}}

    without_logs = build_diagnostics_zip(
        diagnostics={"app": {"version": "1.0.0"}},
        settings_snapshot={"asr": {"provider": "mock"}},
        log_files=[("backend-2026-12-14.log", b"ok")],
        include_logs=False,
    )
    with zipfile.ZipFile(io.BytesIO(without_logs)) as archive:
        assert sorted(archive.namelist()) == ["diagnostics.json", "settings.json"]


def test_load_log_file_redacts_and_truncates(tmp_path: Path) -> None:
    path = tmp_path / "backend-2026-12-14.log"
    path.write_text("tail-secret-xyz " + "a" * 100 + "\n", encoding="utf-8")

    redacted = load_log_file(path, runtime_secrets=["tail-secret-xyz"])
    assert b"tail-secret-xyz" not in redacted
    assert b"***" in redacted

    truncated = load_log_file(path, runtime_secrets=[], max_bytes=10)
    text = truncated.decode("utf-8")
    assert text.startswith("[truncated: last 10 bytes of ")
    assert len(text.splitlines()[-1]) <= 10

    assert load_log_file(tmp_path / "missing.log") == b""
