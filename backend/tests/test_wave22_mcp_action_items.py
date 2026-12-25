"""Wave 22 M22-BE-004 tests: conditional read-only MCP `list_action_items` (CCR-025 / S10-A & S10-B #1-#4).

Anti-Fake scope note:
- Uses isolated temporary SQLite v8 databases (`tmp_path`), in-process `McpServer` / `McpToolbox`
  constructor injection for Tier 1 (`MCP_ACTION_ITEMS_BUILD_ENABLED` remains `False` by default),
  and real stdio subprocess smoke checks confirming the default `False` build stays 8 tools even
  with `--enable-action-items`.
- Tier 2 (an isolated build with `MCP_ACTION_ITEMS_BUILD_ENABLED = True` + packaged `.exe` +
  real external client 9-tool handshake) is NOT_EXECUTED here.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.mcp import (
    ACTION_ITEMS_TOOL_DEFINITION,
    MCP_ACTION_ITEMS_BUILD_ENABLED,
    MCP_ACTION_ITEMS_TOOL_NAME,
    MCP_FORBIDDEN_TABLES,
    MCP_MAX_CONTENT_CHARS,
    TOOL_DEFINITIONS,
    TOOL_NAMES,
    McpServer,
    build_parser,
    serialize_mcp_json,
)
from app.mcp.tools import McpInternalError, McpToolbox, build_readonly_uri, open_readonly
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import V1EnhRepository

EXPECTED_8_TOOLS = (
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


def _seed_v8_db(db_path: Path) -> Database:
    db = Database(db_path)
    db.initialize()
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)

    # 1. Ended live meeting A
    mrepo.create_meeting(meeting_id="mtg_live_a", title="需求A", source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id="utt_a1",
        meeting_id="mtg_live_a",
        speaker_id="spk_other",
        channel="loopback",
        text="张三周五前完成联调测试",
        start_ms=1000,
        end_ms=3000,
    )
    # 2. Ended live meeting B (same second timestamp scenario)
    mrepo.create_meeting(meeting_id="mtg_live_b", title="需求B", source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id="utt_b1",
        meeting_id="mtg_live_b",
        speaker_id="spk_other",
        channel="loopback",
        text="张三_100%\\ops 下周一提交设计",
        start_ms=1000,
        end_ms=3000,
    )
    # 3. Excluded meetings: active live, ended mock, ended replay
    mrepo.create_meeting(meeting_id="mtg_active", title="进行中", source_mode="live", status="active")
    mrepo.create_meeting(meeting_id="mtg_mock", title="模拟会", source_mode="mock", status="ended")
    mrepo.create_meeting(meeting_id="mtg_replay", title="回放会", source_mode="replay", status="ended")

    # Insert items directly via SQL / repo to cover all origins, statuses, and exclusions.
    with db.connection() as conn:
        # Live A: open manual (verified)
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000001', 'mtg_live_a', '完成联调测试', NULL, '张三', '周五前',
              'high', 'open', 'utt_a1', 1000, '张三周五前完成联调测试', 'verified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:05:00Z'
            )
            """
        )
        # Live A: done AI item (edited_by_user=1 must still report origin='ai')
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000002', 'mtg_live_a', 'AI任务已改名', NULL, '张三', '',
              'medium', 'done', NULL, NULL, '', 'unverified',
              'ai', 1, 'qwen-plus', 'dashscope', 0, 'key_ai_done', '2026-12-25T10:00:00Z', '2026-12-25T10:04:00Z'
            )
            """
        )
        # Live A: cancelled item
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000003', 'mtg_live_a', '已取消事项', NULL, '', '',
              'low', 'cancelled', NULL, NULL, '', 'unverified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:03:00Z'
            )
            """
        )
        # Live A: mock AI item (MUST be excluded)
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000004', 'mtg_live_a', 'MOCK_ITEM_EXCLUDED', NULL, '张三', '',
              'high', 'open', NULL, NULL, '', 'unverified',
              'ai', 0, 'mock-llm', 'mock', 1, 'key_mock', '2026-12-25T10:00:00Z', '2026-12-25T10:06:00Z'
            )
            """
        )
        # Live B: open manual with SQL wildcard owner name
        conn.execute(
            """
            INSERT INTO action_items (
              id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
              source_utterance_id, source_start_ms, evidence_quote, evidence_status,
              origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
              'act_00000000000000000000000000000005', 'mtg_live_b', '提交设计稿', NULL, '张三_100%\\ops', '下周一',
              'medium', 'open', 'utt_b1', 1000, '张三_100%\\ops 下周一提交设计', 'verified',
              'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:02:00Z'
            )
            """
        )
        # Excluded meetings' open items
        for idx, mid in enumerate(("mtg_active", "mtg_mock", "mtg_replay"), start=6):
            conn.execute(
                f"""
                INSERT INTO action_items (
                  id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
                  source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                  origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (
                  'act_0000000000000000000000000000000{idx}', '{mid}', 'EXCLUDED_{mid}', NULL, '李四', '',
                  'high', 'open', NULL, NULL, '', 'unverified',
                  'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', '2026-12-25T10:07:00Z'
                )
                """
            )
        # Forbidden table sentinels + auxiliary table sentinels
        conn.execute(
            """
            INSERT INTO action_item_requests (meeting_id, request_id, operation, run_id, request_digest, state, owner_instance_id, created_at_ms, lease_expires_at_ms)
            VALUES ('mtg_live_a', 'REQ_SENTINEL_999', 'create', 'run_1', 'dig_1', 'committed', 'inst_1', 1, 2)
            """
        )
        conn.execute(
            """
            INSERT INTO action_item_suppressions (meeting_id, identity_key)
            VALUES ('mtg_live_a', 'SUPP_SENTINEL_999')
            """
        )
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at_ms)
            VALUES ('secret_test', '{"api_key":"SECRET_KEY_999"}', 1000)
            """
        )
    assert vrepo is not None
    return db


def _call(server: McpServer, req_id: int, method: str, params: Any = None) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    resp = server.handle(msg)
    assert resp is not None
    return resp


def test_s10a_default_gate_false_no_env_override_and_abbrev_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "meeting_copilot.db"
    _seed_v8_db(db_path)

    # Unique code-level constant MUST default to False; global tool constants stay 8 tools.
    assert MCP_ACTION_ITEMS_BUILD_ENABLED is False
    assert TOOL_NAMES == EXPECTED_8_TOOLS
    assert len(TOOL_DEFINITIONS) == 8
    assert MCP_ACTION_ITEMS_TOOL_NAME not in TOOL_NAMES

    # Parser MUST reject abbreviations (allow_abbrev=False).
    parser = build_parser()
    assert parser.allow_abbrev is False
    for abbrev in ("--enable-act", "--enable-action", "--d"):
        with pytest.raises(SystemExit):
            parser.parse_args([abbrev])
    assert parser.parse_args(["--enable-action-items"]).enable_action_items is True

    # Real stdio subprocess with --enable-action-items AND fake env var MUST stay fail-closed at 8 tools.
    env = os.environ.copy()
    env.update(
        {
            "MC_DATA_DIR": str(tmp_path),
            "MCP_ACTION_ITEMS_BUILD_ENABLED": "true",
            "MC_MCP_ENABLE_ACTION_ITEMS": "1",
            "PYTHONPATH": str(Path(__file__).resolve().parent.parent),
        }
    )
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_action_items", "arguments": {}}},
    ]
    proc = subprocess.run(
        [sys.executable, "-m", "app.mcp_server", "--enable-action-items"],
        env=env,
        input="\n".join(json.dumps(r) for r in reqs) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {r["id"]: r for r in lines}
    assert tuple(t["name"] for t in by_id[2]["result"]["tools"]) == EXPECTED_8_TOOLS
    assert by_id[3]["error"]["code"] == -32602


def test_s10b_instance_isolation_schema_guards_and_no_auto_reenable(tmp_path: Path) -> None:
    db_path = tmp_path / "meeting_copilot.db"
    _seed_v8_db(db_path)

    # Sibling instances on the SAME v8 DB: one opted-in, one default.
    server_9 = McpServer(
        McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    )
    server_8 = McpServer(
        McpToolbox(db_path=db_path, enable_action_items=False, action_items_build_enabled=True)
    )
    assert tuple(t["name"] for t in _call(server_9, 1, "tools/list")["result"]["tools"]) == (
        *EXPECTED_8_TOOLS,
        MCP_ACTION_ITEMS_TOOL_NAME,
    )
    assert tuple(t["name"] for t in _call(server_8, 2, "tools/list")["result"]["tools"]) == EXPECTED_8_TOOLS
    assert _call(server_8, 3, "tools/call", {"name": "list_action_items", "arguments": {}})["error"]["code"] == -32602

    # Verify global TOOL_DEFINITIONS was never mutated.
    assert len(TOOL_DEFINITIONS) == 8
    assert ACTION_ITEMS_TOOL_DEFINITION["name"] == MCP_ACTION_ITEMS_TOOL_NAME

    # Invalidate DB (simulate schema version jump to 9) -> revokes permanently; restoring v8 MUST NOT re-enable!
    conn = sqlite3.connect(str(db_path))
    conn.execute("INSERT INTO schema_migrations (version, applied_at_ms) VALUES (9, 9999)")
    conn.commit()
    conn.close()

    assert tuple(t["name"] for t in _call(server_9, 4, "tools/list")["result"]["tools"]) == EXPECTED_8_TOOLS
    assert _call(server_9, 5, "tools/call", {"name": "list_action_items", "arguments": {}})["error"]["code"] == -32602

    # Restore DB to v8 -> original server_9 MUST stay revoked (no auto re-enable).
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM schema_migrations WHERE version = 9")
    conn.commit()
    conn.close()
    assert tuple(t["name"] for t in _call(server_9, 6, "tools/list")["result"]["tools"]) == EXPECTED_8_TOOLS

    # View masquerading as action_items table MUST be rejected on a fresh instance.
    fake_db = tmp_path / "view_fake.db"
    _seed_v8_db(fake_db)
    vconn = sqlite3.connect(str(fake_db))
    vconn.execute("PRAGMA foreign_keys = OFF;")
    vconn.execute("ALTER TABLE action_items RENAME TO action_items_real")
    vconn.execute("CREATE VIEW action_items AS SELECT * FROM action_items_real")
    vconn.commit()
    vconn.close()
    server_view = McpServer(
        McpToolbox(db_path=fake_db, enable_action_items=True, action_items_build_enabled=True)
    )
    assert tuple(t["name"] for t in _call(server_view, 7, "tools/list")["result"]["tools"]) == EXPECTED_8_TOOLS

    # v7 DB (no version 8) MUST be rejected.
    v7_db = tmp_path / "v7.db"
    _seed_v8_db(v7_db)
    v7c = sqlite3.connect(str(v7_db))
    v7c.execute("DELETE FROM schema_migrations WHERE version = 8")
    v7c.commit()
    v7c.close()
    server_v7 = McpServer(
        McpToolbox(db_path=v7_db, enable_action_items=True, action_items_build_enabled=True)
    )
    assert tuple(t["name"] for t in _call(server_v7, 8, "tools/list")["result"]["tools"]) == EXPECTED_8_TOOLS


def test_s10b_filtering_10_keys_wildcards_and_uri_special_chars(tmp_path: Path) -> None:
    # Special URI characters (#, %, spaces) valid on Windows NTFS MUST open safely read-only.
    # Also verify `?` percent-encoding directly via `build_readonly_uri` (NTFS forbids literal `?`).
    encoded_q = build_readonly_uri(tmp_path / "a?b#c%d.db")
    assert "%3F" in encoded_q and "%23" in encoded_q and "%25" in encoded_q
    special_dir = tmp_path / "dir #1 %20 test"
    special_dir.mkdir(parents=True)
    db_path = special_dir / "meeting#copilot%v8 1.db"
    _seed_v8_db(db_path)

    with open_readonly(db_path) as ro_conn:
        assert int(ro_conn.execute("PRAGMA query_only;").fetchone()[0]) == 1
        with pytest.raises(sqlite3.OperationalError):
            ro_conn.execute("DELETE FROM action_items")

    server = McpServer(
        McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    )

    # Default (no args): cross-meeting, ended, live, non-mock, status='open' ONLY (2 items).
    r_def = _call(server, 1, "tools/call", {"name": "list_action_items"})
    assert r_def["result"]["isError"] is False
    text = r_def["result"]["content"][0]["text"]
    assert len(text) <= MCP_MAX_CONTENT_CHARS
    inner = json.loads(text)
    assert text == serialize_mcp_json(inner)  # Exact compact serialization
    assert set(inner.keys()) == {"items", "has_more", "next_offset"}
    assert inner["has_more"] is False and inner["next_offset"] is None
    assert len(inner["items"]) == 2
    for item in inner["items"]:
        assert set(item.keys()) == EXPECTED_10_KEYS
        assert item["source_mode"] == "live"
        assert item["is_mock"] is False
        assert "EXCLUDED_" not in item["title"]
        assert "MOCK_ITEM" not in item["title"]
    assert [i["title"] for i in inner["items"]] == ["完成联调测试", "提交设计稿"]

    # SQL wildcard characters in owner must match literally.
    r_owner = _call(
        server,
        2,
        "tools/call",
        {"name": "list_action_items", "arguments": {"owner": "张三_100%\\ops", "status": "all"}},
    )
    owner_inner = json.loads(r_owner["result"]["content"][0]["text"])
    assert [i["title"] for i in owner_inner["items"]] == ["提交设计稿"]

    # status='all' for mtg_live_a returns 3 (excludes mock item); edited AI retains origin='ai'.
    r_all = _call(
        server,
        3,
        "tools/call",
        {"name": "list_action_items", "arguments": {"meeting_id": "mtg_live_a", "status": "all"}},
    )
    all_items = json.loads(r_all["result"]["content"][0]["text"])["items"]
    assert len(all_items) == 3
    ai_done = next(i for i in all_items if i["title"] == "AI任务已改名")
    assert ai_done["origin"] == "ai"
    assert ai_done["status"] == "done"
    assert ai_done["due_text"] == ""
    assert ai_done["evidence_status"] == "unverified"

    # Unknown / excluded meeting_id returns same empty page.
    for mid in ("mtg_nonexistent", "mtg_mock", "mtg_replay", "mtg_active"):
        r_emp = _call(
            server,
            4,
            "tools/call",
            {"name": "list_action_items", "arguments": {"meeting_id": mid}},
        )
        assert json.loads(r_emp["result"]["content"][0]["text"]) == {
            "items": [],
            "has_more": False,
            "next_offset": None,
        }


def test_s10b_strict_params_validation_notifications_and_batch_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "meeting_copilot.db"
    _seed_v8_db(db_path)
    server = McpServer(
        McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    )

    # Top-level non-object message -> -32600.
    assert server.handle("not-an-object")["error"]["code"] == -32600  # type: ignore[arg-type,index]

    # Non-object params on request with id -> -32602; on notification without id -> silent None.
    for bad_params in ([], "str", 123, True, False):
        resp = server.handle({"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": bad_params})
        assert resp is not None and resp["error"]["code"] == -32602
        notif = server.handle({"jsonrpc": "2.0", "method": "tools/list", "params": bad_params})
        assert notif is None

    # Invalid arguments for list_action_items (checked strictly; explicit `null` MUST be rejected).
    bad_args_list: list[Any] = [
        None,
        [],
        False,
        0,
        "oops",
        {"extra": 1},
        {"limit": 0},
        {"limit": 101},
        {"limit": True},
        {"limit": 1.5},
        {"limit": "10"},
        {"limit": None},
        {"offset": -1},
        {"offset": False},
        {"offset": 2147483648},
        {"status": "pending"},
        {"status": None},
        {"meeting_id": "   "},
        {"meeting_id": "x" * 129},
        {"owner": ""},
        {"owner": "x" * 121},
    ]
    for idx, bad_args in enumerate(bad_args_list):
        resp = _call(
            server,
            100 + idx,
            "tools/call",
            {"name": "list_action_items", "arguments": bad_args},
        )
        assert resp["error"]["code"] == -32602, (bad_args, resp)


def test_s10b_exact_4000_char_budget_shrink_and_overflow_error(tmp_path: Path) -> None:
    db_path = tmp_path / "budget.db"
    db = Database(db_path)
    db.initialize()
    mrepo = MeetingRepository(db)
    mrepo.create_meeting(meeting_id="mtg_b", title="预算测试", source_mode="live", status="ended")

    # Helper to compute serialized length of N identical items.
    def _build_item(title: str) -> dict[str, Any]:
        return {
            "meeting_id": "mtg_b",
            "title": title,
            "owner_name": "",
            "due_text": "",
            "priority": "medium",
            "status": "open",
            "origin": "manual",
            "evidence_status": "unverified",
            "source_mode": "live",
            "is_mock": False,
        }

    # Build 25 items of ~220 chars each -> > 4000 chars total, shrinks cleanly by whole items.
    with db.connection() as conn:
        for idx in range(25):
            title = f"任务{idx:02d}_" + ("中" * 200)
            conn.execute(
                """
                INSERT INTO action_items (
                  id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
                  source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                  origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (
                  ?, 'mtg_b', ?, NULL, '', '', 'medium', 'open',
                  NULL, NULL, '', 'unverified', 'manual', 1, '', 'manual', 0, NULL,
                  '2026-12-25T10:00:00Z', ?
                )
                """,
                (f"act_{idx:032x}", title, f"2026-12-25T10:00:{idx:02d}Z"),
            )

    server = McpServer(
        McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    )

    # Walk all pages and confirm zero overlap, zero omission, strictly advancing next_offset, every page <= 4000 chars.
    seen_titles: list[str] = []
    offset = 0
    pages = 0
    while True:
        pages += 1
        resp = _call(
            server,
            pages,
            "tools/call",
            {"name": "list_action_items", "arguments": {"limit": 100, "offset": offset}},
        )
        assert "error" not in resp, resp
        text = resp["result"]["content"][0]["text"]
        assert len(text) <= MCP_MAX_CONTENT_CHARS
        inner = json.loads(text)
        items = inner["items"]
        assert len(items) >= 1
        seen_titles.extend(i["title"] for i in items)
        if not inner["has_more"]:
            assert inner["next_offset"] is None
            break
        assert inner["next_offset"] == offset + len(items)
        assert inner["next_offset"] > offset
        offset = inner["next_offset"]

    assert pages >= 2
    assert len(seen_titles) == 25
    assert len(set(seen_titles)) == 25

    # Exact 3,999 / 4,000 / 4,001 boundary using a single-meeting isolated DB with 10-char padded items.
    exact_db = tmp_path / "exact_4000.db"
    edb = Database(exact_db)
    edb.initialize()
    MeetingRepository(edb).create_meeting(meeting_id="mtg_b", title="精确边界", source_mode="live", status="ended")
    # 12 items with 110-char titles + 1 padded item land cleanly on exact 4,000 chars (all <= 239 chars).
    titles_base = [f"T{i:02d}_" + ("x" * 110) for i in range(12)]
    titles_4000 = [*titles_base, "p"]
    cur_len = len(serialize_mcp_json({"items": [_build_item(t) for t in titles_4000], "has_more": False, "next_offset": None}))
    delta = 4000 - cur_len
    assert 0 <= delta <= 238, (cur_len, delta)
    titles_4000[-1] = "p" * (1 + delta)
    assert len(serialize_mcp_json({"items": [_build_item(t) for t in titles_4000], "has_more": False, "next_offset": None})) == 4000

    with edb.connection() as conn:
        for idx, t in enumerate(titles_4000):
            conn.execute(
                """
                INSERT INTO action_items (
                  id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
                  source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                  origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (?, 'mtg_b', ?, NULL, '', '', 'medium', 'open', NULL, NULL, '', 'unverified',
                  'manual', 1, '', 'manual', 0, NULL, '2026-12-25T10:00:00Z', ?)
                """,
                (f"act_{idx:032x}", t, f"2026-12-25T10:00:{idx:02d}Z"),
            )
    eserver = McpServer(McpToolbox(db_path=exact_db, enable_action_items=True, action_items_build_enabled=True))
    r_4000 = _call(eserver, 1, "tools/call", {"name": "list_action_items", "arguments": {"limit": 100}})
    t_4000 = r_4000["result"]["content"][0]["text"]
    assert len(t_4000) == 4000
    assert json.loads(t_4000)["has_more"] is False

    # Add 1 char -> 4,001 -> must shrink by 1 whole item.
    with edb.connection() as conn:
        conn.execute(
            "UPDATE action_items SET title = title || 'z' WHERE id = ?",
            (f"act_{len(titles_4000) - 1:032x}",),
        )
    r_4001 = _call(eserver, 2, "tools/call", {"name": "list_action_items", "arguments": {"limit": 100}})
    t_4001 = r_4001["result"]["content"][0]["text"]
    assert len(t_4001) <= 4000
    p_4001 = json.loads(t_4001)
    assert len(p_4001["items"]) == len(titles_4000) - 1
    assert p_4001["has_more"] is True
    assert p_4001["next_offset"] == len(titles_4000) - 1

    # Single-item overflow (> 4000 chars even alone, e.g. via monkeypatched budget) -> -32603, never empty page.
    overflow_tb = McpToolbox(db_path=exact_db, enable_action_items=True, action_items_build_enabled=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.mcp.tools.MCP_MAX_CONTENT_CHARS", 100)
        mp.setattr("app.mcp.server.MCP_MAX_CONTENT_CHARS", 100)
        r_ov = _call(
            McpServer(overflow_tb),
            3,
            "tools/call",
            {"name": "list_action_items", "arguments": {"limit": 1}},
        )
        assert r_ov["error"]["code"] == -32603

    # Cursor overflow (offset == max_offset with has_more=True) -> -32603 with safe fixed message.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.mcp.tools.MCP_ACTION_ITEMS_MAX_OFFSET", 1)
        r_cur = _call(
            server,
            99,
            "tools/call",
            {"name": "list_action_items", "arguments": {"limit": 1, "offset": 1}},
        )
        assert r_cur["error"]["code"] == -32603
        assert "cursor overflow" in r_cur["error"]["message"]

    # Corrupted stored enum value -> -32603 with zero raw echo.
    corrupt_db = tmp_path / "corrupt.db"
    _seed_v8_db(corrupt_db)
    cc = sqlite3.connect(str(corrupt_db))
    cc.execute("PRAGMA ignore_check_constraints = ON;")
    cc.execute(
        "UPDATE action_items SET priority = 'SECRET_CORRUPT_PRIO' WHERE id = 'act_00000000000000000000000000000001'"
    )
    cc.commit()
    cc.close()
    cserver = McpServer(McpToolbox(db_path=corrupt_db, enable_action_items=True, action_items_build_enabled=True))
    r_corrupt = _call(cserver, 4, "tools/call", {"name": "list_action_items"})
    assert r_corrupt["error"]["code"] == -32603
    assert "SECRET_CORRUPT_PRIO" not in json.dumps(r_corrupt)


def test_s10b_zero_echo_exception_and_authorizer_column_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "meeting_copilot.db"
    _seed_v8_db(db_path)

    # 1. Zero-echo exception truncation before server.py:172.
    tb = McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    secret_exc = "SELECT secret FROM C:/private/path.db WHERE token=SUPER_SECRET_SENTINEL_777"
    orig_open = open_readonly
    call_count = 0

    def _boom_on_query(path: Path, *, isolation_level: str | None = "") -> sqlite3.Connection:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return orig_open(path, isolation_level=isolation_level)
        raise sqlite3.OperationalError(secret_exc)

    monkeypatch.setattr("app.mcp.tools.open_readonly", _boom_on_query)
    resp = _call(McpServer(tb), 1, "tools/call", {"name": "list_action_items"})
    assert resp["error"]["code"] == -32603
    assert "SUPER_SECRET_SENTINEL_777" not in resp["error"]["message"]
    assert "private/path" not in resp["error"]["message"]
    assert "SELECT" not in resp["error"]["message"]

    # 2. SQLite authorizer confirms ONLY approved tables/columns are read during list_action_items.
    monkeypatch.setattr("app.mcp.tools.open_readonly", orig_open)
    reads: list[tuple[str, str]] = []

    def _tracking_open(path: Path, *, isolation_level: str | None = "") -> sqlite3.Connection:
        conn = orig_open(path, isolation_level=isolation_level)

        def _auth(action: int, arg1: Any, arg2: Any, _db: Any, _src: Any) -> int:
            if action == sqlite3.SQLITE_READ:
                reads.append((str(arg1), str(arg2)))
            return sqlite3.SQLITE_OK

        conn.set_authorizer(_auth)
        return conn

    monkeypatch.setattr("app.mcp.tools.open_readonly", _tracking_open)
    tb2 = McpToolbox(db_path=db_path, enable_action_items=True, action_items_build_enabled=True)
    r_ok = _call(McpServer(tb2), 2, "tools/call", {"name": "list_action_items"})
    assert r_ok["result"]["isError"] is False

    read_tables = {t for t, _ in reads}
    for forbidden in (*MCP_FORBIDDEN_TABLES, "action_item_requests", "action_item_suppressions", "utterances", "summaries"):
        assert forbidden not in read_tables, f"list_action_items unexpectedly read {forbidden}: {reads}"
    ai_cols_read = {c for t, c in reads if t == "action_items"}
    for forbidden_col in ("evidence_quote", "source_utterance_id", "source_start_ms", "owner_speaker_id", "identity_key", "model", "provider", "edited_by_user", "created_at"):
        assert forbidden_col not in ai_cols_read, f"list_action_items unexpectedly read action_items.{forbidden_col}"
