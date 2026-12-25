"""Wave 22 M22-BE-002 REST API, export security, logging redaction, and S10-A MCP isolation tests (S5, S8, S10-A)."""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import RuntimeConfig
from app.core.logging import RecentErrorBufferHandler, SecretRedactingFilter, redact_text
from app.main import create_app
from app.mcp.tools import McpToolbox, open_readonly
from app.storage.v1enh_repo import ActionItemWithMeetingRecord, ActionItemRecord
from app.domain.v1enh.export import render_action_items_csv, render_action_items_md

TOKEN = "tok_wave22_test_secret_1234567890abcdef"
HEADERS = {"X-MC-Token": TOKEN}


def _make_client(tmp_path: Path) -> tuple[TestClient, object]:
    cfg = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        data_dir=tmp_path,
        auth_token=TOKEN,
        log_file_enabled=False,
    )
    app = create_app(cfg)
    return TestClient(app), app


def _seed_meeting(app: object, meeting_id: str = "mtg_api_1", title: str = "周评审") -> None:
    mrepo = app.state.meeting_repo  # type: ignore[attr-defined]
    mrepo.create_meeting(meeting_id=meeting_id, title=title, source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id=f"u_{meeting_id}",
        meeting_id=meeting_id,
        speaker_id="spk_other",
        channel="loopback",
        text="本周完成文档归档",
        start_ms=1000,
        end_ms=3000,
    )


def test_s8_auth_401_before_405_allow_get_cors_and_no_input_echo(tmp_path: Path) -> None:
    client, app = _make_client(tmp_path)
    _seed_meeting(app)

    # 1. Unauthenticated non-GET on /action-items/export MUST return 401 (NOT 405!).
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        resp = client.request(method, "/api/v1/action-items/export")
        assert resp.status_code == 401, (method, resp.status_code, resp.text)

    # 2. Authenticated non-GET on /action-items/export MUST return 405 with Allow: GET.
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        resp = client.request(method, "/api/v1/action-items/export?format=csv", headers=HEADERS)
        assert resp.status_code == 405, (method, resp.status_code, resp.text)
        assert resp.headers.get("allow") == "GET"

    # 3. CORS preflight OPTIONS is NOT intercepted by 405 handler; GET exposes Content-Disposition.
    opt = client.options(
        "/api/v1/action-items/export",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-MC-Token",
        },
    )
    assert opt.status_code == 200
    get_cors = client.get(
        "/api/v1/action-items/export?format=csv",
        headers={**HEADERS, "Origin": "http://127.0.0.1:5173"},
    )
    assert get_cors.status_code == 200
    assert "content-disposition" in get_cors.headers.get("access-control-expose-headers", "").lower()

    # 4. Invalid format returns 400 VALIDATION_ERROR without echoing raw user input.
    poison = "EVIL_FMT_SECRET_123"
    bad_fmt = client.get(f"/api/v1/action-items/export?format={poison}", headers=HEADERS)
    assert bad_fmt.status_code == 400
    assert poison not in bad_fmt.text

    # 5. Pagination/extra query params on /export return 422 without echoing values.
    bad_q = client.get("/api/v1/action-items/export?limit=10&extra_key=EVIL_VAL", headers=HEADERS)
    assert bad_q.status_code == 422
    assert "EVIL_VAL" not in bad_q.text

    # 6. Non-existent meeting_id returns 200 empty list / empty header.
    empty_list = client.get("/api/v1/action-items?meeting_id=mtg_missing", headers=HEADERS)
    assert empty_list.status_code == 200
    assert empty_list.json() == {"items": [], "total": 0}
    empty_csv = client.get("/api/v1/action-items/export?meeting_id=mtg_missing&format=csv", headers=HEADERS)
    assert empty_csv.status_code == 200
    assert "Content-Disposition" in empty_csv.headers


def test_s5_crud_filters_and_csv_md_escaping_roundtrip(tmp_path: Path) -> None:
    client, app = _make_client(tmp_path)
    _seed_meeting(app, "mtg_c", "需求_100%\\测试")

    # Create manual item with formula-injection title & markdown metacharacters.
    req_id = str(uuid.uuid4())
    create_resp = client.post(
        "/api/v1/meetings/mtg_c/action-items",
        headers=HEADERS,
        json={
            "request_id": req_id,
            "expected_revision": 0,
            "title": "\ufeff\u200b =1+1 | [x](http://evil) <script>\n换行",
            "owner_name": "张三",
            "due_text": "\t@SUM(A1:A2)",
            "priority": "high",
            "source_utterance_id": "u_mtg_c",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["id"].startswith("act_") and len(created["id"]) == 36
    assert created["evidence_status"] == "verified"

    # Re-sending same request_id returns 409 already_processed.
    dup = client.post(
        "/api/v1/meetings/mtg_c/action-items",
        headers=HEADERS,
        json={
            "request_id": req_id,
            "expected_revision": 0,
            "title": "\ufeff\u200b =1+1 | [x](http://evil) <script>\n换行",
            "owner_name": "张三",
            "due_text": "\t@SUM(A1:A2)",
            "priority": "high",
            "source_utterance_id": "u_mtg_c",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["details"]["reason"] == "already_processed"

    # Literal LIKE escaping for %, _, \.
    search_resp = client.get("/api/v1/action-items?q=%25", headers=HEADERS)
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1

    # DELETE rejects extra query params (422) and duplicate expected_revision (422).
    bad_del = client.delete(
        f"/api/v1/action-items/{created['id']}?expected_revision=1&foo=bar",
        headers=HEADERS,
    )
    assert bad_del.status_code == 422

    # CSV export: UTF-8 BOM, CRLF, dual-condition formula prefix, NO quote text / NO internal ID.
    csv_resp = client.get("/api/v1/action-items/export?format=csv", headers=HEADERS)
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")
    parsed_rows = list(csv.reader(io.StringIO(csv_resp.content[3:].decode("utf-8"))))
    assert len(parsed_rows) == 2
    assert parsed_rows[1][2].startswith("'")  # BOM + \u200b + space + =1+1 prefixed!
    assert parsed_rows[1][4].startswith("'")  # leading Tab prefixed!
    full_csv = csv_resp.content.decode("utf-8-sig")
    assert "本周完成文档归档" not in full_csv
    assert created["id"] not in full_csv
    assert "u_mtg_c" not in full_csv

    # MD export: newlines flattened & special chars escaped.
    md_resp = client.get("/api/v1/action-items/export?format=md", headers=HEADERS)
    assert md_resp.status_code == 200
    md_text = md_resp.content.decode("utf-8")
    assert r"\|" in md_text and r"\[x\]" in md_text and r"\<script\>" in md_text
    assert "\n换行" not in md_text
    assert "本周完成文档归档" not in md_text

    # Delete meeting cascade removes action items, requests, and suppressions.
    del_mtg = client.delete("/api/v1/meetings/mtg_c", headers=HEADERS)
    assert del_mtg.status_code == 200
    with app.state.database.connection() as conn:  # type: ignore[attr-defined]
        assert conn.execute("SELECT COUNT(*) FROM action_items").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM action_item_requests").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM action_item_suppressions").fetchone()[0] == 0


def test_export_renderers_exclude_internal_metadata() -> None:
    rec = ActionItemWithMeetingRecord(
        item=ActionItemRecord(
            id="act_99999999999999999999999999999999",
            meeting_id="mtg_secret_id",
            title="普通任务",
            owner_speaker_id="spk_secret",
            owner_name="李四",
            due_text="下周一",
            priority="medium",
            status="open",
            source_utterance_id="utt_secret",
            source_start_ms=12345,
            evidence_quote="PRIVATE_QUOTE_MARKER",
            evidence_status="verified",
            origin="ai",
            edited_by_user=False,
            model="qwen-plus",
            provider="dashscope",
            is_mock=False,
            identity_key="k_secret_identity",
            created_at="2026-12-25T00:00:00Z",
            updated_at="2026-12-25T00:00:00Z",
            action_revision=1,
        ),
        meeting_title="周会",
        started_at="2026-12-25T01:00:00Z",
        source_mode="live",
    )
    csv_text = render_action_items_csv([rec]).decode("utf-8-sig")
    md_text = render_action_items_md([rec])
    for text in (csv_text, md_text):
        for forbidden in ("PRIVATE_QUOTE_MARKER", "act_9999", "spk_secret", "utt_secret", "k_secret_identity", "mtg_secret_id"):
            assert forbidden not in text
    assert "普通任务" in csv_text and "普通任务" in md_text


def test_s10a_secret_redacting_filter_strips_action_item_query_strings() -> None:
    flt = SecretRedactingFilter(secret_values_provider=lambda: [TOKEN])
    samples = [
        '127.0.0.1 - "GET /api/v1/action-items?q=%E7%A7%98%E5%AF%86&owner=Alice HTTP/1.1" 200 OK',
        '127.0.0.1 - "GET /api/v1/action-items/?q=LEAK1&q=LEAK2 HTTP/1.1" 401 Unauthorized',
        '127.0.0.1 - "DELETE /api/v1/action-items/export?format=csv&q=LEAK3 HTTP/1.1" 405 Method Not Allowed',
        '127.0.0.1 - "GET /api/v1/action-items/export/?q=LEAK4 HTTP/1.1" 422 Unprocessable Entity',
        '127.0.0.1 - "DELETE /api/v1/action-items/act_0123456789abcdef0123456789abcdef?expected_revision=1&extra=LEAK5 HTTP/1.1" 500 Internal Server Error',
    ]
    buf = RecentErrorBufferHandler()
    buf.addFilter(flt)
    for line in samples:
        rec = logging.LogRecord("uvicorn.access", logging.WARNING, __file__, 1, line, (), None)
        assert flt.filter(rec)
        buf.emit(rec)
        cleaned = rec.getMessage()
        for leak in ("%E7%A7%98%E5%AF%86", "Alice", "LEAK1", "LEAK2", "LEAK3", "LEAK4", "LEAK5", "expected_revision"):
            assert leak not in cleaned, cleaned
        assert "?" not in cleaned
    # Verify standalone redact_text matches filter behavior.
    assert "LEAK9" not in redact_text("GET /api/v1/action-items?q=LEAK9 HTTP/1.1")


def test_s10a_original_8_mcp_tools_never_read_v8_tables_or_columns(tmp_path: Path) -> None:
    _client, app = _make_client(tmp_path)
    _seed_meeting(app, "mtg_mcp", "MCP 隔离会")
    app.state.v1enh_repo.upsert_summary_cas(  # type: ignore[attr-defined]
        meeting_id="mtg_mcp",
        content_md="## 1. 结论\n测试纪要",
        template_id="weekly_sync",
        model="qwen-plus",
        provider="dashscope",
        is_mock=False,
        used_map_reduce=False,
        expected_revision=None,
    )
    app.state.v1enh_service.create_action_item(  # type: ignore[attr-defined]
        "mtg_mcp",
        request_id=str(uuid.uuid4()),
        expected_revision=0,
        title="SECRET_V8_ACTION_ITEM",
        owner_name="张三",
    )

    db_path = tmp_path / "meeting_copilot.db"
    # Verify SQLite authorizer across all 8 original MCP tools.
    forbidden_tables = {"action_items", "action_item_requests", "action_item_suppressions"}
    forbidden_cols = {"template_id", "revision", "action_revision"}
    read_violations: list[tuple[str | None, str | None]] = []

    toolbox = McpToolbox(db_path=db_path)
    orig_open = open_readonly

    def _audited_open(path: Path) -> sqlite3.Connection:
        conn = orig_open(path)

        def _auth(action: int, arg1: str | None, arg2: str | None, _db: str | None, _src: str | None) -> int:
            if action == sqlite3.SQLITE_READ:
                if arg1 in forbidden_tables or arg2 in forbidden_cols:
                    read_violations.append((arg1, arg2))
            return sqlite3.SQLITE_OK

        conn.set_authorizer(_auth)
        return conn

    import app.mcp.tools as mcp_tools_mod
    orig_ref = mcp_tools_mod.open_readonly
    mcp_tools_mod.open_readonly = _audited_open
    try:
        calls = [
            ("list_meetings", {}),
            ("get_meeting", {"meeting_id": "mtg_mcp"}),
            ("get_transcript", {"meeting_id": "mtg_mcp"}),
            ("get_summary", {"meeting_id": "mtg_mcp"}),
            ("search_meetings", {"q": "归档"}),
            ("search_kb", {"query": "测试"}),
            ("list_terms", {}),
            ("get_usage", {"range": "all"}),
        ]
        for name, args in calls:
            out = toolbox.dispatch(name, args)
            assert "SECRET_V8_ACTION_ITEM" not in str(out)
            assert "weekly_sync" not in str(out)
            assert "action_revision" not in str(out)
        assert read_violations == [], f"Original 8 MCP tools read v8 artifacts: {read_violations}"
    finally:
        mcp_tools_mod.open_readonly = orig_ref


def test_rework_export_dup_query_unicode_rev_csv_formula_and_logging_sinks(tmp_path: Path) -> None:
    """Covers review M-2 (dup query), L-1 (Unicode digit rev), L-2 (/meetings/*/action-items),
    and direct non-hollow CSV formula-injection defense for BOM/ZWSP/Tab/CR/LF/NBSP."""
    client, app = _make_client(tmp_path)
    _seed_meeting(app)

    # M-2: Duplicate query keys on GET /export return 422 with zero echo.
    dup = client.get("/api/v1/action-items/export?format=csv&format=md", headers=HEADERS)
    assert dup.status_code == 422
    assert "csv" not in dup.text and "md" not in dup.text

    # L-1: Unicode superscript digit on DELETE expected_revision returns 422 (NOT 500!).
    created = client.post(
        "/api/v1/meetings/mtg_api_1/action-items",
        headers=HEADERS,
        json={"request_id": str(uuid.uuid4()), "expected_revision": 0, "title": "测试删"},
    )
    assert created.status_code == 201
    item_id = created.json()["id"]
    bad_rev = client.delete(f"/api/v1/action-items/{item_id}?expected_revision=%C2%B2", headers=HEADERS)
    assert bad_rev.status_code == 422

    # L-2: Query-string redaction covers /meetings/{id}/action-items* and all sinks incl. file & stderr.
    from app.core.logging import DailyRotatingFileHandler
    sample_line = (
        'GET /api/v1/meetings/mtg_1/action-items?owner=SECRET_O&q=SECRET_Q HTTP/1.1 404 '
        'GET /api/v1/action-items/export?q=SECRET_E HTTP/1.1 405'
    )
    redacted = redact_text(sample_line)
    assert "SECRET_O" not in redacted and "SECRET_Q" not in redacted and "SECRET_E" not in redacted
    assert "/api/v1/meetings/mtg_1/action-items" in redacted
    assert "/api/v1/action-items/export" in redacted

    log_dir = tmp_path / "logs"
    fh = DailyRotatingFileHandler(log_dir)
    fh.addFilter(SecretRedactingFilter())
    buf = io.StringIO()
    sh = logging.StreamHandler(buf)
    sh.addFilter(SecretRedactingFilter())
    lg = logging.getLogger("test_w22_rework_sinks")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    lg.handlers = [fh, sh]
    lg.info(sample_line)
    fh.flush()
    fh.close()
    assert "SECRET_O" not in buf.getvalue() and "SECRET_E" not in buf.getvalue()
    log_files = list(log_dir.glob("*.log"))
    assert len(log_files) == 1
    file_text = log_files[0].read_text(encoding="utf-8")
    assert "SECRET_O" not in file_text and "SECRET_E" not in file_text

    # Direct non-hollow CSV formula defense tests (bypassing strip_unicode_whitespace).
    for payload in ("\ufeff\u200b=1+1", "\t@SUM(A1)", "\r+1", "\n-1", "\u00a0-1"):
        rec = ActionItemWithMeetingRecord(
            item=ActionItemRecord(
                id="act_" + "1" * 32,
                meeting_id="mtg_api_1",
                action_revision=1,
                title=payload,
                owner_speaker_id=None,
                owner_name="张三",
                due_text="",
                priority="medium",
                status="open",
                source_utterance_id=None,
                source_start_ms=None,
                evidence_quote="",
                evidence_status="unverified",
                origin="manual",
                edited_by_user=True,
                model="",
                provider="manual",
                is_mock=False,
                identity_key=None,
                created_at="2026-12-25T00:00:00Z",
                updated_at="2026-12-25T00:00:00Z",
            ),
            meeting_title="周评审",
            started_at="2026-12-25T00:00:00Z",
            source_mode="live",
        )
        raw_csv = render_action_items_csv([rec])
        assert raw_csv.startswith(b"\xef\xbb\xbf")
        rows = list(csv.reader(io.StringIO(raw_csv[3:].decode("utf-8"))))
        assert rows[1][2] == f"'{payload}", repr(rows[1][2])
