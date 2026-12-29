"""Wave 29.5 Batch III tests for M29-BE-502 (W29-55-01 .. W29-55-04).

Covers shared lifecycle extraction and prepare migration (audit stays on original path in BE-502):
- W29-55-01: concurrent identical create dedup (single slot reservation), post-submit replay 409,
  same request_id with mismatched params 409 while original task remains untouched.
- W29-55-02: empty candidates -> DONE directly; 6 candidates -> repeated GET keeps ticket with
  decreasing remaining_ms, single winning resume returns (1, 6), replay returns 409; empty select
  cancels without source re-read; terminal GET never exposes pause_id or slots.
- W29-55-03: concurrent resume barrier + cancel insertion (<=1 claim); blocked old graph aclose()
  holds slot and delays new 201; failed old aclose() disables runner (503) without creating new task;
  two-session global quota isolation.
- W29-55-04: exact 30s active, 120s wait (polling does not renew), and 30s resume boundaries;
  hung graph.start() / graph.resume() actively cancelled with 504 AGENT_TIMEOUT (U4 / W295-C33);
  failed cleanup retains slot and disables runner; silent post-retention eviction cleans task,
  dedup, timers, and idle session high-water index (C4 / W295-C35).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.agent.runner import AgentTaskRunner
from app.agent.state import (
    AgentError,
    AgentErrorCode,
    CandidateRef,
    CandidateSpec,
    PrepareScopeRef,
    TaskState,
)

SESS_A = "a" * 32
SESS_B = "b" * 32
SESS_C = "c" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
SNAP_A = "9" * 64
SNAP_B = "8" * 64
SCOPE_A = PrepareScopeRef(meeting_id="mtg_w295_01", offset=0)
SCOPE_B = PrepareScopeRef(meeting_id="mtg_w295_02", offset=50)


class _FakeClock:
    def __init__(self, start_s: float = 100.0) -> None:
        self.now_s = start_s

    def __call__(self) -> float:
        return self.now_s

    def advance_ms(self, delta_ms: float) -> None:
        self.now_s += delta_ms / 1000.0


class _ControlledGraph:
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

    async def start(self, *, slots: tuple[int, ...], generation: int) -> tuple[str, tuple[int, ...], int]:
        self.start_calls += 1
        if self._on_start is not None:
            return await self._on_start(slots, generation)
        if not slots:
            return ("DONE", (), 1)
        return ("WAITING_INPUT", slots, 1)

    async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
        self.resume_calls += 1
        if self._on_resume is not None:
            return await self._on_resume(selected_slots, action)
        if action == "cancel" or not selected_slots:
            return ("CANCELLED", (), 2)
        return ("DONE", selected_slots, 2)

    async def aclose(self) -> bool:
        self.close_calls += 1
        if self._on_close is not None:
            return await self._on_close()
        return True


def _candidates(count: int) -> tuple[CandidateSpec, ...]:
    return tuple(
        CandidateSpec(
            slot=i,
            category="pending",
            refs=(CandidateRef(row=0, utterance_id=f"u_{i}"),),
        )
        for i in range(1, count + 1)
    )


def test_w29_55_01_concurrent_dedup_post_submit_replay_and_param_mismatch() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        entered = asyncio.Event()
        release = asyncio.Event()
        verify_calls = 0

        async def _scope_verifier(_scope: Any, _snap: str, _deadline: float) -> None:
            nonlocal verify_calls
            verify_calls += 1
            entered.set()
            await release.wait()

        async def _cand_verifier(_scope: Any, _snap: str, _items: Any, _deadline: float) -> None:
            return None

        graph = _ControlledGraph()
        runner = AgentTaskRunner(
            scope_verifier=_scope_verifier,
            candidate_verifier=_cand_verifier,
            graph_factory=lambda _gen: graph,
            clock=clock,
        )

        # Concurrent identical create requests hit scope-verify barrier -> single reservation.
        t1 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A,
                request_id=REQ_1,
                kind="prepare",
                generation=1,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        )
        await entered.wait()
        t2 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A,
                request_id=REQ_1,
                kind="prepare",
                generation=1,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        )
        await asyncio.sleep(0)
        assert runner.active_count == 1
        assert verify_calls == 1
        release.set()

        r1, r2 = await asyncio.gather(t1, t2)
        assert r1.task_id == r2.task_id
        assert {r1.replayed, r2.replayed} == {False, True}

        # Same request_id with different params -> 409 AGENT_CONFLICT, original task stays RUNNING.
        for bad_kwargs in (
            dict(generation=1, scope=SCOPE_A, snapshot=SNAP_B),
            dict(generation=1, scope=SCOPE_B, snapshot=SNAP_A),
            dict(generation=2, scope=SCOPE_A, snapshot=SNAP_A),
        ):
            with pytest.raises(AgentError) as exc_info:
                await runner.create_task(
                    session_id=SESS_A,
                    request_id=REQ_1,
                    kind="prepare",
                    **bad_kwargs,
                )
            assert exc_info.value.status_code == 409
            assert exc_info.value.code is AgentErrorCode.AGENT_CONFLICT

        st = await runner.get_status(session_id=SESS_A, task_id=r1.task_id, generation=1)
        assert st.state == "RUNNING"

        # After submit_candidates, replay returns 409 AGENT_CONFLICT without affecting task.
        sub = await runner.submit_candidates(
            session_id=SESS_A,
            task_id=r1.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=_candidates(1),
        )
        assert sub.state == "WAITING_INPUT"
        with pytest.raises(AgentError) as exc_replay:
            await runner.create_task(
                session_id=SESS_A,
                request_id=REQ_1,
                kind="prepare",
                generation=1,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        assert exc_replay.value.status_code == 409
        assert exc_replay.value.code is AgentErrorCode.AGENT_CONFLICT
        st_after = await runner.get_status(session_id=SESS_A, task_id=r1.task_id, generation=1)
        assert st_after.state == "WAITING_INPUT"

        await runner.shutdown()

    asyncio.run(_run())


def test_w29_55_02_empty_candidates_select_1_and_6_empty_cancel_and_terminal_get() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        scope_calls = 0

        async def _scope_verifier(_scope: Any, _snap: str, _deadline: float) -> None:
            nonlocal scope_calls
            scope_calls += 1

        async def _cand_verifier(_scope: Any, _snap: str, _items: Any, _deadline: float) -> None:
            return None

        graphs = [_ControlledGraph(), _ControlledGraph(), _ControlledGraph()]
        g_idx = 0

        def _factory(_gen: int) -> _ControlledGraph:
            nonlocal g_idx
            g = graphs[g_idx]
            g_idx += 1
            return g

        runner = AgentTaskRunner(
            scope_verifier=_scope_verifier,
            candidate_verifier=_cand_verifier,
            graph_factory=_factory,
            clock=clock,
        )

        # 1. Empty candidates -> DONE immediately, single cleanup, terminal GET has no ticket/slots.
        t_empty = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        s_empty = await runner.submit_candidates(
            session_id=SESS_A, task_id=t_empty.task_id, generation=1, snapshot=SNAP_A, items=()
        )
        assert s_empty.state == "DONE"
        assert graphs[0].close_calls == 1
        g_empty = await runner.get_status(session_id=SESS_A, task_id=t_empty.task_id, generation=1)
        assert g_empty.to_dict() == {"task_id": t_empty.task_id, "generation": 1, "state": "DONE"}

        # 2. 6 candidates -> polling keeps pause_id with decreasing remaining_ms; resume (1, 6) wins once.
        t_six = await runner.create_task(
            session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t_six.task_id, generation=2, snapshot=SNAP_A, items=_candidates(6)
        )
        p1 = await runner.get_status(session_id=SESS_A, task_id=t_six.task_id, generation=2)
        assert p1.state == "WAITING_INPUT" and p1.pause_id is not None and p1.slots == (1, 2, 3, 4, 5, 6)
        clock.advance_ms(5_000)
        p2 = await runner.get_status(session_id=SESS_A, task_id=t_six.task_id, generation=2)
        assert p2.state == "WAITING_INPUT" and p2.pause_id == p1.pause_id
        assert p2.remaining_ms is not None and p1.remaining_ms is not None and p2.remaining_ms < p1.remaining_ms

        res_ok = await runner.resume_task(
            session_id=SESS_A,
            task_id=t_six.task_id,
            generation=2,
            snapshot=SNAP_A,
            pause_id=p1.pause_id,
            selected_slots=(1, 6),
        )
        assert res_ok.state == "DONE" and res_ok.selected_slots == (1, 6)
        assert graphs[1].close_calls == 1

        # Second resume with same pause_id -> 409; terminal GET omits ticket & slots.
        with pytest.raises(AgentError) as exc_dup:
            await runner.resume_task(
                session_id=SESS_A,
                task_id=t_six.task_id,
                generation=2,
                snapshot=SNAP_A,
                pause_id=p1.pause_id,
                selected_slots=(1, 6),
            )
        assert exc_dup.value.status_code == 409
        g_done = await runner.get_status(session_id=SESS_A, task_id=t_six.task_id, generation=2)
        assert g_done.to_dict() == {"task_id": t_six.task_id, "generation": 2, "state": "DONE"}

        # 3. Empty selection cancels immediately without re-reading source.
        t_cancel = await runner.create_task(
            session_id=SESS_A, request_id=REQ_3, kind="prepare", generation=3, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t_cancel.task_id, generation=3, snapshot=SNAP_A, items=_candidates(2)
        )
        pc = await runner.get_status(session_id=SESS_A, task_id=t_cancel.task_id, generation=3)
        assert pc.pause_id is not None
        before_scope = scope_calls
        res_cancel = await runner.resume_task(
            session_id=SESS_A,
            task_id=t_cancel.task_id,
            generation=3,
            snapshot=SNAP_A,
            pause_id=pc.pause_id,
            selected_slots=(),
        )
        assert res_cancel.state == "CANCELLED" and res_cancel.selected_slots == ()
        assert scope_calls == before_scope
        assert graphs[2].close_calls == 1
        g_cancel = await runner.get_status(session_id=SESS_A, task_id=t_cancel.task_id, generation=3)
        assert g_cancel.to_dict() == {"task_id": t_cancel.task_id, "generation": 3, "state": "CANCELLED"}

        await runner.shutdown()

    asyncio.run(_run())


def test_w29_55_03_concurrent_resume_barrier_cancel_delayed_cleanup_and_two_session_quota() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        verify_entered = asyncio.Event()
        verify_release = asyncio.Event()
        verify_gate = {"enabled": False}

        async def _scope_verifier(_scope: Any, _snap: str, _deadline: float) -> None:
            if verify_gate["enabled"]:
                verify_entered.set()
                await verify_release.wait()

        async def _cand_verifier(_scope: Any, _snap: str, _items: Any, _deadline: float) -> None:
            return None

        close_entered = asyncio.Event()
        close_release = asyncio.Event()
        close_state = {"block": False, "ok": True}

        def _make_graph(_gen: int) -> _ControlledGraph:
            async def _on_close() -> bool:
                if close_state["block"]:
                    close_entered.set()
                    await close_release.wait()
                return bool(close_state["ok"])

            return _ControlledGraph(on_close=_on_close)

        runner = AgentTaskRunner(
            scope_verifier=_scope_verifier,
            candidate_verifier=_cand_verifier,
            graph_factory=_make_graph,
            clock=clock,
            max_global_active=2,
        )

        # 1. Two concurrent resumes hit verify barrier -> at most one succeeds.
        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(2)
        )
        st1 = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert st1.pause_id is not None

        verify_gate["enabled"] = True
        r1_task = asyncio.create_task(
            runner.resume_task(
                session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, pause_id=st1.pause_id, selected_slots=(1,)
            )
        )
        r2_task = asyncio.create_task(
            runner.resume_task(
                session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, pause_id=st1.pause_id, selected_slots=(2,)
            )
        )
        await verify_entered.wait()
        verify_release.set()
        outcomes = await asyncio.gather(r1_task, r2_task, return_exceptions=True)
        wins = [o for o in outcomes if not isinstance(o, BaseException)]
        errs = [o for o in outcomes if isinstance(o, AgentError)]
        assert len(wins) == 1 and len(errs) == 1 and errs[0].status_code == 409

        # 2. Cancel during resume verify barrier blocks both.
        verify_gate["enabled"] = False
        t2 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t2.task_id, generation=2, snapshot=SNAP_A, items=_candidates(2)
        )
        st2 = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st2.pause_id is not None

        verify_entered.clear()
        verify_release.clear()
        verify_gate["enabled"] = True
        rc = asyncio.create_task(
            runner.resume_task(
                session_id=SESS_A, task_id=t2.task_id, generation=2, snapshot=SNAP_A, pause_id=st2.pause_id, selected_slots=(1,)
            )
        )
        await verify_entered.wait()
        await runner.cancel_task(session_id=SESS_A, task_id=t2.task_id, generation=2)
        verify_release.set()
        with pytest.raises(AgentError) as exc_rc:
            await rc
        assert exc_rc.value.status_code == 409

        # 3. Two sessions fill max_global_active=2; session C gets 429; session A higher-gen blocks on old aclose().
        verify_gate["enabled"] = False
        ta = await runner.create_task(
            session_id=SESS_A, request_id=REQ_3, kind="prepare", generation=3, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=ta.task_id, generation=3, snapshot=SNAP_A, items=_candidates(1)
        )
        tb = await runner.create_task(
            session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        assert runner.active_count == 2

        with pytest.raises(AgentError) as exc_cap:
            await runner.create_task(
                session_id=SESS_C, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_cap.value.status_code == 429

        close_state["block"] = True
        ta_next = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A, request_id="4" * 32, kind="prepare", generation=4, scope=SCOPE_A, snapshot=SNAP_A
            )
        )
        await close_entered.wait()
        # While old graph cleanup is still blocked, slot remains occupied and new task is NOT created yet!
        assert runner.active_count == 2
        assert not ta_next.done()
        close_release.set()
        ta_new = await ta_next
        assert ta_new.state == "RUNNING" and ta_new.generation == 4
        # Session B remains completely unaffected.
        stb = await runner.get_status(session_id=SESS_B, task_id=tb.task_id, generation=1)
        assert stb.state == "RUNNING"

        await runner.shutdown()

        # 4. Failed old graph cleanup during higher-gen create disables runner (503) and never creates new task.
        runner_fail = AgentTaskRunner(
            scope_verifier=_scope_verifier,
            candidate_verifier=_cand_verifier,
            graph_factory=lambda _g: _ControlledGraph(on_close=lambda: asyncio.sleep(0, result=False)),
            clock=clock,
        )
        t_old = await runner_fail.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_fail.submit_candidates(
            session_id=SESS_A, task_id=t_old.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        with pytest.raises(AgentError) as exc_fail:
            await runner_fail.create_task(
                session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_fail.value.status_code == 503
        assert runner_fail.is_disabled is True
        assert runner_fail.active_count == 1
        assert runner_fail.retained_count == 1  # new task never created!

    asyncio.run(_run())


def test_w29_55_04_active_30s_wait_120s_resume_30s_hung_graph_and_silent_c4_eviction() -> None:
    async def _run() -> None:
        async def _ok_scope(_scope: Any, _snap: str, _deadline: float) -> None:
            return None

        async def _ok_cand(_scope: Any, _snap: str, _items: Any, _deadline: float) -> None:
            return None

        # 1. Exact fake-clock boundaries (30s active, 120s wait, polling doesn't renew).
        clock = _FakeClock()
        runner_b = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(),
            clock=clock,
        )
        tb = await runner_b.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        clock.advance_ms(29_999)
        assert (await runner_b.get_status(session_id=SESS_A, task_id=tb.task_id, generation=1)).state == "RUNNING"
        clock.advance_ms(1)
        assert (await runner_b.get_status(session_id=SESS_A, task_id=tb.task_id, generation=1)).state == "EXPIRED"

        tb2 = await runner_b.create_task(
            session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_b.submit_candidates(
            session_id=SESS_A, task_id=tb2.task_id, generation=2, snapshot=SNAP_A, items=_candidates(1)
        )
        clock.advance_ms(60_000)
        mid = await runner_b.get_status(session_id=SESS_A, task_id=tb2.task_id, generation=2)
        assert mid.state == "WAITING_INPUT" and mid.remaining_ms == 60_000
        clock.advance_ms(60_000)  # exact 120_000ms total; poll did NOT renew
        exp = await runner_b.get_status(session_id=SESS_A, task_id=tb2.task_id, generation=2)
        assert exp.state == "EXPIRED"
        await runner_b.shutdown()

        # 2. Hung graph.start() is actively cancelled with 504 AGENT_TIMEOUT (U4 / W295-C33).
        never = asyncio.Event()

        async def _hang_start(_slots: Any, _gen: int) -> tuple[str, tuple[int, ...], int]:
            await never.wait()
            return ("WAITING_INPUT", (1,), 1)

        runner_hang_start = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(on_start=_hang_start),
            clock=time.monotonic,
            op_timeout_ms=60,
        )
        ths = await runner_hang_start.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_to1:
            await runner_hang_start.submit_candidates(
                session_id=SESS_A, task_id=ths.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
            )
        assert exc_to1.value.status_code == 504
        assert exc_to1.value.code is AgentErrorCode.AGENT_TIMEOUT
        st_hs = await runner_hang_start.get_status(session_id=SESS_A, task_id=ths.task_id, generation=1)
        assert st_hs.to_dict() == {"task_id": ths.task_id, "generation": 1, "state": "EXPIRED"}
        assert runner_hang_start.active_count == 0
        await runner_hang_start.shutdown()

        # 3. Hung graph.resume() is actively cancelled with 504 AGENT_TIMEOUT.
        async def _hang_resume(_slots: Any, _action: str) -> tuple[str, tuple[int, ...], int]:
            await never.wait()
            return ("DONE", (1,), 2)

        runner_hang_res = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(on_resume=_hang_resume),
            clock=time.monotonic,
            op_timeout_ms=60,
        )
        thr = await runner_hang_res.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_hang_res.submit_candidates(
            session_id=SESS_A, task_id=thr.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        pw = await runner_hang_res.get_status(session_id=SESS_A, task_id=thr.task_id, generation=1)
        assert pw.pause_id is not None
        with pytest.raises(AgentError) as exc_to2:
            await runner_hang_res.resume_task(
                session_id=SESS_A, task_id=thr.task_id, generation=1, snapshot=SNAP_A, pause_id=pw.pause_id, selected_slots=(1,)
            )
        assert exc_to2.value.status_code == 504
        assert exc_to2.value.code is AgentErrorCode.AGENT_TIMEOUT
        st_hr = await runner_hang_res.get_status(session_id=SESS_A, task_id=thr.task_id, generation=1)
        assert st_hr.to_dict() == {"task_id": thr.task_id, "generation": 1, "state": "EXPIRED"}
        await runner_hang_res.shutdown()

        # 4. Silent post-retention eviction (C4 / W295-C35): ZERO API calls trigger purge!
        runner_evict = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(),
            clock=time.monotonic,
            terminal_ttl_ms=40,
        )
        te = await runner_evict.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_evict.submit_candidates(
            session_id=SESS_A, task_id=te.task_id, generation=1, snapshot=SNAP_A, items=()
        )
        assert runner_evict.retained_count == 1
        assert runner_evict.dedup_count == 1
        assert runner_evict.session_index_count == 1
        # Wait silently with zero runner calls!
        await asyncio.sleep(0.15)
        assert runner_evict.retained_count == 0
        assert runner_evict.dedup_count == 0
        assert runner_evict.session_index_count == 0
        assert runner_evict.active_timer_count == 0
        with pytest.raises(AgentError) as exc_gone:
            await runner_evict.get_status(session_id=SESS_A, task_id=te.task_id, generation=1)
        assert exc_gone.value.status_code == 404
        await runner_evict.shutdown()

    asyncio.run(_run())


def test_b1_concurrent_cleanup_waits_and_retains_slot_on_failure() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        close_entered = asyncio.Event()
        close_release = asyncio.Event()

        async def _slow_fail_close() -> bool:
            close_entered.set()
            await close_release.wait()
            return False

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        g = _ControlledGraph(on_close=_slow_fail_close)
        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: g,
            clock=clock,
        )
        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        rec = runner._tasks[t1.task_id]

        c1 = asyncio.create_task(runner._run_cleanup_sync(rec))
        await close_entered.wait()
        c2 = asyncio.create_task(runner._run_cleanup_sync(rec))
        await asyncio.sleep(0)
        # Second caller MUST wait for in-flight aclose() and keep slot occupied!
        assert not c2.done()
        assert runner.active_count == 1

        close_release.set()
        ok1, ok2 = await asyncio.gather(c1, c2)
        assert ok1 is False and ok2 is False
        assert runner.active_count == 1
        assert runner.is_disabled is True
        assert g.close_calls == 1

    asyncio.run(_run())


def test_b2_retention_arm_does_not_leak_other_expired_tasks() -> None:
    async def _run() -> None:
        clock = _FakeClock()

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        async def _advance_close_a() -> bool:
            clock.advance_ms(40_000)  # Exceeds both terminal TTL and B's 30s active budget
            return True

        g_a = _ControlledGraph(on_close=_advance_close_a)
        g_b = _ControlledGraph()
        graphs = [g_a, g_b]

        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: graphs.pop(0),
            clock=clock,
            terminal_ttl_ms=30_000,
        )
        ta = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=ta.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        tb = await runner.create_task(
            session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_B, task_id=tb.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        # Cancel A; A's slow close advances clock past TTL. B must NOT be transitioned/leaked inside A's close!
        await runner.cancel_task(session_id=SESS_A, task_id=ta.task_id, generation=1)
        assert ta.task_id not in runner._tasks
        # Now clock is past B's 120s wait only if we advance 90s more; simulate B's op timeout too.
        clock.advance_ms(90_000)
        st_b = await runner.get_status(session_id=SESS_B, task_id=tb.task_id, generation=1)
        assert st_b.state == "EXPIRED"
        assert g_b.close_calls == 1
        assert runner.active_count == 0
        await runner.shutdown()

    asyncio.run(_run())


def test_h1_m3_higher_gen_waits_on_terminal_cleaning_task_and_reserves_slot() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        close_entered = asyncio.Event()
        close_release = asyncio.Event()

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        first_graph = {"flag": True}

        def _factory(_gen: int) -> _ControlledGraph:
            if first_graph["flag"]:
                first_graph["flag"] = False

                async def _block_close() -> bool:
                    close_entered.set()
                    await close_release.wait()
                    return True

                return _ControlledGraph(on_close=_block_close)
            return _ControlledGraph()

        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=_factory,
            clock=clock,
            max_global_active=2,
        )
        ta1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=ta1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        await runner.create_task(
            session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )

        # Cancel A (terminal, but aclose() is still blocked!)
        cancel_t = asyncio.create_task(runner.cancel_task(session_id=SESS_A, task_id=ta1.task_id, generation=1))
        await close_entered.wait()

        # Higher-gen A create MUST wait for old terminal task cleanup instead of returning 201 early or 429!
        create_a2 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
            )
        )
        await asyncio.sleep(0)
        assert not create_a2.done()

        # Meanwhile session C tries to steal the slot -> MUST get 429!
        with pytest.raises(AgentError) as exc_c:
            await runner.create_task(
                session_id=SESS_C, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_c.value.status_code == 429

        close_release.set()
        await cancel_t
        res_a2 = await create_a2
        assert res_a2.state == "RUNNING" and res_a2.generation == 2
        assert runner.active_count == 2
        await runner.shutdown()

    asyncio.run(_run())


def test_h2_cancel_during_graph_factory_with_close_failure_retains_slot() -> None:
    async def _run() -> None:
        clock = _FakeClock()
        runner_ref: dict[str, AgentTaskRunner] = {}
        task_id_ref: dict[str, str] = {}

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        async def _fail_close() -> bool:
            return False

        def _factory(_gen: int) -> _ControlledGraph:
            # Synchronously mark task CANCELLED with active_slot_kind=None as cancel_task would before graph attaches.
            rec = runner_ref["r"]._tasks[task_id_ref["tid"]]
            runner_ref["r"]._transition_terminal_locked(rec, rec.state.__class__.CANCELLED, clock() * 1000.0)
            rec.active_slot_kind = None
            return _ControlledGraph(on_close=_fail_close)

        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=_factory,
            clock=clock,
        )
        runner_ref["r"] = runner
        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        task_id_ref["tid"] = t1.task_id
        with pytest.raises(AgentError) as exc_info:
            await runner.submit_candidates(
                session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
            )
        assert exc_info.value.status_code == 409
        assert runner.is_disabled is True
        assert runner.active_count == 1  # Slot restored & retained!
        assert runner.retained_count == 1

    asyncio.run(_run())


def test_m1_m2_early_retention_wake_cancelled_create_and_resume_30s_boundary() -> None:
    async def _run() -> None:
        # 1. M1: early _on_retention_timeout re-arms retention_timer and still evicts cleanly.
        clock = _FakeClock()

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(),
            clock=clock,
            terminal_ttl_ms=30_000,
        )
        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, items=()
        )
        # Fire early (0ms elapsed < 30_000ms)
        runner._on_retention_timeout(t1.task_id)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert runner.retained_count == 1
        assert runner.active_timer_count == 1  # re-armed!

        # 2. Controlled-clock resume 30s -1ms / 0ms exact boundary.
        def _make_resume_graph(advance_ms: float) -> _ControlledGraph:
            async def _on_res(sel: Any, _act: str) -> tuple[str, tuple[int, ...], int]:
                clock.advance_ms(advance_ms)
                return ("DONE", sel, 2)

            return _ControlledGraph(on_resume=_on_res)

        runner_exact_ok = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _make_resume_graph(29_999),
            clock=clock,
            op_timeout_ms=30_000,
        )
        tok = await runner_exact_ok.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_exact_ok.submit_candidates(
            session_id=SESS_A, task_id=tok.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        pwok = await runner_exact_ok.get_status(session_id=SESS_A, task_id=tok.task_id, generation=1)
        assert pwok.pause_id is not None
        res_29999 = await runner_exact_ok.resume_task(
            session_id=SESS_A, task_id=tok.task_id, generation=1, snapshot=SNAP_A, pause_id=pwok.pause_id, selected_slots=(1,)
        )
        assert res_29999.state == "DONE"
        await runner_exact_ok.shutdown()

        runner_exact_exp = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _make_resume_graph(30_000),
            clock=clock,
            op_timeout_ms=30_000,
        )
        texp = await runner_exact_exp.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_exact_exp.submit_candidates(
            session_id=SESS_A, task_id=texp.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        pwexp = await runner_exact_exp.get_status(session_id=SESS_A, task_id=texp.task_id, generation=1)
        assert pwexp.pause_id is not None
        with pytest.raises(AgentError) as exc_30000:
            await runner_exact_exp.resume_task(
                session_id=SESS_A, task_id=texp.task_id, generation=1, snapshot=SNAP_A, pause_id=pwexp.pause_id, selected_slots=(1,)
            )
        assert exc_30000.value.status_code == 504
        assert exc_30000.value.code is AgentErrorCode.AGENT_TIMEOUT
        assert (await runner_exact_exp.get_status(session_id=SESS_A, task_id=texp.task_id, generation=1)).state == "EXPIRED"
        await runner_exact_exp.shutdown()
        await runner.shutdown()

        # 3. M2: CancelledError during scope_verifier transitions CREATED -> CANCELLED with active_count=0.
        entered = asyncio.Event()
        never = asyncio.Event()

        async def _block_scope(_s: Any, _snap: str, _d: float) -> None:
            entered.set()
            await never.wait()

        runner_c = AgentTaskRunner(
            scope_verifier=_block_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _ControlledGraph(),
            clock=clock,
        )
        ct = asyncio.create_task(
            runner_c.create_task(
                session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        )
        await entered.wait()
        ct.cancel()
        with pytest.raises(asyncio.CancelledError):
            await ct
        assert runner_c.active_count == 0
        await runner_c.shutdown()

    asyncio.run(_run())


def test_r2_h1_wait_replace_does_not_drop_other_expired_task() -> None:
    """R2-H1: create waiter hitting _pending_replace_sessions skips prune until woken so to_cleanup is never dropped."""

    async def _run() -> None:
        clock = _FakeClock()

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        a_aclose_started = asyncio.Event()
        a_aclose_release = asyncio.Event()
        b_closed = 0

        class _TrackedGraph(_ControlledGraph):
            def __init__(self, tag: str) -> None:
                super().__init__()
                self._tag = tag

            async def aclose(self) -> bool:
                nonlocal b_closed
                if self._tag == "a1":
                    a_aclose_started.set()
                    await a_aclose_release.wait()
                elif self._tag == "b1":
                    b_closed += 1
                self.close_calls += 1
                return True

        tags = iter(["a1", "b1", "a2", "a3"])
        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _TrackedGraph(next(tags)),
            clock=clock,
            op_timeout_ms=30_000,
            wait_timeout_ms=30_000,
            terminal_ttl_ms=60_000,
        )

        # Create t_a1 (gen 1) and t_b1 (gen 1) and submit so live graphs are attached.
        t_a1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t_a1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        t_b1 = await runner.create_task(
            session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_B, task_id=t_b1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        assert t_a1.task_id in runner._tasks
        assert t_b1.task_id in runner._tasks

        # Caller 1 starts replacing t_a1 and blocks inside t_a1.aclose().
        c1 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
            )
        )
        await a_aclose_started.wait()
        assert SESS_A in runner._pending_replace_sessions

        # Advance clock past t_b1's wait timeout while c1 is blocked.
        clock.advance_ms(31_000)

        # Caller 2 enters create_task(SESS_A, gen=3) and must take wait_replace_ev WITHOUT pruning t_b1 away.
        c2 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A, request_id=REQ_3, kind="prepare", generation=3, scope=SCOPE_A, snapshot=SNAP_A
            )
        )
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        # t_b1 must NOT have been silently pruned with its graph unclosed.
        assert t_b1.task_id in runner._tasks
        assert b_closed == 0

        # Release a1 cleanup: c1 wakes, prunes & closes t_b1, creates gen=2; c2 (gen=3) either replaces
        # after c1 finishes or preempts c1 during scope_verifier (legal 409 for c1).
        a_aclose_release.set()
        try:
            r1 = await c1
        except AgentError as exc:
            assert exc.status_code == 409
            assert exc.code is AgentErrorCode.AGENT_CONFLICT
        else:
            assert r1.generation == 2
        r2 = await c2
        assert r2.generation == 3
        assert b_closed == 1
        assert runner._tasks[t_b1.task_id].state is TaskState.EXPIRED

        await runner.shutdown()

    asyncio.run(_run())


def test_r2_h2_cleanup_cancelled_error_never_deadlocks_and_fails_closed() -> None:
    """R2-H2: CancelledError inside graph.aclose() clears cleanup_in_flight, sets cleanup_done, and fails closed."""

    async def _run() -> None:
        clock = _FakeClock()

        async def _ok_scope(_s: Any, _snap: str, _d: float) -> None:
            return None

        async def _ok_cand(_s: Any, _snap: str, _i: Any, _d: float) -> None:
            return None

        aclose_started = asyncio.Event()
        never = asyncio.Event()

        class _HangingCloseGraph(_ControlledGraph):
            async def aclose(self) -> bool:
                aclose_started.set()
                await never.wait()
                return True

        runner = AgentTaskRunner(
            scope_verifier=_ok_scope,
            candidate_verifier=_ok_cand,
            graph_factory=lambda _g: _HangingCloseGraph(),
            clock=clock,
        )

        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t1.task_id, generation=1, snapshot=SNAP_A, items=_candidates(1)
        )
        rec = runner._tasks[t1.task_id]

        # Caller 1 cancels t1 and blocks inside graph.aclose().
        c1 = asyncio.create_task(
            runner.cancel_task(session_id=SESS_A, task_id=t1.task_id, generation=1)
        )
        await aclose_started.wait()
        assert rec.cleanup_in_flight is True

        # Waiter 2 waits on the same single-flight cleanup_done event.
        waiter = asyncio.create_task(runner._run_cleanup_sync(rec))
        await asyncio.sleep(0)

        # Cancel caller 1 while graph.aclose() is suspended.
        c1.cancel()
        with pytest.raises(asyncio.CancelledError):
            await c1

        # Waiter 2 must wake immediately (no deadlock) and observe failed cleanup.
        w_ok = await asyncio.wait_for(waiter, timeout=1.0)
        assert w_ok is False
        assert rec.cleanup_in_flight is False
        assert rec.cleanup_failed is True
        assert rec.cleanup_done.is_set() is True
        assert rec.active_slot_kind == "waiting"
        assert runner._disabled is True
        assert runner._failure_counts["cleanup_failed"] == 1

        # Subsequent operations fail closed with 503.
        with pytest.raises(AgentError) as exc:
            await runner.create_task(
                session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc.value.status_code == 503
        assert exc.value.code is AgentErrorCode.AGENT_UNAVAILABLE

        await runner.shutdown()

    asyncio.run(_run())
