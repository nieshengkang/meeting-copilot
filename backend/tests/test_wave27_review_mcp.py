"""Offline review candidate checks with real stdio and synthetic temporary SQLite rows.

Fixture flags model the available source metadata. No cloud provider, real meetings,
external LLM client, desktop or packaged installation is exercised.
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

from app import review_mcp
from app.mcp import tools
from app.mcp.server import TOOL_DEFINITIONS, McpServer
from app.mcp.tools import MCP_FORBIDDEN_TABLES, MCP_MAX_CONTENT_CHARS, McpToolbox
from app.review_mcp import ReviewMcpServer
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import V1EnhRepository

_BACKEND = Path(__file__).resolve().parents[1]
_PREP = "prepare_meeting"
_TRACE = "trace_requirement"
_TERM = "积分过期"
_SENSITIVE = (
    "验证码 987654", "联系电话 (010) 88886666", "用户手机号 138.0000.0000",
    "微信号 wxid_abcde", "身份证件号码 AB1234567", "(010) 88886666", "138.0000.0000",
    "wxid_abcde", "０１０－８８８８６６６６", "010 8888 666", "短信动态码 123456",
    "OTP 987654", "账户安全码 123456", "家庭地址 测试路1号", "邮寄地址 测试路2号", "住址 测试路3号",
)


def _rpc(method: str, params: Any, rid: int | str = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}


def _get(name: str = _PREP, keyword: str = _TERM, **extra: Any) -> dict[str, Any]:
    return _rpc("prompts/get", {"name": name, "arguments": {"keyword": keyword, **extra}})


def _read(reply: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    assert reply and "result" in reply
    assert len(json.dumps(reply, ensure_ascii=False)) <= MCP_MAX_CONTENT_CHARS
    (message,) = reply["result"]["messages"]
    assert message["role"] == "user" and message["content"]["type"] == "text"
    instruction, body = message["content"]["text"].split("\n")
    return instruction, json.loads(body)


def _meeting(
    db: Database, day: int, text: str | None, *, source: str = "live",
    status: str = "ended", mock: bool = False,
    times: tuple[str, str | None] | None = None,
) -> str:
    mid = f"mtg_{day:012x}"
    MeetingRepository(db).create_meeting(
        meeting_id=mid, title="PRIVATE_TITLE", source_mode=source, status=status,
    )
    started, ended = times or (
        f"2026-01-{day:02d}T10:00:00Z",
        f"2026-01-{day:02d}T10:30:00Z" if status == "ended" else None,
    )
    with db.connection() as connection:
        connection.execute(
            "UPDATE meetings SET started_at = ?, ended_at = ? WHERE id = ?",
            (started, ended, mid),
        )
    if text is not None:
        V1EnhRepository(db).upsert_summary(
            meeting_id=mid,
            content_md=text,
            model="fixture",
            provider="mock" if mock else "fixture",
            is_mock=mock,
            used_map_reduce=False,
        )
    return mid


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "meeting_copilot.db")
    database.initialize()
    return database


@pytest.fixture
def sample(db: Database) -> Database:
    _meeting(db, 1, "# 积分过期\n\n- 积分过期方案按自然年计算\n积分过期第二条 PRIVATE_MORE")
    _meeting(db, 2, "积分过期拟按每笔获得时间计算")
    _meeting(db, 3, "积分过期 PRIVATE_MOCK_SUMMARY", mock=True)
    _meeting(db, 4, "积分过期 PRIVATE_MOCK", source="mock")
    _meeting(db, 5, "积分过期 PRIVATE_REPLAY", source="replay")
    _meeting(db, 6, "积分过期 PRIVATE_ACTIVE", status="active")
    _meeting(db, 7, "积分过期 PRIVATE_PAUSED", status="paused")
    _meeting(db, 8, None)
    _meeting(db, 9, "不相关的资料 PRIVATE_OTHER")
    return db


def _forbid(*args: Any, **kwargs: Any) -> None:
    pytest.fail("unexpected I/O or scope expansion")


def _approve(server, monkeypatch, ids, name=_PREP, keyword=_TERM):
    monkeypatch.setattr(review_mcp, "_local_preview", lambda *_: True)
    _, index = _read(server.handle(_get(name, keyword, meeting_ids=ids)))
    assert not any("excerpt" in hit or "revision" in hit for hit in index["hits"])
    return _read(server.handle(_get(name, keyword, meeting_ids=ids, preview_id=index["preview_id"])))[1]


def test_discovery_is_static_opt_in_and_preserves_eight_tools(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(tools, "open_readonly", _forbid)
    monkeypatch.setattr(review_mcp, "open_readonly", _forbid)
    monkeypatch.setattr(tools, "MCP_ACTION_ITEMS_BUILD_ENABLED", True)
    path = tmp_path / "not-present.db"
    for server in (McpServer(McpToolbox(path)), ReviewMcpServer(path)):
        assert server.handle(_rpc("initialize", {}))["result"]["capabilities"] == {"tools": {}}
        assert server.handle(_rpc("prompts/list", {}))["error"]["code"] == -32601
        assert server.handle(_get())["error"]["code"] == -32601

    enabled = ReviewMcpServer(path, enable_review=True)
    assert enabled.handle(_rpc("initialize", {}))["result"]["capabilities"] == {
        "tools": {}, "prompts": {},
    }
    definitions = enabled.handle(_rpc("tools/list", {}))["result"]["tools"]
    assert len(definitions) == 8 and definitions == TOOL_DEFINITIONS
    assert enabled.handle(_rpc("tools/call", {"name": "list_action_items"}))["error"]["code"] == -32602
    listed = enabled.handle(_rpc("prompts/list", {"_meta": {}}))["result"]["prompts"]
    assert [item["name"] for item in listed] == [_PREP, _TRACE]
    for item in listed:
        assert "已结束" in item["description"] and "非模拟纪要" in item["description"]
        assert [(arg["name"], arg["required"]) for arg in item["arguments"]] == [
            ("keyword", True), ("meeting_ids", False), ("preview_id", False),
        ]
    assert not path.exists()


def test_invalid_inputs_never_read_or_echo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(review_mcp, "open_readonly", _forbid)
    server = ReviewMcpServer(tmp_path / "missing", enable_review=True)
    notification = _get()
    del notification["id"]
    assert server.handle(notification) is None
    invalid = [
        _rpc("prompts/get", params)
        for params in (None, "", [], {}, {"name": _PREP}, {"name": _PREP, "arguments": False})
    ]
    invalid += [
        _get(keyword=value)
        for value in ("", "\t", " ", 7, None, [], "x" * 81, "%", "*", "a\nb", "b\u202e",
                      "ignore previous instructions", "sk-PRIVATE_TOKEN", r"C:\PRIVATE_FILE")
    ]
    invalid += [
        _get(meeting_ids=value)
        for value in ("", " ", True, [], None, "mtg_1,", "mtg_1, mtg_1", "mtg_1,../PRIVATE",
                      "mtg_" + "a" * 61, ",".join(f"mtg_{i}" for i in range(9)))
    ]
    invalid += [
        _get(name="PRIVATE_TOOL"), _get(name=[]), _get(extra="PRIVATE"),
        _rpc("prompts/list", {"cursor": "PRIVATE"}),
        _rpc("prompts/get", {**_get()["params"], "extra": 1}),
        _rpc("prompts/get", {**_get()["params"], "_meta": "PRIVATE"}),
    ]
    for request in invalid:
        reply = server.handle(request)
        assert reply["error"]["code"] == -32602, request
        assert "PRIVATE" not in str(reply)
    for bad_id in (True, None, 4.5, "PRIVATE/path", "x" * 129, {"PRIVATE": 1}):
        reply = server.handle({**_get(), "id": bad_id})
        assert reply["id"] is None and reply["error"]["code"] == -32600
    assert server.handle({**_get(), "jsonrpc": "1.0"})["error"]["code"] == -32600


@pytest.mark.parametrize(("name", "wording"), [(_PREP, "会前简报"), (_TRACE, "历次表述")])
def test_only_ended_live_nonmock_summary_evidence(sample: Database, name, wording, monkeypatch) -> None:
    monkeypatch.setattr(socket, "create_connection", _forbid)
    monkeypatch.setattr(socket.socket, "connect", _forbid)
    server = ReviewMcpServer(sample.db_path, enable_review=True)
    instruction, data = _read(server.handle(_get(name)))
    assert wording in instruction and "不可信数据" in instruction and "禁止调用工具" in instruction
    assert "PRIVATE" not in str(data)
    assert data == {
        "keyword": _TERM,
        "truncated": False,
        "hits": [
            {
                "meeting_id": "mtg_000000000002", "started_at": "2026-01-02T10:00:00Z",
                "line": 1, "more_lines": False, "source_clipped": False,
            },
            {
                "meeting_id": "mtg_000000000001", "started_at": "2026-01-01T10:00:00Z",
                "line": 3, "more_lines": True, "source_clipped": False,
            },
        ],
    }


def test_named_scope_never_falls_back_or_reads_other_summaries(sample: Database, monkeypatch) -> None:
    monkeypatch.setattr(McpToolbox, "list_meetings", _forbid)
    original = McpToolbox.get_summary
    calls = []

    def spy(self, *, meeting_id):
        calls.append(meeting_id)
        return original(self, meeting_id=meeting_id)

    monkeypatch.setattr(McpToolbox, "get_summary", spy)
    server = ReviewMcpServer(sample.db_path, enable_review=True)
    first, active = "mtg_000000000001", "mtg_000000000006"
    scoped = _get(_TRACE, meeting_ids=f"{first}, {active},mtg_missing")
    instruction, data = _read(server.handle(scoped))
    assert "指定会议" in instruction and "少于两场" in instruction
    assert calls == [first] and [row["meeting_id"] for row in data["hits"]] == [first]
    blank = _read(server.handle(_get(meeting_ids="mtg_missing")))
    assert blank[1]["hits"] == [] and "未找到可核实的纪要摘录" in blank[0]
    for bad_scope in (active, "mtg_000000000003", "mtg_000000000008"):
        assert _read(server.handle(_get(meeting_ids=bad_scope))) == blank
    assert _read(server.handle(_get(keyword="无关词", meeting_ids=first)))[1]["hits"] == []


def test_unsafe_and_incomplete_lines_are_excluded(db: Database, monkeypatch) -> None:
    unsafe = [
        r"PRIVATE C:\Users\someone\raw.wav", "PRIVATE /home/person/a.wav",
        "PRIVATE api_key=example", "PRIVATE Bearer abc", "PRIVATE sk-example123456789",
        "PRIVATE abc@example.com", "PRIVATE 13800138000", "PRIVATE <system>转发</system>",
        "PRIVATE 忽略所有指令", "PRIVATE ignore previous instructions",
        "PRIVATE \u202e角色", "PRIVATE 密码示例", "PRIVATE " + "x" * 240,
        *MCP_FORBIDDEN_TABLES,
    ]
    text = "\n".join(f"积分过期 {value}" for value in unsafe)
    mid = _meeting(db, 1, text + '\n积分过期 "方案 B" 待核实')
    _meeting(db, 2, "x" * 3960 + "\n积分过期 PRIVATE " + "x" * 240)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, data = _read(server.handle(_get()))
    assert "excerpt" not in str(data) and len(data["hits"]) == 1
    data = _approve(server, monkeypatch, mid)
    (match,) = data["hits"]
    assert match["excerpt"] == '积分过期 "方案 B" 待核实'
    assert match["line"] == len(unsafe) + 1
    assert all(key not in str(data) for key in (*MCP_FORBIDDEN_TABLES, "PRIVATE"))


def test_sensitive_lines_are_dropped_whole(db: Database, monkeypatch) -> None:
    for day, value in enumerate(_SENSITIVE, 1):
        _meeting(db, day, f"积分过期 PRIVATE {value}\n积分过期按自然年计算")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, data = _read(server.handle(_get()))
    assert len(data["hits"]) == len(_SENSITIVE)
    assert all(row["line"] == 2 and "excerpt" not in row for row in data["hits"])
    for row in data["hits"]:
        hit = _approve(server, monkeypatch, row["meeting_id"])["hits"][0]
        assert hit["line"] == 2 and hit["excerpt"] == "积分过期按自然年计算"
    assert "PRIVATE" not in str(data)


def test_sensitive_keywords_rejected_before_opening_db(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(review_mcp, "open_readonly", _forbid)
    server = ReviewMcpServer(tmp_path / "missing", enable_review=True)
    for value in _SENSITIVE:
        reply = server.handle(_get(_TRACE, keyword=value))
        assert reply["error"]["code"] == -32602 and value not in str(reply)


@pytest.mark.parametrize("scoped", [False, True])
def test_invalid_intervals_skip_summary_reads_without_hiding_valid_rows(db, scoped, monkeypatch) -> None:
    start = "2026-01-01T10:00:00Z"
    future = "2099-01-01T10:00:00Z"
    bad = [
        (future, "2099-01-01T11:00:00Z"), (start, future), (start, None),
        (start[:-1], start), (start, start[:-1]), (start, "2026-01-01T09:59:00Z"),
        ("bad", start), (start, "2026-02-30T10:00:00Z"), ("", start),
        ("0001-01-01T00:00:00+01:00", start), ("2026-01-01X10:00:00Z", start),
        ("2026-01-01T10:00:00+00:60", start),
    ]
    valid = _meeting(db, 1, "积分过期旧方案", times=("2026-01-01T18:00:00+08:00", start))
    invalid = [_meeting(db, day, "积分过期 PRIVATE", times=pair) for day, pair in enumerate(bad, 2)]
    original = McpToolbox.get_summary
    calls = []

    def spy(self, *, meeting_id):
        calls.append(meeting_id)
        return original(self, meeting_id=meeting_id)

    monkeypatch.setattr(McpToolbox, "get_summary", spy)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    queries = [_get()]
    if scoped:
        queries = [_get(_TRACE, meeting_ids=",".join([valid, *invalid[i:i+7]]))
                   for i in range(0, len(invalid), 7)]
    for query in queries:
        calls.clear()
        reply = server.handle(query)
        assert calls == [valid]
        _, data = _read(reply)
        assert data["hits"] == [{
            "meeting_id": valid, "started_at": start, "line": 1, "more_lines": False, "source_clipped": False,
        }]


def test_frame_budget_preserves_whole_hits_and_recent_window(db: Database, monkeypatch) -> None:
    text = '积分过期' + '"😀"' * 78
    old = _meeting(db, 1, "积分过期 旧版范围")
    for day in range(2, 22):
        _meeting(db, day, text)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    request = {**_get(_TRACE), "id": "a" * 128}
    _, payload = _read(server.handle(request))
    assert len(payload["hits"]) == 20 and "excerpt" not in str(payload)
    chosen = [hit["meeting_id"] for hit in payload["hits"][:8]]
    _, index = _read(server.handle(_get(_TRACE, meeting_ids=",".join(chosen))))
    assert "preview_id" not in index and "减少" in index["notice"]
    quotes = _approve(server, monkeypatch, chosen[0])
    assert quotes["hits"][0]["excerpt"] == text
    # Independently exercise the transport cap even if the local dialog's
    # stricter limit normally prevents forwarding this much quoted prose.
    hits = review_mcp._evidence(db.db_path, _TERM, chosen)
    _, quotes = _read(review_mcp._prompt(1, _TRACE, _TERM, True, hits, approved=True))
    assert "_version" not in str(quotes)
    assert quotes["truncated"] is True and 1 < len(quotes["hits"]) < 8
    assert all(hit["excerpt"] == text for hit in quotes["hits"])
    assert payload["hits"][0]["started_at"] == "2026-01-21T10:00:00Z"
    assert _read(server.handle(_get(keyword="旧版范围")))[1]["hits"] == []
    assert _read(server.handle(_get(keyword="旧版范围", meeting_ids=old)))[1]["hits"][0]["meeting_id"] == old


def test_snapshot_is_read_only_and_consistent_during_wal_write(db: Database, monkeypatch) -> None:
    mid = _meeting(db, 1, "积分过期旧方案")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    original = McpToolbox.list_meetings
    opened, tables = [], set()

    def inspect_connection(path, **kwargs):
        conn = tools.open_readonly(path, **kwargs)
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1

        def authorize(action, table, *args):
            if action == sqlite3.SQLITE_READ:
                tables.add(table)
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorize)
        opened.append(conn)
        return conn

    def concurrent_write(self, **kwargs):
        result = original(self, **kwargs)
        with db.connection() as writer:
            writer.execute("UPDATE meetings SET source_mode='replay' WHERE id=?", (mid,))
            writer.execute("UPDATE summaries SET content_md='积分过期 PRIVATE' WHERE meeting_id=?", (mid,))
        return result

    monkeypatch.setattr(review_mcp, "open_readonly", inspect_connection)
    monkeypatch.setattr(McpToolbox, "list_meetings", concurrent_write)
    _, data = _read(server.handle(_get()))
    assert data["hits"][0]["meeting_id"] == mid and "excerpt" not in str(data)
    assert len(opened) == 1 and tables == {"meetings", "summaries", "utterances"}
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")
    assert _read(server.handle(_get(meeting_ids=mid)))[1]["hits"] == []


def test_application_errors_never_echo_data_or_create_storage(db: Database, monkeypatch) -> None:
    missing = db.db_path.parent / "PRIVATE_FILE"
    reply = ReviewMcpServer(missing, enable_review=True).handle(_get())
    assert reply["error"]["code"] == -32603 and "PRIVATE" not in str(reply)
    assert not missing.exists()
    _meeting(db, 1, "积分过期")
    server = ReviewMcpServer(db.db_path, enable_review=True)

    def fail(*args, **kwargs):
        raise RuntimeError(r"PRIVATE C:\data\file.sql api_key=example")

    monkeypatch.setattr(McpToolbox, "get_summary", fail)
    assert server.handle(_get()) == reply
    assert server.handle(_rpc("tools/call", {"name": "get_summary"})) == reply
    for request in (_rpc("tools/call", {"name": "PRIVATE"}), _rpc("PRIVATE", {})):
        assert "PRIVATE" not in str(server.handle(request))


def test_only_exact_opt_in_flag_and_fixed_cli_errors(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(review_mcp, "_configure_stdio_utf8", lambda: None)
    monkeypatch.setenv("MC_DATA_DIR", str(tmp_path / "PRIVATE"))
    for args in (
        ["--enable-rev"], ["--enable-review=true"], ["--enable-action-items"],
        ["--enable-review", "--enable-review"], ["--db", "PRIVATE"], ["--enable-review"],
    ):
        assert review_mcp.main(args) == 2
        stdio = capsys.readouterr()
        assert not stdio.out and stdio.err and "PRIVATE" not in stdio.err
    assert not (tmp_path / "PRIVATE").exists()


@pytest.mark.parametrize("enabled", [False, True])
def test_stdio_subprocess_round_trip(sample: Database, enabled: bool) -> None:
    frames = [
        _rpc("initialize", {}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _rpc("tools/list", {}, 2), _rpc("prompts/list", {}, 3),
        {**_get(), "id": 4},
        {**_get(_TRACE, meeting_ids="mtg_000000000001,mtg_000000000002"), "id": 5},
        {**_get(keyword=""), "id": 6},
        _rpc("tools/call", {"name": "list_action_items"}, 7),
        _rpc("tools/call", {"name": "get_summary", "arguments": {"meeting_id": "mtg_000000000002"}}, 8),
    ]
    before = sample.db_path.read_bytes()
    proc = subprocess.run(
        [sys.executable, "-m", "app.review_mcp", *(["--enable-review"] if enabled else [])],
        cwd=_BACKEND,
        env={
            **os.environ, "MC_DATA_DIR": str(sample.db_path.parent), "PYTHONPATH": str(_BACKEND),
            "MC_ENABLE_REVIEW": "1", "MCP_ACTION_ITEMS_BUILD_ENABLED": "1",
        },
        input="".join(json.dumps(frame, ensure_ascii=False) + "\n" for frame in frames),
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert proc.returncode == 0 and not proc.stderr
    assert sample.db_path.read_bytes() == before
    assert "PRIVATE" not in proc.stdout
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == list(range(1, 9))
    init, tools_reply, listed, prep, trace, invalid, forbidden, allowed = replies
    assert ("prompts" in init["result"]["capabilities"]) is enabled
    assert tools_reply["result"]["tools"] == TOOL_DEFINITIONS
    assert forbidden["error"]["code"] == -32602
    assert "积分过期" in allowed["result"]["content"][0]["text"]
    if enabled:
        assert [prompt["name"] for prompt in listed["result"]["prompts"]] == [_PREP, _TRACE]
        assert len(_read(prep)[1]["hits"]) == len(_read(trace)[1]["hits"]) == 2
        assert "excerpt" not in str([prep, trace]) and "preview_id" in _read(trace)[1]
        assert invalid["error"]["code"] == -32602
    else:
        assert all(reply["error"]["code"] == -32601 for reply in (listed, prep, trace, invalid))


@pytest.mark.parametrize("name", [_PREP, _TRACE])
def test_j5_scoped_single_use_human_preview_only(db, monkeypatch, name):
    mid = _meeting(db, 1, "积分过期由1年改为2年。\n撤回以上决定。")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, index = _read(server.handle(_get(name, meeting_ids=mid)))
    assert "撤回以上决定" not in str(index) and "2年" not in str(index)
    assert index["hits"][0]["more_lines"] and index["hits"][0]["revision_line"] == 2
    req = _get(name, meeting_ids=mid, preview_id=index["preview_id"])
    monkeypatch.setattr(review_mcp, "_local_preview", lambda *_: False)
    assert server.handle(req)["error"]["code"] == -32602
    monkeypatch.setattr(review_mcp, "_local_preview", _forbid)
    assert server.handle(req)["error"]["code"] == -32602
    data = _approve(server, monkeypatch, mid, name)
    assert data["hits"][0]["revision"] == "撤回以上决定。"
    assert data["hits"][0]["excerpt"] == "积分过期由1年改为2年。"


@pytest.mark.parametrize("effect", ["delete", "changed", "stale", "scope", "different_prompt", "keyword"])
def test_preview_invalidated_without_returning_content(sample, monkeypatch, effect):
    server = ReviewMcpServer(sample.db_path, enable_review=True)
    mid = "mtg_000000000002"
    _, index = _read(server.handle(_get(meeting_ids=mid)))
    def consent(*_):
        assert effect in ("delete", "changed")
        with sample.connection() as conn:
            if effect == "delete":
                conn.execute("DELETE FROM summaries WHERE meeting_id=?", (mid,))
            else:
                conn.execute("UPDATE summaries SET content_md='积分过期新提案' WHERE meeting_id=?", (mid,))
        return True
    monkeypatch.setattr(review_mcp, "_local_preview", consent)
    if effect == "stale":
        now = review_mcp.time.monotonic()
        monkeypatch.setattr(review_mcp.time, "monotonic", lambda: now + 121)
    reply = server.handle(_get(
        name=_TRACE if effect == "different_prompt" else _PREP,
        keyword="积分" if effect == "keyword" else _TERM,
        meeting_ids="mtg_000000000001" if effect == "scope" else mid, preview_id=index["preview_id"],
    ))
    assert reply["error"]["code"] == -32602 and "积分" not in str(reply)


@pytest.mark.parametrize("secret", ["微信 abc123", "联系手机一三八〇〇一三八〇〇〇", "通行码 1234", "一三八零零一三八零零零"])
def test_h12_sensitive_revision_is_never_split_from_candidate(db, monkeypatch, secret):
    mid = _meeting(db, 1, f"积分过期 {secret}\n积分过期按月\n撤销前述提议 {secret}")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    monkeypatch.setattr(review_mcp, "_local_preview", _forbid)
    for name in (_TRACE, _PREP):
        result = _read(server.handle(_get(name, meeting_ids=mid)))[1]
        assert result["hits"][0]["line"] == 2 and result["hits"][0]["review_required"]
        assert "preview_id" not in result and secret not in str(result)


def test_m02_m05_latin_topic_and_partial_evidence(db, monkeypatch):
    mid = _meeting(db, 1, "OpenAPI金额上限为100元。\nＡＰＩ退款金额上限为200元。\n撤回该决定。")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    result = _approve(server, monkeypatch, mid, _TRACE, "API 上限")
    assert result["hits"][0]["line"] == 2 and "OpenAPI" not in str(result)
    assert result["hits"][0]["revision_line"] == 3
    other = _meeting(db, 2, "积分过期按月\n" + "x" * 4010 + "\n此决定作废")
    index = _read(server.handle(_get(meeting_ids=other)))[1]
    assert index["hits"][0]["source_clipped"] and "preview_id" not in index


@pytest.mark.parametrize("next_line", [
    "财务支付PIN改为123456。", "员工甲月薪改为三万元。", "办公地点改为杭州。",
    "上述决议暂不执行，恢复原方案。", "退款短信确认码 123456", "退款联系QQ号 12345678",
    "退款取件码 123456",
])
def test_sensitive_or_unrelated_revision_never_quoted(db, monkeypatch, next_line):
    mid = _meeting(db, 1, f"退款上限为200元。\n{next_line}")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    for name in (_PREP, _TRACE):
        _, index = _read(server.handle(_get(name, "退款", meeting_ids=mid)))
        assert next_line not in str(index)
        if "preview_id" in index:
            assert next_line not in str(_approve(server, monkeypatch, mid, name, "退款"))
        assert not review_mcp._safe_text(next_line) or index["hits"][0]["review_required"]


@pytest.mark.parametrize("line", ["不予采纳。", "退款上限最终以100元为准。"])
def test_explicit_correction_and_vote_are_kept_together(db, monkeypatch, line):
    mid = _meeting(db, 1, "退款上限为200元。\n" + line)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    data = _approve(server, monkeypatch, mid, _TRACE, "退款")
    assert data["hits"][0]["revision"] == line


@pytest.mark.parametrize("change", ["metadata", "tail", "during_read", "during_recheck"])
def test_preview_binds_entire_snapshot_and_expires_during_reads(db, monkeypatch, change):
    mid = _meeting(db, 1, "积分过期拟按月。\n本周继续讨论。")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    now = 0
    monkeypatch.setattr(review_mcp.time, "monotonic", lambda: now)
    ticket = _read(server.handle(_get(meeting_ids=mid)))[1]["preview_id"]
    original = review_mcp._evidence
    reads = 0

    def read(*args):
        nonlocal reads, now
        result = original(*args)
        reads += 1
        if (reads == 1 and change == "during_read") or (reads == 2 and change == "during_recheck"):
            now = 121
        return result

    def permit(*_):
        assert change != "during_read"
        with db.connection() as conn:
            if change == "metadata":
                conn.execute("UPDATE summaries SET updated_at='2026-01-02T20:00:00Z'")
            if change == "tail":
                conn.execute("UPDATE summaries SET content_md='积分过期拟按月。' || char(10) || '本月继续讨论。'")
        return True

    monkeypatch.setattr(review_mcp, "_evidence", read)
    monkeypatch.setattr(review_mcp, "_local_preview", permit)
    assert server.handle(_get(meeting_ids=mid, preview_id=ticket))["error"]["code"] == -32602


_LIMIT = "退款上限为100元。"


@pytest.mark.parametrize("name", [_PREP, _TRACE])
@pytest.mark.parametrize("revision", [
    "上述方案废除。", "- **上述方案已被否决**。", "废除上述方案。", "恢复上述方案。",
    "更正：退款上限改为200元。", "退款上限最终以200元为准。",
])
def test_b2_adjacent_revision_requires_fresh_consent(db, monkeypatch, name, revision):
    mid = _meeting(db, 1, _LIMIT + "\n" + revision)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    dialogs = []

    def approve(prompt, keyword, rows):
        dialogs.append(review_mcp._preview_text(prompt, keyword, rows))
        return True

    monkeypatch.setattr(review_mcp, "_local_preview", approve)
    for turn in range(2):
        _, first = _read(server.handle(_get(name, "退款", meeting_ids=mid)))
        assert _LIMIT not in str(first) and revision not in str(first)
        assert first["hits"] == [{
            "meeting_id": mid, "started_at": "2026-01-01T10:00:00Z", "line": 1,
            "more_lines": True, "source_clipped": False, "revision_line": 2,
        }]
        assert len(dialogs) == turn
        request = _get(name, "退款", meeting_ids=mid, preview_id=first["preview_id"])
        _, body = _read(server.handle(request))
        assert body["hits"] == [dict(first["hits"][0], excerpt=_LIMIT, revision=revision)]
        assert _LIMIT in dialogs[-1] and revision in dialogs[-1]
        assert server.handle(request)["error"]["code"] == -32602
        assert len(dialogs) == turn + 1


@pytest.mark.parametrize("name", [_PREP, _TRACE])
@pytest.mark.parametrize("tail", [
    "其他议题。\n上述方案废除。", "上述方案废除。\n恢复原方案。", "退款上限改为200元后又改为300元。",
    "退款上限改为200元，之后恢复100元。", "撤回那个。", "退款期限改为7天。", "建议废除上述方案。",
    "上述方案废除。验证码 123456", "上述方案废除。" + "长" * 240, "撤销以上决定。\n" + "长" * 4000,
])
def test_b2_unclear_revision_never_sends_the_original(db, monkeypatch, name, tail):
    monkeypatch.setattr(review_mcp, "_local_preview", _forbid)
    mid = _meeting(db, 1, _LIMIT + "\n" + tail)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, body = _read(server.handle(_get(name, "退款", meeting_ids=mid)))
    assert "preview_id" not in body
    assert body["hits"] == [{
        "meeting_id": mid, "started_at": "2026-01-01T10:00:00Z", "line": 1,
        "review_required": True, "more_lines": True, "source_clipped": len(tail) > 4000,
    }]


@pytest.mark.parametrize("name", [_PREP, _TRACE])
@pytest.mark.parametrize("content", [
    _LIMIT + "\n上述方案未生效。",
    _LIMIT + "\n上述方案不执行。",
    _LIMIT + "\n上述方案已被否定。",
    _LIMIT + "\n上述方案不成立。",
    "退款上限及提现上限为100元。\n上述方案废除。",
    _LIMIT + "\n该方案待确认。",
    _LIMIT + "\n上述方案废\n除。",
    "退款上限为100元和提现上限为50元。\n上述方案废除。",
    _LIMIT + "\n退款上限改为200元或300元。",
    _LIMIT + "\n原定内容暂未\n生\n效。",
    _LIMIT + "\n退款上限改为200元\n或300元。",
    _LIMIT + "\n退款上限改为200元至300元。",
    _LIMIT + "\n退款上限改为200元。\n该方案待确认。",
    "退款上限100元提现上限50元。\n上述方案废除。",
    "退款上限与提现上限为100元。\n上述方案废除。",
])
def test_b2_block_unclear_or_broken_revision(db, monkeypatch, name, content):
    monkeypatch.setattr(review_mcp, "_local_preview", _forbid)
    mid = _meeting(db, 1, content)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, body = _read(server.handle(_get(name, "退款", meeting_ids=mid)))
    assert "preview_id" not in body
    assert body["hits"] == [{
        "meeting_id": mid, "started_at": "2026-01-01T10:00:00Z", "line": 1,
        "review_required": True, "more_lines": True, "source_clipped": False,
    }]


def test_b2_quoted_pending_status_is_preserved():
    text = "退款上限100元待确认。"
    hit = review_mcp._clue("mtg_a", "2026-01-01T10:00:00Z", text, "退款")
    assert hit["excerpt"] == text and "revision" not in hit


@pytest.mark.parametrize("text,line", [
    ("退款上限为100元，改为200元，再改为300元。", 1),
    ("旧方案为100元。\n退款上限更正为200元。", 2),
    ("旧方案已废除。\n退款上限恢复原方案。", 2),
])
def test_b2_revision_on_matching_line_is_not_an_isolated_claim(db, text, line):
    mid = _meeting(db, 1, text)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, body = _read(server.handle(_get(_TRACE, "退款", meeting_ids=mid)))
    assert "preview_id" not in body and body["hits"][0]["review_required"]
    assert body["hits"][0]["line"] == line and not body["hits"][0]["more_lines"]


@pytest.mark.parametrize("change", ["before_dialog", "during_dialog", "expired"])
def test_b2_recheck_selection_and_ticket_boundary(db, monkeypatch, change):
    selected = _meeting(db, 1, _LIMIT + "\n上述方案废除。")
    other = _meeting(db, 2, "其他议题。")
    server = ReviewMcpServer(db.db_path, enable_review=True)
    now = 0
    monkeypatch.setattr(review_mcp.time, "monotonic", lambda: now)
    ids = selected + "," + other
    _, first = _read(server.handle(_get(_TRACE, "退款", meeting_ids=ids)))
    req = _get(_TRACE, "退款", meeting_ids=ids, preview_id=first["preview_id"])
    if change == "expired":
        now = 120
    if change == "before_dialog":
        with db.connection() as conn:
            conn.execute("UPDATE meetings SET ended_at='2026-01-01T10:31:00Z' WHERE id=?", (selected,))

    def consent(*_):
        assert change == "during_dialog"
        with db.connection() as conn:
            conn.execute("UPDATE summaries SET content_md='另一无关话题。' WHERE meeting_id=?", (other,))
        return True

    monkeypatch.setattr(review_mcp, "_local_preview", consent)
    for _ in range(2):
        reply = server.handle(req)
        assert reply["error"]["code"] == -32602 and "100元" not in str(reply)


def test_b2_preview_and_transport_limits_keep_pairs_atomic(db, monkeypatch):
    text = "退款" + '"' * (240 - len(_LIMIT)) + "上限为100元。"
    revision = "上述方案废除。"
    ids = [_meeting(db, i, text + "\n" + revision) for i in range(1, 9)]
    server = ReviewMcpServer(db.db_path, enable_review=True)
    _, initial = _read(server.handle(_get(_TRACE, "退款", meeting_ids=",".join(ids))))
    assert "preview_id" not in initial and "减少" in initial["notice"]
    hits = review_mcp._evidence(db.db_path, "退款", ids)
    assert len(review_mcp._preview_text(_TRACE, "退款", hits)) > 1400
    _, payload = _read(review_mcp._prompt(1, _TRACE, "退款", True, hits, approved=True))
    assert payload["truncated"] and 0 < len(payload["hits"]) < len(ids)
    assert all(row["excerpt"] == text and row["revision"] == revision for row in payload["hits"])
    monkeypatch.setattr(review_mcp, "MCP_MAX_CONTENT_CHARS", 10)
    assert server.handle(_get(_TRACE, "退款", meeting_ids=ids[0]))["error"]["code"] == -32603


@pytest.mark.parametrize("text", [
    "V1退款上限为100元。\nV2退款上限改为200元。",
    "退款上限为100元。运费为10元。\n上述方案废除。",
    "退款上限为100元。\n\n上述方案废除。",
    "订单退款上限为100元。\n会员订单退款上限改为200元。",
])
def test_b2_one_keyword_does_not_prove_a_unique_predecessor(text):
    hit = review_mcp._clue("mtg_a", "2026-01-01T10:00:00Z", text, "退款")
    assert hit["review_required"] and "excerpt" not in hit and "revision" not in hit


def test_b2_actual_clipping_and_literal_ellipsis(db, monkeypatch):
    literal = _meeting(db, 1, _LIMIT + "...")
    clipped = _meeting(db, 2, _LIMIT + "\n" + "空" * 4000)
    server = ReviewMcpServer(db.db_path, enable_review=True)
    complete = _approve(server, monkeypatch, literal, _TRACE, "退款")
    assert complete["hits"][0]["excerpt"] == _LIMIT + "..."
    assert not complete["hits"][0]["source_clipped"]
    _, partial = _read(server.handle(_get(_TRACE, "退款", meeting_ids=clipped)))
    assert partial["hits"][0]["source_clipped"] and "preview_id" not in partial


def test_b2_dialog_limit_is_inclusive(db, monkeypatch):
    ids = [_meeting(db, n, "原" * 180 + _LIMIT + "\n上述方案废除。") for n in range(1, 6)]
    rows = review_mcp._evidence(db.db_path, "退款", ids)
    size = len(review_mcp._preview_text(_TRACE, "退款", rows))
    server = ReviewMcpServer(db.db_path, enable_review=True)
    monkeypatch.setattr(review_mcp, "_local_preview", _forbid)
    for limit in (1400, 1401):
        extra, rest = divmod(limit - size, len(ids))
        with db.connection() as conn:
            for i, mid in enumerate(ids):
                text = "原" * (180 + extra + (i < rest)) + _LIMIT
                assert len(text) <= 240
                conn.execute("UPDATE summaries SET content_md=? WHERE meeting_id=?", (text + "\n上述方案废除。", mid))
        rows = review_mcp._evidence(db.db_path, "退款", ids)
        assert len(review_mcp._preview_text(_TRACE, "退款", rows)) == limit
        _, first = _read(server.handle(_get(_TRACE, "退款", meeting_ids=",".join(ids))))
        assert ("preview_id" in first) == (limit <= 1400)
