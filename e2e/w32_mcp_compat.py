"""Wave 32 Batch II `M32-INT-001` isolated stdio MCP compatibility harness.

Verifies `W32-04-01` and `W32-04-03` without modifying any MCP backend source
or touching any real user data directory:

- Scenario A: Default `python -X utf8 -m app.mcp_server` via real stdio subprocess
  (`MC_DATA_DIR` only):
  * `initialize`: `serverInfo.name == "meeting-copilot-mcp"`, `capabilities == {"tools": {}}`
  * `tools/list`: strictly 8 read-only tools (no 9th `list_action_items`, no prompts)
  * `prompts/list` & `prompts/get`: `-32601` with `error.message.startswith("method not found")`
  * All 8 read-only tools succeed, forbidden tables (`explanations`, `meeting_qas`,
    `utterance_voiceprints`, `app_settings`) & secrets never leak, `search_kb` stays local
    BM25 (`is_mock=True`), long transcript/summary clip at `<= 4,000` chars
  * Read-only SQLite guard (`PRAGMA query_only=ON` rejects write SQL) and forged env /
    `--enable-action-items` cannot unlock a 9th tool

- Scenario B: Explicit `python -X utf8 -m app.review_mcp --enable-review` vs negative
  control without `--enable-review` (`MC_DATA_DIR` only; `--db` rejected):
  * Negative control (no `--enable-review`): `prompts/list` & `prompts/get` return `-32601`
    with `error.message.startswith("method not found")`
  * Negative CLI `--db`: exits non-zero (`2`)
  * Enabled real stdio subprocess (`--enable-review`):
    - `initialize`: `serverInfo.name == "meeting-copilot-review"`,
      `capabilities == {"tools": {}, "prompts": {}}`
    - `tools/list`: strictly the same 8 tools (prompts never enter `tools/list`)
    - `prompts/list`: strictly `["prepare_meeting", "trace_requirement"]`
    - `prompts/get`: unscoped returns references only (ended + live + `is_mock=0` only);
      explicit 1..8 meetings issues 32-char `120s` `preview_id` without excerpts;
      full serialized JSON-RPC response `<= 4,000` chars;
      invalid meeting counts (`0` or `> 8`), changed params, and tampered `preview_id` return `-32602`
  * Controlled in-process `ReviewMcpServer` stdio `serve()` verification (with monkeypatched
    `_local_preview` / `time.monotonic` to avoid blocking native Win32 GUI `MessageBoxW`,
    clearly labeled in the output report):
    - Denied consent (`_local_preview -> False`) returns `-32602` and consumes `preview_id`
    - Expired `preview_id` (`>= 120s`) returns `-32602` without invoking `_local_preview`
    - Approved consent (`_local_preview -> True`) returns excerpts with full serialized
      JSON-RPC response `<= 4,000` chars, and multi-hit transport clipping preserves `<= 4,000` chars

Run directly:
    python -X utf8 e2e/w32_mcp_compat.py
"""

from __future__ import annotations

import gc
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import review_mcp  # noqa: E402
from app.mcp.server import PROTOCOL_VERSION, serve  # noqa: E402
from app.mcp.tools import MCP_FORBIDDEN_TABLES, MCP_MAX_CONTENT_CHARS, open_readonly  # noqa: E402
from app.review_mcp import ReviewMcpServer  # noqa: E402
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
EXPECTED_2_PROMPTS: tuple[str, ...] = ("prepare_meeting", "trace_requirement")

FORBIDDEN_SENTINELS: tuple[str, ...] = (
    "W32_FORBIDDEN_EXP_SECRET",
    "W32_FORBIDDEN_QA_SECRET",
    "W32_FORBIDDEN_VP_SECRET",
    "W32_FORBIDDEN_SET_SECRET",
    "sk-proj-w32mocksecret1234567890",
    "W32_PRIVATE_MOCK_SOURCE",
    "W32_PRIVATE_ACTIVE_STATUS",
    "W32_PRIVATE_MOCK_SUMMARY",
)


@dataclass(frozen=True)
class CheckRecord:
    id: str
    mode: str  # "real_subprocess" | "in_process_controlled_consent" | "sqlite_ro"
    passed: bool
    detail: str


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _rpc(method: str, params: Any = None, req_id: int | str | None = 1) -> dict[str, Any]:
    frame: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        frame["id"] = req_id
    if params is not None:
        frame["params"] = params
    return frame


def _run_stdio_subprocess(
    module: str,
    args: list[str],
    requests: list[dict[str, Any]],
    *,
    data_dir: Path,
    extra_env: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], str, int]:
    env = os.environ.copy()
    existing_pypath = env.get("PYTHONPATH", "")
    env.update(
        {
            "MC_DATA_DIR": str(data_dir),
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{existing_pypath}"
            if existing_pypath
            else str(BACKEND_DIR),
        }
    )
    if extra_env:
        env.update(extra_env)
    cmd = [sys.executable, "-X", "utf8", "-m", module, *args]
    proc = subprocess.run(
        cmd,
        cwd=str(BACKEND_DIR),
        env=env,
        input="".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return responses, proc.stderr, proc.returncode


def _seed_isolated_db(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()

    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    krepo = KBRepository(db)

    now = datetime.now(timezone.utc)

    def _iso_pair(days_ago: int) -> tuple[str, str]:
        start = now - timedelta(days=days_ago, hours=1)
        end = start + timedelta(minutes=30)
        return (
            start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def _seed_meeting(
        mid: str,
        title: str,
        summary_md: str | None,
        *,
        days_ago: int,
        source_mode: str = "live",
        status: str = "ended",
        is_mock: bool = False,
    ) -> None:
        mrepo.create_meeting(
            meeting_id=mid,
            title=title,
            kb_ids=["kb_w32"],
            source_mode=source_mode,
            status=status,
        )
        started, ended = _iso_pair(days_ago)
        with db.connection() as conn:
            conn.execute(
                "UPDATE meetings SET started_at = ?, ended_at = ?, duration_s = ? WHERE id = ?",
                (started, ended if status == "ended" else None, 1800 if status == "ended" else 0, mid),
            )
        if summary_md is not None:
            vrepo.upsert_summary(
                meeting_id=mid,
                content_md=summary_md,
                model="mock-gpt" if is_mock else "w32-synthetic-model",
                provider="mock" if is_mock else "synthetic",
                is_mock=is_mock,
                used_map_reduce=False,
            )

    # Valid ended + live + is_mock=0 meetings
    _seed_meeting(
        "mtg_000000000001",
        "订单超时规则评审V1",
        "订单超时规则：普通订单超过 30 分钟未支付自动关闭。\n补充说明：历史版本按 45 分钟执行。",
        days_ago=3,
    )
    _seed_meeting(
        "mtg_000000000002",
        "订单超时规则评审V2",
        "订单超时规则：秒杀订单超过 15 分钟未支付自动关闭。",
        days_ago=2,
    )
    _seed_meeting(
        "mtg_000000000003",
        "超长纪要截断测试",
        "超长纪要标题\n" + ("长" * (MCP_MAX_CONTENT_CHARS + 500)),
        days_ago=4,
    )

    # 8 meetings with long quoted lines for 1400-char preview & 4000-char transport cap tests
    long_line = '批量超限词' + '"核"' * 75  # 5 + 225 = 230 chars <= _LINE_LIMIT (240)
    for idx in range(4, 12):
        _seed_meeting(
            f"mtg_{idx:012x}",
            f"批量截断验证会_{idx}",
            long_line,
            days_ago=10 + idx,
        )

    # Excluded meetings (mock source_mode / active status / is_mock=1 summary)
    _seed_meeting(
        "mtg_0000000000f1",
        "模拟来源会议",
        "订单超时规则 W32_PRIVATE_MOCK_SOURCE",
        days_ago=5,
        source_mode="mock",
        status="ended",
        is_mock=False,
    )
    _seed_meeting(
        "mtg_0000000000f2",
        "进行中会议",
        "订单超时规则 W32_PRIVATE_ACTIVE_STATUS",
        days_ago=1,
        source_mode="live",
        status="active",
        is_mock=False,
    )
    _seed_meeting(
        "mtg_0000000000f3",
        "模拟纪要会议",
        "订单超时规则 W32_PRIVATE_MOCK_SUMMARY",
        days_ago=6,
        source_mode="live",
        status="ended",
        is_mock=True,
    )

    # Utterances (including oversized > 4,000 chars utterance)
    mrepo.create_utterance(
        utterance_id="utt_w32_1",
        meeting_id="mtg_000000000001",
        speaker_id="spk_other",
        channel="loopback",
        text="订单超时规则需要区分普通订单与秒杀订单。",
        start_ms=0,
        end_ms=2000,
    )
    mrepo.create_utterance(
        utterance_id="utt_w32_long",
        meeting_id="mtg_000000000001",
        speaker_id="spk_self",
        channel="mic",
        text="超长转写前缀_" + ("甲" * (MCP_MAX_CONTENT_CHARS + 500)),
        start_ms=2500,
        end_ms=5000,
    )
    mrepo.create_utterance(
        utterance_id="utt_w32_2",
        meeting_id="mtg_000000000002",
        speaker_id="spk_other",
        channel="loopback",
        text="秒杀订单超过十五分钟未支付自动关闭。",
        start_ms=0,
        end_ms=2000,
    )

    # KB + Term + Usage
    krepo.create_kb(
        kb_id="kb_w32",
        name="订单知识库",
        description="W32 isolated test KB",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dim=64,
    )
    krepo.save_document_with_chunks(
        doc_id="doc_w32_1",
        kb_id="kb_w32",
        filename="订单超时规则.md",
        version="v4",
        file_ext=".md",
        file_size=128,
        file_path="kb/doc_w32_1.md",
        content_md="# 订单超时规则\n普通订单 30 分钟关闭，秒杀订单 15 分钟关闭。",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[
            (
                "chk_w32_1",
                0,
                "# 订单超时规则",
                "订单超时规则：普通订单超过 30 分钟未支付自动关闭，秒杀订单超过 15 分钟未支付自动关闭。",
                48,
            )
        ],
    )
    vrepo.create_term(
        term_id="term_w32_1",
        kb_id="kb_w32",
        term="订单超时关闭",
        definition="未支付订单超过阈值后系统自动关闭并释放库存",
    )
    recent_iso = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    vrepo.record_usage(
        record_id="usg_w32_1",
        meeting_id="mtg_000000000001",
        kind="asr",
        provider="volcengine",
        model="seedasr_twopass",
        is_mock=False,
        audio_ms=60_000,
        estimated_cost_cny=0.075,
        created_at=recent_iso,
    )

    # Forbidden tables sensitive rows (must NEVER appear in any MCP response)
    with db.connection() as conn:
        conn.execute(
            """
            INSERT INTO segments (
              id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color,
              start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at
            ) VALUES (
              'seg_w32_1', 'mtg_000000000001', 1, 'spk_other', '他人', '#2563eb',
              0, 2000, '订单超时规则', '["utt_w32_1"]', 0, 'done', ?
            )
            """,
            (recent_iso,),
        )
        conn.execute(
            """
            INSERT INTO explanations (
              segment_id, meeting_id, verbosity, talk_md, logic_md, relation_md,
              questions_md, content_md, citations_json, model, provider, is_mock, updated_at
            ) VALUES (
              'seg_w32_1', 'mtg_000000000001', 'standard', 'W32_FORBIDDEN_EXP_SECRET', '', '',
              '', 'W32_FORBIDDEN_EXP_SECRET', '[]', 'mock', 'mock', 1, ?
            )
            """,
            (recent_iso,),
        )
        conn.execute(
            """
            INSERT INTO meeting_qas (
              id, meeting_id, question, answer_md, citations_json,
              model, provider, is_mock, status, created_at
            ) VALUES (
              'qa_w32_1', 'mtg_000000000001', 'W32_FORBIDDEN_QA_SECRET', 'W32_FORBIDDEN_QA_SECRET',
              '[]', 'mock', 'mock', 1, 'done', ?
            )
            """,
            (recent_iso,),
        )
        conn.execute(
            """
            INSERT INTO utterance_voiceprints (
              utterance_id, meeting_id, speaker_id, embedding_blob, duration_ms, created_at_ms
            ) VALUES ('utt_w32_1', 'mtg_000000000001', 'spk_other', ?, 2000, 1767100000000)
            """,
            (b"W32_FORBIDDEN_VP_SECRET",),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO app_settings (key, value_json, updated_at_ms)
            VALUES ('api_keys', '{"W32_FORBIDDEN_SET_SECRET":"sk-proj-w32mocksecret1234567890"}', 1767100000000)
            """
        )

    # Flush WAL to main DB file so read-only checks have deterministic byte-level snapshot
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    return db_path


def _assert_no_forbidden_leaks(payload_text: str, *, context: str) -> None:
    lowered = payload_text.lower()
    for table in MCP_FORBIDDEN_TABLES:
        _assert(table not in lowered, f"{context}: leaked forbidden table name {table!r}")
    for sentinel in FORBIDDEN_SENTINELS:
        _assert(sentinel not in payload_text, f"{context}: leaked sentinel {sentinel!r}")


def _extract_prompt_json(reply: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    raw = json.dumps(reply, ensure_ascii=False)
    _assert(
        len(raw) <= MCP_MAX_CONTENT_CHARS,
        f"full JSON-RPC response exceeded {MCP_MAX_CONTENT_CHARS} chars: got {len(raw)}",
    )
    _assert("result" in reply, f"expected result in reply, got: {reply}")
    messages = reply["result"]["messages"]
    _assert(len(messages) == 1, f"expected 1 prompt message, got: {len(messages)}")
    content = messages[0]["content"]
    _assert(content["type"] == "text", f"expected text content, got: {content}")
    instruction, body = content["text"].split("\n", 1)
    return instruction, json.loads(body)


def verify_scenario_a(data_dir: Path, db_path: Path) -> list[CheckRecord]:
    records: list[CheckRecord] = []

    reqs = [
        _rpc("initialize", {}, 1),
        _rpc("notifications/initialized", None, None),
        _rpc("tools/list", {}, 2),
        _rpc("prompts/list", {}, 3),
        _rpc("prompts/get", {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则"}}, 4),
        _rpc("tools/call", {"name": "list_meetings", "arguments": {"limit": 20}}, 5),
        _rpc("tools/call", {"name": "get_meeting", "arguments": {"meeting_id": "mtg_000000000001"}}, 6),
        _rpc("tools/call", {"name": "get_transcript", "arguments": {"meeting_id": "mtg_000000000001", "limit": 200}}, 7),
        _rpc("tools/call", {"name": "get_summary", "arguments": {"meeting_id": "mtg_000000000003"}}, 8),
        _rpc("tools/call", {"name": "search_meetings", "arguments": {"q": "订单超时", "limit": 10}}, 9),
        _rpc("tools/call", {"name": "search_kb", "arguments": {"query": "订单超时", "top_k": 5}}, 10),
        _rpc("tools/call", {"name": "list_terms", "arguments": {"kb_id": "kb_w32"}}, 11),
        _rpc("tools/call", {"name": "get_usage", "arguments": {"range": "all"}}, 12),
        _rpc("tools/call", {"name": "list_action_items", "arguments": {}}, 13),
        _rpc("tools/call", {"name": "delete_meeting", "arguments": {"meeting_id": "mtg_000000000001"}}, 14),
    ]

    resps, stderr, rc = _run_stdio_subprocess("app.mcp_server", [], reqs, data_dir=data_dir)
    _assert(rc == 0, f"app.mcp_server exited {rc}: {stderr}")
    _assert([r["id"] for r in resps] == list(range(1, 15)), f"unexpected response ids: {[r.get('id') for r in resps]}")
    by_id = {r["id"]: r for r in resps}

    # 1. initialize
    init_res = by_id[1]["result"]
    _assert(init_res["protocolVersion"] == PROTOCOL_VERSION, f"unexpected protocolVersion: {init_res}")
    _assert(init_res["serverInfo"]["name"] == "meeting-copilot-mcp", f"unexpected serverInfo: {init_res}")
    _assert(init_res["capabilities"] == {"tools": {}}, f"unexpected capabilities: {init_res['capabilities']}")
    records.append(
        CheckRecord(
            "A-01_initialize",
            "real_subprocess",
            True,
            "serverInfo.name=meeting-copilot-mcp, capabilities={'tools': {}} (no prompts)",
        )
    )

    # 2. tools/list
    tools = by_id[2]["result"]["tools"]
    tool_names = tuple(t["name"] for t in tools)
    _assert(tool_names == EXPECTED_8_TOOLS, f"tools/list mismatch: {tool_names}")
    _assert("list_action_items" not in tool_names, "9th tool leaked into default tools/list")
    for p in EXPECTED_2_PROMPTS:
        _assert(p not in tool_names, f"prompt {p} leaked into tools/list")
    _assert_no_forbidden_leaks(json.dumps(tools, ensure_ascii=False), context="A tools/list")
    records.append(
        CheckRecord(
            "A-02_tools_list",
            "real_subprocess",
            True,
            f"strictly 8 tools ({', '.join(tool_names)})",
        )
    )

    # 3. prompts/list & prompts/get -> -32601 method not found
    for rid, method in ((3, "prompts/list"), (4, "prompts/get")):
        err = by_id[rid]["error"]
        _assert(err["code"] == -32601, f"{method} expected -32601, got {err}")
        _assert(
            isinstance(err.get("message"), str) and err["message"].startswith("method not found"),
            f"{method} expected message prefix 'method not found', got {err}",
        )
    records.append(
        CheckRecord(
            "A-03_prompts_rejected",
            "real_subprocess",
            True,
            "prompts/list and prompts/get returned -32601 ('method not found: ...')",
        )
    )

    # 4. All 8 tools + clipping <= 4,000 + forbidden table filtering
    tool_texts: list[str] = []
    for rid in range(5, 13):
        resp = by_id[rid]
        _assert("result" in resp and resp["result"]["isError"] is False, f"tool call {rid} failed: {resp}")
        txt = resp["result"]["content"][0]["text"]
        tool_texts.append(txt)
        _assert_no_forbidden_leaks(txt, context=f"A tool id={rid}")

    transcript_payload = json.loads(by_id[7]["result"]["content"][0]["text"])
    long_utt = next(u for u in transcript_payload["utterances"] if u["utterance_id"] == "utt_w32_long")
    _assert(
        len(long_utt["text"]) == MCP_MAX_CONTENT_CHARS and long_utt["text"].endswith("..."),
        f"get_transcript failed 4000-char clip: len={len(long_utt['text'])}",
    )
    summary_payload = json.loads(by_id[8]["result"]["content"][0]["text"])
    _assert(
        len(summary_payload["content_md"]) == MCP_MAX_CONTENT_CHARS and summary_payload["content_md"].endswith("..."),
        f"get_summary failed 4000-char clip: len={len(summary_payload['content_md'])}",
    )
    kb_payload = json.loads(by_id[10]["result"]["content"][0]["text"])
    _assert(kb_payload["is_mock"] is True and len(kb_payload["hits"]) >= 1, f"search_kb unexpected: {kb_payload}")
    terms_payload = json.loads(by_id[11]["result"]["content"][0]["text"])
    _assert(any(t["term"] == "订单超时关闭" for t in terms_payload["items"]), f"list_terms unexpected: {terms_payload}")
    usage_payload = json.loads(by_id[12]["result"]["content"][0]["text"])
    _assert(usage_payload["totals"]["records"] >= 1, f"get_usage unexpected: {usage_payload}")

    records.append(
        CheckRecord(
            "A-04_tools_readonly_and_clip",
            "real_subprocess",
            True,
            "8 tools succeeded; 4,000-char truncation verified; 0 forbidden table/sentinel leaks",
        )
    )

    # 5. Disallowed / write tool call rejected (-32602) + forged env cannot unlock 9th tool
    _assert(by_id[13]["error"]["code"] == -32602, f"list_action_items should fail -32602, got {by_id[13]}")
    _assert(by_id[14]["error"]["code"] == -32602, f"delete_meeting should fail -32602, got {by_id[14]}")

    forged_resps, forged_err, forged_rc = _run_stdio_subprocess(
        "app.mcp_server",
        ["--enable-action-items"],
        [_rpc("tools/list", {}, 1), _rpc("tools/call", {"name": "list_action_items", "arguments": {}}, 2)],
        data_dir=data_dir,
        extra_env={"MCP_ACTION_ITEMS_BUILD_ENABLED": "true", "MC_MCP_ENABLE_ACTION_ITEMS": "1"},
    )
    _assert(forged_rc == 0, f"forged app.mcp_server failed: {forged_err}")
    _assert(
        tuple(t["name"] for t in forged_resps[0]["result"]["tools"]) == EXPECTED_8_TOOLS,
        "forged env/flag altered default 8 tools",
    )
    _assert(forged_resps[1]["error"]["code"] == -32602, "forged env/flag allowed list_action_items")

    # 6. SQLite mode=ro + PRAGMA query_only=ON enforcement
    with closing(open_readonly(db_path)) as ro_conn:
        q_only = ro_conn.execute("PRAGMA query_only;").fetchone()
        _assert(q_only is not None and int(q_only[0]) == 1, f"PRAGMA query_only not 1: {q_only}")
        for write_sql in (
            "DELETE FROM meetings",
            "UPDATE meetings SET title = 'mutated'",
            "INSERT INTO app_settings (key, value_json, updated_at_ms) VALUES ('x', '1', 1)",
            "CREATE TABLE evil_table (id TEXT)",
        ):
            failed = False
            try:
                ro_conn.execute(write_sql)
            except sqlite3.OperationalError:
                failed = True
            _assert(failed, f"read-only connection failed to block SQL: {write_sql}")

    records.append(
        CheckRecord(
            "A-05_readonly_sql_and_no_9th_tool",
            "sqlite_ro",
            True,
            "mode=ro + PRAGMA query_only=ON blocked all write SQL; forged flags stayed at 8 tools",
        )
    )
    return records


def verify_scenario_b(data_dir: Path) -> list[CheckRecord]:
    records: list[CheckRecord] = []

    # B-1: Negative control — python -X utf8 -m app.review_mcp WITHOUT --enable-review
    neg_reqs = [
        _rpc("initialize", {}, 1),
        _rpc("tools/list", {}, 2),
        _rpc("prompts/list", {}, 3),
        _rpc("prompts/get", {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则"}}, 4),
    ]
    neg_resps, neg_err, neg_rc = _run_stdio_subprocess("app.review_mcp", [], neg_reqs, data_dir=data_dir)
    _assert(neg_rc == 0, f"review_mcp (no flag) exited {neg_rc}: {neg_err}")
    neg_by_id = {r["id"]: r for r in neg_resps}
    _assert(neg_by_id[1]["result"]["serverInfo"]["name"] == "meeting-copilot-mcp", f"unexpected neg serverInfo: {neg_by_id[1]}")
    _assert(neg_by_id[1]["result"]["capabilities"] == {"tools": {}}, f"unexpected neg caps: {neg_by_id[1]}")
    _assert(tuple(t["name"] for t in neg_by_id[2]["result"]["tools"]) == EXPECTED_8_TOOLS, "neg tools mismatch")
    for rid in (3, 4):
        err = neg_by_id[rid]["error"]
        _assert(err["code"] == -32601, f"neg expected -32601, got {err}")
        _assert(
            isinstance(err.get("message"), str) and err["message"].startswith("method not found"),
            f"neg expected prefix 'method not found', got {err}",
        )
    records.append(
        CheckRecord(
            "B-01_negative_without_flag",
            "real_subprocess",
            True,
            "without --enable-review: prompts/list & prompts/get returned -32601 ('method not found')",
        )
    )

    # B-2: Negative CLI check — review_mcp MUST NOT accept --db (only MC_DATA_DIR)
    _db_resps, db_err, db_rc = _run_stdio_subprocess(
        "app.review_mcp",
        ["--db", str(data_dir / "meeting_copilot.db")],
        [],
        data_dir=data_dir,
    )
    _assert(db_rc == 2, f"review_mcp --db expected exit code 2, got {db_rc}: {db_err}")
    records.append(
        CheckRecord(
            "B-02_cli_rejects_db_flag",
            "real_subprocess",
            True,
            "review_mcp --db rejected with exit code 2 (MC_DATA_DIR only)",
        )
    )

    # B-3: Enabled real stdio subprocess — python -X utf8 -m app.review_mcp --enable-review
    eight_ids = ",".join(f"mtg_{idx:012x}" for idx in range(4, 12))
    nine_ids = ",".join(["mtg_000000000001", eight_ids])
    pos_reqs_1 = [
        _rpc("initialize", {}, 1),
        _rpc("tools/list", {}, 2),
        _rpc("prompts/list", {}, 3),
        _rpc("prompts/get", {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则"}}, 4),
        _rpc(
            "prompts/get",
            {
                "name": "trace_requirement",
                "arguments": {
                    "keyword": "订单超时规则",
                    "meeting_ids": "mtg_000000000001,mtg_000000000002",
                },
            },
            5,
        ),
        # Invalid meeting counts (0 -> empty string, >8 -> 9 IDs)
        _rpc("prompts/get", {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": ""}}, 6),
        _rpc("prompts/get", {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": nine_ids}}, 7),
        # Oversized preview across 8 meetings -> notice + full JSON-RPC response <= 4000 chars
        _rpc("prompts/get", {"name": "trace_requirement", "arguments": {"keyword": "批量超限词", "meeting_ids": eight_ids}}, 8),
        # Tampered preview_id format & unknown 32-hex preview_id
        _rpc(
            "prompts/get",
            {
                "name": "prepare_meeting",
                "arguments": {
                    "keyword": "订单超时规则",
                    "meeting_ids": "mtg_000000000001",
                    "preview_id": "bad-tampered-id",
                },
            },
            9,
        ),
        _rpc(
            "prompts/get",
            {
                "name": "prepare_meeting",
                "arguments": {
                    "keyword": "订单超时规则",
                    "meeting_ids": "mtg_000000000001",
                    "preview_id": "0" * 32,
                },
            },
            10,
        ),
        _rpc("tools/call", {"name": "get_summary", "arguments": {"meeting_id": "mtg_000000000001"}}, 11),
        _rpc("tools/call", {"name": "list_action_items", "arguments": {}}, 12),
    ]
    pos_resps, pos_err, pos_rc = _run_stdio_subprocess(
        "app.review_mcp", ["--enable-review"], pos_reqs_1, data_dir=data_dir
    )
    _assert(pos_rc == 0, f"review_mcp --enable-review exited {pos_rc}: {pos_err}")
    pos_by_id = {r["id"]: r for r in pos_resps}

    init_res = pos_by_id[1]["result"]
    _assert(init_res["serverInfo"]["name"] == "meeting-copilot-review", f"unexpected serverInfo: {init_res}")
    _assert(
        init_res["capabilities"] == {"tools": {}, "prompts": {}},
        f"unexpected capabilities: {init_res['capabilities']}",
    )
    tools = pos_by_id[2]["result"]["tools"]
    tool_names = tuple(t["name"] for t in tools)
    _assert(tool_names == EXPECTED_8_TOOLS, f"enabled review_mcp tools/list mismatch: {tool_names}")
    for p in EXPECTED_2_PROMPTS:
        _assert(p not in tool_names, f"prompt {p} entered tools/list")

    prompts = pos_by_id[3]["result"]["prompts"]
    _assert(tuple(p["name"] for p in prompts) == EXPECTED_2_PROMPTS, f"prompts/list mismatch: {prompts}")

    records.append(
        CheckRecord(
            "B-03_enabled_discovery",
            "real_subprocess",
            True,
            "serverInfo.name=meeting-copilot-review, capabilities={tools,prompts}, tools/list=8, prompts/list=2",
        )
    )

    # Unscoped prompts/get -> references only, excludes mock/active/mock-summary, <= 4000 chars
    _, unscoped_data = _extract_prompt_json(pos_by_id[4])
    _assert("preview_id" not in unscoped_data, f"unscoped must not issue preview_id: {unscoped_data}")
    _assert("excerpt" not in json.dumps(pos_by_id[4], ensure_ascii=False), "unscoped must not disclose excerpts")
    _assert(
        [h["meeting_id"] for h in unscoped_data["hits"]] == ["mtg_000000000002", "mtg_000000000001"],
        f"unexpected unscoped hits (must include only ended/live/non-mock): {unscoped_data['hits']}",
    )
    _assert_no_forbidden_leaks(json.dumps(pos_by_id[4], ensure_ascii=False), context="B unscoped")

    # Scoped prompts/get -> issues 32-char preview_id, still no excerpt, <= 4000 chars
    _, scoped_data = _extract_prompt_json(pos_by_id[5])
    preview_id_1 = scoped_data.get("preview_id")
    _assert(
        isinstance(preview_id_1, str) and len(preview_id_1) == 32,
        f"expected 32-char preview_id, got: {preview_id_1!r}",
    )
    _assert("excerpt" not in json.dumps(pos_by_id[5], ensure_ascii=False), "scoped preview step must not disclose excerpts")

    # Invalid counts (0, >8), tampered preview_id -> -32602
    for rid in (6, 7, 9, 10):
        _assert(pos_by_id[rid]["error"]["code"] == -32602, f"id={rid} expected -32602, got {pos_by_id[rid]}")

    # Oversized 8-meeting scope -> notice and full JSON-RPC response <= 4000
    _, oversized_data = _extract_prompt_json(pos_by_id[8])
    _assert("preview_id" not in oversized_data and "notice" in oversized_data, f"expected notice for oversized preview: {oversized_data}")
    _assert("excerpt" not in json.dumps(pos_by_id[8], ensure_ascii=False), "oversized preview leaked excerpt")

    # 8-tool parity inside review_mcp
    _assert(pos_by_id[11]["result"]["isError"] is False, f"get_summary failed in review_mcp: {pos_by_id[11]}")
    _assert(pos_by_id[12]["error"]["code"] == -32602, f"list_action_items should fail -32602 in review_mcp: {pos_by_id[12]}")

    # B-4: Interactive Popen stdio round-trip in REAL subprocess to test issued preview_id with changed params & tampered ID
    env = os.environ.copy()
    existing_pypath = env.get("PYTHONPATH", "")
    env.update(
        {
            "MC_DATA_DIR": str(data_dir),
            "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{existing_pypath}"
            if existing_pypath
            else str(BACKEND_DIR),
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "app.review_mcp", "--enable-review"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None

        def _send_recv(frame: dict[str, Any]) -> dict[str, Any]:
            proc.stdin.write(json.dumps(frame, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            _assert(bool(line), "EOF from review_mcp subprocess")
            return json.loads(line)

        # Case 1: changed keyword with issued preview_id -> -32602 (never calls _local_preview)
        r_issue_1 = _send_recv(
            _rpc(
                "prompts/get",
                {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
                101,
            )
        )
        _, d1 = _extract_prompt_json(r_issue_1)
        pid_1 = d1["preview_id"]
        r_changed_kw = _send_recv(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": pid_1,
                    },
                },
                102,
            )
        )
        _assert(r_changed_kw["error"]["code"] == -32602, f"changed keyword should return -32602: {r_changed_kw}")

        # Case 2: changed meeting_ids with issued preview_id -> -32602
        r_issue_2 = _send_recv(
            _rpc(
                "prompts/get",
                {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
                103,
            )
        )
        _, d2 = _extract_prompt_json(r_issue_2)
        pid_2 = d2["preview_id"]
        r_changed_scope = _send_recv(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000002",
                        "preview_id": pid_2,
                    },
                },
                104,
            )
        )
        _assert(r_changed_scope["error"]["code"] == -32602, f"changed scope should return -32602: {r_changed_scope}")

        # Case 3: tampered issued preview_id (flip last hex char) -> -32602
        r_issue_3 = _send_recv(
            _rpc(
                "prompts/get",
                {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
                105,
            )
        )
        _, d3 = _extract_prompt_json(r_issue_3)
        pid_3 = d3["preview_id"]
        flipped = pid_3[:-1] + ("1" if pid_3[-1] != "1" else "2")
        r_tampered = _send_recv(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": flipped,
                    },
                },
                106,
            )
        )
        _assert(r_tampered["error"]["code"] == -32602, f"tampered preview_id should return -32602: {r_tampered}")

        # Case 4: changed prompt name (prepare_meeting -> trace_requirement) with issued preview_id -> -32602
        r_issue_4 = _send_recv(
            _rpc(
                "prompts/get",
                {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
                107,
            )
        )
        _, d4 = _extract_prompt_json(r_issue_4)
        pid_4 = d4["preview_id"]
        r_changed_name = _send_recv(
            _rpc(
                "prompts/get",
                {
                    "name": "trace_requirement",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": pid_4,
                    },
                },
                108,
            )
        )
        _assert(r_changed_name["error"]["code"] == -32602, f"changed prompt name should return -32602: {r_changed_name}")

        proc.stdin.close()
        stderr_out = proc.stderr.read() if proc.stderr else ""
        rc = proc.wait(timeout=10)
        _assert(rc == 0, f"interactive review_mcp exited {rc}: {stderr_out}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    records.append(
        CheckRecord(
            "B-04_real_subprocess_scope_and_param_tamper",
            "real_subprocess",
            True,
            "unscoped refs only, 120s preview_id issued on scope, 0/>8 meetings & changed params & tampered preview_id -> -32602",
        )
    )

    # B-5: Controlled local consent (_local_preview) & 120s TTL & <= 4000-char excerpt truncation
    # Run through real `ReviewMcpServer` + `serve()` stdio loop with in-memory patched `_local_preview`
    # and `time.monotonic` (avoids hanging on Windows GUI MessageBoxW).
    orig_local_preview = review_mcp._local_preview
    orig_monotonic = review_mcp.time.monotonic
    try:
        consent_decision = False
        consent_calls = 0
        fake_now = 10_000.0

        def _controlled_preview(name: str, keyword: str, rows: list[dict[str, Any]]) -> bool:
            nonlocal consent_calls
            consent_calls += 1
            return consent_decision

        review_mcp._local_preview = _controlled_preview
        review_mcp.time.monotonic = lambda: fake_now

        server = ReviewMcpServer(data_dir / "meeting_copilot.db", enable_review=True)

        # 5a. Deny consent -> -32602 + single-use consumed
        buf_out = io.StringIO()
        step_issue = _rpc(
            "prompts/get",
            {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
            201,
        )
        serve(server, stdin=io.StringIO(json.dumps(step_issue, ensure_ascii=False) + "\n"), stdout=buf_out)
        _, issue_data = _extract_prompt_json(json.loads(buf_out.getvalue().splitlines()[0]))
        deny_pid = issue_data["preview_id"]

        consent_decision = False
        deny_resp = server.handle(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": deny_pid,
                    },
                },
                202,
            )
        )
        _assert(deny_resp is not None and deny_resp["error"]["code"] == -32602, f"denied preview should return -32602: {deny_resp}")
        _assert("普通订单超过 30 分钟" not in json.dumps(deny_resp, ensure_ascii=False), "denied preview leaked excerpt")
        _assert(consent_calls == 1, f"expected 1 consent call, got {consent_calls}")

        # Reuse consumed preview_id even with consent=True -> -32602 and no consent call
        consent_decision = True
        replay_resp = server.handle(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": deny_pid,
                    },
                },
                203,
            )
        )
        _assert(replay_resp is not None and replay_resp["error"]["code"] == -32602, f"reused preview should return -32602: {replay_resp}")
        _assert(consent_calls == 1, "consumed preview_id should not re-invoke _local_preview")

        # 5b. Expired 120s TTL -> -32602 without calling _local_preview
        r_exp_issue = server.handle(
            _rpc(
                "prompts/get",
                {"name": "prepare_meeting", "arguments": {"keyword": "订单超时规则", "meeting_ids": "mtg_000000000001"}},
                204,
            )
        )
        _, exp_data = _extract_prompt_json(r_exp_issue)
        exp_pid = exp_data["preview_id"]
        fake_now += 120.0
        r_expired = server.handle(
            _rpc(
                "prompts/get",
                {
                    "name": "prepare_meeting",
                    "arguments": {
                        "keyword": "订单超时规则",
                        "meeting_ids": "mtg_000000000001",
                        "preview_id": exp_pid,
                    },
                },
                205,
            )
        )
        _assert(r_expired is not None and r_expired["error"]["code"] == -32602, f"expired preview should return -32602: {r_expired}")
        _assert(consent_calls == 1, "expired preview_id should not invoke _local_preview")

        # 5c. Approved consent for both prepare_meeting and trace_requirement -> excerpts + <= 4000 chars
        for req_id_base, pname, mids in (
            (300, "prepare_meeting", "mtg_000000000001"),
            (310, "trace_requirement", "mtg_000000000001,mtg_000000000002"),
        ):
            r_pre = server.handle(
                _rpc(
                    "prompts/get",
                    {"name": pname, "arguments": {"keyword": "订单超时规则", "meeting_ids": mids}},
                    req_id_base,
                )
            )
            _, pre_data = _extract_prompt_json(r_pre)
            valid_pid = pre_data["preview_id"]
            r_ok = server.handle(
                _rpc(
                    "prompts/get",
                    {
                        "name": pname,
                        "arguments": {
                            "keyword": "订单超时规则",
                            "meeting_ids": mids,
                            "preview_id": valid_pid,
                        },
                    },
                    req_id_base + 1,
                )
            )
            _, ok_data = _extract_prompt_json(r_ok)
            _assert(len(ok_data["hits"]) >= 1 and "excerpt" in ok_data["hits"][0], f"approved {pname} missing excerpt: {ok_data}")
            _assert_no_forbidden_leaks(json.dumps(r_ok, ensure_ascii=False), context=f"B approved {pname}")

        # 5d. Approved 8-meeting transport truncation stays <= 4,000 chars with truncated=True
        eight_list = [f"mtg_{idx:012x}" for idx in range(4, 12)]
        hits_8 = review_mcp._evidence(data_dir / "meeting_copilot.db", "批量超限词", eight_list)
        _assert(len(hits_8) == 8, f"expected 8 hits, got {len(hits_8)}")
        clipped_resp = review_mcp._prompt(401, "trace_requirement", "批量超限词", True, hits_8, approved=True)
        _, clipped_data = _extract_prompt_json(clipped_resp)
        _assert(
            clipped_data["truncated"] is True and 1 <= len(clipped_data["hits"]) < 8,
            f"expected truncated approved hits < 8, got: {clipped_data}",
        )
    finally:
        review_mcp._local_preview = orig_local_preview
        review_mcp.time.monotonic = orig_monotonic

    records.append(
        CheckRecord(
            "B-05_controlled_consent_ttl_and_4000_clip",
            "in_process_controlled_consent",
            True,
            "deny -> -32602 & consumed; 120s TTL -> -32602; approved prepare_meeting & trace_requirement -> excerpts & full JSON-RPC <= 4000 chars",
        )
    )
    return records


def main() -> int:
    tmp_dir = Path(tempfile.mkdtemp(prefix="w32_mcp_compat_"))
    try:
        data_dir = tmp_dir / "isolated_mc_data"
        db_path = _seed_isolated_db(data_dir)
        db_bytes_before = db_path.read_bytes()

        scenario_a_records = verify_scenario_a(data_dir, db_path)
        scenario_b_records = verify_scenario_b(data_dir)

        db_bytes_after = db_path.read_bytes()
        _assert(db_bytes_before == db_bytes_after, "SQLite database file bytes changed during read-only MCP tests!")

        all_records = scenario_a_records + scenario_b_records
        report = {
            "status": "PASS",
            "total_checks": len(all_records),
            "passed_checks": sum(1 for r in all_records if r.passed),
            "db_unchanged": True,
            "expected_default_tools": list(EXPECTED_8_TOOLS),
            "expected_review_prompts": list(EXPECTED_2_PROMPTS),
            "checks": [
                {
                    "id": r.id,
                    "mode": r.mode,
                    "passed": r.passed,
                    "detail": r.detail,
                }
                for r in all_records
            ],
            "boundary_notes": {
                "real_subprocess": "Executed real stdio subprocesses via python -X utf8 -m app.mcp_server and app.review_mcp (--enable-review vs omitted) with MC_DATA_DIR only.",
                "in_process_controlled_consent": "Exercised ReviewMcpServer + serve() with monkeypatched _local_preview and time.monotonic to verify 120s TTL, deny/consume, and <= 4,000-char approved truncation without triggering Win32 MessageBoxW GUI.",
            },
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        err_report = {
            "status": "FAIL",
            "error": str(exc),
        }
        print(json.dumps(err_report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    finally:
        gc.collect()
        shutil.rmtree(tmp_dir)


if __name__ == "__main__":
    raise SystemExit(main())
