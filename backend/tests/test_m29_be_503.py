"""Wave 29.5 Batch III tests for M29-BE-503 (W29-56-01 .. W29-56-04).

Covers typed audit adapter migration onto shared AgentTaskRunner lifecycle:
- W29-56-01: verdict routing (all-verified direct DONE, incomplete-dims/gap_codes/conflict
  reclassified to WAITING_INPUT), weak_clue_count 3 vs 4, empty items 422, plus real
  AuditGraphSession smoke test when langgraph is installed.
- W29-56-02: keep_pending returns exact pending_slots; source change before keep_pending
  returns 409 AGENT_STALE; snapshot mismatch returns 409 AGENT_STALE while gen mismatch
  with same snapshot returns 409 AGENT_CONFLICT; reselect/cancel return CANCELLED with
  empty pending_slots and 0 source re-reads; disallowed actions rejected 422.
- W29-56-03: interleaved prepare + audit share dedup, generation high-water, replacement
  barrier, and global quota (no per-kind doubling); cross-kind submit/resume misuse 422;
  429 AGENT_CAPACITY during audit resume preserves pause_id and wait_deadline_ms.
- W29-56-04: hung audit start/resume actively cancelled with 504 AGENT_TIMEOUT (terminal
  GET 200 EXPIRED without ticket/slots); aclose() False or exception returns 503, retains
  slot, disables runner, and leaks zero secret text; successful sample cleans up once;
  silent C4 eviction clears mixed prepare+audit indices; W28-only audit_enabled=False
  returns 404 without importing app.agent.audit; R2-L2 CancelledError during candidate
  verify transitions to CANCELLED immediately.
"""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from app.agent.runner import AgentTaskRunner
from app.agent.state import (
    AUDIT_DIMENSIONS,
    AgentError,
    AgentErrorCode,
    AuditCandidateSpec,
    AuditDocCitationRef,
    AuditDocRef,
    AuditScopeRef,
    CandidateRef,
    CandidateSpec,
    PrepareScopeRef,
    TaskState,
)

HAS_LANGGRAPH = importlib.util.find_spec("langgraph") is not None

SESS_A = "a" * 32
SESS_B = "b" * 32
SESS_C = "c" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
SNAP_A = "9" * 64
SNAP_B = "8" * 64
ALL_DIMS = tuple(sorted(AUDIT_DIMENSIONS))
MISSING_DIM = ALL_DIMS[:-1]
PREPARE_SCOPE_A = PrepareScopeRef(meeting_id="mtg_w295_01", offset=0)
AUDIT_SCOPE_A = AuditScopeRef(
    kb_id="kb_w295",
    old_doc=AuditDocRef(doc_id="doc_old", version="v1"),
    meeting=PrepareScopeRef(meeting_id="mtg_w295_01", offset=0),
    new_doc=AuditDocRef(doc_id="doc_new", version="v2"),
)


class _FakeClock:
    def __init__(self, start_s: float = 200.0) -> None:
        self.now_s = start_s

    def __call__(self) -> float:
        return self.now_s

    def advance_ms(self, delta_ms: float) -> None:
        self.now_s += delta_ms / 1000.0


class _ControlledPrepareGraph:
    def __init__(self, *, on_close: Any = None) -> None:
        self._on_close = on_close
        self.start_calls = 0
        self.resume_calls = 0
        self.close_calls = 0

    async def start(self, *, slots: tuple[int, ...], generation: int) -> tuple[str, tuple[int, ...], int]:
        self.start_calls += 1
        if not slots:
            return ("DONE", (), 1)
        return ("WAITING_INPUT", slots, 1)

    async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
        self.resume_calls += 1
        return ("DONE", selected_slots, 2)

    async def aclose(self) -> bool:
        self.close_calls += 1
        if self._on_close is not None:
            return bool(await self._on_close())
        return True


class _ControlledAuditGraph:
    def __init__(
        self,
        *,
        on_start: Any = None,
        on_resume: Any = None,
        on_close: Any = None,
    ) -> None:
        self._on_start = on_start
        self._on_resume = on_resume
        self._on_close = on_close
        self.start_calls = 0
        self.resume_calls = 0
        self.close_calls = 0
        self.last_start_payload: dict[str, Any] | None = None

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        raw_verdicts: tuple[int, ...],
        has_gap_flags: tuple[bool, ...],
        complete_dims_flags: tuple[bool, ...],
        weak_clue_counts: tuple[int, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        self.start_calls += 1
        self.last_start_payload = {
            "slots": slots,
            "generation": generation,
            "raw_verdicts": raw_verdicts,
            "has_gap_flags": has_gap_flags,
            "complete_dims_flags": complete_dims_flags,
            "weak_clue_counts": weak_clue_counts,
        }
        if self._on_start is not None:
            return await self._on_start(self.last_start_payload)
        pending = tuple(s for s, v in zip(slots, raw_verdicts, strict=True) if v != 0)
        if not pending:
            return ("DONE", (), 1)
        return ("WAITING_INPUT", pending, 1)

    async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
        self.resume_calls += 1
        if self._on_resume is not None:
            return await self._on_resume(selected_slots, action)
        assert self.last_start_payload is not None
        pending = tuple(
            s
            for s, v in zip(
                self.last_start_payload["slots"],
                self.last_start_payload["raw_verdicts"],
                strict=True,
            )
            if v != 0
        )
        if action == "keep_pending":
            return ("DONE", pending, 2)
        return ("CANCELLED", (), 2)

    async def aclose(self) -> bool:
        self.close_calls += 1
        if self._on_close is not None:
            return bool(await self._on_close())
        return True


def _prepare_items(count: int) -> tuple[CandidateSpec, ...]:
    return tuple(
        CandidateSpec(
            slot=i,
            category="pending",
            refs=(CandidateRef(row=i, utterance_id=f"u_{i}"),),
        )
        for i in range(1, count + 1)
    )


def _audit_item(
    slot: int,
    *,
    verdict: str = "verified",
    dimensions: tuple[str, ...] = ALL_DIMS,
    gap_codes: tuple[str, ...] = (),
    weak_clue_count: int = 0,
) -> AuditCandidateSpec:
    return AuditCandidateSpec(
        slot=slot,
        verdict=verdict,  # type: ignore[arg-type]
        dimensions=dimensions,
        old_refs=(AuditDocCitationRef(doc_id="doc_old", chunk_id=f"oc_{slot}"),),
        meeting_refs=(CandidateRef(row=slot, utterance_id=f"u_{slot}"),),
        new_refs=(AuditDocCitationRef(doc_id="doc_new", chunk_id=f"nc_{slot}"),),
        weak_clue_count=weak_clue_count,
        gap_codes=gap_codes,
    )


async def _ok_prep_scope(_s: PrepareScopeRef, _snap: str, _d: float) -> None:
    return None


async def _ok_prep_cand(_s: PrepareScopeRef, _snap: str, _items: tuple[CandidateSpec, ...], _d: float) -> None:
    return None


async def _ok_audit_scope(_s: AuditScopeRef, _snap: str, _d: float) -> None:
    return None


async def _ok_audit_cand(_s: AuditScopeRef, _snap: str, _items: tuple[AuditCandidateSpec, ...], _d: float) -> None:
    return None


def _make_runner(
    *,
    clock: _FakeClock | None = None,
    prep_graph_factory: Any = None,
    audit_graph_factory: Any = None,
    audit_scope_verifier: Any = None,
    audit_candidate_verifier: Any = None,
    audit_enabled: bool = True,
    op_timeout_ms: int = 30_000,
    wait_timeout_ms: int = 120_000,
    terminal_ttl_ms: int = 30_000,
    max_global_active: int = 2,
    max_session_running: int = 1,
) -> AgentTaskRunner:
    return AgentTaskRunner(
        scope_verifier=_ok_prep_scope,
        candidate_verifier=_ok_prep_cand,
        graph_factory=prep_graph_factory or (lambda _g: _ControlledPrepareGraph()),
        audit_scope_verifier=audit_scope_verifier or _ok_audit_scope,
        audit_candidate_verifier=audit_candidate_verifier or _ok_audit_cand,
        audit_graph_factory=audit_graph_factory or (lambda _g: _ControlledAuditGraph()),
        audit_enabled=audit_enabled,
        clock=clock or _FakeClock(),
        op_timeout_ms=op_timeout_ms,
        wait_timeout_ms=wait_timeout_ms,
        terminal_ttl_ms=terminal_ttl_ms,
        max_global_active=max_global_active,
        max_session_running=max_session_running,
    )


def test_w29_56_01_verdict_routing_weak_clues_and_empty_items() -> None:
    """W29-56-01: typed audit payload reclassifies untrusted verified claims, enforces weak clues 3 vs 4 and empty 422."""

    async def _run() -> None:
        graphs: list[_ControlledAuditGraph] = []

        def _make_g(_gen: int) -> _ControlledAuditGraph:
            g = _ControlledAuditGraph()
            graphs.append(g)
            return g

        runner = _make_runner(audit_graph_factory=_make_g)

        # 1. All-verified (all 6 dims, no gaps) -> DONE directly with single aclose().
        t1 = await runner.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        s1 = await runner.submit_audit_candidates(
            session_id=SESS_A,
            task_id=t1.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="verified", weak_clue_count=3),),
        )
        assert s1.state == "DONE"
        assert graphs[-1].close_calls == 1
        assert graphs[-1].last_start_payload == {
            "slots": (1,),
            "generation": 1,
            "raw_verdicts": (0,),
            "has_gap_flags": (False,),
            "complete_dims_flags": (True,),
            "weak_clue_counts": (3,),
        }

        # 2. Mixed: slot 1 incomplete dims claiming verified, slot 2 gap_codes claiming verified,
        #    slot 3 conflict, slot 4 valid verified -> WAITING_INPUT for (1, 2, 3).
        t2 = await runner.create_audit_task(
            session_id=SESS_A, request_id=REQ_2, generation=2, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        s2 = await runner.submit_audit_candidates(
            session_id=SESS_A,
            task_id=t2.task_id,
            generation=2,
            snapshot=SNAP_A,
            items=(
                _audit_item(1, verdict="verified", dimensions=MISSING_DIM),
                _audit_item(2, verdict="verified", gap_codes=("missing_new_clause",)),
                _audit_item(3, verdict="conflict"),
                _audit_item(4, verdict="verified"),
            ),
        )
        assert s2.state == "WAITING_INPUT"
        st2 = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st2.slots == (1, 2, 3)
        assert graphs[-1].last_start_payload is not None
        assert graphs[-1].last_start_payload["raw_verdicts"] == (1, 1, 2, 0)
        assert graphs[-1].last_start_payload["has_gap_flags"] == (False, True, False, False)
        assert graphs[-1].last_start_payload["complete_dims_flags"] == (False, True, True, True)

        # 3. weak_clue_count=4 rejected 422 before hitting graph.
        graphs_before_w4 = len(graphs)
        t3 = await runner.create_audit_task(
            session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_w4:
            await runner.submit_audit_candidates(
                session_id=SESS_B,
                task_id=t3.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="insufficient", weak_clue_count=4),),
            )
        assert exc_w4.value.status_code == 422
        assert exc_w4.value.code is AgentErrorCode.VALIDATION_ERROR
        assert len(graphs) == graphs_before_w4

        # 4. Empty items rejected 422.
        with pytest.raises(AgentError) as exc_empty:
            await runner.submit_audit_candidates(
                session_id=SESS_B,
                task_id=t3.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(),
            )
        assert exc_empty.value.status_code == 422
        assert exc_empty.value.code is AgentErrorCode.VALIDATION_ERROR
        assert len(graphs) == graphs_before_w4

        # 5. Faulty/malicious graph returning DONE when all_clean=False -> 500 INTERNAL_ERROR (FAILED).
        async def _bad_direct_done(_payload: dict[str, Any]) -> tuple[str, tuple[int, ...], int]:
            return ("DONE", (), 1)

        r_bad_done = _make_runner(audit_graph_factory=lambda _g: _ControlledAuditGraph(on_start=_bad_direct_done))
        tb1 = await r_bad_done.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_bd:
            await r_bad_done.submit_audit_candidates(
                session_id=SESS_A,
                task_id=tb1.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="conflict"),),
            )
        assert exc_bd.value.status_code == 500
        assert exc_bd.value.code is AgentErrorCode.INTERNAL_ERROR
        assert (await r_bad_done.get_status(session_id=SESS_A, task_id=tb1.task_id, generation=1)).state == "FAILED"
        await r_bad_done.shutdown()

        # 6. Faulty graph returning WAITING_INPUT with empty out_slots=() -> 500 INTERNAL_ERROR (FAILED).
        async def _bad_empty_wait(_payload: dict[str, Any]) -> tuple[str, tuple[int, ...], int]:
            return ("WAITING_INPUT", (), 1)

        r_bad_wait = _make_runner(audit_graph_factory=lambda _g: _ControlledAuditGraph(on_start=_bad_empty_wait))
        tb2 = await r_bad_wait.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_bw:
            await r_bad_wait.submit_audit_candidates(
                session_id=SESS_A,
                task_id=tb2.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="insufficient"),),
            )
        assert exc_bw.value.status_code == 500
        assert exc_bw.value.code is AgentErrorCode.INTERNAL_ERROR
        assert (await r_bad_wait.get_status(session_id=SESS_A, task_id=tb2.task_id, generation=1)).state == "FAILED"
        await r_bad_wait.shutdown()

        await runner.shutdown()

    asyncio.run(_run())


@pytest.mark.skipif(not HAS_LANGGRAPH, reason="langgraph optional runtime not installed in current test env")
def test_w29_56_01_real_audit_graph_session_adapter_smoke() -> None:
    """Smoke test real AuditGraphSession matches AuditGraphHandle protocol via migrated runner."""
    from app.agent.audit import AuditGraphSession

    async def _run() -> None:
        runner = _make_runner(audit_graph_factory=lambda gen: AuditGraphSession(gen))
        t1 = await runner.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        s1 = await runner.submit_audit_candidates(
            session_id=SESS_A,
            task_id=t1.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(
                _audit_item(1, verdict="verified", dimensions=MISSING_DIM),
                _audit_item(2, verdict="verified"),
            ),
        )
        assert s1.state == "WAITING_INPUT"
        st = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert st.pause_id is not None
        assert st.slots == (1,)
        res = await runner.resume_audit_task(
            session_id=SESS_A,
            task_id=t1.task_id,
            generation=1,
            snapshot=SNAP_A,
            pause_id=st.pause_id,
            action="keep_pending",
        )
        assert res.state == "DONE"
        assert res.action == "keep_pending"
        assert res.pending_slots == (1,)
        await runner.shutdown()

    asyncio.run(_run())


def test_w29_56_02_resume_actions_stale_and_zero_reread_on_cancel() -> None:
    """W29-56-02: keep_pending preserves pending_slots; source stale/mismatch -> 409 AGENT_STALE; reselect/cancel 0 re-reads."""

    async def _run() -> None:
        scope_reads = 0
        fail_stale = False

        async def _scope_ver(_s: AuditScopeRef, _snap: str, _d: float) -> None:
            nonlocal scope_reads
            scope_reads += 1
            if fail_stale:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        a_graphs_w2: list[_ControlledAuditGraph] = []

        def _make_ag_w2(_g: int) -> _ControlledAuditGraph:
            g = _ControlledAuditGraph()
            a_graphs_w2.append(g)
            return g

        runner = _make_runner(audit_scope_verifier=_scope_ver, audit_graph_factory=_make_ag_w2)

        # 1. keep_pending returns DONE with exact pending_slots; terminal GET hides ticket/slots.
        t1 = await runner.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        # M3: submit_audit_candidates snapshot mismatch -> 409 AGENT_STALE; same snapshot wrong gen -> 409 AGENT_CONFLICT.
        with pytest.raises(AgentError) as exc_sub_snap:
            await runner.submit_audit_candidates(
                session_id=SESS_A,
                task_id=t1.task_id,
                generation=1,
                snapshot=SNAP_B,
                items=(_audit_item(1, verdict="conflict"),),
            )
        assert exc_sub_snap.value.status_code == 409
        assert exc_sub_snap.value.code is AgentErrorCode.AGENT_STALE
        with pytest.raises(AgentError) as exc_sub_gen:
            await runner.submit_audit_candidates(
                session_id=SESS_A,
                task_id=t1.task_id,
                generation=99,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="conflict"),),
            )
        assert exc_sub_gen.value.status_code == 409
        assert exc_sub_gen.value.code is AgentErrorCode.AGENT_CONFLICT
        await runner.submit_audit_candidates(
            session_id=SESS_A,
            task_id=t1.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="conflict"), _audit_item(2, verdict="verified")),
        )
        st1 = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert st1.pause_id is not None

        # Disallowed actions -> 422 without consuming ticket.
        for bad in ("accept", "force_confirm", "ignore_conflict", ""):
            with pytest.raises(AgentError) as exc_bad:
                await runner.resume_audit_task(
                    session_id=SESS_A,
                    task_id=t1.task_id,
                    generation=1,
                    snapshot=SNAP_A,
                    pause_id=st1.pause_id,
                    action=bad,
                )
            assert exc_bad.value.status_code == 422

        # Snapshot mismatch -> 409 AGENT_STALE; gen mismatch (same snapshot) -> 409 AGENT_CONFLICT.
        with pytest.raises(AgentError) as exc_snap:
            await runner.resume_audit_task(
                session_id=SESS_A,
                task_id=t1.task_id,
                generation=1,
                snapshot=SNAP_B,
                pause_id=st1.pause_id,
                action="keep_pending",
            )
        assert exc_snap.value.status_code == 409
        assert exc_snap.value.code is AgentErrorCode.AGENT_STALE

        with pytest.raises(AgentError) as exc_gen:
            await runner.resume_audit_task(
                session_id=SESS_A,
                task_id=t1.task_id,
                generation=99,
                snapshot=SNAP_A,
                pause_id=st1.pause_id,
                action="keep_pending",
            )
        assert exc_gen.value.status_code == 409
        assert exc_gen.value.code is AgentErrorCode.AGENT_CONFLICT

        reads_before = scope_reads
        r1 = await runner.resume_audit_task(
            session_id=SESS_A,
            task_id=t1.task_id,
            generation=1,
            snapshot=SNAP_A,
            pause_id=st1.pause_id,
            action="keep_pending",
        )
        assert scope_reads == reads_before + 1
        assert r1.state == "DONE"
        assert r1.action == "keep_pending"
        assert r1.pending_slots == (1,)
        term1 = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert term1.state == "DONE"
        assert term1.pause_id is None
        assert term1.slots is None

        # 2. Source changes before keep_pending -> 409 AGENT_STALE, task transitions STALE.
        t2 = await runner.create_audit_task(
            session_id=SESS_A, request_id=REQ_2, generation=2, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_audit_candidates(
            session_id=SESS_A,
            task_id=t2.task_id,
            generation=2,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        st2 = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st2.pause_id is not None
        fail_stale = True
        with pytest.raises(AgentError) as exc_stale:
            await runner.resume_audit_task(
                session_id=SESS_A,
                task_id=t2.task_id,
                generation=2,
                snapshot=SNAP_A,
                pause_id=st2.pause_id,
                action="keep_pending",
            )
        assert exc_stale.value.status_code == 409
        assert exc_stale.value.code is AgentErrorCode.AGENT_STALE
        assert a_graphs_w2[-1].resume_calls == 0
        assert (await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)).state == "STALE"
        fail_stale = False

        # 3. reselect & cancel return CANCELLED with pending_slots=() and 0 source re-reads.
        for idx, act in enumerate(("reselect", "cancel"), start=3):
            req = f"{idx:032x}"
            tk = await runner.create_audit_task(
                session_id=SESS_B, request_id=req, generation=idx, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
            await runner.submit_audit_candidates(
                session_id=SESS_B,
                task_id=tk.task_id,
                generation=idx,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="insufficient"),),
            )
            stk = await runner.get_status(session_id=SESS_B, task_id=tk.task_id, generation=idx)
            assert stk.pause_id is not None
            before = scope_reads
            rk = await runner.resume_audit_task(
                session_id=SESS_B,
                task_id=tk.task_id,
                generation=idx,
                snapshot=SNAP_A,
                pause_id=stk.pause_id,
                action=act,
            )
            assert scope_reads == before  # 0 re-reads!
            assert a_graphs_w2[-1].close_calls == 1
            assert rk.state == "CANCELLED"
            assert rk.action == act
            assert rk.pending_slots == ()

        await runner.shutdown()

    asyncio.run(_run())


def test_w29_56_03_mixed_prepare_audit_dedup_replace_quota_and_429_preserves_ticket() -> None:
    """W29-56-03: prepare+audit share dedup/gen/replacement/quota; cross-kind misuse 422; 429 preserves pause_id/deadline."""

    async def _run() -> None:
        clock = _FakeClock()
        p_close_started = asyncio.Event()
        p_close_release = asyncio.Event()
        p_graphs: list[_ControlledPrepareGraph] = []
        a_graphs: list[_ControlledAuditGraph] = []

        async def _block_first_p_close() -> bool:
            if len(p_graphs) == 1:
                p_close_started.set()
                await p_close_release.wait()
            return True

        def _make_pg(_g: int) -> _ControlledPrepareGraph:
            g = _ControlledPrepareGraph(on_close=_block_first_p_close)
            p_graphs.append(g)
            return g

        def _make_ag(_g: int) -> _ControlledAuditGraph:
            g = _ControlledAuditGraph()
            a_graphs.append(g)
            return g

        runner = _make_runner(
            clock=clock,
            prep_graph_factory=_make_pg,
            audit_graph_factory=_make_ag,
            max_global_active=2,
            max_session_running=1,
        )

        # Create prepare in SESS_A (gen 1) and audit in SESS_B (gen 1) -> global quota 2/2 full.
        tp = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=PREPARE_SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=tp.task_id, generation=1, snapshot=SNAP_A, items=_prepare_items(1)
        )
        ta = await runner.create_audit_task(
            session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_audit_candidates(
            session_id=SESS_B,
            task_id=ta.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )

        # Same (session, request_id) cross-kind -> 409 AGENT_CONFLICT.
        with pytest.raises(AgentError) as exc_ck_dup:
            await runner.create_audit_task(
                session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_ck_dup.value.status_code == 409
        assert exc_ck_dup.value.code is AgentErrorCode.AGENT_CONFLICT

        # Same generation different request_id cross-kind -> 409 AGENT_CONFLICT.
        with pytest.raises(AgentError) as exc_ck_gen:
            await runner.create_audit_task(
                session_id=SESS_A, request_id=REQ_2, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_ck_gen.value.status_code == 409
        assert exc_ck_gen.value.code is AgentErrorCode.AGENT_CONFLICT

        # Shared global quota (no per-kind doubling): SESS_C audit gets 429.
        with pytest.raises(AgentError) as exc_cap:
            await runner.create_audit_task(
                session_id=SESS_C, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_cap.value.status_code == 429
        assert exc_cap.value.code is AgentErrorCode.AGENT_CAPACITY

        # Cross-kind submit/resume misuse -> 422.
        st_p = await runner.get_status(session_id=SESS_A, task_id=tp.task_id, generation=1)
        st_a = await runner.get_status(session_id=SESS_B, task_id=ta.task_id, generation=1)
        assert st_p.pause_id is not None and st_a.pause_id is not None

        with pytest.raises(AgentError) as exc_mis1:
            await runner.submit_audit_candidates(
                session_id=SESS_A, task_id=tp.task_id, generation=1, snapshot=SNAP_A, items=(_audit_item(1),)
            )
        assert exc_mis1.value.status_code == 422
        with pytest.raises(AgentError) as exc_mis1b:
            await runner.submit_candidates(
                session_id=SESS_B, task_id=ta.task_id, generation=1, snapshot=SNAP_A, items=_prepare_items(1)
            )
        assert exc_mis1b.value.status_code == 422
        with pytest.raises(AgentError) as exc_mis2:
            await runner.resume_audit_task(
                session_id=SESS_A,
                task_id=tp.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_p.pause_id,
                action="keep_pending",
            )
        assert exc_mis2.value.status_code == 422
        with pytest.raises(AgentError) as exc_mis3:
            await runner.resume_task(
                session_id=SESS_B,
                task_id=ta.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_a.pause_id,
                selected_slots=(1,),
            )
        assert exc_mis3.value.status_code == 422

        # Higher-gen audit replacing prepare in SESS_A waits on prepare aclose(); SESS_B untouched.
        replace_task = asyncio.create_task(
            runner.create_audit_task(
                session_id=SESS_A, request_id=REQ_2, generation=2, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        )
        await p_close_started.wait()
        assert not replace_task.done()
        assert (await runner.get_status(session_id=SESS_B, task_id=ta.task_id, generation=1)).state == "WAITING_INPUT"
        p_close_release.set()
        ta2 = await replace_task
        assert ta2.generation == 2
        assert (await runner.get_status(session_id=SESS_A, task_id=tp.task_id, generation=1)).state == "CANCELLED"

        # 429 during audit resume preserves pause_id and wait_deadline_ms (no renewal, no consumption).
        clock.advance_ms(5_000)
        before_st = await runner.get_status(session_id=SESS_B, task_id=ta.task_id, generation=1)
        assert before_st.pause_id == st_a.pause_id
        assert before_st.remaining_ms == 115_000

        runner._max_session_running = 0
        with pytest.raises(AgentError) as exc_r429:
            await runner.resume_audit_task(
                session_id=SESS_B,
                task_id=ta.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_a.pause_id,
                action="keep_pending",
            )
        assert exc_r429.value.status_code == 429
        assert exc_r429.value.code is AgentErrorCode.AGENT_CAPACITY

        clock.advance_ms(5_000)
        after_st = await runner.get_status(session_id=SESS_B, task_id=ta.task_id, generation=1)
        assert after_st.pause_id == st_a.pause_id
        assert after_st.remaining_ms == 110_000  # Not renewed!

        runner._max_session_running = 1
        res_ok = await runner.resume_audit_task(
            session_id=SESS_B,
            task_id=ta.task_id,
            generation=1,
            snapshot=SNAP_A,
            pause_id=st_a.pause_id,
            action="keep_pending",
        )
        assert res_ok.state == "DONE"
        assert res_ok.pending_slots == (1,)

        # Reverse replacement: higher-gen prepare replacing audit in SESS_A waits on audit aclose().
        a_close_started = asyncio.Event()
        a_close_release = asyncio.Event()
        r_rev = _make_runner(
            audit_graph_factory=lambda _g: _ControlledAuditGraph(
                on_close=lambda: _block_ev(a_close_started, a_close_release)
            )
        )

        async def _block_ev(started: asyncio.Event, release: asyncio.Event) -> bool:
            started.set()
            await release.wait()
            return True

        ta_rev = await r_rev.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_rev.submit_audit_candidates(
            session_id=SESS_A,
            task_id=ta_rev.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        rep_prep = asyncio.create_task(
            r_rev.create_task(
                session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=PREPARE_SCOPE_A, snapshot=SNAP_A
            )
        )
        await a_close_started.wait()
        assert not rep_prep.done()
        a_close_release.set()
        tp_rev = await rep_prep
        assert tp_rev.generation == 2
        assert (await r_rev.get_status(session_id=SESS_A, task_id=ta_rev.task_id, generation=1)).state == "CANCELLED"
        await r_rev.shutdown()

        await runner.shutdown()

    asyncio.run(_run())


def test_w29_56_04_timeout_cleanup_fail_closed_eviction_and_r2_l2() -> None:
    """W29-56-04: hung audit start/resume -> 504 AGENT_TIMEOUT; aclose False/exc -> 503 fail-closed; C4 silent eviction; R2-L2."""

    async def _run() -> None:
        # 1. Hung audit graph.start() and graph.resume() actively cancelled -> 504 AGENT_TIMEOUT.
        never = asyncio.Event()

        async def _hang_start(_payload: dict[str, Any]) -> tuple[str, tuple[int, ...], int]:
            await never.wait()
            return ("DONE", (), 1)

        r_start_to = _make_runner(
            clock=time.monotonic,
            audit_graph_factory=lambda _g: _ControlledAuditGraph(on_start=_hang_start),
            op_timeout_ms=100,
        )
        ts = await r_start_to.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        t0 = time.monotonic()
        with pytest.raises(AgentError) as exc_sto:
            await r_start_to.submit_audit_candidates(
                session_id=SESS_A,
                task_id=ts.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="verified"),),
            )
        assert time.monotonic() - t0 < 2.0
        assert exc_sto.value.status_code == 504
        assert exc_sto.value.code is AgentErrorCode.AGENT_TIMEOUT
        gs = await r_start_to.get_status(session_id=SESS_A, task_id=ts.task_id, generation=1)
        assert gs.state == "EXPIRED" and gs.pause_id is None and gs.slots is None
        await r_start_to.shutdown()

        async def _hang_res(_sel: tuple[int, ...], _act: str) -> tuple[str, tuple[int, ...], int]:
            await never.wait()
            return ("DONE", (1,), 2)

        r_res_to = _make_runner(
            clock=time.monotonic,
            audit_graph_factory=lambda _g: _ControlledAuditGraph(on_resume=_hang_res),
            op_timeout_ms=100,
        )
        tr = await r_res_to.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_res_to.submit_audit_candidates(
            session_id=SESS_A,
            task_id=tr.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        p_tr = await r_res_to.get_status(session_id=SESS_A, task_id=tr.task_id, generation=1)
        assert p_tr.pause_id is not None
        t0 = time.monotonic()
        with pytest.raises(AgentError) as exc_rto:
            await r_res_to.resume_audit_task(
                session_id=SESS_A,
                task_id=tr.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=p_tr.pause_id,
                action="keep_pending",
            )
        assert time.monotonic() - t0 < 2.0
        assert exc_rto.value.status_code == 504
        assert exc_rto.value.code is AgentErrorCode.AGENT_TIMEOUT
        gr = await r_res_to.get_status(session_id=SESS_A, task_id=tr.task_id, generation=1)
        assert gr.state == "EXPIRED" and gr.pause_id is None and gr.slots is None
        await r_res_to.shutdown()

        # 2. aclose() returning False on submit(all_clean=True) -> 503, GET=FAILED (M1), slot retained, runner disabled.
        cf_graphs: list[_ControlledAuditGraph] = []

        async def _close_false() -> bool:
            return False

        def _make_cf(_g: int) -> _ControlledAuditGraph:
            g = _ControlledAuditGraph(on_close=_close_false)
            cf_graphs.append(g)
            return g

        r_cf = _make_runner(audit_graph_factory=_make_cf)
        tcf = await r_cf.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_cf:
            await r_cf.submit_audit_candidates(
                session_id=SESS_A,
                task_id=tcf.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="verified"),),
            )
        assert exc_cf.value.status_code == 503
        assert exc_cf.value.code is AgentErrorCode.AGENT_UNAVAILABLE
        assert (await r_cf.get_status(session_id=SESS_A, task_id=tcf.task_id, generation=1)).state == "FAILED"
        assert cf_graphs[-1].close_calls == 1
        assert r_cf.failure_counts["cleanup_failed"] == 1
        assert r_cf.is_disabled is True
        assert r_cf.active_count == 1
        with pytest.raises(AgentError) as exc_cf2:
            await r_cf.create_audit_task(
                session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_cf2.value.status_code == 503
        await r_cf.shutdown()

        # 3. aclose() raising exception with secret sentinel on resume(keep_pending) -> 503, GET=FAILED (M1), zero leak.
        cb_graphs: list[_ControlledAuditGraph] = []

        async def _close_boom() -> bool:
            raise RuntimeError("SECRET_TRANSCRIPT_BODY_NEVER_LEAK")

        def _make_cb(_g: int) -> _ControlledAuditGraph:
            g = _ControlledAuditGraph(on_close=_close_boom)
            cb_graphs.append(g)
            return g

        r_cb = _make_runner(audit_graph_factory=_make_cb)
        tcb = await r_cb.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_cb.submit_audit_candidates(
            session_id=SESS_A,
            task_id=tcb.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        st_cb = await r_cb.get_status(session_id=SESS_A, task_id=tcb.task_id, generation=1)
        assert st_cb.pause_id is not None
        with pytest.raises(AgentError) as exc_cb:
            await r_cb.resume_audit_task(
                session_id=SESS_A,
                task_id=tcb.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_cb.pause_id,
                action="keep_pending",
            )
        assert exc_cb.value.status_code == 503
        assert "SECRET_TRANSCRIPT_BODY" not in exc_cb.value.message
        assert "SECRET_TRANSCRIPT_BODY" not in str(exc_cb.value.to_payload())
        assert (await r_cb.get_status(session_id=SESS_A, task_id=tcb.task_id, generation=1)).state == "FAILED"
        assert cb_graphs[-1].close_calls == 1
        assert r_cb.failure_counts["cleanup_failed"] == 1
        assert r_cb.is_disabled is True
        assert r_cb.active_count == 1
        with pytest.raises(AgentError) as exc_cb2:
            await r_cb.create_audit_task(
                session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_cb2.value.status_code == 503
        await r_cb.shutdown()

        # 3a. aclose() returning False on resume(cancel) -> 503, slot retained, runner disabled.
        r_cc = _make_runner(audit_graph_factory=lambda _g: _ControlledAuditGraph(on_close=_close_false))
        tcc = await r_cc.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_cc.submit_audit_candidates(
            session_id=SESS_A,
            task_id=tcc.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        st_cc = await r_cc.get_status(session_id=SESS_A, task_id=tcc.task_id, generation=1)
        assert st_cc.pause_id is not None
        with pytest.raises(AgentError) as exc_cc:
            await r_cc.resume_audit_task(
                session_id=SESS_A,
                task_id=tcc.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_cc.pause_id,
                action="cancel",
            )
        assert exc_cc.value.status_code == 503
        assert (await r_cc.get_status(session_id=SESS_A, task_id=tcc.task_id, generation=1)).state == "CANCELLED"
        assert r_cc.failure_counts["cleanup_failed"] == 1
        assert r_cc.is_disabled is True
        assert r_cc.active_count == 1
        await r_cc.shutdown()

        # 3b. M1 in-flight: GET while DONE aclose() is still pending reports RUNNING (never prematurely DONE).
        inf_started = asyncio.Event()
        inf_release = asyncio.Event()

        async def _close_wait() -> bool:
            inf_started.set()
            await inf_release.wait()
            return True

        r_inf = _make_runner(audit_graph_factory=lambda _g: _ControlledAuditGraph(on_close=_close_wait))
        tinf = await r_inf.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        sub_inf = asyncio.create_task(
            r_inf.submit_audit_candidates(
                session_id=SESS_A,
                task_id=tinf.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="verified"),),
            )
        )
        await inf_started.wait()
        assert (await r_inf.get_status(session_id=SESS_A, task_id=tinf.task_id, generation=1)).state == "RUNNING"
        inf_release.set()
        assert (await sub_inf).state == "DONE"
        assert (await r_inf.get_status(session_id=SESS_A, task_id=tinf.task_id, generation=1)).state == "DONE"
        await r_inf.shutdown()

        # 3c. M2: failed cleanup of an expired task in SESS_B stops create and submit in SESS_A with 503.
        m2_clock = _FakeClock()
        m2_starts = 0

        class _M2Graph(_ControlledAuditGraph):
            def __init__(self, fail_close: bool) -> None:
                super().__init__()
                self._fail_close = fail_close

            async def start(self, **kwargs: Any) -> tuple[str, tuple[int, ...], int]:
                nonlocal m2_starts
                m2_starts += 1
                return await super().start(**kwargs)

            async def aclose(self) -> bool:
                self.close_calls += 1
                return not self._fail_close

        m2_flags = iter([True, False, False])
        r_m2 = _make_runner(
            clock=m2_clock,
            audit_graph_factory=lambda _g: _M2Graph(next(m2_flags)),
            wait_timeout_ms=10_000,
        )
        tb = await r_m2.create_audit_task(
            session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_m2.submit_audit_candidates(
            session_id=SESS_B,
            task_id=tb.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        # Expire SESS_B task without triggering prune yet; create SESS_A task before expiry.
        ta_m2 = await r_m2.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        m2_clock.advance_ms(11_000)
        starts_before = m2_starts
        with pytest.raises(AgentError) as exc_m2_sub:
            await r_m2.submit_audit_candidates(
                session_id=SESS_A,
                task_id=ta_m2.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1, verdict="verified"),),
            )
        assert exc_m2_sub.value.status_code == 503
        assert m2_starts == starts_before
        assert r_m2.is_disabled is True
        await r_m2.shutdown()

        # M2 create path:
        m2c_clock = _FakeClock()
        r_m2c = _make_runner(
            clock=m2c_clock,
            audit_graph_factory=lambda _g: _ControlledAuditGraph(on_close=_close_false),
            wait_timeout_ms=10_000,
        )
        tb_c = await r_m2c.create_audit_task(
            session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_m2c.submit_audit_candidates(
            session_id=SESS_B,
            task_id=tb_c.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="insufficient"),),
        )
        m2c_clock.advance_ms(11_000)
        with pytest.raises(AgentError) as exc_m2_cr:
            await r_m2c.create_audit_task(
                session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
            )
        assert exc_m2_cr.value.status_code == 503
        assert r_m2c.is_disabled is True
        assert all(rec.state is not TaskState.CREATED for rec in r_m2c._tasks.values())
        await r_m2c.shutdown()

        # 4. C4 silent retention eviction across mixed prepare + audit tasks.
        r_ev = _make_runner(clock=time.monotonic, terminal_ttl_ms=50)
        tp = await r_ev.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=PREPARE_SCOPE_A, snapshot=SNAP_A
        )
        await r_ev.submit_candidates(
            session_id=SESS_A, task_id=tp.task_id, generation=1, snapshot=SNAP_A, items=()
        )
        ta = await r_ev.create_audit_task(
            session_id=SESS_B, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        await r_ev.submit_audit_candidates(
            session_id=SESS_B,
            task_id=ta.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=(_audit_item(1, verdict="verified"),),
        )
        assert r_ev.retained_count == 2
        assert r_ev.session_index_count == 2
        await asyncio.sleep(0.15)
        assert r_ev.retained_count == 0
        assert r_ev.dedup_count == 0
        assert r_ev.session_index_count == 0
        assert r_ev.active_timer_count == 0
        await r_ev.shutdown()

        # 5. R2-L2: CancelledError during candidate_verify_fn transitions to CANCELLED immediately.
        entered = asyncio.Event()

        async def _block_cand(_s: AuditScopeRef, _snap: str, _i: Any, _d: float) -> None:
            entered.set()
            await never.wait()

        r_c = _make_runner(audit_candidate_verifier=_block_cand)
        tc = await r_c.create_audit_task(
            session_id=SESS_A, request_id=REQ_1, generation=1, scope=AUDIT_SCOPE_A, snapshot=SNAP_A
        )
        sub_task = asyncio.create_task(
            r_c.submit_audit_candidates(
                session_id=SESS_A,
                task_id=tc.task_id,
                generation=1,
                snapshot=SNAP_A,
                items=(_audit_item(1),),
            )
        )
        await entered.wait()
        sub_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await sub_task
        assert r_c.active_count == 0
        assert (await r_c.get_status(session_id=SESS_A, task_id=tc.task_id, generation=1)).state == "CANCELLED"
        await r_c.shutdown()

    asyncio.run(_run())


def test_w29_56_04_disabled_audit_never_imports_audit_module() -> None:
    """W28-only lazy import guard: audit_enabled=False returns 404 without importing app.agent.audit."""
    backend_dir = str(Path(__file__).resolve().parents[1])
    code = f"""
import asyncio, sys
sys.path.insert(0, {backend_dir!r})
from app.agent.runner import AgentTaskRunner
from app.agent.state import AgentError, AuditCandidateSpec, AuditDocCitationRef, AuditDocRef, AuditScopeRef, CandidateRef, PrepareScopeRef

async def ok_scope(s, snap, d): return None
async def ok_cand(s, snap, items, d): return None
class G:
    async def start(self, *, slots, generation): return ("DONE", (), 1)
    async def resume(self, *, selected_slots, action): return ("DONE", (), 2)
    async def aclose(self): return True

async def main():
    r = AgentTaskRunner(scope_verifier=ok_scope, candidate_verifier=ok_cand, graph_factory=lambda _g: G(), audit_enabled=False)
    scope = AuditScopeRef(kb_id="kb", old_doc=AuditDocRef("o", "1"), meeting=PrepareScopeRef("m", 0), new_doc=AuditDocRef("n", "2"))
    item = AuditCandidateSpec(
        slot=1, verdict="verified",
        dimensions=("subject", "action", "condition", "metric", "polarity", "sequence"),
        old_refs=(AuditDocCitationRef("o", "c1"),),
        meeting_refs=(CandidateRef(1, "u1"),),
        new_refs=(AuditDocCitationRef("n", "c2"),),
        weak_clue_count=0, gap_codes=(),
    )
    for coro in (
        r.create_audit_task(session_id="a"*32, request_id="1"*32, generation=1, scope=scope, snapshot="9"*64),
        r.submit_audit_candidates(session_id="a"*32, task_id="2"*32, generation=1, snapshot="9"*64, items=(item,)),
        r.resume_audit_task(session_id="a"*32, task_id="2"*32, generation=1, snapshot="9"*64, pause_id="3"*32, action="keep_pending"),
    ):
        try:
            await coro
        except AgentError as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError("expected 404")
    assert "app.agent.audit" not in sys.modules, "app.agent.audit must not be imported when disabled"

asyncio.run(main())
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
