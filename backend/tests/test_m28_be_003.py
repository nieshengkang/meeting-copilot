"""Integration & contract tests for Wave 28 Batch II routes, scope & graph (M28-BE-003).

Covers W28-06-01 ~ W28-06-08:
- Dual-gate isolation: default build has zero agent routes, zero CORS expansion, zero eager imports
- Mutual exclusivity with J4 candidate/official modes
- Auth-first 401, uniform 404 (no 307/405/body read), Cache-Control: no-store, CORS headers
- All 34 wire-examples.json samples + duplicate keys, compressed body, BOM, NaN, 64KiB+1, GET/DELETE body
- All 8 source-vectors.json canonical SHA-256 digests + UTF-16 unit counts
- Scope tampering/shift/delete/limits (6000/6001, 240000/240001 UTF-16, future, replay, explicit is_mock)
- Blocking reader timeout keeps event loop responsive (504 AGENT_TIMEOUT)
- Access-log redaction of task IDs, invalid paths, and queries
- Full HTTP lifecycle with real LangGraph (when installed) + fail-closed 503 when absent
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agent.scope import (
    MAX_UTF16_UNITS,
    ReadOnlyScopeAdapter,
    compute_canonical_digest,
    _build_verified_snapshot,
    _utf16_units,
)
from app.agent.state import AgentError, AgentErrorCode, CandidateRef, CandidateSpec, PrepareScopeRef
from app.api.agent_schemas import (
    parse_cancel_payload,
    parse_candidates_payload,
    parse_create_payload,
    parse_resume_payload,
)
from app.api.routes_agent import AgentAccessLogFilter
from app.core.config import ConfigError, RuntimeConfig
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
WIRE_EXAMPLES_PATH = REPO_ROOT / "planning" / "ccr" / "CCR-035" / "wire-examples.json"
SOURCE_VECTORS_PATH = REPO_ROOT / "planning" / "ccr" / "CCR-035" / "source-vectors.json"

HAS_LANGGRAPH = importlib.util.find_spec("langgraph") is not None

TOKEN = "t" * 40
SESS_A = "1" * 32
SESS_B = "2" * 32
REQ_1 = "a" * 32
SNAP_BASE = "9793151f014aa2cf98db14eddd183b1d5559ce525a05c60d11edeccbd5a752c7"


@dataclass(frozen=True)
class FakeMeeting:
    id: str
    title: str
    status: str
    source_mode: str
    started_at: str
    ended_at: str | None
    utterance_count: int
    is_mock: bool | None = None


@dataclass(frozen=True)
class FakeUtterance:
    utterance_id: str
    meeting_id: str
    speaker_id: str
    speaker_name: str
    channel: str
    start_ms: int
    end_ms: int
    text: str
    is_mock: bool | None = None


def _make_config(tmp_path: Path, name: str = "data") -> RuntimeConfig:
    data_dir = tmp_path / name
    data_dir.mkdir(parents=True, exist_ok=True)
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=data_dir,
        runtime_profile="development",
        log_file_enabled=False,
    )


def _baseline_meeting_and_utts() -> tuple[FakeMeeting, list[FakeUtterance]]:
    return (
        FakeMeeting(
            id="mtg_fixture28",
            title="订单评审📦",
            status="ended",
            source_mode="live",
            started_at="2026-12-20T08:00:00+08:00",
            ended_at="2026-12-20T08:30:00+08:00",
            utterance_count=2,
        ),
        [
            FakeUtterance(
                utterance_id="u_a",
                meeting_id="mtg_fixture28",
                speaker_id="s_a",
                speaker_name="林晓",
                channel="loopback",
                start_ms=1000,
                end_ms=1400,
                text="普通订单，\r\n还是 30 分钟？",
            ),
            FakeUtterance(
                utterance_id="u_b",
                meeting_id="mtg_fixture28",
                speaker_id="s_b",
                speaker_name="林晓",
                channel="mic",
                start_ms=1000,
                end_ms=1800,
                text="这次秒杀呢？📦",
            ),
        ],
    )


def _seed_baseline_db(app: Any) -> None:
    """Seed the real SQLite database inside app with the exact baseline fixture."""
    with app.state.database.write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO meetings (
                id, title, kb_ids_json, status, source_mode,
                started_at, ended_at, duration_s, created_at
            )
            VALUES (?, ?, '[]', 'ended', 'live', ?, ?, 1800, ?)
            """,
            (
                "mtg_fixture28",
                "订单评审📦",
                "2026-12-20T08:00:00+08:00",
                "2026-12-20T08:30:00+08:00",
                "2026-12-20T08:00:00+08:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO speakers (
                id, name, role, color, meeting_id,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "s_a",
                "林晓",
                "remote",
                "#0EA5E9",
                "mtg_fixture28",
                "2026-12-20T08:00:00+08:00",
                "2026-12-20T08:00:00+08:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO speakers (
                id, name, role, color, meeting_id,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "s_b",
                "林晓",
                "self",
                "#10B981",
                "mtg_fixture28",
                "2026-12-20T08:00:00+08:00",
                "2026-12-20T08:00:00+08:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO utterances (
                id, meeting_id, speaker_id, channel, text,
                start_ms, end_ms, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "u_a",
                "mtg_fixture28",
                "s_a",
                "loopback",
                "普通订单，\r\n还是 30 分钟？",
                1000,
                1400,
                "2026-12-20T08:00:01+08:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO utterances (
                id, meeting_id, speaker_id, channel, text,
                start_ms, end_ms, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "u_b",
                "mtg_fixture28",
                "s_b",
                "mic",
                "这次秒杀呢？📦",
                1000,
                1800,
                "2026-12-20T08:00:02+08:00",
            ),
        )


def _assert_error_envelope(body: dict[str, Any], expected_code: str | None = None) -> None:
    assert set(body.keys()) == {"error"}
    err = body["error"]
    assert set(err.keys()) == {"code", "message", "details"}
    assert err["details"] == {}
    assert isinstance(err["message"], str) and 1 <= len(err["message"]) <= 120
    if expected_code is not None:
        assert err["code"] == expected_code


def test_w28_06_01_default_build_has_no_agent_routes_and_no_cors_expansion(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, "default")
    # Ensure modules are not eagerly pulled in by default create_app.
    before_agent = "app.api.routes_agent" in sys.modules
    app = create_app(cfg)
    if not before_agent:
        assert "app.api.routes_agent" not in sys.modules
    assert app.state.w28_agent_runner is None

    with TestClient(app) as client:
        r = client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
        assert r.status_code == 404
        # Default FastAPI 404 shape (not our agent envelope).
        assert r.json().get("detail") == "Not Found" or r.json().get("error", {}).get("code") != "AGENT_UNAVAILABLE"

        preflight = client.options(
            "/api/v1/agent/tasks",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-MC-Agent-Session,X-MC-Agent-Generation",
            },
        )
        allow_hdrs = preflight.headers.get("access-control-allow-headers", "").lower()
        assert "x-mc-agent-session" not in allow_hdrs
        assert "x-mc-agent-generation" not in allow_hdrs


def test_w28_06_01_mutual_exclusivity_with_j4_mode(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, "j4-candidate")
    with pytest.raises(ConfigError):
        create_app(cfg, candidate=True, capability="a" * 64, w28_agent_enabled=True)


def test_w28_06_02_auth_first_uniform_404_no_store_and_cors(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, "cand")
    app = create_app(cfg, w28_agent_enabled=True)

    with TestClient(app, follow_redirects=False) as client:
        # 1. Auth runs BEFORE JSON parsing: bad token + garbage body -> 401 UNAUTHORIZED + no-store
        r_unauth = client.post(
            "/api/v1/agent/tasks",
            headers={"X-MC-Token": "wrong", "Content-Type": "application/json"},
            content=b"{not-valid-json",
        )
        assert r_unauth.status_code == 401
        assert r_unauth.headers.get("cache-control") == "no-store"
        _assert_error_envelope(r_unauth.json(), "UNAUTHORIZED")

        # 2. Trailing slash / wrong method / query string / unmatched path -> uniform 404 (no 307/405)
        for method, path in (
            ("GET", "/api/v1/agent/capabilities/"),
            ("POST", "/api/v1/agent/capabilities"),
            ("GET", "/api/v1/agent/capabilities?foo=1"),
            ("GET", "/api/v1/agent/tasks"),
            ("POST", "/api/v1/agent/tasks/"),
            ("GET", "/api/v1/agent/unknown/path"),
            ("PUT", f"/api/v1/agent/tasks/{'a' * 32}"),
            ("GET", f"/api/v1/agent/tasks/{'a' * 32}?x=1"),
        ):
            r = client.request(method, path, headers={"X-MC-Token": TOKEN})
            assert r.status_code == 404, f"Expected 404 for {method} {path}, got {r.status_code}"
            assert r.headers.get("cache-control") == "no-store"
            _assert_error_envelope(r.json(), "NOT_FOUND")

        # 3. CORS preflight allows the two Wave 28 headers for localhost origin.
        pre = client.options(
            "/api/v1/agent/tasks",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-MC-Token,X-MC-Agent-Session,X-MC-Agent-Generation",
            },
        )
        assert pre.status_code == 200
        allow_hdrs = pre.headers.get("access-control-allow-headers", "").lower()
        assert "x-mc-agent-session" in allow_hdrs
        assert "x-mc-agent-generation" in allow_hdrs


def test_w28_06_03_wire_examples_and_strict_body_limits(tmp_path: Path) -> None:
    examples = json.loads(WIRE_EXAMPLES_PATH.read_text(encoding="utf-8"))
    assert len(examples) == 34

    req_parsers = {
        "Create": parse_create_payload,
        "Candidates": parse_candidates_payload,
        "Resume": parse_resume_payload,
        "Cancel": parse_cancel_payload,
    }
    checked_req = 0
    for sample in examples:
        schema = sample["schema"]
        if schema in req_parsers:
            checked_req += 1
            if sample["valid"]:
                req_parsers[schema](sample["value"])
            else:
                with pytest.raises(AgentError) as exc_info:
                    req_parsers[schema](sample["value"])
                assert exc_info.value.status_code == 422
    assert checked_req >= 15

    # HTTP-level negative body checks: dup keys, compressed, BOM, NaN, 64KiB+1, GET/DELETE body.
    cfg = _make_config(tmp_path, "strict")
    app = create_app(cfg, w28_agent_enabled=True)
    base_hdrs = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}

    with TestClient(app) as client:
        # Duplicate JSON key
        r_dup = client.post(
            "/api/v1/agent/tasks",
            headers={**base_hdrs, "Content-Type": "application/json"},
            content=b'{"generation":1,"generation":2}',
        )
        assert r_dup.status_code == 422
        _assert_error_envelope(r_dup.json(), "VALIDATION_ERROR")

        # Content-Encoding rejected
        r_gz = client.post(
            "/api/v1/agent/tasks",
            headers={**base_hdrs, "Content-Type": "application/json", "Content-Encoding": "gzip"},
            content=b"{}",
        )
        assert r_gz.status_code == 422
        _assert_error_envelope(r_gz.json(), "VALIDATION_ERROR")

        # UTF-8 BOM rejected
        r_bom = client.post(
            "/api/v1/agent/tasks",
            headers={**base_hdrs, "Content-Type": "application/json; charset=utf-8"},
            content=b"\xef\xbb\xbf{}",
        )
        assert r_bom.status_code == 422

        # 65_537 bytes -> 413 AGENT_TOO_LARGE
        r_big = client.post(
            "/api/v1/agent/tasks",
            headers={**base_hdrs, "Content-Type": "application/json"},
            content=b"{" + b" " * 65_535 + b"}",
        )
        assert r_big.status_code == 413
        _assert_error_envelope(r_big.json(), "AGENT_TOO_LARGE")

        # Non-empty GET/DELETE body rejected
        r_get_body = client.request(
            "GET",
            f"/api/v1/agent/tasks/{'a' * 32}",
            headers={**base_hdrs, "X-MC-Agent-Generation": "1"},
            content=b"x",
        )
        assert r_get_body.status_code == 422
        _assert_error_envelope(r_get_body.json(), "VALIDATION_ERROR")

        r_del_body = client.request(
            "DELETE",
            f"/api/v1/agent/tasks/{'a' * 32}",
            headers={**base_hdrs, "X-MC-Agent-Generation": "1"},
            content=b"x",
        )
        assert r_del_body.status_code == 422
        _assert_error_envelope(r_del_body.json(), "VALIDATION_ERROR")

        # Secret/sentinel text never echoed in error payload.
        secret_sentinel = "SUPER_SECRET_SENTINEL_999"
        r_leak = client.post(
            "/api/v1/agent/tasks",
            headers={**base_hdrs, "Content-Type": "application/json"},
            content=json.dumps({"extra": secret_sentinel}).encode("utf-8"),
        )
        assert r_leak.status_code == 422
        assert secret_sentinel not in r_leak.text


def test_w28_06_05_all_8_source_vectors_match_exactly() -> None:
    vectors = json.loads(SOURCE_VECTORS_PATH.read_text(encoding="utf-8"))
    assert len(vectors) == 8
    for vec in vectors:
        digest = compute_canonical_digest(vec["data"])
        assert digest == vec["sha256"], f"Digest mismatch on vector {vec['name']}"
        units = sum(_utf16_units(row[7]) for row in vec["data"][2])
        assert units == vec["units"], f"UTF-16 unit mismatch on vector {vec['name']}"


def test_w28_06_06_scope_mutations_limits_and_mock_rejection() -> None:
    now = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)
    meta, utts = _baseline_meeting_and_utts()

    # Exact baseline succeeds.
    snap = _build_verified_snapshot(meta, utts, meta, "mtg_fixture28", now)
    assert snap.digest == SNAP_BASE
    assert snap.utf16_units == 24

    # Metadata changed between 1st and 2nd page read -> AGENT_STALE.
    meta_changed = FakeMeeting(**{**meta.__dict__, "title": "被改动"})
    with pytest.raises(AgentError) as exc_shift:
        _build_verified_snapshot(meta, utts, meta_changed, "mtg_fixture28", now)
    assert exc_shift.value.code is AgentErrorCode.AGENT_STALE

    # Explicit is_mock=True rejected.
    mock_utt = FakeUtterance(**{**utts[0].__dict__, "is_mock": True})
    with pytest.raises(AgentError) as exc_mock:
        _build_verified_snapshot(meta, [mock_utt, utts[1]], meta, "mtg_fixture28", now)
    assert exc_mock.value.code is AgentErrorCode.AGENT_STALE

    # Replay mode rejected.
    replay_meta = FakeMeeting(**{**meta.__dict__, "source_mode": "replay"})
    with pytest.raises(AgentError) as exc_replay:
        _build_verified_snapshot(replay_meta, utts, replay_meta, "mtg_fixture28", now)
    assert exc_replay.value.code is AgentErrorCode.AGENT_STALE

    # Future ended_at rejected.
    future_meta = FakeMeeting(**{**meta.__dict__, "ended_at": (now + timedelta(minutes=5)).isoformat()})
    with pytest.raises(AgentError) as exc_future:
        _build_verified_snapshot(future_meta, utts, future_meta, "mtg_fixture28", now)
    assert exc_future.value.code is AgentErrorCode.AGENT_STALE

    # 6000 allowed, 6001 rejected.
    m6000 = FakeMeeting(**{**meta.__dict__, "utterance_count": 6000})
    u6000 = [
        FakeUtterance(f"u_{i}", "mtg_fixture28", "s_a", "A", "mic", i, i + 1, "x")
        for i in range(6000)
    ]
    assert _build_verified_snapshot(m6000, u6000, m6000, "mtg_fixture28", now).utf16_units == 6000
    m6001 = FakeMeeting(**{**meta.__dict__, "utterance_count": 6001})
    u6001 = u6000 + [FakeUtterance("u_6000", "mtg_fixture28", "s_a", "A", "mic", 6000, 6001, "x")]
    with pytest.raises(AgentError) as exc_6001:
        _build_verified_snapshot(m6001, u6001, m6001, "mtg_fixture28", now)
    assert exc_6001.value.code is AgentErrorCode.AGENT_STALE

    # 240_000 UTF-16 allowed, 240_001 -> 413 AGENT_TOO_LARGE.
    m_one = FakeMeeting(**{**meta.__dict__, "utterance_count": 1})
    u_ok = [FakeUtterance("u_1", "mtg_fixture28", "s_a", "A", "mic", 0, 1, "a" * MAX_UTF16_UNITS)]
    assert _build_verified_snapshot(m_one, u_ok, m_one, "mtg_fixture28", now).utf16_units == MAX_UTF16_UNITS
    u_over = [FakeUtterance("u_1", "mtg_fixture28", "s_a", "A", "mic", 0, 1, "a" * (MAX_UTF16_UNITS + 1))]
    with pytest.raises(AgentError) as exc_utf16:
        _build_verified_snapshot(m_one, u_over, m_one, "mtg_fixture28", now)
    assert exc_utf16.value.status_code == 413
    assert exc_utf16.value.code is AgentErrorCode.AGENT_TOO_LARGE


def test_w28_06_07_blocking_reader_timeout_keeps_loop_responsive() -> None:
    release = threading.Event()

    def _slow_list_meetings(*, limit: int, offset: int) -> tuple[list[FakeMeeting], int]:
        release.wait(timeout=2.0)
        return [], 0

    adapter = ReadOnlyScopeAdapter(
        list_meetings=_slow_list_meetings,
        list_meeting_utterances=lambda mid: [],
    )

    async def _run() -> None:
        ticks = 0

        async def _heartbeat() -> None:
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.01)
                ticks += 1

        hb = asyncio.create_task(_heartbeat())
        deadline_ms = time.monotonic() * 1000.0 + 80.0
        with pytest.raises(AgentError) as exc_info:
            await adapter.verify_scope(
                PrepareScopeRef(meeting_id="mtg_fixture28", offset=0),
                SNAP_BASE,
                deadline_ms,
            )
        assert exc_info.value.status_code == 504
        assert exc_info.value.code is AgentErrorCode.AGENT_TIMEOUT
        await hb
        assert ticks >= 2
        release.set()

    asyncio.run(_run())


def test_w28_06_08_access_log_filter_redacts_task_ids_and_queries() -> None:
    flt = AgentAccessLogFilter()
    tid = "f" * 32
    rec = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", "GET", f"/api/v1/agent/tasks/{tid}?secret=abc", "1.1", 200),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    rendered = rec.getMessage()
    assert tid not in rendered
    assert "secret=abc" not in rendered
    assert "/api/v1/agent/tasks/{task_id}" in rendered

    rec_bad = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", "GET", "/api/v1/agent/evil/raw_meeting_secret?q=1", "1.1", 404),
        exc_info=None,
    )
    assert flt.filter(rec_bad) is True
    assert "raw_meeting_secret" not in rec_bad.getMessage()
    assert "/api/v1/agent/{redacted}" in rec_bad.getMessage()


def test_w28_06_04_full_http_lifecycle_real_graph_or_fail_closed_503(tmp_path: Path) -> None:
    cfg = _make_config(tmp_path, "lifecycle")
    app = create_app(cfg, w28_agent_enabled=True)
    _seed_baseline_db(app)

    hdrs = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}
    with TestClient(app) as client:
        caps = client.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
        if not HAS_LANGGRAPH:
            assert caps.status_code == 503
            _assert_error_envelope(caps.json(), "AGENT_UNAVAILABLE")
            return

        assert caps.status_code == 200
        assert caps.headers.get("cache-control") == "no-store"
        assert caps.json() == {"version": "w28.1", "prepare": True, "watch": True, "max_topics": 6}

        # 1. Create task (201)
        r_create = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": REQ_1,
                "kind": "prepare",
                "generation": 1,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r_create.status_code == 201
        created = r_create.json()
        task_id = created["task_id"]
        assert created["state"] == "RUNNING"
        assert created["snapshot"] == SNAP_BASE

        # 2. Submit candidates -> WAITING_INPUT (no pause_id or raw text in response)
        r_sub = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=hdrs,
            json={
                "generation": 1,
                "snapshot": SNAP_BASE,
                "items": [
                    {
                        "slot": 1,
                        "category": "pending",
                        "refs": [
                            {"row": 0, "utterance_id": "u_a"},
                            {"row": 1, "utterance_id": "u_b"},
                        ],
                    }
                ],
            },
        )
        assert r_sub.status_code == 200
        assert r_sub.json() == {"task_id": task_id, "generation": 1, "state": "WAITING_INPUT"}

        # 3. Cross-session GET -> 404; own GET -> WAITING_INPUT with pause_id
        r_other = client.get(
            f"/api/v1/agent/tasks/{task_id}",
            headers={"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_B, "X-MC-Agent-Generation": "1"},
        )
        assert r_other.status_code == 404

        r_st = client.get(
            f"/api/v1/agent/tasks/{task_id}",
            headers={**hdrs, "X-MC-Agent-Generation": "1"},
        )
        assert r_st.status_code == 200
        st = r_st.json()
        assert st["state"] == "WAITING_INPUT"
        assert st["slots"] == [1]
        assert 1 <= st["remaining_ms"] <= 120_000
        pause_id = st["pause_id"]

        # 4. Resume -> DONE with selected_slots
        r_res = client.post(
            f"/api/v1/agent/tasks/{task_id}/resume",
            headers=hdrs,
            json={
                "generation": 1,
                "snapshot": SNAP_BASE,
                "pause_id": pause_id,
                "selected_slots": [1],
            },
        )
        assert r_res.status_code == 200
        assert r_res.json() == {
            "task_id": task_id,
            "generation": 1,
            "state": "DONE",
            "selected_slots": [1],
        }

        # 5. Terminal GET hides pause_id and selected_slots
        r_term = client.get(
            f"/api/v1/agent/tasks/{task_id}",
            headers={**hdrs, "X-MC-Agent-Generation": "1"},
        )
        assert r_term.status_code == 200
        assert r_term.json() == {"task_id": task_id, "generation": 1, "state": "DONE"}

        # 6. Idempotent DELETE
        r_del = client.delete(
            f"/api/v1/agent/tasks/{task_id}",
            headers={**hdrs, "X-MC-Agent-Generation": "1"},
        )
        assert r_del.status_code == 200
        assert r_del.json() == {"released": True}
        assert app.state.w28_agent_runner.active_count == 0


def test_w28_06_01_all_7_ops_auth_method_slash_and_zero_source_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _make_config(tmp_path, "all7ops")
    app = create_app(cfg, w28_agent_enabled=True)
    read_calls = {"meetings": 0, "utts": 0}
    orig_lm = app.state.v1enh_service.list_meetings
    orig_lu = app.state.realtime_service.list_meeting_utterances

    def _spy_lm(*args: Any, **kwargs: Any) -> Any:
        read_calls["meetings"] += 1
        return orig_lm(*args, **kwargs)

    def _spy_lu(*args: Any, **kwargs: Any) -> Any:
        read_calls["utts"] += 1
        return orig_lu(*args, **kwargs)

    monkeypatch.setattr(app.state.v1enh_service, "list_meetings", _spy_lm)
    monkeypatch.setattr(app.state.realtime_service, "list_meeting_utterances", _spy_lu)

    tid = "a" * 32
    ops: list[tuple[str, str, str]] = [
        ("GET", "/api/v1/agent/capabilities", "POST"),
        ("POST", "/api/v1/agent/tasks", "GET"),
        ("POST", f"/api/v1/agent/tasks/{tid}/candidates", "GET"),
        ("GET", f"/api/v1/agent/tasks/{tid}", "PUT"),
        ("POST", f"/api/v1/agent/tasks/{tid}/resume", "GET"),
        ("POST", f"/api/v1/agent/tasks/{tid}/cancel", "GET"),
        ("DELETE", f"/api/v1/agent/tasks/{tid}", "PATCH"),
    ]
    with TestClient(app, follow_redirects=False) as client:
        for method, path, wrong_method in ops:
            # Missing token -> 401
            r_miss = client.request(method, path)
            assert r_miss.status_code == 401, f"{method} {path} missing token"
            assert r_miss.headers.get("cache-control") == "no-store"
            _assert_error_envelope(r_miss.json(), "UNAUTHORIZED")

            # Wrong token + malformed JSON -> 401 (auth runs BEFORE body parsing)
            r_bad = client.request(
                method,
                path,
                headers={"X-MC-Token": "bad", "Content-Type": "application/json"},
                content=b"{malformed",
            )
            assert r_bad.status_code == 401, f"{method} {path} bad token"
            assert r_bad.headers.get("cache-control") == "no-store"
            _assert_error_envelope(r_bad.json(), "UNAUTHORIZED")

            # Wrong method (authenticated) -> 404 (never 405)
            r_wm = client.request(wrong_method, path, headers={"X-MC-Token": TOKEN})
            assert r_wm.status_code == 404, f"{wrong_method} {path} wrong method"
            assert r_wm.headers.get("cache-control") == "no-store"
            _assert_error_envelope(r_wm.json(), "NOT_FOUND")

            # Trailing slash (authenticated) -> 404 (never 307)
            r_slash = client.request(method, path + "/", headers={"X-MC-Token": TOKEN})
            assert r_slash.status_code == 404, f"{method} {path}/ trailing slash"
            assert r_slash.headers.get("cache-control") == "no-store"
            _assert_error_envelope(r_slash.json(), "NOT_FOUND")

    assert read_calls == {"meetings": 0, "utts": 0}


def _validate_wire_sample(schema: str, value: Any) -> bool:
    import re

    hex32 = re.compile(r"^[a-f0-9]{32}$")
    hex64 = re.compile(r"^[a-f0-9]{64}$")
    codes = {
        "UNAUTHORIZED", "NOT_FOUND", "VALIDATION_ERROR", "AGENT_CONFLICT",
        "AGENT_STALE", "AGENT_EXPIRED", "AGENT_TOO_LARGE", "AGENT_CAPACITY",
        "AGENT_UNAVAILABLE", "AGENT_TIMEOUT", "INTERNAL_ERROR",
    }
    terms = {"DONE", "CANCELLED", "FAILED", "EXPIRED", "STALE"}

    def _is_int(v: Any, lo: int, hi: int) -> bool:
        return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi

    def _is_slots(v: Any, lo: int, hi: int) -> bool:
        return (
            isinstance(v, list)
            and lo <= len(v) <= hi
            and all(_is_int(s, 1, 6) for s in v)
            and len(v) == len(set(v))
        )

    if schema in {"Create", "Candidates", "Resume", "Cancel"}:
        parser = {
            "Create": parse_create_payload,
            "Candidates": parse_candidates_payload,
            "Resume": parse_resume_payload,
            "Cancel": parse_cancel_payload,
        }[schema]
        try:
            parser(value)
            return True
        except AgentError:
            return False

    if not isinstance(value, dict):
        return False
    if schema == "Capabilities":
        return (
            set(value.keys()) == {"version", "prepare", "watch", "max_topics"}
            and value["version"] == "w28.1"
            and value["prepare"] is True
            and value["watch"] is True
            and value["max_topics"] == 6
            and not isinstance(value["max_topics"], bool)
        )
    if schema == "Created":
        return (
            set(value.keys()) == {"task_id", "generation", "state", "snapshot"}
            and isinstance(value["task_id"], str) and bool(hex32.fullmatch(value["task_id"]))
            and _is_int(value["generation"], 1, 2_147_483_647)
            and value["state"] == "RUNNING"
            and isinstance(value["snapshot"], str) and bool(hex64.fullmatch(value["snapshot"]))
        )
    if schema == "Submitted":
        return (
            set(value.keys()) == {"task_id", "generation", "state"}
            and isinstance(value["task_id"], str) and bool(hex32.fullmatch(value["task_id"]))
            and _is_int(value["generation"], 1, 2_147_483_647)
            and value["state"] in {"WAITING_INPUT", "DONE"}
        )
    if schema == "Status":
        if not (isinstance(value.get("task_id"), str) and bool(hex32.fullmatch(value["task_id"]))):
            return False
        if not _is_int(value.get("generation"), 1, 2_147_483_647):
            return False
        if value.get("state") == "WAITING_INPUT":
            return (
                set(value.keys()) == {"task_id", "generation", "state", "pause_id", "remaining_ms", "slots"}
                and isinstance(value["pause_id"], str) and bool(hex32.fullmatch(value["pause_id"]))
                and _is_int(value["remaining_ms"], 1, 120_000)
                and _is_slots(value["slots"], 1, 6)
            )
        return set(value.keys()) == {"task_id", "generation", "state"} and value.get("state") in (terms | {"RUNNING"})
    if schema == "Resumed":
        if not (
            set(value.keys()) == {"task_id", "generation", "state", "selected_slots"}
            and isinstance(value["task_id"], str) and bool(hex32.fullmatch(value["task_id"]))
            and _is_int(value["generation"], 1, 2_147_483_647)
        ):
            return False
        if value["state"] == "DONE":
            return _is_slots(value["selected_slots"], 1, 6)
        if value["state"] == "CANCELLED":
            return _is_slots(value["selected_slots"], 0, 0)
        return False
    if schema == "Terminal":
        return (
            set(value.keys()) == {"task_id", "generation", "state"}
            and isinstance(value["task_id"], str) and bool(hex32.fullmatch(value["task_id"]))
            and _is_int(value["generation"], 1, 2_147_483_647)
            and value["state"] in terms
        )
    if schema == "Released":
        return set(value.keys()) == {"released"} and value["released"] is True
    if schema == "Error":
        err = value.get("error")
        return (
            set(value.keys()) == {"error"}
            and isinstance(err, dict)
            and set(err.keys()) == {"code", "message", "details"}
            and err["code"] in codes
            and isinstance(err["message"], str) and 1 <= len(err["message"]) <= 120
            and err["details"] == {}
        )
    return False


def test_w28_06_03_all_34_wire_examples_exact_match() -> None:
    examples = json.loads(WIRE_EXAMPLES_PATH.read_text(encoding="utf-8"))
    assert len(examples) == 34
    valid_count = sum(1 for s in examples if s["valid"] is True)
    invalid_count = sum(1 for s in examples if s["valid"] is False)
    assert valid_count == 18
    assert invalid_count == 16
    for idx, sample in enumerate(examples):
        actual = _validate_wire_sample(sample["schema"], sample["value"])
        assert actual is sample["valid"], f"Mismatch at sample #{idx} ({sample['schema']})"


def test_w28_06_04_empty_items_empty_select_replay_and_checkpoint_sentinels(tmp_path: Path) -> None:
    if not HAS_LANGGRAPH:
        pytest.skip("Requires real LangGraph in candidate environment")
    cfg = _make_config(tmp_path, "edges")
    app = create_app(cfg, w28_agent_enabled=True)
    _seed_baseline_db(app)
    hdrs = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}

    with TestClient(app) as client:
        # 1. Idempotent POST /tasks replay returns 201 before submit, 409 after submit.
        req_body = {
            "request_id": REQ_1,
            "kind": "prepare",
            "generation": 1,
            "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
            "snapshot": SNAP_BASE,
        }
        r1 = client.post("/api/v1/agent/tasks", headers=hdrs, json=req_body)
        r2 = client.post("/api/v1/agent/tasks", headers=hdrs, json=req_body)
        assert r1.status_code == 201 and r2.status_code == 201
        tid1 = r1.json()["task_id"]
        assert r2.json()["task_id"] == tid1

        # Empty items -> 200 DONE directly.
        r_empty = client.post(
            f"/api/v1/agent/tasks/{tid1}/candidates",
            headers=hdrs,
            json={"generation": 1, "snapshot": SNAP_BASE, "items": []},
        )
        assert r_empty.status_code == 200
        assert r_empty.json() == {"task_id": tid1, "generation": 1, "state": "DONE"}

        r3 = client.post("/api/v1/agent/tasks", headers=hdrs, json=req_body)
        assert r3.status_code == 409

        # 2. Paused task checkpoint sentinel check + empty selected_slots -> CANCELLED.
        r4 = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={**req_body, "request_id": "b" * 32, "generation": 2},
        )
        assert r4.status_code == 201
        tid2 = r4.json()["task_id"]
        r_sub = client.post(
            f"/api/v1/agent/tasks/{tid2}/candidates",
            headers=hdrs,
            json={
                "generation": 2,
                "snapshot": SNAP_BASE,
                "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "u_a"}]}],
            },
        )
        assert r_sub.status_code == 200 and r_sub.json()["state"] == "WAITING_INPUT"
        st = client.get(
            f"/api/v1/agent/tasks/{tid2}",
            headers={**hdrs, "X-MC-Agent-Generation": "2"},
        ).json()
        pause_id = st["pause_id"]

        rec = app.state.w28_agent_runner._tasks[tid2]
        ckpt_dump = rec.graph.dump_checkpoint_text()
        for sentinel in ("普通订单", "这次秒杀", "订单评审", "mtg_fixture28", SESS_A, TOKEN, pause_id):
            assert sentinel not in ckpt_dump, f"Sentinel leaked into checkpoint: {sentinel}"

        r_cancel_sel = client.post(
            f"/api/v1/agent/tasks/{tid2}/resume",
            headers=hdrs,
            json={"generation": 2, "snapshot": SNAP_BASE, "pause_id": pause_id, "selected_slots": []},
        )
        assert r_cancel_sel.status_code == 200
        assert r_cancel_sel.json() == {
            "task_id": tid2,
            "generation": 2,
            "state": "CANCELLED",
            "selected_slots": [],
        }

        # 3. Lifespan exit while a task is paused must clean up active count to 0.
        r5 = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={**req_body, "request_id": "c" * 32, "generation": 3},
        )
        tid3 = r5.json()["task_id"]
        client.post(
            f"/api/v1/agent/tasks/{tid3}/candidates",
            headers=hdrs,
            json={
                "generation": 3,
                "snapshot": SNAP_BASE,
                "items": [{"slot": 1, "category": "recap", "refs": [{"row": 0, "utterance_id": "u_a"}]}],
            },
        )
        assert app.state.w28_agent_runner.active_count == 1
    assert app.state.w28_agent_runner.active_count == 0


def test_w28_06_05_and_06_http_invalid_batches_and_live_db_mutations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not HAS_LANGGRAPH:
        pytest.skip("Requires real LangGraph in candidate environment")
    cfg = _make_config(tmp_path, "mutations")
    app = create_app(cfg, w28_agent_enabled=True)
    _seed_baseline_db(app)
    hdrs = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}

    with TestClient(app) as client:
        # Invalid candidate batches (dup ref, out-of-range row, gapped slots [1, 3]).
        r = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": REQ_1,
                "kind": "prepare",
                "generation": 1,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        tid = r.json()["task_id"]
        for bad_items in (
            [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "u_a"}, {"row": 0, "utterance_id": "u_a"}]}],
            [{"slot": 1, "category": "pending", "refs": [{"row": 5, "utterance_id": "u_a"}]}],
            [
                {"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "u_a"}]},
                {"slot": 3, "category": "recap", "refs": [{"row": 1, "utterance_id": "u_b"}]},
            ],
        ):
            r_bad = client.post(
                f"/api/v1/agent/tasks/{tid}/candidates",
                headers=hdrs,
                json={"generation": 1, "snapshot": SNAP_BASE, "items": bad_items},
            )
            assert r_bad.status_code == 422

        # Valid submit on a fresh task pauses it; mutate live DB text -> resume returns 409 AGENT_STALE.
        r_live = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": "a1" * 16,
                "kind": "prepare",
                "generation": 10,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r_live.status_code == 201
        tid = r_live.json()["task_id"]
        r_sub_live = client.post(
            f"/api/v1/agent/tasks/{tid}/candidates",
            headers=hdrs,
            json={
                "generation": 10,
                "snapshot": SNAP_BASE,
                "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": "u_a"}]}],
            },
        )
        assert r_sub_live.status_code == 200 and r_sub_live.json()["state"] == "WAITING_INPUT"
        pause_id = client.get(
            f"/api/v1/agent/tasks/{tid}",
            headers={**hdrs, "X-MC-Agent-Generation": "10"},
        ).json()["pause_id"]

        # Mutate text in SQLite directly.
        with app.state.database.write_transaction() as conn:
            conn.execute("UPDATE utterances SET text = ? WHERE id = 'u_a'", ("普通订单，\r\n还是 15 分钟？",))

        r_stale = client.post(
            f"/api/v1/agent/tasks/{tid}/resume",
            headers=hdrs,
            json={"generation": 10, "snapshot": SNAP_BASE, "pause_id": pause_id, "selected_slots": [1]},
        )
        assert r_stale.status_code == 409
        _assert_error_envelope(r_stale.json(), "AGENT_STALE")

        # Offset shift: asking for offset=50 must NOT scan offset=0.
        seen_offsets: list[int] = []
        orig_lm = app.state.v1enh_repo.list_meetings

        def _track_offset(*, limit: int = 50, offset: int = 0) -> Any:
            seen_offsets.append(offset)
            return orig_lm(limit=limit, offset=offset)

        monkeypatch.setattr(app.state.v1enh_repo, "list_meetings", _track_offset)
        r_shift = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": "d" * 32,
                "kind": "prepare",
                "generation": 11,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 50},
                "snapshot": SNAP_BASE,
            },
        )
        assert r_shift.status_code == 409
        _assert_error_envelope(r_shift.json(), "AGENT_STALE")
        assert seen_offsets == [50]

        # Same-name speaker swap & meeting delete -> AGENT_STALE.
        with app.state.database.write_transaction() as conn:
            conn.execute("UPDATE utterances SET text = ? WHERE id = 'u_a'", ("普通订单，\r\n还是 30 分钟？",))
            conn.execute("INSERT INTO speakers (id, name, role, color, meeting_id, created_at, updated_at) VALUES ('s_c', '林晓', 'remote', '#000', 'mtg_fixture28', '2026-12-20T08:00:00+08:00', '2026-12-20T08:00:00+08:00')")
            conn.execute("UPDATE utterances SET speaker_id = 's_c' WHERE id = 'u_a'")
        r_swap = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": "e" * 32,
                "kind": "prepare",
                "generation": 12,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r_swap.status_code == 409
        _assert_error_envelope(r_swap.json(), "AGENT_STALE")

        with app.state.database.write_transaction() as conn:
            conn.execute("DELETE FROM meetings WHERE id = 'mtg_fixture28'")
        r_del = client.post(
            "/api/v1/agent/tasks",
            headers=hdrs,
            json={
                "request_id": "f" * 32,
                "kind": "prepare",
                "generation": 13,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r_del.status_code == 409
        _assert_error_envelope(r_del.json(), "AGENT_STALE")


def test_w28_06_07_invalid_metadata_never_reads_utterances() -> None:
    now = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)
    meta, _ = _baseline_meeting_and_utts()
    bad_cases = [
        FakeMeeting(**{**meta.__dict__, "utterance_count": 6001}),
        FakeMeeting(**{**meta.__dict__, "source_mode": "replay"}),
        FakeMeeting(**{**meta.__dict__, "ended_at": (now + timedelta(minutes=1)).isoformat()}),
    ]
    for bad_meta in bad_cases:
        utt_calls = {"n": 0}

        def _lu(_mid: str) -> list[FakeUtterance]:
            utt_calls["n"] += 1
            return []

        adapter = ReadOnlyScopeAdapter(
            list_meetings=lambda *, limit, offset, m=bad_meta: ([m], 1),
            list_meeting_utterances=_lu,
            utc_now=lambda: now,
        )
        with pytest.raises(AgentError) as exc_info:
            asyncio.run(
                adapter.verify_scope(
                    PrepareScopeRef(meeting_id="mtg_fixture28", offset=0),
                    SNAP_BASE,
                    time.monotonic() * 1000.0 + 5_000.0,
                )
            )
        assert exc_info.value.code is AgentErrorCode.AGENT_STALE
        assert utt_calls["n"] == 0


def test_w28_06_08_exception_with_secret_id_never_leaks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    import app.agent.prepare as _prepare_mod

    monkeypatch.setattr(_prepare_mod, "probe_prepare_runtime", lambda: True)
    cfg = _make_config(tmp_path, "noleak")
    app = create_app(cfg, w28_agent_enabled=True)
    secret_mid = "mtg_PRIVATE_LEAK_TOKEN_987"
    secret_text = "SECRET_TRANSCRIPT_BODY_654"

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"failed reading {secret_mid} body={secret_text}")

    monkeypatch.setattr(app.state.v1enh_repo, "list_meetings", _boom)

    with TestClient(app) as client, caplog.at_level(logging.DEBUG):
        r = client.post(
            "/api/v1/agent/tasks",
            headers={"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A},
            json={
                "request_id": REQ_1,
                "kind": "prepare",
                "generation": 1,
                "scope": {"meeting_id": secret_mid, "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r.status_code == 500
        _assert_error_envelope(r.json(), "INTERNAL_ERROR")
        assert secret_mid not in r.text
        assert secret_text not in r.text
        assert secret_mid not in caplog.text
        assert secret_text not in caplog.text


def test_h01_create_app_follows_pkg_is_w28_agent_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.agent as agent_pkg

    cfg_off = _make_config(tmp_path, "flag_off")
    monkeypatch.setattr(agent_pkg, "is_w28_agent_build", lambda: False)
    app_off = create_app(cfg_off)
    assert app_off.state.w28_agent_runner is None

    cfg_on = _make_config(tmp_path, "flag_on")
    monkeypatch.setattr(agent_pkg, "is_w28_agent_build", lambda: True)
    app_on = create_app(cfg_on)
    assert app_on.state.w28_agent_runner is not None


def test_m03_unexpected_utterance_read_error_returns_500_without_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import app.agent.prepare as _prepare_mod

    monkeypatch.setattr(_prepare_mod, "probe_prepare_runtime", lambda: True)
    cfg = _make_config(tmp_path, "m03")
    app = create_app(cfg, w28_agent_enabled=True)
    _seed_baseline_db(app)
    secret = "UTTERANCE_DB_SECRET_4321"

    def _boom_utts(_mid: str) -> Any:
        raise RuntimeError(f"sqlite failure {secret}")

    monkeypatch.setattr(app.state.meeting_repo, "list_utterances", _boom_utts)
    with TestClient(app) as client, caplog.at_level(logging.DEBUG):
        r = client.post(
            "/api/v1/agent/tasks",
            headers={"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A},
            json={
                "request_id": REQ_1,
                "kind": "prepare",
                "generation": 1,
                "scope": {"meeting_id": "mtg_fixture28", "offset": 0},
                "snapshot": SNAP_BASE,
            },
        )
        assert r.status_code == 500
        _assert_error_envelope(r.json(), "INTERNAL_ERROR")
        assert secret not in r.text
        assert secret not in caplog.text
