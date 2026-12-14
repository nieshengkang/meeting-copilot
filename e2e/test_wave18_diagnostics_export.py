"""Wave 18 diagnostics bundle export smoke tests (M18-BE-001 / CCR-014).

Anti-Fake scope note:
- Spawns real Python backend subprocesses (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Real HTTP auth (401), real daily file logging + redaction, real WebSocket JSON replay
  (transcript.final), real knowledge-base upload, real SQLite rows, and a real zip download.
- ASR / LLM / Embedding stay in Mock mode (development profile, `is_mock=true`); no real cloud
  key and no real audio device. An Electron main-process log file is pre-created on disk to
  verify it is exported (redacted) while unknown-prefix files are not.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import queue
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile

import httpx
import pytest
import websockets.sync.client

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"

EXPORT_PATH = "/api/v1/diagnostics/export"

FAKE_ASR_SECRET_ID = "E2E_FAKE_ASR_SECRET_ID_0001"
FAKE_ASR_SECRET_KEY = "E2E_FAKE_ASR_SECRET_KEY_0002"
FAKE_LLM_KEY = "sk-e2e-fake-llm-key-0003abcdef"
FAKE_EMBEDDING_KEY = "E2E_FAKE_EMBEDDING_KEY_0004"
FAKE_PROXY_PASSWORD = "E2E_FAKE_PROXY_PASSWORD_0005"
FAKE_VALUES = (
    FAKE_ASR_SECRET_ID,
    FAKE_ASR_SECRET_KEY,
    FAKE_LLM_KEY,
    FAKE_EMBEDDING_KEY,
    FAKE_PROXY_PASSWORD,
)

TRANSCRIPT_MARKER = "E2E_TRANSCRIPT_MARKER_7f3a9c"
KB_MARKER = "E2E_KB_BODY_MARKER_4b2e1d"
VOICEPRINT_MARKER = b"E2E_VOICEPRINT_VECTOR_MARKER_9f8e"
AUDIO_MARKER = b"RIFF_E2E_AUDIO_MARKER_5a6b"

_COUNTED_TABLES = (
    "meetings",
    "utterances",
    "segments",
    "speakers",
    "kb_documents",
    "kb_chunks",
    "app_settings",
)


class _BackendSubprocess:
    """Real `python -m app.main` subprocess with stdout handshake and stderr capture."""

    def __init__(self, data_dir: Path, *, log_file_enabled: bool | None = None) -> None:
        self.data_dir = data_dir
        self.log_file_enabled = log_file_enabled
        self.token = secrets.token_hex(32)
        self.proc: subprocess.Popen[str] | None = None
        self.host = ""
        self.port = 0
        self.version = ""
        self._stdout_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._threads: list[threading.Thread] = []

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.port}/ws/events?token={self.token}"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meeting_copilot.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def stderr_text(self) -> str:
        return "".join(self._stderr_lines)

    def start(self) -> _BackendSubprocess:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        pypath = env.get("PYTHONPATH", "")
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": self.token,
                "MC_DATA_DIR": str(self.data_dir),
                "MC_RUNTIME_PROFILE": "development",
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{pypath}" if pypath else str(BACKEND_DIR),
            }
        )
        # `None` keeps the backend default (file logging enabled); tests pass an explicit value.
        env.pop("MC_LOG_FILE_ENABLED", None)
        if self.log_file_enabled is not None:
            env["MC_LOG_FILE_ENABLED"] = "true" if self.log_file_enabled else "false"

        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.main"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.proc.stdout is not None and self.proc.stderr is not None

        def _drain_out() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            try:
                for ln in self.proc.stdout:
                    self._stdout_q.put(ln)
            finally:
                self._stdout_q.put(None)

        def _drain_err() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for ln in self.proc.stderr:
                self._stderr_lines.append(ln)

        t1 = threading.Thread(target=_drain_out, daemon=True)
        t2 = threading.Thread(target=_drain_err, daemon=True)
        t1.start()
        t2.start()
        self._threads = [t1, t2]

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                line = self._stdout_q.get(timeout=0.25)
            except queue.Empty:
                if self.proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            stripped = line.strip()
            if stripped.startswith("{"):
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if obj.get("event") == "server.ready":
                    self.host = str(obj["host"])
                    self.port = int(obj["port"])
                    self.version = str(obj["version"])
                    return self
        self.stop()
        raise AssertionError("Backend failed to emit server.ready:\n" + self.stderr_text())

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10.0)
        for thread in self._threads:
            thread.join(timeout=2.0)


@pytest.fixture(scope="module")
def w18_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("wave18_diagnostics_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        yield backend
    finally:
        backend.stop()


def _zip_members(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {
            name: archive.read(name).decode("utf-8", errors="replace")
            for name in archive.namelist()
        }


def _table_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in _COUNTED_TABLES
        }
    finally:
        conn.close()


def _run_json_replay(
    backend: _BackendSubprocess,
    client: httpx.Client,
    headers: dict[str, str],
) -> list[str]:
    """Run a real JSON replay over WebSocket and return the persisted transcript texts."""
    script = {
        "title": "Wave18 诊断包冒烟",
        "utterances": [
            {
                "channel": "mic",
                "text": f"{TRANSCRIPT_MARKER} 我们这次把积分过期规则改成滚动十二个月清零。",
                "start_ms": 0,
                "end_ms": 360,
            },
            {
                "channel": "loopback",
                "text": "明白，老用户在过期前三十天需要通过短信和站内信提醒。",
                "start_ms": 480,
                "end_ms": 840,
            },
        ],
    }
    texts: list[str] = []
    with websockets.sync.client.connect(backend.ws_url, open_timeout=10) as ws:
        initial = json.loads(ws.recv(timeout=5))
        assert initial.get("type") == "status", initial
        resp = client.post(
            "/api/v1/meetings/replay",
            headers=headers,
            files={
                "file": (
                    "wave18_diag_replay.json",
                    json.dumps(script, ensure_ascii=False).encode("utf-8"),
                    "application/json",
                )
            },
            data={"meeting_title": "Wave18 诊断包冒烟", "speed": "20.0"},
        )
        assert resp.status_code == 202, resp.text
        meeting_id = resp.json()["meeting_id"]

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            try:
                msg = json.loads(ws.recv(timeout=5))
            except TimeoutError as exc:  # pragma: no cover - only on a stalled replay
                raise AssertionError(
                    f"Replay stalled; texts={texts}\nstderr:\n{backend.stderr_text()}"
                ) from exc
            payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
            if msg.get("type") == "transcript.final" and payload.get("meeting_id") == meeting_id:
                texts.append(str(payload.get("text", "")))
            if msg.get("type") == "status" and payload.get("state") == "idle" and len(texts) >= 2:
                break
        else:  # pragma: no cover - only when the replay never finishes
            raise AssertionError(
                f"Replay did not finish; texts={texts}\nstderr:\n{backend.stderr_text()}"
            )
    return texts


def test_wave18_diagnostics_export_end_to_end(w18_backend: _BackendSubprocess) -> None:
    headers = {"X-MC-Token": w18_backend.token}
    today = date.today()
    yesterday = today - timedelta(days=1)
    expired = today - timedelta(days=8)
    today_log = f"backend-{today.isoformat()}.log"
    yesterday_log = f"backend-{yesterday.isoformat()}.log"
    electron_log = f"electron-{today.isoformat()}.log"

    # trust_env=False: local 127.0.0.1 backend must never go through HTTP_PROXY / NO_PROXY
    with httpx.Client(base_url=w18_backend.base_url, timeout=30.0, trust_env=False) as client:
        # 1. Auth gate: missing / wrong token -> 401 with the standard error envelope
        for bad_headers in ({}, {"X-MC-Token": "wrong-token"}):
            denied = client.get(EXPORT_PATH, headers=bad_headers)
            assert denied.status_code == 401
            assert denied.json()["error"]["code"] == "UNAUTHORIZED"

        # 2. Real knowledge-base upload carrying a body marker (default Mock embedding)
        kb_text = f"# Wave18 诊断冒烟\n\n{KB_MARKER} 这里是知识库正文，不允许进入诊断包。\n"
        upload = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=headers,
            files={"file": ("wave18-diag.txt", kb_text.encode("utf-8"), "text/plain")},
            data={"conflict_policy": "ask"},
        )
        assert upload.status_code == 201, upload.text

        # 3. Real JSON replay -> transcript.final events + persisted transcript rows
        transcript_texts = _run_json_replay(w18_backend, client, headers)
        assert len(transcript_texts) >= 2
        assert any(TRANSCRIPT_MARKER in text for text in transcript_texts)

        # 4. Real settings (provider + model names) and fake runtime secrets.
        #    Done after upload/replay so no provider call ever leaves this machine.
        settings = client.get("/api/v1/settings", headers=headers).json()
        settings["asr"] = {
            "provider": "dashscope",
            "app_id": "",
            "engine": "paraformer-realtime-v2",
            "hotwords_enabled": True,
        }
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
        saved = client.put("/api/v1/settings", json=settings, headers=headers)
        assert saved.status_code == 200, saved.text
        synced = client.put(
            "/api/v1/runtime/secrets",
            json={
                "asr": {"secret_id": FAKE_ASR_SECRET_ID, "secret_key": FAKE_ASR_SECRET_KEY},
                "llm_keys": {"default-mock": FAKE_LLM_KEY},
                "embedding_api_key": FAKE_EMBEDDING_KEY,
                "proxy_password": FAKE_PROXY_PASSWORD,
            },
            headers=headers,
        )
        assert synced.status_code == 200 and synced.json()["proxy_configured"] is True

        # 5. Voiceprint vector row + raw audio file on disk (must never be exported)
        conn = sqlite3.connect(str(w18_backend.db_path))
        try:
            conn.execute(
                """
                INSERT INTO speakers (
                    id, name, role, color, meeting_id, is_persistent,
                    embedding_blob, sample_duration_ms, created_at, updated_at
                )
                VALUES (?, ?, 'other', '#123456', NULL, 1, ?, 1000, ?, ?)
                """,
                (
                    "spk_w18_diag",
                    "诊断冒烟说话人",
                    VOICEPRINT_MARKER + bytes(192 * 4),
                    "2026-12-14T00:00:00Z",
                    "2026-12-14T00:00:00Z",
                ),
            )
            conn.commit()
        finally:
            conn.close()
        audio_dir = w18_backend.data_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        (audio_dir / "loopback.wav").write_bytes(AUDIO_MARKER + bytes(1024))

        # 6. Log files: default-on daily file logging, a pre-sync raw leak, an Electron
        #    main-process log, an unknown-prefix file, and an expired file
        assert w18_backend.logs_dir.is_dir(), "File logging must be enabled by default"
        (w18_backend.logs_dir / yesterday_log).write_text(
            f"old raw leak {FAKE_PROXY_PASSWORD} {FAKE_LLM_KEY} {w18_backend.token}\n",
            encoding="utf-8",
        )
        (w18_backend.logs_dir / electron_log).write_text(
            f"main-process line MC_AUTH_TOKEN={w18_backend.token} {FAKE_LLM_KEY}\n",
            encoding="utf-8",
        )
        (w18_backend.logs_dir / f"other-{today.isoformat()}.log").write_text(
            "unknown writer must never be exported\n", encoding="utf-8"
        )
        (w18_backend.logs_dir / f"backend-{expired.isoformat()}.log").write_text(
            f"expired {KB_MARKER}\n", encoding="utf-8"
        )

        # 7. Export must not change meeting / knowledge-base / settings data
        before = (
            _table_counts(w18_backend.db_path),
            client.get("/api/v1/settings", headers=headers).json(),
            client.get("/api/v1/meetings", headers=headers).json(),
            client.get("/api/v1/kbs", headers=headers).json(),
        )

        resp = client.get(EXPORT_PATH, headers=headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/zip"
        assert resp.headers["cache-control"] == "no-store"
        assert re.fullmatch(
            r'attachment; filename="meeting-copilot-diagnostics-\d{4}-\d{2}-\d{2}\.zip"',
            resp.headers["content-disposition"],
        )

        members = _zip_members(resp.content)
        assert sorted(members) == sorted(
            [
                "diagnostics.json",
                "settings.json",
                f"logs/{today_log}",
                f"logs/{yesterday_log}",
                f"logs/{electron_log}",
            ]
        )
        assert not any(name.startswith("logs/other-") for name in members)

        # 8. No secret, transcript text, knowledge-base text, voiceprint, or audio anywhere
        forbidden = [
            *FAKE_VALUES,
            w18_backend.token,
            TRANSCRIPT_MARKER,
            KB_MARKER,
            VOICEPRINT_MARKER.decode("ascii"),
            AUDIO_MARKER.decode("ascii"),
        ]
        forbidden.extend(text for text in transcript_texts if len(text) >= 6)
        for name, text in members.items():
            for needle in forbidden:
                assert needle not in text, f"{needle!r} leaked into {name}"
        assert all(
            not name.lower().endswith((".wav", ".pcm", ".mp3", ".m4a", ".bin", ".txt"))
            for name in members
        )
        assert "***" in members[f"logs/{today_log}"]
        assert "***" in members[f"logs/{yesterday_log}"]

        # 9. diagnostics.json content
        diagnostics = json.loads(members["diagnostics.json"])
        assert diagnostics["app"]["version"] == w18_backend.version
        assert isinstance(diagnostics["app"]["schema_version"], int)
        assert diagnostics["app"]["schema_version"] >= 6
        assert diagnostics["environment"]["runtime_profile"] == "development"
        assert diagnostics["environment"]["system"]
        assert diagnostics["environment"]["python_version"]
        assert diagnostics["runtime"]["log_file_enabled"] is True
        assert diagnostics["runtime"]["logs_included"] is True
        assert diagnostics["runtime"]["log_retention_days"] == 7
        assert diagnostics["runtime"]["log_max_total_bytes"] == 50 * 1024 * 1024
        assert diagnostics["feature_flags"]["mock_providers"] is True
        assert diagnostics["providers"]["asr"] == {
            "provider": "dashscope",
            "model": "paraformer-realtime-v2",
            "hotwords_enabled": True,
        }
        assert diagnostics["providers"]["llm"]["primary"]["model"] == "qwen-plus"
        assert diagnostics["providers"]["embedding"]["model"] == "text-embedding-v3"
        counts = diagnostics["ws_events"]["counts"]
        assert counts["status"] >= 1
        assert counts["transcript.final"] >= 2
        assert diagnostics["ws_events"]["total"] == sum(counts.values())
        assert isinstance(diagnostics["recent_errors"], list)
        assert diagnostics["logs"]["included"] is True
        assert diagnostics["logs"]["count"] == 3
        sources = {item["name"]: item["source"] for item in diagnostics["logs"]["files"]}
        assert sources == {
            today_log: "backend",
            yesterday_log: "backend",
            electron_log: "electron",
        }

        # 10. settings.json content (redacted snapshot, no credentials)
        snapshot = json.loads(members["settings.json"])
        assert set(snapshot) == {"audio", "asr", "llm", "embedding", "explain", "network"}
        assert snapshot["network"]["proxy_url"] == "http://127.0.0.1:7890"
        assert snapshot["network"]["proxy_username"] == "mc-proxy-user"
        flat_settings = json.dumps(snapshot, ensure_ascii=False)
        for token_name in ("api_key", "secret", "password", "token", "has_"):
            assert token_name not in flat_settings

        # 11. Write-time redaction on disk: the real WS `?token=` never lands in the log file
        on_disk = (w18_backend.logs_dir / today_log).read_text(encoding="utf-8")
        assert w18_backend.token not in on_disk
        assert "token=***" in on_disk
        for secret_value in FAKE_VALUES:
            assert secret_value not in on_disk

        # 12. Read-only guarantee
        after = (
            _table_counts(w18_backend.db_path),
            client.get("/api/v1/settings", headers=headers).json(),
            client.get("/api/v1/meetings", headers=headers).json(),
            client.get("/api/v1/kbs", headers=headers).json(),
        )
        assert after == before


def test_wave18_file_logging_disabled_writes_nothing(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    data_dir = tmp_path_factory.mktemp("wave18_diagnostics_disabled_data")
    backend = _BackendSubprocess(data_dir, log_file_enabled=False).start()
    headers = {"X-MC-Token": backend.token}
    try:
        with httpx.Client(base_url=backend.base_url, timeout=30.0, trust_env=False) as client:
            assert client.get("/api/v1/health").status_code == 200
            assert client.get(EXPORT_PATH).status_code == 401
            resp = client.get(EXPORT_PATH, headers=headers)
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "application/zip"

            # Nothing is written to disk, while stderr logging is preserved.
            assert not backend.logs_dir.exists()
            assert "Uvicorn running on" in backend.stderr_text()
            assert backend.token not in backend.stderr_text()

            # Fail-closed: historical log files left on disk are not exported either.
            backend.logs_dir.mkdir(parents=True, exist_ok=True)
            stale_name = f"backend-{date.today().isoformat()}.log"
            (backend.logs_dir / stale_name).write_text("stale historical log\n", encoding="utf-8")
            resp = client.get(EXPORT_PATH, headers=headers)
            assert resp.status_code == 200

        members = _zip_members(resp.content)
        assert sorted(members) == ["diagnostics.json", "settings.json"]
        assert not any(name.startswith("logs/") for name in members)
        assert "stale historical log" not in "\n".join(members.values())
        diagnostics = json.loads(members["diagnostics.json"])
        assert diagnostics["runtime"]["log_file_enabled"] is False
        assert diagnostics["runtime"]["logs_included"] is False
        assert diagnostics["logs"] == {
            "included": False,
            "files": [],
            "count": 0,
            "total_bytes": 0,
        }
    finally:
        backend.stop()
