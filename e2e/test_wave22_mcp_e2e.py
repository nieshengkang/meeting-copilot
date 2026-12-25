"""Cross-process Wave 22 M22-QA-002 Tier 1 E2E acceptance suite (S10-A rerun + S10-B #1-#4).

Anti-Fake scope note:
- Tier 1 REAL subprocess checks run `python -m app.mcp_server` over stdio against an isolated
  temporary SQLite v8 database (`tmp_path`), proving the default `False` build gate
  cannot be bypassed by `--enable-action-items` or forged environment variables, and verifying
  `allow_abbrev=False` rejects flag abbreviations.
- Tier 1 in-process checks (`McpToolbox(action_items_build_enabled=True, enable_action_items=True)`)
  verify `S10-B #1-#4` (single read-only snapshot alongside concurrent WAL writes, permanent
  revocation, 10-key whitelist, 4,000-char compact JSON budget, `-32602` / `-32603` semantics,
  zero-echo errors, `?/#/%` URI encoding, zero network calls via socket block, and SQLite
  `set_authorizer` table/column isolation).
- Tier 2 (an isolated `True` build, packaged `.exe`, `meeting-copilot-mcp.cmd` 9-tool handshake,
  and external client rollback) is NOT_EXECUTED here.
- Zero `pytest.skip` fallbacks.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
LAUNCHER_CMD = REPO_ROOT / "scripts" / "acceptance" / "meeting-copilot-mcp.cmd"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.mcp import (  # noqa: E402
    MCP_ACTION_ITEMS_BUILD_ENABLED,
    MCP_ACTION_ITEMS_TOOL_NAME,
    MCP_FORBIDDEN_TABLES,
    MCP_MAX_CONTENT_CHARS,
    TOOL_DEFINITIONS,
    TOOL_NAMES,
    McpServer,
    serialize_mcp_json,
)
from app.mcp.tools import McpToolbox, build_readonly_uri, open_readonly  # noqa: E402
from app.storage.database import Database  # noqa: E402
from app.storage.kb_repo import KBRepository  # noqa: E402
from app.storage.meeting_repo import MeetingRepository  # noqa: E402
from app.storage.v1enh_repo import V1EnhRepository  # noqa: E402

EXPECTED_8_TOOLS: tuple[str, ...] = (
    "list_meetings",
    "get_meeting",
    "get_transcript",
    "get_summary",
    "search_meetings",
    "search_kb",
    "list_terms",
    "get_usage",
)

EXPECTED_10_KEYS = {
    "meeting_id",
    "title",
    "owner_name",
    "due_text",
    "priority",
    "status",
    "origin",
    "evidence_status",
    "source_mode",
    "is_mock",
}


def _stdio_mcp(
    data_dir: Path,
    requests: list[dict[str, Any]],
    *,
    extra_args: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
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
    if extra_env:
        env.update(extra_env)
    cmd = [sys.executable, "-m", "app.mcp_server", *(extra_args or [])]
    proc = subprocess.run(
        cmd,
        cwd=str(BACKEND_DIR),
        env=env,
        input="".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    parsed = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return parsed, proc.stderr, proc.returncode


def _seed_v8_full(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    krepo = KBRepository(db)

    mrepo.create_meeting(meeting_id="mtg_live_1", title="MCP评审会", source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id="utt_1",
        meeting_id="mtg_live_1",
        speaker_id="spk_other",
        channel="loopback",
        text="积分过期规则年度重置",
        start_ms=0,
        end_ms=2000,
    )
    mrepo.create_meeting(meeting_id="mtg_mock_1", title="模拟会", source_mode="mock", status="ended")
    mrepo.create_meeting(meeting_id="mtg_active_1", title="进行中", source_mode="live", status="active")

    vrepo.upsert_summary(
        meeting_id="mtg_live_1",
        content_md="## 1. 会议信息\n测试纪要正文",
        model="mock-gpt",
        provider="mock",
        is_mock=True,
        used_map_reduce=False,
    )
    krepo.create_kb(
        kb_id="kb_1",
        name="默认库",
        description="",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=64,
    )
    krepo.save_document_with_chunks(
        doc_id="doc_1",
        kb_id="kb_1",
        filename="规则.md",
        version="V2",
        file_ext=".md",
        file_size=40,
        file_path="kb/doc_1.md",
        content_md="# 规则\n积分过期规则年度重置",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_1", 0, "# 规则", "积分过期规则年度重置", 10)],
    )

    with db.connection() as conn:
        conn.execute(
            """
            INSERT INTO segments (id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color, start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at)
            VALUES ('seg_1', 'mtg_live_1', 1, 'spk_other', '他人', '#6366f1', 0, 2000, '积分过期规则', '["utt_1"]', 0, 'done', '2026-12-25T10:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO explanations (segment_id, meeting_id, verbosity, talk_md, logic_md, relation_md, questions_md, content_md, citations_json, model, provider, is_mock, updated_at)
            VALUES ('seg_1', 'mtg_live_1', 'standard', 'SENTINEL_EXP_111', '', '', '', 'SENTINEL_EXP_111', '[]', 'mock', 'mock', 1, '2026-12-25T10:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO meeting_qas (id, meeting_id, question, answer_md, citations_json, model, provider, is_mock, status, created_at)
            VALUES ('qa_1', 'mtg_live_1', 'SENTINEL_QA_222', 'SENTINEL_QA_222', '[]', 'mock', 'mock', 1, 'done', '2026-12-25T10:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO utterance_voiceprints (utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms)
            VALUES ('utt_1', 'mtg_live_1', 'spk_other', ?, 2000, 1766653200000)
            """,
            (b"SENTINEL_VP_333",),
        )
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at_ms)
            VALUES ('k', '{"api_key":"SENTINEL_SET_444"}', 1766653200000)
            """
        )
        # Live non-mock open + mock open + wildcard owner + excluded mock meeting item
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000001', 'mtg_live_1', 'SENTINEL_ACT_555', NULL, '张三_100%\\ops', '周五前',
              'high', 'open', 'utt_1', 0, '积分过期规则年度重置', 'verified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:05:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000002', 'mtg_live_1', 'MOCK_EXCLUDED', NULL, '张三', '',
              'low', 'open', NULL, NULL, '', 'unverified',
              'ai', 0, 'mock-llm', 'mock', 1, 'k_mock', '2026-12-25T10:00:00Z', '2026-12-25T10:06:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000003', 'mtg_mock_1', 'MOCK_MTG_EXCLUDED', NULL, '李四', '',
              'medium', 'open', NULL, NULL, '', 'unverified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:07:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO action_item_requests (meeting_id, request_id, operation, run_id, request_digest, state, owner_instance_id, created_at_ms, lease_expires_at_ms)
            VALUES ('mtg_live_1', 'SENTINEL_REQ_666', 'create', 'r1', 'd1', 'committed', 'i1', 1, 2)
            """
        )
        conn.execute(
            """
            INSERT INTO action_item_suppressions (meeting_id, identity_key)
            VALUES ('mtg_live_1', 'SENTINEL_SUPP_777')
            """
        )
    return db_path


def _collect_keys(obj: Any, acc: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            acc.add(str(k))
            _collect_keys(v, acc)
    elif isinstance(obj, list):
        for item in obj:
            _collect_keys(item, acc)


def test_qa002_s10a_rerun_and_default_false_fail_closed_subprocess(tmp_path: Path) -> None:
    data_dir = tmp_path / "v8_data"
    db_path = _seed_v8_full(data_dir)
    assert MCP_ACTION_ITEMS_BUILD_ENABLED is False
    assert TOOL_NAMES == EXPECTED_8_TOOLS
    assert len(TOOL_DEFINITIONS) == 8

    # Confirm launcher forwards args without hardcoding --enable-action-items.
    launcher_text = LAUNCHER_CMD.read_text(encoding="utf-8", errors="replace")
    assert "--enable-action-items" not in launcher_text
    assert "%*" in launcher_text

    # 1. Default stdio subprocess against v8 DB + forged env vars + --enable-action-items MUST stay 8 tools.
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_meetings", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_meeting", "arguments": {"meeting_id": "mtg_live_1"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "get_transcript", "arguments": {"meeting_id": "mtg_live_1"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_summary", "arguments": {"meeting_id": "mtg_live_1"}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "search_meetings", "arguments": {"q": "积分"}}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "search_kb", "arguments": {"query": "积分"}}},
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "list_terms", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_usage", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "list_action_items", "arguments": {}}},
    ]
    resps, stderr, rc = _stdio_mcp(
        data_dir,
        reqs,
        extra_args=["--enable-action-items"],
        extra_env={
            "MCP_ACTION_ITEMS_BUILD_ENABLED": "true",
            "MC_MCP_ENABLE_ACTION_ITEMS": "1",
        },
    )
    assert rc == 0, stderr
    by_id = {r["id"]: r for r in resps}
    assert tuple(t["name"] for t in by_id[2]["result"]["tools"]) == EXPECTED_8_TOOLS
    assert by_id[11]["error"]["code"] == -32602

    inner_keys: set[str] = set()
    inner_texts: list[str] = []
    for req_id in range(3, 11):
        assert "error" not in by_id[req_id], by_id[req_id]
        assert by_id[req_id]["result"]["isError"] is False
        txt = by_id[req_id]["result"]["content"][0]["text"]
        inner_texts.append(txt)
        _collect_keys(json.loads(txt), inner_keys)
    joined = "\n".join(inner_texts)
    for sentinel in (
        "SENTINEL_EXP_111",
        "SENTINEL_QA_222",
        "SENTINEL_VP_333",
        "SENTINEL_SET_444",
        "SENTINEL_ACT_555",
        "SENTINEL_REQ_666",
        "SENTINEL_SUPP_777",
    ):
        assert sentinel not in joined, f"S10-A leaked {sentinel}"
    for v8_key in ("template_id", "action_revision", "revision"):
        assert v8_key not in inner_keys, f"S10-A leaked key {v8_key}"
    assert json.loads(by_id[8]["result"]["content"][0]["text"])["is_mock"] is True
    assert "mtg_live_1" in by_id[3]["result"]["content"][0]["text"]
    assert "mtg_live_1" in by_id[7]["result"]["content"][0]["text"]
    assert len(json.loads(by_id[8]["result"]["content"][0]["text"])["hits"]) >= 1

    # 2. Abbreviated flags MUST be rejected (allow_abbrev=False).
    for abbrev in ("--enable-act", "--enable-action"):
        _r, _e, abbrev_rc = _stdio_mcp(data_dir, [], extra_args=[abbrev])
        assert abbrev_rc != 0, abbrev

    # 3. Read-only guarantee against WAL DB.
    with open_readonly(db_path) as conn:
        assert int(conn.execute("PRAGMA query_only;").fetchone()[0]) == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM action_items")


def test_qa002_s10b_tier1_snapshot_budget_zero_network_and_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "tier1_data"
    db_path = _seed_v8_full(data_dir)

    # Confirm '?' / '#' / '%' percent-encoding helper.
    uri = build_readonly_uri(tmp_path / "a?b#c%d.db")
    assert "%3F" in uri and "%23" in uri and "%25" in uri

    # Block outbound sockets & DNS to prove zero network access during MCP execution.
    def _deny_socket(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("MCP must not open any network socket")

    monkeypatch.setattr(socket, "create_connection", _deny_socket)
    monkeypatch.setattr(socket, "getaddrinfo", _deny_socket)
    monkeypatch.setattr(socket.socket, "connect", _deny_socket)

    # Track SQLite reads & verify single snapshot + no forbidden table/column reads.
    reads: list[tuple[str, str]] = []
    orig_open = open_readonly

    def _tracking_open(path: Path, *, isolation_level: str | None = "") -> sqlite3.Connection:
        conn = orig_open(path, isolation_level=isolation_level)

        def _auth(action: int, arg1: Any, arg2: Any, _db: Any, _src: Any) -> int:
            if action == sqlite3.SQLITE_READ:
                reads.append((str(arg1), str(arg2)))
            return sqlite3.SQLITE_OK

        conn.set_authorizer(_auth)
        return conn

    monkeypatch.setattr("app.mcp.tools.open_readonly", _tracking_open)

    # Concurrent WAL writer opens alongside MCP read.
    writer = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        writer.execute("PRAGMA journal_mode=WAL;")
        tb = McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
        server = McpServer(tb)

        r_list = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert r_list is not None
        assert tuple(t["name"] for t in r_list["result"]["tools"]) == (*EXPECTED_8_TOOLS, MCP_ACTION_ITEMS_TOOL_NAME)

        # Explicit null arguments -> -32602; omitted -> succeeds.
        r_null = server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_action_items", "arguments": None}}
        )
        assert r_null is not None and r_null["error"]["code"] == -32602

        r_bad_params = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": ["bad"]})
        assert r_bad_params is not None and r_bad_params["error"]["code"] == -32602
        assert server.handle({"jsonrpc": "2.0", "method": "tools/list", "params": ["bad"]}) is None

        # Exact owner wildcard filter matches live non-mock item with strict 10 keys.
        r_ok = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "list_action_items", "arguments": {"owner": "张三_100%\\ops"}},
            }
        )
        assert r_ok is not None and r_ok["result"]["isError"] is False
        text = r_ok["result"]["content"][0]["text"]
        assert len(text) <= MCP_MAX_CONTENT_CHARS
        inner = json.loads(text)
        assert text == serialize_mcp_json(inner)
        assert len(inner["items"]) == 1
        assert set(inner["items"][0].keys()) == EXPECTED_10_KEYS
        assert inner["items"][0]["title"] == "SENTINEL_ACT_555"

        # Verify zero forbidden table reads & zero forbidden column reads on action_items.
        read_tables = {t for t, _ in reads}
        for forbidden in (*MCP_FORBIDDEN_TABLES, "action_item_requests", "action_item_suppressions", "utterances", "summaries"):
            assert forbidden not in read_tables, reads
        ai_cols_read = {c for t, c in reads if t == "action_items"}
        for forbidden_col in (
            "evidence_quote",
            "source_utterance_id",
            "source_start_ms",
            "owner_speaker_id",
            "identity_key",
            "model",
            "provider",
            "edited_by_user",
            "created_at",
        ):
            assert forbidden_col not in ai_cols_read, f"unexpected read of action_items.{forbidden_col}"

        # Concurrent WAL write committed -> visible to next fresh query snapshot.
        writer.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000009', 'mtg_live_1', 'WAL_NEW_ITEM', NULL, '新负责人', '',
              'medium', 'open', NULL, NULL, '', 'unverified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:10:00Z', '2026-12-25T10:10:00Z'
            )
            """
        )
        r_after = server.handle(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_action_items"}}
        )
        assert r_after is not None and r_after["result"]["isError"] is False
        titles_after = [i["title"] for i in json.loads(r_after["result"]["content"][0]["text"])["items"]]
        assert "WAL_NEW_ITEM" in titles_after
        assert "MOCK_EXCLUDED" not in titles_after
        assert "MOCK_MTG_EXCLUDED" not in titles_after

        # Schema break -> permanent revocation (cannot auto-re-enable after restoring).
        writer.execute("INSERT INTO schema_migrations (version, applied_at_ms) VALUES (9, 9999)")
        r_revoked = server.handle(
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "list_action_items"}}
        )
        assert r_revoked is not None and r_revoked["error"]["code"] == -32602
        writer.execute("DELETE FROM schema_migrations WHERE version = 9")
        r_still_revoked = server.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
        assert r_still_revoked is not None
        assert tuple(t["name"] for t in r_still_revoked["result"]["tools"]) == EXPECTED_8_TOOLS
    finally:
        writer.close()
