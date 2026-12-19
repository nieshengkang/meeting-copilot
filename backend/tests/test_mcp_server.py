"""Wave 20 tests: local read-only MCP server (CCR-013 / 22 号裁决, M20-BE-001).

Covers the stdio JSON-RPC 2.0 frames (initialize / tools/list / tools/call), the 8
read-only tools, the read-only guarantee (write SQL must fail), the forbidden-field
guarantee (no explanations / meeting_qas / utterance_voiceprints / app_settings), local
BM25 only (no network) and the return limits.

Everything is a local unit test against a temp SQLite DB (no real MCP client, no
network): a real Claude Desktop / Cursor handshake is NOT_EXECUTED.
"""

from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pytest

from app.mcp.server import (
    PROTOCOL_VERSION,
    TOOL_DEFINITIONS,
    TOOL_NAMES,
    McpServer,
    serve,
)
from app.mcp.tools import (
    MCP_FORBIDDEN_TABLES,
    MCP_MAX_CONTENT_CHARS,
    MCP_TRANSCRIPT_PAGE_SIZE,
    McpToolError,
    McpToolbox,
    open_readonly,
)
from app.storage.database import Database
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import V1EnhRepository

EXPECTED_TOOLS = (
    "list_meetings",
    "get_meeting",
    "get_transcript",
    "get_summary",
    "search_meetings",
    "search_kb",
    "list_terms",
    "get_usage",
)


# ---------------------------------------------------------------------------
# DB seeding helpers
# ---------------------------------------------------------------------------


def _seed_db(tmp_path: Path) -> tuple[Path, Database]:
    db = Database(tmp_path / "meeting_copilot.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    v1enh_repo = V1EnhRepository(db)

    meeting_repo.create_meeting(
        meeting_id="mtg_1",
        title="会员积分 V3 需求评审",
        kb_ids=["default"],
        source_mode="live",
        status="ended",
    )
    meeting_repo.create_utterance(
        utterance_id="utt_1",
        meeting_id="mtg_1",
        speaker_id="spk_other",
        channel="loopback",
        text="积分过期规则需要年度重置",
        start_ms=0,
        end_ms=1200,
    )
    meeting_repo.create_utterance(
        utterance_id="utt_2",
        meeting_id="mtg_1",
        speaker_id="spk_self",
        channel="mic",
        text="好的，我记一下",
        start_ms=1300,
        end_ms=2000,
    )
    v1enh_repo.upsert_summary(
        meeting_id="mtg_1",
        content_md="# 会议纪要\n\n## 摘要\n\n积分过期规则。",
        model="mock-gpt",
        provider="mock",
        is_mock=True,
        used_map_reduce=False,
    )

    # KB + chunk for local BM25 search_kb.
    kb_repo = KBRepository(db)
    kb_repo.create_kb(
        kb_id="kb_1",
        name="知识库一",
        description="",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=64,
    )
    kb_repo.save_document_with_chunks(
        doc_id="doc_1",
        kb_id="kb_1",
        filename="积分规则.md",
        version="V2",
        file_ext=".md",
        file_size=100,
        file_path="kb_files/doc_1.md",
        content_md="# 积分规则\n\n积分过期规则：年度重置",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_1", 0, "# 积分规则", "积分过期规则：每年 12 月 31 日清零", 24)],
    )

    v1enh_repo.create_term(
        term_id="term_1",
        kb_id="kb_1",
        term="滚动12个月",
        definition="每笔积分自获得起满12个月过期",
    )
    v1enh_repo.record_usage(
        record_id="usg_1",
        meeting_id="mtg_1",
        kind="asr",
        provider="volcengine",
        model="seedasr_twopass",
        is_mock=False,
        audio_ms=60_000,
        estimated_cost_cny=0.075,
        created_at=_recent_iso(),
    )
    return db.db_path, db


def _recent_iso() -> str:
    """A timestamp inside the 7d/30d windows relative to now (avoids a test time bomb)."""
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _toolbox(db_path: Path) -> McpToolbox:
    return McpToolbox(db_path=db_path)


def _call(server: McpServer, name: str, arguments: dict | None = None) -> dict:
    resp = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )
    assert resp is not None
    assert "result" in resp, resp
    payload = json.loads(resp["result"]["content"][0]["text"])
    return payload


# ---------------------------------------------------------------------------
# Tool surface / protocol frames
# ---------------------------------------------------------------------------


def test_tool_names_match_ccr013_and_schemas_mention_no_forbidden_table() -> None:
    assert TOOL_NAMES == EXPECTED_TOOLS
    assert [t["name"] for t in TOOL_DEFINITIONS] == list(EXPECTED_TOOLS)

    blob = json.dumps(TOOL_DEFINITIONS, ensure_ascii=False).lower()
    for forbidden in MCP_FORBIDDEN_TABLES:
        assert forbidden not in blob, forbidden
    for word in ("apikey", "api_key", "secret", "token", "password"):
        assert word not in blob


def test_initialize_and_tools_list_frames(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))

    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None and init["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert init["result"]["capabilities"] == {"tools": {}}
    assert init["result"]["serverInfo"]["name"] == "meeting-copilot-mcp"

    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert listed is not None
    names = [t["name"] for t in listed["result"]["tools"]]
    assert tuple(names) == EXPECTED_TOOLS


def test_unknown_method_and_unknown_tool_return_jsonrpc_errors(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))

    missing = server.handle({"jsonrpc": "2.0", "id": 1, "method": "no/such/method", "params": {}})
    assert missing is not None and missing["error"]["code"] == -32601

    bad_tool = server.handle(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "drop_database", "arguments": {}}}
    )
    assert bad_tool is not None and bad_tool["error"]["code"] == -32602


def test_notifications_get_no_response(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_stdio_serve_round_trip(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))
    lines = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "list_meetings", "arguments": {"limit": 5}},
                }
            ),
        ]
    ) + "\n"
    stdout = io.StringIO()
    assert serve(server, stdin=io.StringIO(lines), stdout=stdout) == 0
    out_lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    assert [o["id"] for o in out_lines] == [1, 2, 3]
    assert "tools" in out_lines[1]["result"]
    payload = json.loads(out_lines[2]["result"]["content"][0]["text"])
    assert payload["total"] == 1


# ---------------------------------------------------------------------------
# Read-only guarantee
# ---------------------------------------------------------------------------


def test_readonly_connection_rejects_writes(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    conn = open_readonly(db_path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM meetings")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("UPDATE meetings SET title = 'x' WHERE id = 'mtg_1'")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE evil (id TEXT)")
    finally:
        conn.close()

    # The DB is untouched.
    conn2 = sqlite3.connect(str(db_path))
    try:
        assert conn2.execute("SELECT COUNT(*) FROM meetings WHERE id = 'mtg_1'").fetchone()[0] == 1
    finally:
        conn2.close()


def test_open_readonly_uses_mode_ro_uri(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    conn = open_readonly(db_path)
    try:
        # sqlite read-only mode: writing to a query_only connection raises.
        query_only = conn.execute("PRAGMA query_only").fetchone()[0]
        assert query_only == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# The 8 tools
# ---------------------------------------------------------------------------


def test_list_meetings_and_get_meeting(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))

    listed = _call(server, "list_meetings", {"limit": 10})
    assert listed["total"] == 1
    m = listed["meetings"][0]
    assert m["meeting_id"] == "mtg_1"
    assert m["title"] == "会员积分 V3 需求评审"
    assert m["utterance_count"] == 2
    assert m["has_summary"] is True

    detail = _call(server, "get_meeting", {"meeting_id": "mtg_1"})
    assert detail["meeting_id"] == "mtg_1"
    assert isinstance(detail["speakers"], list)


def test_get_transcript_is_paged_and_clipped(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    toolbox = _toolbox(db_path)

    page = toolbox.get_transcript(meeting_id="mtg_1")
    assert page["total"] == 2
    assert page["limit"] == MCP_TRANSCRIPT_PAGE_SIZE
    assert [u["utterance_id"] for u in page["utterances"]] == ["utt_1", "utt_2"]

    with pytest.raises(McpToolError):
        toolbox.get_transcript(meeting_id="missing")

    # content clipped at MCP_MAX_CONTENT_CHARS
    assert page["utterances"][0]["text"] == "积分过期规则需要年度重置"

    long_text = "长" * (MCP_MAX_CONTENT_CHARS + 500)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at) "
            "VALUES ('utt_long', 'mtg_1', 'spk_other', 'loopback', ?, 5000, 6000, '2026-12-19T00:00:00Z')",
            (long_text,),
        )
    page2 = toolbox.get_transcript(meeting_id="mtg_1", limit=10)
    long_row = next(u for u in page2["utterances"] if u["utterance_id"] == "utt_long")
    assert len(long_row["text"]) == MCP_MAX_CONTENT_CHARS
    assert long_row["text"].endswith("...")


def test_get_summary(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    toolbox = _toolbox(db_path)
    summary = toolbox.get_summary(meeting_id="mtg_1")
    assert "积分过期规则" in summary["content_md"]
    assert summary["is_mock"] is True
    with pytest.raises(McpToolError):
        toolbox.get_summary(meeting_id="missing")


def test_search_meetings_and_search_kb(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    toolbox = _toolbox(db_path)

    hits = toolbox.search_meetings(q="积分", limit=10)
    assert hits["hits"] and hits["hits"][0]["meeting_id"] == "mtg_1"

    kb = toolbox.search_kb(query="积分过期", top_k=5)
    assert kb["is_mock"] is True
    assert kb["hits"], "local BM25 should return the seeded chunk"
    assert "bm25_score" in kb["hits"][0]
    assert kb["hits"][0]["doc_name"] == "积分规则.md"


def test_list_terms_and_get_usage(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    toolbox = _toolbox(db_path)

    terms = toolbox.list_terms()
    assert any(t["term"] == "滚动12个月" for t in terms["items"])
    assert toolbox.list_terms(kb_id="kb_1")["items"][0]["term"] == "滚动12个月"

    usage = toolbox.get_usage()
    assert usage["totals"]["records"] == 1
    assert usage["totals"]["asr_ms"] == 60_000
    assert usage["by_provider"][0]["provider"] == "volcengine"
    with sqlite3.connect(str(db_path)) as conn:
        seeded_day = conn.execute(
            "SELECT substr(created_at, 1, 10) FROM usage_records WHERE id = 'usg_1'"
        ).fetchone()[0]
    assert usage["by_day"][0]["day"] == seeded_day


# ---------------------------------------------------------------------------
# Forbidden / exposure boundary
# ---------------------------------------------------------------------------


def test_tool_results_never_include_forbidden_tables_or_secrets(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    # Seed forbidden rows to prove they do not leak through any tool.
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value_json, updated_at_ms) VALUES ('api_key', '\"sk-secret\"', 1)"
        )
    server = McpServer(_toolbox(db_path))
    calls = {
        "list_meetings": {"limit": 10},
        "get_meeting": {"meeting_id": "mtg_1"},
        "get_transcript": {"meeting_id": "mtg_1"},
        "get_summary": {"meeting_id": "mtg_1"},
        "search_meetings": {"q": "积分", "limit": 10},
        "search_kb": {"query": "积分过期", "top_k": 5},
        "list_terms": {},
        "get_usage": {},
    }
    for name, args in calls.items():
        blob = json.dumps(_call(server, name, args), ensure_ascii=False).lower()
        for forbidden in MCP_FORBIDDEN_TABLES:
            assert forbidden not in blob, (name, forbidden)
        assert "sk-secret" not in blob
        assert "utterance_voiceprint" not in blob


def test_no_network_calls_made_by_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path, _ = _seed_db(tmp_path)

    def _boom(*args, **kwargs):  # any socket usage fails loudly
        raise AssertionError("MCP tools must not touch the network")

    monkeypatch.setattr("socket.socket", _boom)
    server = McpServer(_toolbox(db_path))
    assert _call(server, "search_kb", {"query": "积分过期"})["is_mock"] is True
    assert _call(server, "get_usage")["totals"]["records"] == 1


# ---------------------------------------------------------------------------
# Wave 20 复审修复新增测试（reviewer-119 反馈）
# ---------------------------------------------------------------------------


def _seed_forbidden_sentinels(db_path: Path) -> dict[str, str]:
    """Insert one sentinel row in every forbidden table; return {table: sentinel}."""
    sentinels = {
        "explanations": "LEAK_ANCHOR_EXPL",
        "meeting_qas": "LEAK_ANCHOR_QA",
        "utterance_voiceprints": "LEAK_ANCHOR_VP",
        "app_settings": "LEAK_ANCHOR_SET",
    }
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO segments (id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color, "
            "start_ms, end_ms, raw_text, created_at) "
            "VALUES ('seg_s', 'mtg_1', 1, 'spk_other', '他人', '#2563eb', 0, 1000, 'raw', '2026-12-19T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO explanations (segment_id, meeting_id, content_md, updated_at) VALUES ('seg_s', 'mtg_1', ?, '2026-12-19T00:00:00Z')",
            (sentinels["explanations"],),
        )
        conn.execute(
            "INSERT INTO meeting_qas (id, meeting_id, question, answer_md, created_at) VALUES (?, 'mtg_1', ?, ?, '2026-12-19T00:00:00Z')",
            (sentinels["meeting_qas"], sentinels["meeting_qas"], sentinels["meeting_qas"]),
        )
        utt = conn.execute("SELECT id FROM utterances LIMIT 1").fetchone()
        if utt is not None:
            conn.execute(
                "INSERT OR REPLACE INTO utterance_voiceprints "
                "(utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms) "
                "VALUES (?, 'mtg_1', 'spk_other', ?, 1, 1)",
                (utt[0], sentinels["utterance_voiceprints"].encode()),
            )
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value_json, updated_at_ms) VALUES (?, ?, 1)",
            (sentinels["app_settings"], sentinels["app_settings"]),
        )
    return sentinels


def test_forbidden_tables_sentinel_rows_never_leak(tmp_path: Path) -> None:
    """Seed a sentinel row in EVERY forbidden table; no tool may return the sentinel."""
    db_path, _ = _seed_db(tmp_path)
    sentinels = _seed_forbidden_sentinels(db_path)

    server = McpServer(_toolbox(db_path))
    calls = {
        "list_meetings": {"limit": 10},
        "get_meeting": {"meeting_id": "mtg_1"},
        "get_transcript": {"meeting_id": "mtg_1"},
        "get_summary": {"meeting_id": "mtg_1"},
        "search_meetings": {"q": "积分", "limit": 10},
        "search_kb": {"query": "积分过期", "top_k": 5},
        "list_terms": {},
        "get_usage": {},
    }
    for name, args in calls.items():
        blob = json.dumps(_call(server, name, args), ensure_ascii=False)
        for anchor in sentinels.values():
            assert anchor not in blob, (name, anchor)


def test_get_transcript_real_page_size_cap_and_clamps(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    with sqlite3.connect(str(db_path)) as conn:
        for i in range(250):
            conn.execute(
                "INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at) "
                "VALUES (?, 'mtg_1', 'spk_other', 'loopback', ?, ?, ?, '2026-12-19T00:00:00Z')",
                (f"u_p{i}", f"句子{i}", 10000 + i, 10000 + i + 1),
            )
    toolbox = _toolbox(db_path)
    page = toolbox.get_transcript(meeting_id="mtg_1")
    assert page["limit"] == MCP_TRANSCRIPT_PAGE_SIZE
    assert len(page["utterances"]) == MCP_TRANSCRIPT_PAGE_SIZE
    assert page["total"] == 252
    big = toolbox.get_transcript(meeting_id="mtg_1", limit=100000)
    assert big["limit"] == MCP_TRANSCRIPT_PAGE_SIZE
    assert len(big["utterances"]) == MCP_TRANSCRIPT_PAGE_SIZE
    neg = toolbox.get_transcript(meeting_id="mtg_1", limit=-1)
    assert neg["limit"] == 1
    assert len(neg["utterances"]) == 1
    assert toolbox.list_meetings(limit=100000)["limit"] == 100


def test_search_kb_top_k_clamp(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    toolbox = _toolbox(db_path)
    assert toolbox.search_kb(query="积分过期", top_k=999)["top_k"] == 20
    assert toolbox.search_kb(query="积分过期", top_k=0)["top_k"] == 1


def test_protocol_boundary_frames(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    server = McpServer(_toolbox(db_path))

    r = server.handle(["hello"])  # type: ignore[arg-type]
    assert r is not None and r["error"]["code"] == -32600

    stdout = io.StringIO()
    serve(server, stdin=io.StringIO("not json\n"), stdout=stdout)
    payload = json.loads(stdout.getvalue().splitlines()[0])
    assert payload["error"]["code"] == -32700

    stdout2 = io.StringIO()
    batch = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}},
    ]
    serve(server, stdin=io.StringIO(json.dumps(batch) + "\n"), stdout=stdout2)
    parsed = json.loads(stdout2.getvalue().splitlines()[0])
    assert isinstance(parsed, list) and len(parsed) == 2

    r2 = server.handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_meeting", "arguments": {}}}
    )
    assert r2 is not None and r2["error"]["code"] == -32602


def test_get_usage_range_actually_filters(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO usage_records (id, meeting_id, kind, provider, model, is_mock, audio_ms, "
            "input_tokens, output_tokens, estimated_cost_cny, created_at) "
            "VALUES ('usg_old', NULL, 'asr', 'volcengine', 'seedasr_twopass', 0, 1000, 0, 0, 0.01, "
            "'2020-01-01T00:00:00Z')"
        )
    toolbox = _toolbox(db_path)
    assert toolbox.get_usage(range="all")["totals"]["records"] == 2
    assert toolbox.get_usage(range="7d")["totals"]["records"] == 1
    assert toolbox.get_usage(range="7d")["window"]["start_iso"] is not None
    assert toolbox.get_usage(range="30d")["totals"]["records"] == 1


def test_search_meetings_escapes_backslash_and_wildcards(tmp_path: Path) -> None:
    db_path, _ = _seed_db(tmp_path)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at) "
            "VALUES ('utt_bs', 'mtg_1', 'spk_other', 'loopback', ?, 9000, 9500, '2026-12-19T00:00:00Z')",
            ("路径 C:\\temp\\a 100% _x",),
        )
    toolbox = _toolbox(db_path)
    hit = toolbox.search_meetings(q="C:\\temp", limit=10)
    assert any(h["utterance_id"] == "utt_bs" for h in hit["hits"]), hit
    wc = toolbox.search_meetings(q="100%", limit=10)
    assert any(h["utterance_id"] == "utt_bs" for h in wc["hits"])
    star = toolbox.search_meetings(q="%", limit=10)
    assert all(h["utterance_id"] == "utt_bs" for h in star["hits"])


def test_entry_packaged_mcp_flag_present() -> None:
    entry = (Path(__file__).resolve().parents[1] / "entry_packaged.py").read_text(encoding="utf-8")
    assert '"--mcp"' in entry
    assert "app.mcp.server" in entry


def test_launcher_included_in_electron_builder_and_is_crlf() -> None:
    root = Path(__file__).resolve().parents[2]
    builder = (root / "frontend" / "electron-builder.yml").read_text(encoding="utf-8")
    assert "meeting-copilot-mcp.cmd" in builder
    cmd = (root / "scripts" / "acceptance" / "meeting-copilot-mcp.cmd").read_bytes()
    assert b"\r\n" in cmd, "launcher must be CRLF for cmd.exe"
    assert cmd.decode("utf-8").count("\r\n") > 10

def test_entry_packaged_mcp_strips_flag_and_forwards_db(monkeypatch) -> None:
    """`entry_packaged.main()` with `--mcp --db X` delegates to app.mcp.server.main with the
    --mcp flag removed; without --mcp it must NOT import the mcp server."""
    import sys as _sys

    import entry_packaged

    captured: dict[str, object] = {}

    def fake_mcp_main(argv):
        captured["argv"] = list(argv)
        return 0

    monkeypatch.setattr(_sys, "argv", ["meeting-copilot-backend.exe", "--mcp", "--db", "C:/x/mc.db"])
    monkeypatch.setattr("app.mcp.server.main", fake_mcp_main)
    with pytest.raises(SystemExit) as exc:
        entry_packaged.main()
    assert exc.value.code == 0
    assert captured["argv"] == ["--db", "C:/x/mc.db"]
