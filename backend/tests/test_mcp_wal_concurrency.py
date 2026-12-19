"""Wave 20 QA: MCP server WAL concurrency smoke + subprocess stdio smoke (M20-QA-001).

Covers the two QA ACs that are not pure tool unit tests:

- WAL concurrency: a read-only MCP connection can query while the desktop-side writer
  keeps writing (no lock conflict, no corruption).
- `python -m app.mcp_server` subprocess: real stdio JSON-RPC round-trip (initialize →
  tools/list → tools/call) against a temp DB, proving the entry point works with the
  actual module command.

A real Claude Desktop / Cursor client handshake stays NOT_EXECUTED.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

from app.mcp.tools import McpToolbox, open_readonly
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _make_db(tmp_path: Path) -> Path:
    db = Database(tmp_path / "meeting_copilot.db")
    db.initialize()
    repo = MeetingRepository(db)
    repo.create_meeting(
        meeting_id="mtg_wal",
        title="WAL 并发冒烟",
        source_mode="live",
        status="ended",
    )
    return db.db_path


def test_wal_readonly_connection_coexists_with_writes(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    repo = MeetingRepository(Database(db_path))

    # A read-only connection holds an open read transaction while writes continue.
    conn = open_readonly(db_path)
    try:
        before = conn.execute("SELECT COUNT(*) FROM utterances").fetchone()[0]
        for index in range(50):
            repo.create_utterance(
                utterance_id=f"utt_{index}",
                meeting_id="mtg_wal",
                speaker_id="spk_other",
                channel="loopback",
                text=f"句子 {index}",
                start_ms=index * 100,
                end_ms=index * 100 + 90,
            )
        # The read-only snapshot is consistent (SQLite WAL readers do not block writers).
        conn2 = open_readonly(db_path)
        after = conn2.execute("SELECT COUNT(*) FROM utterances").fetchone()[0]
        conn2.close()
        assert before == 0 and after == 50
    finally:
        conn.close()


def test_concurrent_toolbox_reads_during_writes(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    repo = MeetingRepository(Database(db_path))
    toolbox = McpToolbox(db_path=db_path)
    errors: list[Exception] = []

    def _writer() -> None:
        try:
            for index in range(100):
                repo.create_utterance(
                    utterance_id=f"w_{index}",
                    meeting_id="mtg_wal",
                    speaker_id="spk_other",
                    channel="loopback",
                    text=f"并发写入 {index}",
                    start_ms=index,
                    end_ms=index + 1,
                )
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    def _reader() -> None:
        try:
            for _ in range(30):
                toolbox.list_meetings(limit=5)
                toolbox.get_transcript(meeting_id="mtg_wal", limit=10)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_writer), threading.Thread(target=_reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    assert toolbox.get_transcript(meeting_id="mtg_wal", limit=1)["total"] == 100


def test_python_m_app_mcp_server_subprocess_stdio_round_trip(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_DIR)

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_meetings", "arguments": {"limit": 3}},
        },
    ]
    stdin_text = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "app.mcp_server", "--db", str(db_path)],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(BACKEND_DIR),
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert [r["id"] for r in responses] == [1, 2, 3]
    assert "protocolVersion" in responses[0]["result"]
    assert [t["name"] for t in responses[1]["result"]["tools"]][0] == "list_meetings"
    payload = json.loads(responses[2]["result"]["content"][0]["text"])
    assert payload["total"] == 1


def test_mcp_launcher_script_exists_with_mcp_flag() -> None:
    script = BACKEND_DIR.parent / "scripts" / "acceptance" / "meeting-copilot-mcp.cmd"
    assert script.exists()
    text = script.read_text(encoding="utf-8")
    assert "app.mcp_server" in text
    assert "--mcp" in text
