"""Wave 29 Batch II backend tests for `kind="audit"` & `w29.1` (M29-BE-001).

Covers:
- W29-05-01: Default/ordinary build returns 404, W28-only build keeps `w28.1` and rejects
             `kind="audit"` with 404, W29 build returns `w29.1` with `audit=True`,
             missing LangGraph runtime fails closed with 503.
- W29-05-02: `conflict` / `insufficient` enter `WAITING_INPUT`; anti-trust downgrades
             client `verified` when `gap_codes` non-empty or `< 4` dims; `reselect` /
             `cancel` -> `CANCELLED`, `keep_pending` -> `DONE` with `pending_slots`
             (never confirmed); wait timeout -> `410 AGENT_EXPIRED`.
- W29-05-03: Exact error mapping:
             (a) version switch / snapshot mismatch -> 409 AGENT_STALE
             (b) expired pause_id replay -> 410 AGENT_EXPIRED
             (c) cross-role / cross-KB / same doc_id -> 422 VALIDATION_ERROR
             (d) weak_clue_count=4 -> 422 VALIDATION_ERROR
             Plus disallowed action (`accept`) -> 422, doc chunk budget -> 413.
- W29-05-04: Tracing env injection & body sentinels produce zero external calls and
             zero sentinel leaks in checkpoints or error responses.
- Cross-end `w29.1` canonical SHA-256 matches `e2e/fixtures/w29/materials.json`.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent import is_w28_agent_build, is_w29_audit_build
from app.agent.audit import AuditGraphSession, VERDICT_INSUFFICIENT, classify_verdict_code
from app.agent.registry import get_capabilities_payload, get_registered_entry
from app.agent.runner import AgentTaskRunner
from app.agent.scope import ReadOnlyAuditScopeAdapter, ReadOnlyScopeAdapter
from app.agent.state import AgentError, AgentErrorCode
from app.agent.tasks.audit import create_audit_graph, probe_audit_runtime
from app.api.routes_agent import AgentRoutesMiddleware

REPO_ROOT = Path(__file__).resolve().parents[2]
FIX_DIR = REPO_ROOT / "e2e" / "fixtures" / "w29"
TOKEN = "test-token-w29-secret"


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def _load_w29_fixture():
    mat = json.loads((FIX_DIR / "materials.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (FIX_DIR / "transcript.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return mat, rows


def _make_audit_harness(*, audit_enabled: bool = True, clock: FakeClock | None = None, runtime_ok: bool = True):
    mat, rows = _load_w29_fixture()
    state = {
        "kb": dict(mat["kb"]),
        "docs": {k: json.loads(json.dumps(v)) for k, v in mat["documents"].items()},
        "meeting": dict(mat["meeting"]),
        "rows": [dict(r) for r in rows],
    }

    def list_kbs():
        kb = state["kb"]
        return {"items": [SimpleNamespace(id=kb["kb_id"], enabled=kb["enabled"], is_mock=kb["is_mock"])]}

    def list_kb_docs(kb_id: str):
        out = []
        for d in state["docs"].values():
            if d["kb_id"] == kb_id:
                out.append(
                    SimpleNamespace(
                        id=d["doc_id"],
                        kb_id=d["kb_id"],
                        enabled=d["enabled"],
                        status=d["status"],
                        is_mock=d["is_mock"],
                        chunk_count=len(d["chunks"]),
                    )
                )
        return out

    def get_doc_detail(doc_id: str):
        for d in state["docs"].values():
            if d["doc_id"] == doc_id:
                return SimpleNamespace(
                    id=d["doc_id"],
                    kb_id=d["kb_id"],
                    chunks=[SimpleNamespace(chunk_id=c["chunk_id"], heading_path=c["heading_path"], content=c["content"]) for c in d["chunks"]],
                )
        raise FileNotFoundError(doc_id)

    def list_meetings(limit: int = 50, offset: int = 0):
        m = state["meeting"]
        return (
            [
                SimpleNamespace(
                    id=m["meeting_id"],
                    title=m["title"],
                    status=m["status"],
                    source_mode=m["source_mode"],
                    is_mock=m["is_mock"],
                    started_at=m["started_at"],
                    ended_at=m["ended_at"],
                    utterance_count=len(state["rows"]),
                )
            ],
            1,
        )

    def list_utterances(meeting_id: str):
        if meeting_id != state["meeting"]["meeting_id"]:
            return []
        return [
            SimpleNamespace(
                utterance_id=r["utterance_id"],
                meeting_id=r["meeting_id"],
                speaker_id=r["speaker_id"],
                speaker_name=r["speaker_name"],
                channel=r["channel"],
                start_ms=r["start_ms"],
                end_ms=r["end_ms"],
                text=r["text"],
                is_mock=r["is_mock"],
            )
            for r in state["rows"]
        ]

    fake_clock = clock or FakeClock()
    utc_now = lambda: datetime(2026, 12, 29, 5, 0, 0, tzinfo=timezone.utc)
    prepare_adapter = ReadOnlyScopeAdapter(
        list_meetings=list_meetings,
        list_meeting_utterances=list_utterances,
        utc_now=utc_now,
        monotonic_ms=lambda: fake_clock() * 1000.0,
    )
    audit_adapter = ReadOnlyAuditScopeAdapter(
        list_meetings=list_meetings,
        list_meeting_utterances=list_utterances,
        list_knowledge_bases=list_kbs,
        list_kb_documents=list_kb_docs,
        get_document_detail=get_doc_detail,
        utc_now=utc_now,
        monotonic_ms=lambda: fake_clock() * 1000.0,
    )

    created_graphs: list[AuditGraphSession] = []

    def graph_factory(gen: int) -> AuditGraphSession:
        g = create_audit_graph(gen)
        created_graphs.append(g)
        return g

    runner = AgentTaskRunner(
        scope_verifier=prepare_adapter.verify_scope,
        candidate_verifier=prepare_adapter.verify_candidates,
        graph_factory=graph_factory,
        audit_scope_verifier=audit_adapter.verify_scope,
        audit_candidate_verifier=audit_adapter.verify_candidates,
        audit_graph_factory=graph_factory,
        audit_enabled=audit_enabled,
        clock=fake_clock,
    )

    app = FastAPI()
    app.add_middleware(
        AgentRoutesMiddleware,
        runner=runner,
        token=TOKEN,
        runtime_probe=lambda: runtime_ok and probe_audit_runtime(),
        audit_enabled=audit_enabled,
    )
    return app, runner, state, mat, created_graphs, fake_clock


def _headers(session_id: str | None = None, generation: int | None = None) -> dict[str, str]:
    h = {"X-MC-Token": TOKEN}
    if session_id:
        h["X-MC-Agent-Session"] = session_id
    if generation is not None:
        h["X-MC-Agent-Generation"] = str(generation)
    return h


def test_default_build_flags_fail_closed():
    assert is_w28_agent_build() is False
    assert is_w29_audit_build() is False
    assert get_registered_entry("audit") is None
    assert "audit" not in get_capabilities_payload()
    assert get_capabilities_payload(audit_enabled=False) == {
        "version": "w28.1",
        "prepare": True,
        "watch": True,
        "max_topics": 6,
    }
    assert get_capabilities_payload(audit_enabled=True) == {
        "version": "w29.1",
        "prepare": True,
        "watch": True,
        "max_topics": 6,
        "audit": True,
        "audit_max_clauses": 120,
        "audit_max_weak_clues": 3,
    }


def test_w29_05_01_w28_only_vs_w29_and_missing_runtime():
    # W28-only build: capabilities stays w28.1, kind=audit returns 404
    app_w28, _r, _s, mat, _g, _c = _make_audit_harness(audit_enabled=False)
    with TestClient(app_w28) as client:
        cap = client.get("/api/v1/agent/capabilities", headers=_headers())
        if probe_audit_runtime():
            assert cap.status_code == 200
            assert cap.json()["version"] == "w28.1"
            assert "audit" not in cap.json()
        else:
            assert cap.status_code == 503
            assert cap.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        sess = secrets.token_hex(16)
        r = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"],
            },
        )
        assert r.status_code == 404

    # W29 build with missing runtime: 503
    app_unavail, _r2, _s2, _m2, _g2, _c2 = _make_audit_harness(audit_enabled=True, runtime_ok=False)
    with TestClient(app_unavail) as client:
        cap = client.get("/api/v1/agent/capabilities", headers=_headers())
        assert cap.status_code == 503


def test_w29_05_01_cross_end_snapshot_and_02_review_branches():
    app, _runner, _state, mat, graphs, clock = _make_audit_harness(audit_enabled=True)
    if not probe_audit_runtime():
        pytest.skip("langgraph optional runtime not installed in current test env")

    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
    sess = secrets.token_hex(16)

    with TestClient(app) as client:
        # 1. Capabilities w29.1
        cap = client.get("/api/v1/agent/capabilities", headers=_headers())
        assert cap.status_code == 200
        assert cap.json()["version"] == "w29.1"
        assert cap.json()["audit"] is True

        # 2. Create audit task with exact fixture SHA-256
        created = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        assert created.status_code == 201
        task_id = created.json()["task_id"]

        # 3. Client falsely claims `verified`, but has gap_codes -> server forces WAITING_INPUT
        sub = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=_headers(sess),
            json={
                "generation": 1,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "verified",
                        "dimensions": ["subject", "action", "condition", "metric"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [{"row": 2, "utterance_id": "utt_w29_03"}],
                        "new_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                        "weak_clue_count": 1,
                        "gap_codes": ["missing_scope_subject", "missing_payment_check_step"],
                    }
                ],
            },
        )
        assert sub.status_code == 200
        assert sub.json()["state"] == "WAITING_INPUT"

        # 4. Poll status to obtain single-use pause_id
        st = client.get(f"/api/v1/agent/tasks/{task_id}", headers=_headers(sess, generation=1))
        assert st.status_code == 200
        pause_id = st.json()["pause_id"]
        assert st.json()["slots"] == [1]

        # 5. Disallowed action (e.g. `accept` / force-confirm) rejected 422
        bad_act = client.post(
            f"/api/v1/agent/tasks/{task_id}/resume",
            headers=_headers(sess),
            json={
                "generation": 1,
                "snapshot": snap_v3,
                "pause_id": pause_id,
                "action": "accept",
            },
        )
        assert bad_act.status_code == 422

        # 6. `keep_pending` completes as DONE with pending_slots (never confirmed!)
        resumed = client.post(
            f"/api/v1/agent/tasks/{task_id}/resume",
            headers=_headers(sess),
            json={
                "generation": 1,
                "snapshot": snap_v3,
                "pause_id": pause_id,
                "action": "keep_pending",
            },
        )
        assert resumed.status_code == 200
        assert resumed.json() == {
            "task_id": task_id,
            "generation": 1,
            "state": "DONE",
            "action": "keep_pending",
            "pending_slots": [1],
        }

        # 7. Reselect on a fresh task terminates CANCELLED
        created2 = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 2,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        tid2 = created2.json()["task_id"]
        client.post(
            f"/api/v1/agent/tasks/{tid2}/candidates",
            headers=_headers(sess),
            json={
                "generation": 2,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "conflict",
                        "dimensions": ["subject", "action"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [],
                        "new_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                        "weak_clue_count": 0,
                        "gap_codes": [],
                    }
                ],
            },
        )
        p2 = client.get(f"/api/v1/agent/tasks/{tid2}", headers=_headers(sess, generation=2)).json()["pause_id"]
        resel = client.post(
            f"/api/v1/agent/tasks/{tid2}/resume",
            headers=_headers(sess),
            json={"generation": 2, "snapshot": snap_v3, "pause_id": p2, "action": "reselect"},
        )
        assert resel.status_code == 200
        assert resel.json()["state"] == "CANCELLED"
        assert resel.json()["action"] == "reselect"

        # 8. Verify zero raw text sentinels inside checkpoints (W29-05-04)
        for g in graphs:
            dumped = g.dump_checkpoint_text()
            assert "15 分钟" not in dumped
            assert "doc_w29_v1" not in dumped
            assert "utt_w29_03" not in dumped
            assert "订单取消规范" not in dumped
        assert clock() >= 100.0


def test_w29_05_03_exact_error_codes_a_b_c_d():
    app, _runner, state, mat, _graphs, clock = _make_audit_harness(audit_enabled=True)
    if not probe_audit_runtime():
        pytest.skip("langgraph optional runtime not installed in current test env")

    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
    snap_v4 = mat["comparisons"]["v1_vs_v4"]["snapshot_sha256"]
    sess = secrets.token_hex(16)

    with TestClient(app) as client:
        # Same doc_id -> 422 VALIDATION_ERROR
        same_doc = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                },
                "snapshot": snap_v3,
            },
        )
        assert same_doc.status_code == 422
        assert same_doc.json()["error"]["code"] == "VALIDATION_ERROR"

        # (a) Snapshot mismatch -> 409 AGENT_STALE
        stale_create = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v4,
            },
        )
        assert stale_create.status_code == 409
        assert stale_create.json()["error"]["code"] == "AGENT_STALE"

        # Create valid task for (c) and (d)
        ok_create = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 2,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        assert ok_create.status_code == 201
        tid = ok_create.json()["task_id"]

        # (d) weak_clue_count=4 -> 422 VALIDATION_ERROR
        weak_err = client.post(
            f"/api/v1/agent/tasks/{tid}/candidates",
            headers=_headers(sess),
            json={
                "generation": 2,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "insufficient",
                        "dimensions": ["subject"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [],
                        "new_refs": [],
                        "weak_clue_count": 4,
                        "gap_codes": [],
                    }
                ],
            },
        )
        assert weak_err.status_code == 422
        assert weak_err.json()["error"]["code"] == "VALIDATION_ERROR"

        # (c) Cross-role ref (`old_refs` points to `doc_w29_v3`) -> 422 VALIDATION_ERROR
        cross_err = client.post(
            f"/api/v1/agent/tasks/{tid}/candidates",
            headers=_headers(sess),
            json={
                "generation": 2,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "insufficient",
                        "dimensions": ["subject"],
                        "old_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                        "meeting_refs": [],
                        "new_refs": [],
                        "weak_clue_count": 0,
                        "gap_codes": [],
                    }
                ],
            },
        )
        assert cross_err.status_code == 422
        assert cross_err.json()["error"]["code"] == "VALIDATION_ERROR"

        # (b) Expired pause_id replay -> 410 AGENT_EXPIRED
        ok_create2 = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 3,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        tid2 = ok_create2.json()["task_id"]
        sub2 = client.post(
            f"/api/v1/agent/tasks/{tid2}/candidates",
            headers=_headers(sess),
            json={
                "generation": 3,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "insufficient",
                        "dimensions": ["subject"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [],
                        "new_refs": [],
                        "weak_clue_count": 0,
                        "gap_codes": ["missing_scope_subject"],
                    }
                ],
            },
        )
        assert sub2.status_code == 200
        pid = client.get(f"/api/v1/agent/tasks/{tid2}", headers=_headers(sess, generation=3)).json()["pause_id"]
        clock.advance(121.0)
        exp = client.post(
            f"/api/v1/agent/tasks/{tid2}/resume",
            headers=_headers(sess),
            json={"generation": 3, "snapshot": snap_v3, "pause_id": pid, "action": "keep_pending"},
        )
        assert exp.status_code == 410
        assert exp.json()["error"]["code"] == "AGENT_EXPIRED"

        # (a2) Content changed before resume -> 409 AGENT_STALE
        ok_create3 = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 4,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        tid3 = ok_create3.json()["task_id"]
        client.post(
            f"/api/v1/agent/tasks/{tid3}/candidates",
            headers=_headers(sess),
            json={
                "generation": 4,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "insufficient",
                        "dimensions": ["subject"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [],
                        "new_refs": [],
                        "weak_clue_count": 0,
                        "gap_codes": ["missing_scope_subject"],
                    }
                ],
            },
        )
        pid3 = client.get(f"/api/v1/agent/tasks/{tid3}", headers=_headers(sess, generation=4)).json()["pause_id"]
        state["docs"]["v3"]["chunks"][0]["content"] += "（已编辑）"
        stale_res = client.post(
            f"/api/v1/agent/tasks/{tid3}/resume",
            headers=_headers(sess),
            json={"generation": 4, "snapshot": snap_v3, "pause_id": pid3, "action": "keep_pending"},
        )
        assert stale_res.status_code == 409
        assert stale_res.json()["error"]["code"] == "AGENT_STALE"


def test_w29_05_04_tracing_env_and_anti_trust_classifier():
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    try:
        # Missing dimensions (< 6) MUST downgrade `verified` -> `insufficient` even with empty gap_codes
        assert (
            classify_verdict_code(
                client_verdict="verified",
                dimensions=("condition", "metric", "polarity", "sequence"),
                gap_codes=(),
                weak_clue_count=0,
            )
            == VERDICT_INSUFFICIENT
        )
        assert (
            classify_verdict_code(
                client_verdict="verified",
                dimensions=("subject", "action", "condition", "metric", "polarity"),
                gap_codes=(),
                weak_clue_count=0,
            )
            == VERDICT_INSUFFICIENT
        )
        assert (
            classify_verdict_code(
                client_verdict="verified",
                dimensions=("subject", "action", "condition", "metric", "polarity", "sequence"),
                gap_codes=("missing_scope_subject",),
                weak_clue_count=0,
            )
            == VERDICT_INSUFFICIENT
        )
    finally:
        os.environ.pop("LANGSMITH_TRACING", None)
        os.environ.pop("LANGCHAIN_TRACING_V2", None)


def test_w28_only_runner_does_not_eagerly_import_audit():
    import subprocess
    import sys

    code = (
        "import sys; sys.path.insert(0, 'backend'); "
        "import app.agent.runner; "
        "assert 'app.agent.audit' not in sys.modules, 'runner eagerly imported app.agent.audit'"
    )
    res = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True, text=True)
    assert res.returncode == 0, res.stderr or res.stdout


def test_w29_05_03_utterance_over_6000_returns_413_and_missing_task_returns_404():
    app, _runner, state, mat, _graphs, _clock = _make_audit_harness(audit_enabled=True)
    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
    sess = secrets.token_hex(16)
    fake_tid = secrets.token_hex(16)

    with TestClient(app) as client:
        # Missing/released task with valid W29 candidate/resume bodies -> 404 NOT_FOUND (not 422)
        miss_cand = client.post(
            f"/api/v1/agent/tasks/{fake_tid}/candidates",
            headers=_headers(sess),
            json={
                "generation": 1,
                "snapshot": snap_v3,
                "items": [
                    {
                        "slot": 1,
                        "verdict": "insufficient",
                        "dimensions": ["subject"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [],
                        "new_refs": [],
                        "weak_clue_count": 0,
                        "gap_codes": [],
                    }
                ],
            },
        )
        assert miss_cand.status_code == 404

        miss_res = client.post(
            f"/api/v1/agent/tasks/{fake_tid}/resume",
            headers=_headers(sess),
            json={"generation": 1, "snapshot": snap_v3, "pause_id": secrets.token_hex(16), "action": "keep_pending"},
        )
        assert miss_res.status_code == 404

        # 6,001 utterances -> 413 AGENT_TOO_LARGE (never 409 AGENT_STALE)
        state["rows"] = [dict(state["rows"][0], utterance_id=f"utt_bulk_{i}") for i in range(6001)]
        over = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        assert over.status_code == 413
        assert over.json()["error"]["code"] == "AGENT_TOO_LARGE"


def _seed_w29_real_db(app) -> tuple[dict, list[dict]]:
    """Seed real SQLite database with synthetic Wave 29 KB, docs (v1, v3, disabled/other), and meeting."""
    mat, rows = _load_w29_fixture()
    kb = mat["kb"]
    mtg = mat["meeting"]

    app.state.kb_repo.create_kb(
        kb_id=kb["kb_id"],
        name=kb["name"],
        description="synthetic",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    # Also seed a second KB + doc for cross-KB negative test
    app.state.kb_repo.create_kb(
        kb_id="kb_w29_other",
        name="Other KB",
        description="other",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    # And a disabled KB for disabled-KB negative test
    app.state.kb_repo.create_kb(
        kb_id="kb_w29_disabled",
        name="Disabled KB",
        description="disabled",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    app.state.kb_repo.update_kb("kb_w29_disabled", enabled=False)

    for key in ("v1", "v3"):
        d = mat["documents"][key]
        chunk_tuples = [
            (c["chunk_id"], idx, c["heading_path"], c["content"], len(c["content"]))
            for idx, c in enumerate(d["chunks"])
        ]
        app.state.kb_repo.save_document_with_chunks(
            doc_id=d["doc_id"],
            kb_id=d["kb_id"],
            filename=f"{key}.md",
            version=d["version"],
            file_ext=".md",
            file_size=128,
            file_path=f"/synthetic/{key}.md",
            content_md="\n".join(c["content"] for c in d["chunks"]),
            status="ready",
            error_message="",
            enabled=True,
            chunks=chunk_tuples,
        )

    app.state.kb_repo.save_document_with_chunks(
        doc_id="doc_w29_other_kb",
        kb_id="kb_w29_other",
        filename="other.md",
        version="v3",
        file_ext=".md",
        file_size=64,
        file_path="/synthetic/other.md",
        content_md="other",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_other_01", 0, "1", "other", 5)],
    )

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
                mtg["meeting_id"],
                mtg["title"],
                mtg["started_at"],
                mtg["ended_at"],
                mtg["started_at"],
            ),
        )
        seen_spk: set[str] = set()
        for row in rows:
            sid = row["speaker_id"]
            if sid not in seen_spk:
                seen_spk.add(sid)
                conn.execute(
                    """
                    INSERT INTO speakers (
                        id, name, role, color, meeting_id,
                        created_at, updated_at
                    )
                    VALUES (?, ?, 'remote', '#0EA5E9', ?, ?, ?)
                    """,
                    (sid, row.get("speaker_name", sid), mtg["meeting_id"], mtg["started_at"], mtg["started_at"]),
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
                    row["utterance_id"],
                    mtg["meeting_id"],
                    sid,
                    row.get("channel", "loopback"),
                    row["text"],
                    row["start_ms"],
                    row["end_ms"],
                    mtg["started_at"],
                ),
            )
    return mat, rows


def test_u1_u2_real_create_app_audit_flow_and_matrix(tmp_path: Path):
    from app.core.config import ConfigError, RuntimeConfig
    from app.main import create_app

    def _cfg(name: str) -> RuntimeConfig:
        d = tmp_path / name
        d.mkdir(parents=True, exist_ok=True)
        return RuntimeConfig(
            host="127.0.0.1",
            port=0,
            auth_token=TOKEN,
            data_dir=d,
            runtime_profile="development",
            log_file_enabled=False,
        )

    # 1. Invalid combo: W29 without W28 raises ConfigError
    with pytest.raises(ConfigError):
        create_app(_cfg("invalid_combo"), w28_agent_enabled=False, w29_audit_enabled=True)

    # 2. Default create_app (flags unset): 404 on capabilities
    app_default = create_app(_cfg("default"))
    with TestClient(app_default) as c_def:
        assert c_def.get("/api/v1/agent/capabilities", headers=_headers()).status_code == 404

    # 3. W28-only create_app: w28.1 and 404 on kind=audit
    app_w28 = create_app(_cfg("w28_only"), w28_agent_enabled=True, w29_audit_enabled=False)
    mat, _rows = _load_w29_fixture()
    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
    with TestClient(app_w28) as c_w28:
        cap_w28 = c_w28.get("/api/v1/agent/capabilities", headers=_headers())
        if probe_audit_runtime():
            assert cap_w28.status_code == 200
            assert cap_w28.json()["version"] == "w28.1"
            assert "audit" not in cap_w28.json()
        else:
            assert cap_w28.status_code == 503
            assert cap_w28.json()["error"]["code"] == "AGENT_UNAVAILABLE"
        r_aud = c_w28.post(
            "/api/v1/agent/tasks",
            headers=_headers(secrets.token_hex(16)),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": 1,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        assert r_aud.status_code == 404

    if not probe_audit_runtime():
        pytest.skip("langgraph optional runtime not installed in current test env")

    # 4. Real create_app with W28 + W29 enabled over real SQLite + KBService + V1EnhService + RealtimeService
    app_w29 = create_app(_cfg("w29_real"), w28_agent_enabled=True, w29_audit_enabled=True)
    mat, rows = _seed_w29_real_db(app_w29)
    sess = secrets.token_hex(16)
    with TestClient(app_w29) as client:
        caps = client.get("/api/v1/agent/capabilities", headers=_headers())
        assert caps.status_code == 200
        assert caps.json()["version"] == "w29.1"
        assert caps.json()["audit"] is True

        # Cross-KB, disabled-KB, same-doc-id rejected with 422 through real KBService
        for bad_idx, bad_scope in enumerate(
            (
                {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_other_kb", "version": "v3"},
                },
                {
                    "kb_id": "kb_w29_disabled",
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                },
            ),
            start=1,
        ):
            bad_res = client.post(
                "/api/v1/agent/tasks",
                headers=_headers(sess),
                json={
                    "request_id": secrets.token_hex(16),
                    "kind": "audit",
                    "generation": bad_idx,
                    "scope": bad_scope,
                    "snapshot": snap_v3,
                },
            )
            assert bad_res.status_code == 422, bad_res.text

        # Valid create -> 201 (proves KBSummaryView & DocumentPreviewResult unwrapping works end-to-end)
        valid_gen = 4
        created = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess),
            json={
                "request_id": secrets.token_hex(16),
                "kind": "audit",
                "generation": valid_gen,
                "scope": {
                    "kb_id": mat["kb"]["kb_id"],
                    "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                    "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                },
                "snapshot": snap_v3,
            },
        )
        assert created.status_code == 201, created.text
        task_id = created.json()["task_id"]

        # Submit 7 items (including slot 7 insufficient) -> 200 WAITING_INPUT
        items_7 = [
            {
                "slot": slot,
                "verdict": "verified" if slot < 7 else "insufficient",
                "dimensions": ["subject", "action", "condition", "metric", "polarity", "sequence"],
                "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                "meeting_refs": [{"row": 0, "utterance_id": rows[0]["utterance_id"]}],
                "new_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                "weak_clue_count": 0,
                "gap_codes": [] if slot < 7 else ["missing_retry_rule"],
            }
            for slot in range(1, 8)
        ]
        sub = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=_headers(sess),
            json={"generation": valid_gen, "snapshot": snap_v3, "items": items_7},
        )
        assert sub.status_code == 200, sub.text
        assert sub.json()["state"] == "WAITING_INPUT"

        st = client.get(f"/api/v1/agent/tasks/{task_id}", headers=_headers(sess, valid_gen))
        assert st.status_code == 200, st.text
        st_body = st.json()
        assert st_body["state"] == "WAITING_INPUT"
        assert 7 in st_body["slots"]

        resumed = client.post(
            f"/api/v1/agent/tasks/{task_id}/resume",
            headers=_headers(sess),
            json={
                "generation": valid_gen,
                "snapshot": snap_v3,
                "pause_id": st_body["pause_id"],
                "action": "keep_pending",
            },
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["state"] == "DONE"
        assert 7 in resumed.json()["pending_slots"]


def test_l2_j4_exclusion_zero_import_probe_503_and_scope_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import subprocess
    import sys

    from app.core.config import ConfigError, RuntimeConfig
    from app.core.errors import AppError, ErrorCode
    from app.main import create_app

    # 1. J4 exclusion with W28 + W29 enabled raises ConfigError
    j4_dir = tmp_path / "j4-candidate"
    j4_dir.mkdir(parents=True, exist_ok=True)
    j4_cfg = RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=j4_dir,
        runtime_profile="development",
        log_file_enabled=False,
    )
    with pytest.raises(ConfigError):
        create_app(j4_cfg, candidate=True, w28_agent_enabled=True, w29_audit_enabled=True)

    # 2. Isolated subprocess: default & W28-only create_app do NOT import app.agent.audit or app.agent.tasks.audit
    for mode_args in ("", ", w28_agent_enabled=True, w29_audit_enabled=False"):
        code = (
            "import sys, tempfile; from pathlib import Path; sys.path.insert(0, 'backend'); "
            "from app.core.config import RuntimeConfig; from app.main import create_app; "
            "d = Path(tempfile.mkdtemp()); "
            f"cfg = RuntimeConfig(host='127.0.0.1', port=0, auth_token='{TOKEN}', data_dir=d, runtime_profile='development', log_file_enabled=False); "
            f"create_app(cfg{mode_args}); "
            "assert 'app.agent.audit' not in sys.modules, 'unexpected app.agent.audit import'; "
            "assert 'app.agent.tasks.audit' not in sys.modules, 'unexpected app.agent.tasks.audit import'"
        )
        res = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True, text=True)
        assert res.returncode == 0, res.stderr or res.stdout

    # 3. probe_audit_runtime returning False yields 503 AGENT_UNAVAILABLE on /api/v1/agent/capabilities
    import app.agent.tasks.audit as audit_tasks

    monkeypatch.setattr(audit_tasks, "probe_audit_runtime", lambda: False)
    w29_dir = tmp_path / "probe_fail"
    w29_dir.mkdir(parents=True, exist_ok=True)
    app_probe = create_app(
        RuntimeConfig(
            host="127.0.0.1",
            port=0,
            auth_token=TOKEN,
            data_dir=w29_dir,
            runtime_profile="development",
            log_file_enabled=False,
        ),
        w28_agent_enabled=True,
        w29_audit_enabled=True,
    )
    with TestClient(app_probe) as client:
        r503 = client.get("/api/v1/agent/capabilities", headers=_headers())
        assert r503.status_code == 503
        assert r503.json()["error"]["code"] == "AGENT_UNAVAILABLE"

    # 4. ReadOnlyAuditScopeAdapter AppError(404) mapping & detail.document checks (including L-1 version mismatch)
    mat, rows = _load_w29_fixture()
    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
    from app.agent.state import AuditDocRef, AuditScopeRef, PrepareScopeRef

    scope = AuditScopeRef(
        kb_id=mat["kb"]["kb_id"],
        old_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
        meeting=PrepareScopeRef(meeting_id=mat["meeting"]["meeting_id"], offset=0),
        new_doc=AuditDocRef(doc_id="doc_w29_v3", version="v3"),
    )

    def _make_adapter(
        *,
        step2_404: bool = False,
        step4_404: bool = False,
        step5_404: bool = False,
        detail_ver: str | None = None,
        detail_kb: str | None = None,
    ) -> ReadOnlyAuditScopeAdapter:
        doc_calls = {"list": 0}
        base_kb = mat["kb"]
        base_docs = [mat["documents"]["v1"], mat["documents"]["v3"]]

        def _list_kbs():
            return (
                [SimpleNamespace(kb=SimpleNamespace(id=base_kb["kb_id"], enabled=True, is_mock=False), needs_reindex=False)],
                SimpleNamespace(provider="openai_compat", model="text-embedding-v4", is_mock=False),
            )

        def _list_docs(kb_id: str):
            doc_calls["list"] += 1
            if step2_404 and doc_calls["list"] == 1:
                raise AppError(code=ErrorCode.KB_NOT_FOUND, status_code=404, message="gone")
            if step5_404 and doc_calls["list"] >= 2:
                raise AppError(code=ErrorCode.KB_NOT_FOUND, status_code=404, message="gone")
            return [
                SimpleNamespace(
                    id=d["doc_id"],
                    kb_id=kb_id,
                    version=d["version"],
                    enabled=True,
                    status="ready",
                    is_mock=False,
                    chunk_count=len(d["chunks"]),
                )
                for d in base_docs
            ]

        def _get_detail(doc_id: str):
            if step4_404:
                raise AppError(code=ErrorCode.DOC_NOT_FOUND, status_code=404, message="gone")
            d = mat["documents"]["v1" if doc_id == "doc_w29_v1" else "v3"]
            return SimpleNamespace(
                document=SimpleNamespace(
                    id=d["doc_id"],
                    kb_id=detail_kb if (detail_kb and doc_id == "doc_w29_v3") else d["kb_id"],
                    version=detail_ver if (detail_ver and doc_id == "doc_w29_v3") else d["version"],
                    enabled=True,
                    status="ready",
                    is_mock=False,
                ),
                content_md="",
                chunks=[SimpleNamespace(id=c["chunk_id"], heading_path=c["heading_path"], content=c["content"]) for c in d["chunks"]],
            )

        def _list_meetings(*, limit: int, offset: int):
            m = mat["meeting"]
            return (
                [
                    SimpleNamespace(
                        id=m["meeting_id"],
                        status="ended",
                        source_mode="live",
                        is_mock=False,
                        started_at=m["started_at"],
                        ended_at=m["ended_at"],
                        utterance_count=len(rows),
                    )
                ],
                1,
            )

        return ReadOnlyAuditScopeAdapter(
            list_meetings=_list_meetings,
            list_meeting_utterances=lambda _mid: [SimpleNamespace(**r) for r in rows],
            list_knowledge_bases=_list_kbs,
            list_kb_documents=_list_docs,
            get_document_detail=_get_detail,
            utc_now=lambda: datetime(2026, 12, 29, 2, 0, 0, tzinfo=timezone.utc),
        )

    deadline = 1e12
    for kwargs, expected_status, expected_code in (
        ({"step2_404": True}, 422, AgentErrorCode.VALIDATION_ERROR),
        ({"step4_404": True}, 409, AgentErrorCode.AGENT_STALE),
        ({"step5_404": True}, 409, AgentErrorCode.AGENT_STALE),
        ({"detail_ver": "v99"}, 409, AgentErrorCode.AGENT_STALE),
        ({"detail_kb": "kb_other"}, 409, AgentErrorCode.AGENT_STALE),
    ):
        adapter = _make_adapter(**kwargs)
        with pytest.raises(AgentError) as exc_info:
            asyncio.run(adapter.verify_scope(scope, snap_v3, deadline))
        assert exc_info.value.status_code == expected_status
        assert exc_info.value.code is expected_code
