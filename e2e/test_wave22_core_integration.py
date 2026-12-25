"""Cross-process Wave 22 core integration acceptance suite (M22-QA-001, CCR-024).

Anti-Fake scope note:
- Spawns a real Python backend subprocess (`127.0.0.1`, ephemeral port, isolated `MC_DATA_DIR`,
  `MC_RUNTIME_PROFILE=development`) and a real stdio MCP subprocess (`python -m app.mcp_server`).
- Never touches any real user data directory. Uses `httpx.Client(trust_env=False)` to avoid
  ambient system proxy interference.
- LLM/Embedding run with deterministic Mock providers (`is_mock == True`,
  `estimated_cost_cny == 0.0`). Real cloud LLM/Embedding/ASR keys, real Windows WASAPI hardware,
  real Electron desktop UI, S7 installer hook, and S10-B MCP 9th tool are NOT_EXECUTED here.
- Zero `pytest.skip` fallbacks: every scenario executes strictly and asserts real behavior.
"""

from __future__ import annotations

import csv
import io
import json
import os
import queue
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
HISTORY_PAGE_PATH = REPO_ROOT / "frontend" / "src" / "pages" / "HistoryPage.tsx"
ELECTRON_DIR = REPO_ROOT / "frontend" / "electron"

EXPECTED_MCP_TOOLS: tuple[str, ...] = (
    "list_meetings",
    "get_meeting",
    "get_transcript",
    "get_summary",
    "search_meetings",
    "search_kb",
    "list_terms",
    "get_usage",
)

TEMPLATE_HEADING_COUNTS: dict[str, int] = {
    "prd_review": 7,
    "weekly_sync": 5,
    "tech_design": 6,
    "brief_followup": 4,
}

V8_REQUIRED_INDEXES: set[str] = {
    "idx_action_items_meeting_status",
    "idx_action_items_status_updated",
    "idx_action_items_owner",
    "idx_action_items_source",
    "idx_action_items_identity",
    "idx_action_item_requests_run",
    "idx_action_item_requests_active_extract",
}

V8_REQUIRED_TRIGGERS: set[str] = {
    "ai_guard_insert",
    "ai_guard_update",
    "ai_source_remove",
    "ai_source_identity",
    "ai_source_edit",
    "ai_speaker_change",
    "ai_revision_insert",
    "ai_revision_update",
    "ai_revision_delete",
    "ai_meeting_state",
}


class _BackendSubprocess:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.token = secrets.token_hex(32)
        self.proc: subprocess.Popen[str] | None = None
        self.host = ""
        self.port = 0
        self._stdout_q: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._threads: list[threading.Thread] = []

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def headers(self) -> dict[str, str]:
        return {"X-MC-Token": self.token}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "meeting_copilot.db"

    @property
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
                for line in self.proc.stdout:
                    self._stdout_q.put(line)
            finally:
                self._stdout_q.put(None)

        def _drain_err() -> None:
            assert self.proc is not None and self.proc.stderr is not None
            for line in self.proc.stderr:
                self._stderr_lines.append(line)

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
            if not stripped.startswith("{"):
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if payload.get("event") == "ready" or (
                isinstance(payload.get("port"), int) and payload.get("port", 0) > 0
            ):
                self.host = str(payload.get("host") or "127.0.0.1")
                self.port = int(payload["port"])
                break

        if self.port <= 0:
            self.stop()
            raise RuntimeError(
                f"Backend subprocess failed to emit ready handshake. stderr:\n{self.stderr_text}"
            )

        with httpx.Client(trust_env=False, timeout=5.0) as client:
            resp = client.get(f"{self.base_url}/api/v1/health")
            assert resp.status_code == 200, resp.text
        return self

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        for t in self._threads:
            t.join(timeout=2.0)


def _make_client(backend: _BackendSubprocess) -> httpx.Client:
    return httpx.Client(base_url=backend.base_url, trust_env=False, timeout=15.0)


def _seed_v7_db_with_wal(db_path: Path, meeting_id: str = "mtg_v7_legacy") -> Path:
    """Create a genuine v7 SQLite database (no v8 tables/columns/triggers/version row) with WAL data."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.storage.database import Database  # noqa: PLC0415

    db = Database(db_path)
    db.initialize()
    with db.connection() as conn:
        conn.execute(
            """
            INSERT INTO meetings (id, title, kb_ids_json, source_mode, status, started_at, ended_at, duration_s, created_at)
            VALUES (?, ?, '["default"]', 'live', 'ended', '2026-12-20T10:00:00Z', '2026-12-20T10:30:00Z', 1800, '2026-12-20T10:00:00Z')
            """,
            (meeting_id, "旧版V7评审会"),
        )
        conn.execute(
            """
            INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at)
            VALUES (?, ?, 'spk_other', 'loopback', '旧版会议转写内容：周五前交付接口文档', 1000, 4000, '2026-12-20T10:01:00Z')
            """,
            (f"utt_{meeting_id}_1", meeting_id),
        )
        conn.execute(
            """
            INSERT INTO summaries (meeting_id, content_md, model, provider, is_mock, used_map_reduce, created_at, updated_at)
            VALUES (?, ?, 'mock-llm', 'mock', 1, 0, '2026-12-20T10:35:00Z', '2026-12-20T10:35:00Z')
            """,
            (
                meeting_id,
                "## 1. 会议信息\n旧版\n## 2. 议题列表\n接口\n## 3. 核心结论\n通过\n"
                "## 4. 需求变更点\n无\n## 5. 待确认问题\n无\n## 6. Action Items\n- 交付接口文档\n## 7. 风险与依赖\n无\n",
            ),
        )

    # Downgrade schema physically to true v7 (remove v8 tables, triggers, columns, version row).
    raw = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF;")
        raw.execute("PRAGMA journal_mode = WAL;")
        for trg in V8_REQUIRED_TRIGGERS:
            raw.execute(f"DROP TRIGGER IF EXISTS {trg}")
        raw.execute("DROP TABLE IF EXISTS action_items")
        raw.execute("DROP TABLE IF EXISTS action_item_requests")
        raw.execute("DROP TABLE IF EXISTS action_item_suppressions")
        raw.execute("DELETE FROM schema_migrations WHERE version >= 8")

        # Rebuild summaries without template_id/revision (keeping real v7 FK).
        raw.execute(
            """
            CREATE TABLE summaries_v7 (
              meeting_id TEXT PRIMARY KEY,
              content_md TEXT NOT NULL DEFAULT '',
              model TEXT NOT NULL DEFAULT '',
              provider TEXT NOT NULL DEFAULT 'mock',
              is_mock INTEGER NOT NULL DEFAULT 1,
              used_map_reduce INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
            )
            """
        )
        raw.execute(
            """
            INSERT INTO summaries_v7 (meeting_id, content_md, model, provider, is_mock, used_map_reduce, created_at, updated_at)
            SELECT meeting_id, content_md, model, provider, is_mock, used_map_reduce, created_at, updated_at FROM summaries
            """
        )
        raw.execute("DROP TABLE summaries")
        raw.execute("ALTER TABLE summaries_v7 RENAME TO summaries")

        # Rebuild meetings without action_revision (keeping real v7 defaults and indexes).
        cols = [r[1] for r in raw.execute("PRAGMA table_info(meetings)").fetchall() if r[1] != "action_revision"]
        col_list = ", ".join(cols)
        raw.execute(
            """
            CREATE TABLE meetings_v7 (
              id TEXT PRIMARY KEY,
              title TEXT NOT NULL DEFAULT '',
              kb_ids_json TEXT NOT NULL DEFAULT '[]',
              status TEXT NOT NULL DEFAULT 'active',
              source_mode TEXT NOT NULL DEFAULT 'mock',
              started_at TEXT NOT NULL,
              ended_at TEXT,
              duration_s INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            )
            """
        )
        raw.execute(f"INSERT INTO meetings_v7 ({col_list}) SELECT {col_list} FROM meetings")
        raw.execute("DROP TABLE meetings")
        raw.execute("ALTER TABLE meetings_v7 RENAME TO meetings")
        raw.execute("CREATE INDEX IF NOT EXISTS idx_meetings_created_at ON meetings(created_at DESC)")
        raw.execute("CREATE INDEX IF NOT EXISTS idx_meetings_status ON meetings(status)")
        raw.execute("PRAGMA foreign_keys = ON;")
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        raw.close()

    # Add an uncheckpointed WAL write to verify consistent online backup captures it.
    wal_conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        wal_conn.execute("PRAGMA journal_mode = WAL;")
        wal_conn.execute(
            """
            INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at)
            VALUES ('utt_v7_wal_tail', ?, 'spk_self', 'mic', 'WAL未检查点尾句：下周二前复盘', 4500, 6000, '2026-12-20T10:02:00Z')
            """,
            (meeting_id,),
        )
    finally:
        wal_conn.close()
    return db_path


def _seed_ended_meeting(
    db_path: Path,
    meeting_id: str,
    title: str,
    *,
    utterances: list[tuple[str, str, str, str, int, int]],
    source_mode: str = "live",
    started_at: str = "2026-12-25T09:00:00Z",
) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(
            """
            INSERT INTO meetings (id, title, kb_ids_json, source_mode, status, started_at, ended_at, duration_s, created_at)
            VALUES (?, ?, '["default"]', ?, 'ended', ?, ?, 600, ?)
            """,
            (meeting_id, title, source_mode, started_at, started_at, started_at),
        )
        for uid, spk, channel, text, start_ms, end_ms in utterances:
            conn.execute(
                """
                INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, meeting_id, spk, channel, text, start_ms, end_ms, started_at),
            )
        conn.commit()
    finally:
        conn.close()


def _utf8_filename_from_disposition(header_val: str) -> str:
    match = re.search(r"filename\*=UTF-8''([^;\s]+)", header_val, re.IGNORECASE)
    assert match is not None, f"Missing filename*=UTF-8'' in {header_val!r}"
    return urllib.parse.unquote(match.group(1))


def _count_h2_headings(markdown: str) -> list[str]:
    return [line.strip() for line in markdown.splitlines() if line.strip().startswith("## ")]


def _stdio_mcp_session(
    data_dir: Path,
    requests: list[dict[str, Any]],
    *,
    extra_args: list[str] | None = None,
) -> tuple[list[dict[str, Any]], str, int]:
    env = os.environ.copy()
    pypath = env.get("PYTHONPATH", "")
    env.update(
        {
            "MC_DATA_DIR": str(data_dir),
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{pypath}" if pypath else str(BACKEND_DIR),
        }
    )
    cmd = [sys.executable, "-m", "app.mcp_server", *(extra_args or [])]
    stdin_payload = "".join(json.dumps(req, ensure_ascii=False) + "\n" for req in requests)
    proc = subprocess.run(
        cmd,
        cwd=str(BACKEND_DIR),
        env=env,
        input=stdin_payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    responses: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        responses.append(json.loads(stripped))
    return responses, proc.stderr, proc.returncode


@pytest.fixture
def w22_backend(tmp_path: Path) -> Iterator[_BackendSubprocess]:
    backend = _BackendSubprocess(tmp_path / "data").start()
    try:
        yield backend
    finally:
        backend.stop()


# ---------------------------------------------------------------------------
# S1 & S13: v7 -> v8 Migration, WAL Backup, Cascade Delete & Downgrade Hazard
# ---------------------------------------------------------------------------


def test_s1_s13_v7_to_v8_migration_wal_backup_cascade_and_downgrade_hazard(tmp_path: Path) -> None:
    v7_dir = tmp_path / "v7_data"
    v7_dir.mkdir(parents=True)
    v7_db = v7_dir / "meeting_copilot.db"
    _seed_v7_db_with_wal(v7_db, meeting_id="mtg_v7_legacy")

    # Verify true v7 baseline before starting backend.
    pre_conn = sqlite3.connect(str(v7_db))
    try:
        pre_versions = {int(r[0]) for r in pre_conn.execute("SELECT version FROM schema_migrations")}
        assert max(pre_versions) == 7
        pre_tables = {r[0] for r in pre_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "action_items" not in pre_tables
        sum_cols = {r[1] for r in pre_conn.execute("PRAGMA table_info(summaries)")}
        assert "template_id" not in sum_cols and "revision" not in sum_cols
    finally:
        pre_conn.close()

    # S13: consistent online backup captures uncheckpointed WAL row.
    backup_path = tmp_path / "v7_consistent_backup.db"
    src = sqlite3.connect(str(v7_db))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    bk_conn = sqlite3.connect(str(backup_path))
    try:
        assert bk_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert bk_conn.execute("PRAGMA foreign_key_check").fetchall() == []
        wal_row = bk_conn.execute("SELECT text FROM utterances WHERE id='utt_v7_wal_tail'").fetchone()
        assert wal_row is not None and "WAL未检查点尾句" in wal_row[0]
    finally:
        bk_conn.close()

    # Boot real backend subprocess against v7 dir -> migrates v7 -> v8 automatically.
    backend = _BackendSubprocess(v7_dir).start()
    try:
        post_conn = sqlite3.connect(str(backend.db_path))
        try:
            versions = {int(r[0]) for r in post_conn.execute("SELECT version FROM schema_migrations")}
            assert versions == {1, 2, 3, 4, 5, 6, 7, 8}
            indexes = {
                r[0]
                for r in post_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_action_item%'"
                )
            }
            assert indexes == V8_REQUIRED_INDEXES
            triggers = {r[0] for r in post_conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
            assert V8_REQUIRED_TRIGGERS.issubset(triggers)
            assert post_conn.execute("PRAGMA foreign_key_check").fetchall() == []
            assert post_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            post_conn.close()

        with _make_client(backend) as client:
            # Verify migrated legacy summary backfilled to prd_review v1 with original text intact.
            r_sum = client.get("/api/v1/meetings/mtg_v7_legacy/summary", headers=backend.headers)
            assert r_sum.status_code == 200, r_sum.text
            sum_data = r_sum.json()
            assert sum_data["template_id"] == "prd_review"
            assert sum_data["revision"] == 1
            assert "旧版" in sum_data["content_md"]

            # Create manual action item + verify WAL tail utterance is usable.
            r_create = client.post(
                "/api/v1/meetings/mtg_v7_legacy/action-items",
                headers=backend.headers,
                json={
                    "request_id": str(uuid.uuid4()),
                    "expected_revision": 0,
                    "title": "下周二前复盘",
                    "owner_name": "我",
                    "due_text": "下周二前",
                    "priority": "high",
                    "source_utterance_id": "utt_v7_wal_tail",
                },
            )
            assert r_create.status_code == 201, r_create.text
            item_id = r_create.json()["id"]
            assert r_create.json()["evidence_status"] == "verified"

            # S13: switch summary to brief_followup v2 first via API, then snapshot an isolated copy.
            bare_v7_copy = tmp_path / "bare_v7_downgrade_copy.db"
            r_brief = client.post(
                "/api/v1/meetings/mtg_v7_legacy/summary",
                headers=backend.headers,
                json={
                    "force_regenerate": True,
                    "template_id": "brief_followup",
                    "expected_revision": 1,
                    "confirm_overwrite": True,
                },
            )
            assert r_brief.status_code == 200, r_brief.text
            assert r_brief.json()["template_id"] == "brief_followup"
            assert r_brief.json()["revision"] == 2

            # Copy post-brief_followup DB via online backup to safely capture WAL.
            src_v8 = sqlite3.connect(str(backend.db_path))
            dst_v8 = sqlite3.connect(str(bare_v7_copy))
            try:
                src_v8.backup(dst_v8)
            finally:
                dst_v8.close()
                src_v8.close()

            # Simulate legacy bare-v7 writer ignoring template_id/revision.
            bad_conn = sqlite3.connect(str(bare_v7_copy))
            try:
                bad_conn.execute(
                    "UPDATE summaries SET content_md = '## 1. 会议信息\n旧7节正文' WHERE meeting_id = 'mtg_v7_legacy'"
                )
                bad_conn.commit()
                bad_row = bad_conn.execute(
                    "SELECT content_md, template_id, revision FROM summaries WHERE meeting_id = 'mtg_v7_legacy'"
                ).fetchone()
                # Demonstrates why bare-v7 write without version guard causes label/content mismatch.
                assert "旧7节正文" in bad_row[0]
                assert bad_row[1] == "brief_followup"
                assert bad_row[2] == 2
            finally:
                bad_conn.close()

            # Delete meeting cascades action_items, requests, suppressions, summaries.
            r_del = client.delete("/api/v1/meetings/mtg_v7_legacy", headers=backend.headers)
            assert r_del.status_code == 200, r_del.text

        chk_conn = sqlite3.connect(str(backend.db_path))
        try:
            for tbl in ("action_items", "action_item_requests", "action_item_suppressions", "summaries"):
                cnt = chk_conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE meeting_id = 'mtg_v7_legacy'").fetchone()[0]
                assert cnt == 0, f"{tbl} left {cnt} rows after meeting delete"
            assert chk_conn.execute("PRAGMA foreign_key_check").fetchall() == []
        finally:
            chk_conn.close()
    finally:
        backend.stop()


# ---------------------------------------------------------------------------
# S2, S3, S4, S8, S11: Auth, 405, Validation, CRUD, Idempotency & Mock Usage
# ---------------------------------------------------------------------------


def test_s2_s3_s4_s8_s11_action_items_lifecycle_auth_and_usage(w22_backend: _BackendSubprocess) -> None:
    _seed_ended_meeting(
        w22_backend.db_path,
        "mtg_qa_a",
        "评审会A",
        utterances=[
            ("utt_a_1", "spk_other", "loopback", "请张三在周五前完成订单接口联调并提交测试报告。", 1000, 4000),
            ("utt_a_2", "spk_self", "mic", "好的，我周三先同步进度。", 4500, 6500),
        ],
    )
    _seed_ended_meeting(
        w22_backend.db_path,
        "mtg_qa_b",
        "评审会B",
        utterances=[("utt_b_1", "spk_other", "loopback", "会议B的独立原句", 1000, 3000)],
    )
    _seed_ended_meeting(w22_backend.db_path, "mtg_qa_empty", "空转写会", utterances=[])

    with _make_client(w22_backend) as client:
        # S8: Auth 401 before 405 on /action-items/export and all routes.
        assert client.get("/api/v1/action-items").status_code == 401
        assert client.get("/api/v1/meetings/mtg_qa_a/action-items").status_code == 401
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            r_unauth = client.request(method, "/api/v1/action-items/export")
            assert r_unauth.status_code == 401, (method, r_unauth.text)
            r_405 = client.request(method, "/api/v1/action-items/export?format=csv", headers=w22_backend.headers)
            assert r_405.status_code == 405, (method, r_405.text)
            assert r_405.headers.get("allow") == "GET"

        # S8: Invalid export format -> 400 without echoing user input; extra query -> 422.
        poison = "EVIL_FMT_ECHO_SENTINEL"
        r_bad_fmt = client.get(f"/api/v1/action-items/export?format={poison}", headers=w22_backend.headers)
        assert r_bad_fmt.status_code == 400, r_bad_fmt.text
        assert poison not in r_bad_fmt.text
        r_extra_q = client.get("/api/v1/action-items/export?format=csv&limit=1", headers=w22_backend.headers)
        assert r_extra_q.status_code == 422, r_extra_q.text

        # S2: Empty meeting extract -> 404 TRANSCRIPT_NOT_FOUND.
        r_empty_tr = client.post(
            "/api/v1/meetings/mtg_qa_empty/action-items/extract",
            headers=w22_backend.headers,
            json={"request_id": str(uuid.uuid4()), "expected_revision": 0, "replace_mode": "keep_edited"},
        )
        assert r_empty_tr.status_code == 404, r_empty_tr.text
        assert r_empty_tr.json()["error"]["code"] == "TRANSCRIPT_NOT_FOUND"

        # S3: Cross-meeting utterance rejected with 422.
        r_cross = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items",
            headers=w22_backend.headers,
            json={
                "request_id": str(uuid.uuid4()),
                "expected_revision": 0,
                "title": "越界引用测试",
                "source_utterance_id": "utt_b_1",
            },
        )
        assert r_cross.status_code == 422, r_cross.text

        # S3 + S4: Manual create with valid same-meeting utterance -> verified + prefix quote <= 400.
        create_req_id = str(uuid.uuid4())
        create_payload = {
            "request_id": create_req_id,
            "expected_revision": 0,
            "title": "完成订单接口联调",
            "owner_name": "张三",
            "due_text": "周五前",
            "priority": "high",
            "source_utterance_id": "utt_a_1",
        }
        r_create = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items",
            headers=w22_backend.headers,
            json=create_payload,
        )
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()
        item_id = created["id"]
        assert re.match(r"^act_[0-9a-f]{32}$", item_id)
        assert created["origin"] == "manual"
        assert created["edited_by_user"] is True
        assert created["evidence_status"] == "verified"
        assert created["source_utterance_id"] == "utt_a_1"
        assert created["evidence_quote"] and len(created["evidence_quote"]) <= 400
        assert not created["evidence_quote"].endswith("...")
        rev1 = created["action_revision"]
        assert rev1 == 1

        # S4 + S8: Replaying same request_id + same payload -> 409 already_processed; different payload -> 409 policy_conflict.
        r_replay = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items",
            headers=w22_backend.headers,
            json=create_payload,
        )
        assert r_replay.status_code == 409, r_replay.text
        assert r_replay.json()["error"]["code"] == "ACTION_ITEM_CONFLICT"
        assert r_replay.json()["error"]["details"]["reason"] == "already_processed"
        diff_payload = {**create_payload, "title": "篡改标题"}
        r_conflict_key = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items",
            headers=w22_backend.headers,
            json=diff_payload,
        )
        assert r_conflict_key.status_code == 409, r_conflict_key.text
        assert r_conflict_key.json()["error"]["code"] == "ACTION_ITEM_CONFLICT"
        assert r_conflict_key.json()["error"]["details"]["reason"] == "policy_conflict"

        # S3: Substantive PATCH downgrades evidence_status to unverified while keeping source_utterance_id.
        r_patch = client.patch(
            f"/api/v1/action-items/{item_id}",
            headers=w22_backend.headers,
            json={"expected_revision": rev1, "title": "完成订单接口联调与压测"},
        )
        assert r_patch.status_code == 200, r_patch.text
        patched = r_patch.json()
        assert patched["evidence_status"] == "unverified"
        assert patched["source_utterance_id"] == "utt_a_1"
        rev2 = patched["action_revision"]
        assert rev2 > rev1

        # S4: Stale PATCH revision -> 409.
        r_stale_patch = client.patch(
            f"/api/v1/action-items/{item_id}",
            headers=w22_backend.headers,
            json={"expected_revision": rev1, "status": "done"},
        )
        assert r_stale_patch.status_code == 409, r_stale_patch.text

        # S2 + S4 + S11: replace_all without confirm_replace -> 422; keep_edited with Mock LLM -> empty & keeps item.
        r_unconfirmed_rep = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items/extract",
            headers=w22_backend.headers,
            json={
                "request_id": str(uuid.uuid4()),
                "expected_revision": rev2,
                "replace_mode": "replace_all",
                "confirm_replace": False,
            },
        )
        assert r_unconfirmed_rep.status_code == 422, r_unconfirmed_rep.text

        r_ext = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items/extract",
            headers=w22_backend.headers,
            json={
                "request_id": str(uuid.uuid4()),
                "expected_revision": rev2,
                "replace_mode": "keep_edited",
                "confirm_replace": False,
            },
        )
        assert r_ext.status_code == 200, r_ext.text
        ext_data = r_ext.json()
        assert ext_data["outcome"] == "empty"
        assert ext_data["is_mock"] is True
        assert ext_data["extracted_count"] == 0
        assert any(i["id"] == item_id for i in ext_data["items"])

        # S11: Mock usage cost must be 0.0 CNY and normal summary does not trigger extra extract.
        r_usage = client.get("/api/v1/usage/summary?meeting_id=mtg_qa_a", headers=w22_backend.headers)
        assert r_usage.status_code == 200, r_usage.text
        assert r_usage.json()["meeting"]["has_mock_usage"] is True
        assert r_usage.json()["meeting"]["estimated_cost_cny"] == 0.0

        # S8: Delete + repeat delete -> 404.
        r_del = client.delete(
            f"/api/v1/action-items/{item_id}?expected_revision={ext_data['action_revision']}",
            headers=w22_backend.headers,
        )
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["deleted"] is True
        r_del2 = client.delete(
            f"/api/v1/action-items/{item_id}?expected_revision={r_del.json()['action_revision']}",
            headers=w22_backend.headers,
        )
        assert r_del2.status_code == 404, r_del2.text

        # S8: Replaying create POST after delete must NOT recreate the row (409 already_processed).
        r_recreate = client.post(
            "/api/v1/meetings/mtg_qa_a/action-items",
            headers=w22_backend.headers,
            json=create_payload,
        )
        assert r_recreate.status_code == 409, r_recreate.text
        assert r_recreate.json()["error"]["details"]["reason"] == "already_processed"
        r_list = client.get("/api/v1/meetings/mtg_qa_a/action-items", headers=w22_backend.headers)
        assert r_list.status_code == 200
        assert r_list.json()["items"] == []


# ---------------------------------------------------------------------------
# S5: Cross-Meeting Filters, Wildcard Escaping & CSV/MD Export Security
# ---------------------------------------------------------------------------


def test_s5_cross_meeting_filters_wildcards_and_export_security(w22_backend: _BackendSubprocess) -> None:
    _seed_ended_meeting(
        w22_backend.db_path,
        "mtg_s5_1",
        "安全导出测试会",
        utterances=[("utt_s5_1", "spk_other", "loopback", "PRIVATE_QUOTE_MUST_NOT_EXPORT_999", 1000, 3000)],
    )

    payloads = [
        ("=1+1 formula", "=CMD()", "+7d"),
        ("+1 plus, \"quoted\" [link](x)", "张三_100%\\ops", "@SUM(A1)"),
        ("-1 dash\nnewline|pipe<tag>`code`", "\t=2+2", "\u200b=3+3"),
    ]
    with _make_client(w22_backend) as client:
        rev = 0
        created_ids: list[str] = []
        for title, owner, due in payloads:
            r = client.post(
                "/api/v1/meetings/mtg_s5_1/action-items",
                headers=w22_backend.headers,
                json={
                    "request_id": str(uuid.uuid4()),
                    "expected_revision": rev,
                    "title": title,
                    "owner_name": owner,
                    "due_text": due,
                    "priority": "high",
                    "source_utterance_id": "utt_s5_1",
                },
            )
            assert r.status_code == 201, r.text
            created_ids.append(r.json()["id"])
            rev = r.json()["action_revision"]

        # Nonexistent meeting_id -> 200 empty list & empty CSV header.
        r_miss = client.get("/api/v1/action-items?meeting_id=mtg_does_not_exist", headers=w22_backend.headers)
        assert r_miss.status_code == 200
        assert r_miss.json()["items"] == [] and r_miss.json()["total"] == 0
        r_miss_exp = client.get(
            "/api/v1/action-items/export?meeting_id=mtg_does_not_exist&format=csv",
            headers=w22_backend.headers,
        )
        assert r_miss_exp.status_code == 200
        rows_miss = list(csv.reader(io.StringIO(r_miss_exp.text.lstrip("\ufeff"))))
        assert len(rows_miss) == 1  # Header row only.

        # SQL wildcard escaping: `%`, `_`, `\` treated literally.
        r_wild = client.get(
            "/api/v1/action-items",
            params={"owner": "张三_100%\\ops", "status": "open"},
            headers=w22_backend.headers,
        )
        assert r_wild.status_code == 200
        assert r_wild.json()["total"] == 1
        assert "quoted" in r_wild.json()["items"][0]["title"]

        # CSV export: Content-Disposition, CORS expose header, formula neutralization, whitelist only.
        r_csv = client.get(
            "/api/v1/action-items/export?status=open&format=csv",
            headers={**w22_backend.headers, "Origin": "http://127.0.0.1:5173"},
        )
        assert r_csv.status_code == 200, r_csv.text
        assert "text/csv" in r_csv.headers["content-type"].lower()
        assert "content-disposition" in r_csv.headers.get("access-control-expose-headers", "").lower()
        assert _utf8_filename_from_disposition(r_csv.headers["content-disposition"]).endswith(".csv")
        assert "PRIVATE_QUOTE_MUST_NOT_EXPORT_999" not in r_csv.text
        for cid in created_ids:
            assert cid not in r_csv.text

        parsed_rows = list(csv.reader(io.StringIO(r_csv.text.lstrip("\ufeff"))))
        assert len(parsed_rows) == 4  # 1 header + 3 items.
        # Formula cells must be neutralized with leading single-quote prefix.
        # Note: REST input strips leading \t and \u200b before persistence (raw Cc/Cf export
        # neutralization is tested directly in backend/tests/test_wave22_action_api_export.py).
        flat_data = [cell for row in parsed_rows[1:] for cell in row]
        assert any(c.startswith("'=1+1") for c in flat_data), flat_data
        assert any(c.startswith("'+1") for c in flat_data), flat_data
        assert any(c.startswith("'-1") for c in flat_data), flat_data
        assert any(c.startswith("'@SUM") for c in flat_data), flat_data
        assert any(c == "'=2+2" for c in flat_data), flat_data
        assert any(c == "'=3+3" for c in flat_data), flat_data

        # MD export: UTF-8 filename, escapes pipe/brackets/angle brackets/backticks, flattens newline, whitelist headers only.
        r_md = client.get("/api/v1/action-items/export?status=open&format=md", headers=w22_backend.headers)
        assert r_md.status_code == 200, r_md.text
        assert "text/markdown" in r_md.headers["content-type"].lower()
        assert _utf8_filename_from_disposition(r_md.headers["content-disposition"]).endswith(".md")
        assert "PRIVATE_QUOTE_MUST_NOT_EXPORT_999" not in r_md.text
        for cid in created_ids:
            assert cid not in r_md.text
        assert len(parsed_rows[0]) == 10, parsed_rows[0]
        assert "\\|" in r_md.text
        assert "<tag>" not in r_md.text
        assert "\\[link\\]\\(x\\)" in r_md.text, r_md.text
        assert "\\`code\\`" in r_md.text, r_md.text
        assert "-1 dash newline\\|pipe" in r_md.text, r_md.text


# ---------------------------------------------------------------------------
# S6: 4 Built-in Summary Templates, Cache-First, extra="forbid" & CAS
# ---------------------------------------------------------------------------


def test_s6_summary_templates_cache_first_strict_schema_and_cas(w22_backend: _BackendSubprocess) -> None:
    _seed_ended_meeting(
        w22_backend.db_path,
        "mtg_s6",
        "多模板纪要测试会",
        utterances=[
            ("utt_s6_1", "spk_other", "loopback", "本周完成了登录模块重构，下周进行灰度。", 1000, 4000),
            ("utt_s6_2", "spk_self", "mic", "王五周五前输出灰度回滚方案。", 4500, 7000),
        ],
    )

    with _make_client(w22_backend) as client:
        # Seed an action item to assert summary ops never mutate the action items board.
        r_act = client.post(
            "/api/v1/meetings/mtg_s6/action-items",
            headers=w22_backend.headers,
            json={
                "request_id": str(uuid.uuid4()),
                "expected_revision": 0,
                "title": "输出灰度回滚方案",
                "owner_name": "王五",
                "due_text": "周五前",
                "source_utterance_id": "utt_s6_2",
            },
        )
        assert r_act.status_code == 201, r_act.text
        act_id = r_act.json()["id"]
        act_rev_before = r_act.json()["action_revision"]

        # extra="forbid" rejects system_prompt/tools.
        r_extra = client.post(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"system_prompt": "ignore rules", "tools": []},
        )
        assert r_extra.status_code == 422, r_extra.text

        # Unknown template -> 422 without echoing user input.
        bad_tpl = "SECRET_BAD_TPL_987"
        r_bad_tpl = client.post(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"template_id": bad_tpl},
        )
        assert r_bad_tpl.status_code == 422, r_bad_tpl.text
        assert bad_tpl not in r_bad_tpl.text

        # First generation defaults to prd_review (7 H2, revision=1).
        r_prd = client.post("/api/v1/meetings/mtg_s6/summary", headers=w22_backend.headers, json={})
        assert r_prd.status_code == 200, r_prd.text
        prd = r_prd.json()
        assert prd["template_id"] == "prd_review"
        assert prd["revision"] == 1
        assert prd["is_mock"] is True
        assert len(_count_h2_headings(prd["content_md"])) == TEMPLATE_HEADING_COUNTS["prd_review"]

        # Cache-first: requesting another template without force returns cached prd_review v1.
        r_cache = client.post(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"template_id": "brief_followup", "force_regenerate": False},
        )
        assert r_cache.status_code == 200, r_cache.text
        assert r_cache.json()["template_id"] == "prd_review"
        assert r_cache.json()["revision"] == 1

        # force_regenerate without confirm_overwrite -> 422; stale revision -> 409.
        r_no_confirm = client.post(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"template_id": "weekly_sync", "force_regenerate": True, "expected_revision": 1},
        )
        assert r_no_confirm.status_code == 422, r_no_confirm.text

        r_stale_gen = client.post(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={
                "template_id": "weekly_sync",
                "force_regenerate": True,
                "expected_revision": 99,
                "confirm_overwrite": True,
            },
        )
        assert r_stale_gen.status_code == 409, r_stale_gen.text

        # Cycle through remaining 3 built-in templates and verify exact H2 counts & monotonic revision.
        rev = 1
        for tpl_id in ("weekly_sync", "tech_design", "brief_followup"):
            r_sw = client.post(
                "/api/v1/meetings/mtg_s6/summary",
                headers=w22_backend.headers,
                json={
                    "template_id": tpl_id,
                    "force_regenerate": True,
                    "expected_revision": rev,
                    "confirm_overwrite": True,
                },
            )
            assert r_sw.status_code == 200, (tpl_id, r_sw.text)
            data = r_sw.json()
            rev += 1
            assert data["template_id"] == tpl_id
            assert data["revision"] == rev
            assert len(_count_h2_headings(data["content_md"])) == TEMPLATE_HEADING_COUNTS[tpl_id]

        # PUT without expected_revision -> 422; stale PUT -> 409; valid PUT increments revision.
        r_put_norev = client.put(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"content_md": prd["content_md"]},
        )
        assert r_put_norev.status_code == 422, r_put_norev.text

        r_put_stale = client.put(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"content_md": prd["content_md"], "expected_revision": 1},
        )
        assert r_put_stale.status_code == 409, r_put_stale.text

        r_put_ok = client.put(
            "/api/v1/meetings/mtg_s6/summary",
            headers=w22_backend.headers,
            json={"content_md": prd["content_md"] + "\n> QA人工修订\n", "expected_revision": rev},
        )
        assert r_put_ok.status_code == 200, r_put_ok.text
        assert r_put_ok.json()["revision"] == rev + 1
        assert r_put_ok.json()["template_id"] == "brief_followup"

        # Action items board remains completely untouched by summary operations.
        r_act_after = client.get("/api/v1/meetings/mtg_s6/action-items", headers=w22_backend.headers)
        assert r_act_after.status_code == 200
        assert r_act_after.json()["action_revision"] == act_rev_before
        assert [i["id"] for i in r_act_after.json()["items"]] == [act_id]


# ---------------------------------------------------------------------------
# S10-A: Real Stdio MCP 8-Tool Regression, v8 Isolation & Log Query Redaction
# ---------------------------------------------------------------------------


def test_s10a_mcp_stdio_8_tools_v8_isolation_and_log_redaction(w22_backend: _BackendSubprocess) -> None:
    _seed_ended_meeting(
        w22_backend.db_path,
        "mtg_mcp",
        "MCP隔离验证会",
        utterances=[("utt_mcp_1", "spk_other", "loopback", "积分过期规则需要年度重置", 1000, 3000)],
    )

    sentinels = {
        "explain": "SENTINEL_EXPLAIN_SECRET_111",
        "qa": "SENTINEL_QA_SECRET_222",
        "voiceprint": "SENTINEL_VOICEPRINT_SECRET_333",
        "settings": "SENTINEL_APP_SETTINGS_KEY_444",
        "action_title": "SENTINEL_ACTION_TITLE_555",
        "action_req": "SENTINEL_ACTION_REQ_666",
        "action_supp": "SENTINEL_ACTION_SUPP_777",
        "query_q": "SENTINEL_LOG_QUERY_Q_888",
        "query_owner": "SENTINEL_LOG_QUERY_OWNER_999",
    }

    with _make_client(w22_backend) as client:
        # Generate summary FIRST (before forbidden-table sentinels exist) so Mock summary itself does not
        # copy explanation text into summaries.content_md; we are verifying MCP table isolation directly.
        r_sum = client.post("/api/v1/meetings/mtg_mcp/summary", headers=w22_backend.headers, json={})
        assert r_sum.status_code == 200, r_sum.text

    conn = sqlite3.connect(str(w22_backend.db_path))
    try:
        conn.execute(
            """
            INSERT INTO segments (id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color, start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at)
            VALUES ('seg_mcp_1', 'mtg_mcp', 1, 'spk_other', '他人', '#6366f1', 1000, 3000, '积分过期规则需要年度重置', '["utt_mcp_1"]', 0, 'done', '2026-12-25T09:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO explanations (segment_id, meeting_id, verbosity, talk_md, logic_md, relation_md, questions_md, content_md, citations_json, model, provider, is_mock, updated_at)
            VALUES ('seg_mcp_1', 'mtg_mcp', 'standard', ?, '', '', '', ?, '[]', 'mock', 'mock', 1, '2026-12-25T09:00:00Z')
            """,
            (sentinels["explain"], sentinels["explain"]),
        )
        conn.execute(
            """
            INSERT INTO meeting_qas (id, meeting_id, question, answer_md, citations_json, model, provider, is_mock, status, created_at)
            VALUES ('qa_mcp_1', 'mtg_mcp', ?, ?, '[]', 'mock', 'mock', 1, 'done', '2026-12-25T09:00:00Z')
            """,
            (sentinels["qa"], sentinels["qa"]),
        )
        conn.execute(
            """
            INSERT INTO utterance_voiceprints (utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms)
            VALUES ('utt_mcp_1', 'mtg_mcp', 'spk_other', ?, 2000, 1766653200000)
            """,
            (sentinels["voiceprint"].encode("utf-8"),),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO app_settings (key, value_json, updated_at_ms)
            VALUES ('fake_secret_key', ?, 1766653200000)
            """,
            (json.dumps({"api_key": sentinels["settings"], "audio_path": "C:/fake/audio.wav"}),),
        )
        conn.execute(
            """
            INSERT INTO action_item_requests (meeting_id, request_id, operation, run_id, request_digest, state, owner_instance_id, created_at_ms, lease_expires_at_ms)
            VALUES ('mtg_mcp', ?, 'create', 'run_mcp_1', 'digest_1', 'committed', 'inst_1', 1000, 2000)
            """,
            (sentinels["action_req"],),
        )
        conn.execute(
            """
            INSERT INTO action_item_suppressions (meeting_id, identity_key)
            VALUES ('mtg_mcp', ?)
            """,
            (sentinels["action_supp"],),
        )
        conn.execute(
            """
            INSERT INTO knowledge_bases (id, name, description, embedding_provider, embedding_model, embedding_dim, created_at, updated_at)
            VALUES ('kb_mcp', 'MCP测试库', '', 'mock', 'mock-embed', 64, '2026-12-25T09:00:00Z', '2026-12-25T09:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO kb_documents (id, kb_id, filename, version, file_ext, file_size, file_path, content_md, status, error_message, enabled, created_at, updated_at)
            VALUES ('doc_mcp', 'kb_mcp', '规则.md', 'V2', '.md', 50, 'kb/doc.md', '积分过期规则', 'ready', '', 1, '2026-12-25T09:00:00Z', '2026-12-25T09:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO kb_chunks (id, doc_id, kb_id, chunk_index, heading_path, content, char_count, created_at)
            VALUES ('chk_mcp', 'doc_mcp', 'kb_mcp', 0, '# 积分', '积分过期规则：年度重置', 12, '2026-12-25T09:00:00Z')
            """
        )
        conn.commit()
    finally:
        conn.close()

    with _make_client(w22_backend) as client:
        # Insert action item through REST.
        r_act = client.post(
            "/api/v1/meetings/mtg_mcp/action-items",
            headers=w22_backend.headers,
            json={
                "request_id": str(uuid.uuid4()),
                "expected_revision": 0,
                "title": sentinels["action_title"],
                "source_utterance_id": "utt_mcp_1",
            },
        )
        assert r_act.status_code == 201, r_act.text

        # Trigger REST requests across 200/401/405/422 with query sentinels for log redaction check.
        qs = urllib.parse.urlencode({"q": sentinels["query_q"], "owner": sentinels["query_owner"]})
        assert client.get(f"/api/v1/action-items?{qs}", headers=w22_backend.headers).status_code == 200
        assert client.get(f"/api/v1/action-items?{qs}").status_code == 401
        assert client.post(f"/api/v1/action-items/export?{qs}", headers=w22_backend.headers).status_code == 405
        assert client.get(f"/api/v1/action-items/export?{qs}&limit=1", headers=w22_backend.headers).status_code == 422

    # Real stdio MCP handshake against upgraded v8 DB (also verify --enable-action-items does not expand tools).
    requests: list[dict[str, Any]] = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_meetings", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_meeting", "arguments": {"meeting_id": "mtg_mcp"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_transcript", "arguments": {"meeting_id": "mtg_mcp"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_summary", "arguments": {"meeting_id": "mtg_mcp"}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "search_meetings", "arguments": {"q": "积分"}}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "search_kb", "arguments": {"query": "积分"}}},
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "list_terms", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_usage", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "list_action_items", "arguments": {}}},
    ]
    responses, mcp_stderr, mcp_rc = _stdio_mcp_session(w22_backend.data_dir, requests)
    assert mcp_rc == 0, mcp_stderr
    by_id = {r["id"]: r for r in responses}

    # Exactly 8 tools in tools/list.
    tools = by_id[2]["result"]["tools"]
    assert tuple(t["name"] for t in tools) == EXPECTED_MCP_TOOLS

    # Guessing list_action_items MUST fail with -32602.
    assert by_id[11]["error"]["code"] == -32602

    # Every one of the 8 approved tool calls must succeed without error and parse cleanly.
    def _collect_keys(obj: Any, acc: set[str]) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                acc.add(str(k))
                _collect_keys(v, acc)
        elif isinstance(obj, list):
            for item in obj:
                _collect_keys(item, acc)

    inner_keys: set[str] = set()
    inner_texts: list[str] = []
    parsed_by_id: dict[int, Any] = {}
    for req_id in range(3, 11):
        resp = by_id[req_id]
        assert "error" not in resp, f"MCP tool call id={req_id} errored: {resp}"
        res = resp["result"]
        assert res.get("isError") is False, f"MCP tool call id={req_id} returned isError: {res}"
        text = res["content"][0]["text"]
        inner_texts.append(text)
        parsed = json.loads(text)
        parsed_by_id[req_id] = parsed
        _collect_keys(parsed, inner_keys)

    # Confirm search_meetings actually queried v8 DB and matched mtg_mcp.
    search_payload = parsed_by_id[7]
    assert json.dumps(search_payload, ensure_ascii=False).find("mtg_mcp") >= 0, search_payload
    assert json.dumps(parsed_by_id[3], ensure_ascii=False).find("mtg_mcp") >= 0, parsed_by_id[3]
    assert json.dumps(parsed_by_id[6], ensure_ascii=False).find("mtg_mcp") >= 0, parsed_by_id[6]

    # All 8 tool payloads must leak ZERO sentinels and ZERO v8-only metadata keys (parsed JSON dicts!).
    combined_inner = "\n".join(inner_texts)
    tools_json = json.dumps(tools, ensure_ascii=False)
    for key in ("explain", "qa", "voiceprint", "settings", "action_title", "action_req", "action_supp"):
        assert sentinels[key] not in combined_inner, f"MCP leaked sentinel {key}"
        assert sentinels[key] not in tools_json, f"MCP tools/list leaked sentinel {key}"
    for forbidden_key in ("template_id", "action_revision", "revision"):
        assert forbidden_key not in inner_keys, f"MCP leaked v8 dict key {forbidden_key}: {inner_keys}"

    # search_kb MUST stay local BM25 only (is_mock: true).
    assert parsed_by_id[8].get("is_mock") is True

    # Stop backend FIRST so stderr reader thread drains completely and log file flushes.
    w22_backend.stop()
    stderr_logs = w22_backend.stderr_text
    log_dir = w22_backend.data_dir / "logs"
    assert log_dir.exists(), f"Expected daily log directory at {log_dir}"
    log_files = sorted(log_dir.glob("backend-*.log"))
    assert len(log_files) >= 1, f"Expected at least one backend-*.log under {log_dir}"
    file_logs = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in log_files)

    # Verify BOTH sinks actually recorded action-items access logs for 200/401/405/422 (non-vacuous).
    for sink_name, sink_text in (("stderr", stderr_logs), ("daily_log", file_logs)):
        assert "/api/v1/action-items" in sink_text, f"{sink_name} missing /api/v1/action-items logs"
        assert "/api/v1/action-items/export" in sink_text, f"{sink_name} missing /export logs"
        for code in ("200", "401", "405", "422"):
            assert re.search(rf"/api/v1/action-items[^\n]*\b{code}\b", sink_text), (
                f"{sink_name} missing status {code} access log line:\n{sink_text}"
            )
        assert sentinels["query_q"] not in sink_text, f"{sink_name} leaked q sentinel!"
        assert sentinels["query_owner"] not in sink_text, f"{sink_name} leaked owner sentinel!"
        assert sentinels["action_title"] not in sink_text, f"{sink_name} leaked action_title sentinel!"

    # Also verify MCP server does NOT activate 9th tool on default build if --enable-action-items is passed.
    flag_resps, _flag_err, flag_rc = _stdio_mcp_session(
        w22_backend.data_dir,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ],
        extra_args=["--enable-action-items"],
    )
    if flag_rc == 0 and flag_resps:
        flag_by_id = {r["id"]: r for r in flag_resps if "id" in r}
        if 2 in flag_by_id:
            flag_tools = tuple(t["name"] for t in flag_by_id[2]["result"]["tools"])
            assert flag_tools == EXPECTED_MCP_TOOLS
    else:
        # Per S10-A: older/core MCP binary rejecting the unknown CLI flag safely exits non-zero.
        assert flag_rc != 0


# ---------------------------------------------------------------------------
# S12 (Static Regression Guard): REV-H-06 Heuristic Deleted & Electron 8-Tool Check
# ---------------------------------------------------------------------------


def test_s12_static_regression_rev_h06_deleted_and_no_electron_mcp_expansion() -> None:
    history_src = HISTORY_PAGE_PATH.read_text(encoding="utf-8")
    # REV-H-06 forbidden hardcoded keyword-threshold speculation markers.
    for forbidden_marker in ("200ms", "300ms", "500 条", "8ms", "Redis 配额"):
        assert forbidden_marker not in history_src, (
            f"HistoryPage.tsx still contains heuristic marker: {forbidden_marker!r}"
        )
    assert "dangerouslySetInnerHTML" not in history_src

    # Desktop Electron MCP self-check must NOT reference list_action_items or enable-action-items.
    for ts_file in ELECTRON_DIR.rglob("*.ts"):
        text = ts_file.read_text(encoding="utf-8", errors="replace")
        assert "list_action_items" not in text, f"{ts_file} must not expose 9th MCP tool"
        assert "enable-action-items" not in text, f"{ts_file} must not pass --enable-action-items"
