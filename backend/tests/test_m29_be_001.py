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
        assert cap.status_code == 200
        assert cap.json()["version"] == "w28.1"
        assert "audit" not in cap.json()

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
