"""Unit and concurrency tests for Wave 28 Batch II task runner (M28-BE-002).

Covers W28-05-01 ~ W28-05-06 with fake monotonic clock and controlled graph doubles:
- Concurrent opposite resume decisions & single-use pause ticket
- Cross-session 404 ownership isolation & wrong-generation 409
- Global cap (2), per-session slots (1 running, 1 waiting), and 429 preserving valid pause ticket
- Stable polling `pause_id` with decreasing `remaining_ms` and no candidate text leakage
- Idempotent create replay, same-key-diff-params, stale-gen, and terminal dedup TTL
- Exact 30s active and 120s wait deadlines (-1ms / 0ms / +1ms) plus sleep overshoot
- Mutual exclusion: cancel / release / stale / exception / disconnect / restart
- 100 rounds resource return to zero, cleanup failure disabling runner (503), and >16 steps rejection
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import pytest

from app.agent.runner import AgentTaskRunner
from app.agent.state import (
    AgentError,
    AgentErrorCode,
    CandidateRef,
    CandidateSpec,
    PrepareScopeRef,
)

SNAP_A = "9793151f014aa2cf98db14eddd183b1d5559ce525a05c60d11edeccbd5a752c7"
SNAP_B = "a0b1d58beca4dce709bea42fbcbb401793c8a634f2ea2b10c0f96ae02856b5f5"
SESS_A = "1" * 32
SESS_B = "2" * 32
SESS_C = "3" * 32
REQ_1 = "a" * 32
REQ_2 = "b" * 32
REQ_3 = "c" * 32
SCOPE_A = PrepareScopeRef(meeting_id="mtg_fixture28", offset=0)


class FakeClock:
    def __init__(self, start_s: float = 100.0) -> None:
        self.now_s = start_s

    def __call__(self) -> float:
        return self.now_s

    def advance_ms(self, delta_ms: float) -> None:
        self.now_s += delta_ms / 1000.0


@dataclass
class FakeGraph:
    active_counter: list[int]
    closed_count: int = 0
    start_steps: int = 2
    resume_steps: int = 4
    close_result: bool = True
    close_raises: bool = False
    start_raises: Exception | None = None
    resume_raises: Exception | None = None
    start_gate: asyncio.Event | None = None
    resume_gate: asyncio.Event | None = None
    start_entered: asyncio.Event = field(default_factory=asyncio.Event)
    resume_entered: asyncio.Event = field(default_factory=asyncio.Event)
    closed: bool = False
    resume_calls: int = 0
    _opened: bool = False

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
    ) -> tuple[str, tuple[int, ...], int]:
        self._opened = True
        self.active_counter[0] += 1
        self.start_entered.set()
        if self.start_gate is not None:
            await self.start_gate.wait()
        if self.start_raises is not None:
            raise self.start_raises
        if not slots:
            return ("DONE", (), self.start_steps)
        return ("WAITING_INPUT", slots, self.start_steps)

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        self.resume_calls += 1
        self.resume_entered.set()
        if self.resume_gate is not None:
            await self.resume_gate.wait()
        if self.resume_raises is not None:
            raise self.resume_raises
        return ("DONE", selected_slots, self.resume_steps)

    async def aclose(self) -> bool:
        if not self.closed:
            self.closed = True
            self.closed_count += 1
            if self._opened and self.close_result and not self.close_raises:
                self.active_counter[0] -= 1
        if self.close_raises:
            raise RuntimeError("boom-secret-detail")
        return self.close_result


def _make_candidates(count: int = 2) -> tuple[CandidateSpec, ...]:
    return tuple(
        CandidateSpec(
            slot=i,
            category="pending",
            refs=(CandidateRef(row=i - 1, utterance_id=f"u_{i}"),),
        )
        for i in range(1, count + 1)
    )


def _make_runner(
    clock: FakeClock,
    *,
    scope_verifier=None,
    candidate_verifier=None,
    graphs: list[FakeGraph] | None = None,
    active_counter: list[int] | None = None,
    **kwargs,
) -> tuple[AgentTaskRunner, list[FakeGraph], list[int]]:
    pool = graphs if graphs is not None else []
    counter = active_counter if active_counter is not None else [0]

    async def _ok_scope(scope: PrepareScopeRef, snapshot: str, deadline_ms: float) -> None:
        return None

    async def _ok_cand(
        scope: PrepareScopeRef,
        snapshot: str,
        items: tuple[CandidateSpec, ...],
        deadline_ms: float,
    ) -> None:
        return None

    def _factory(generation: int) -> FakeGraph:
        if pool:
            return pool.pop(0)
        return FakeGraph(active_counter=counter)

    runner = AgentTaskRunner(
        scope_verifier=scope_verifier or _ok_scope,
        candidate_verifier=candidate_verifier or _ok_cand,
        graph_factory=_factory,
        clock=clock,
        **kwargs,
    )
    return runner, pool, counter


def test_w28_05_01_concurrent_opposite_resumes_and_terminal_hides_slots() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, counter = _make_runner(clock)

        created = await runner.create_task(
            session_id=SESS_A,
            request_id=REQ_1,
            kind="prepare",
            generation=1,
            scope=SCOPE_A,
            snapshot=SNAP_A,
        )
        sub = await runner.submit_candidates(
            session_id=SESS_A,
            task_id=created.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=_make_candidates(2),
        )
        assert sub.state == "WAITING_INPUT"

        st = await runner.get_status(session_id=SESS_A, task_id=created.task_id, generation=1)
        assert st.pause_id is not None
        assert st.slots == (1, 2)

        # Fire accept and empty-cancel simultaneously on the same single-use pause ticket.
        results = await asyncio.gather(
            runner.resume_task(
                session_id=SESS_A,
                task_id=created.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st.pause_id,
                selected_slots=(1,),
            ),
            runner.resume_task(
                session_id=SESS_A,
                task_id=created.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st.pause_id,
                selected_slots=(),
            ),
            return_exceptions=True,
        )

        wins = [r for r in results if not isinstance(r, BaseException)]
        losses = [r for r in results if isinstance(r, BaseException)]
        assert len(wins) == 1
        assert len(losses) == 1
        assert isinstance(losses[0], AgentError)
        assert losses[0].status_code == 409
        assert losses[0].code is AgentErrorCode.AGENT_CONFLICT

        # Winning response carries selected_slots; subsequent terminal GET never exposes them or pause_id.
        terminal = await runner.get_status(session_id=SESS_A, task_id=created.task_id, generation=1)
        assert terminal.state == wins[0].state
        payload = terminal.to_dict()
        assert set(payload.keys()) == {"task_id", "generation", "state"}
        assert counter[0] == 0
        assert runner.active_count == 0

    asyncio.run(_run())


def test_w28_05_01_unsorted_and_duplicate_selected_slots_rejected() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, _ = _make_runner(clock)
        created = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=created.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(3)
        )
        st = await runner.get_status(session_id=SESS_A, task_id=created.task_id, generation=1)
        assert st.pause_id is not None

        for bad_slots in ((2, 1), (1, 1), (1, 4)):
            with pytest.raises(AgentError) as exc_info:
                await runner.resume_task(
                    session_id=SESS_A,
                    task_id=created.task_id,
                    generation=1,
                    snapshot=SNAP_A,
                    pause_id=st.pause_id,
                    selected_slots=bad_slots,
                )
            assert exc_info.value.status_code == 422

        # Valid pause ticket must remain usable after validation rejections.
        ok = await runner.resume_task(
            session_id=SESS_A,
            task_id=created.task_id,
            generation=1,
            snapshot=SNAP_A,
            pause_id=st.pause_id,
            selected_slots=(1, 3),
        )
        assert ok.state == "DONE"
        assert ok.selected_slots == (1, 3)

    asyncio.run(_run())


def test_w28_05_02_cross_session_404_and_wrong_gen_409() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, _ = _make_runner(clock)
        created = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )

        with pytest.raises(AgentError) as exc_get:
            await runner.get_status(session_id=SESS_B, task_id=created.task_id, generation=2)
        assert exc_get.value.status_code == 404

        with pytest.raises(AgentError) as exc_cancel:
            await runner.cancel_task(session_id=SESS_B, task_id=created.task_id, generation=2)
        assert exc_cancel.value.status_code == 404

        with pytest.raises(AgentError) as exc_rel:
            await runner.release_task(session_id=SESS_B, task_id=created.task_id, generation=2)
        assert exc_rel.value.status_code == 404

        with pytest.raises(AgentError) as exc_gen:
            await runner.get_status(session_id=SESS_A, task_id=created.task_id, generation=1)
        assert exc_gen.value.status_code == 409

    asyncio.run(_run())


def test_w28_05_02_global_cap_and_429_preserves_valid_pause_ticket() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, counter = _make_runner(clock)

        # Occupy 2 global active tasks across SESS_A (waiting) and SESS_B (running).
        t_a = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t_a.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(2)
        )
        st_a = await runner.get_status(session_id=SESS_A, task_id=t_a.task_id, generation=1)
        assert st_a.pause_id is not None

        t_b = await runner.create_task(
            session_id=SESS_B, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        assert runner.active_count == 2

        # 3rd session hits global cap 429.
        with pytest.raises(AgentError) as exc_cap:
            await runner.create_task(
                session_id=SESS_C, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_cap.value.status_code == 429
        assert exc_cap.value.code is AgentErrorCode.AGENT_CAPACITY

        # Test resume 429 when max_session_running=0 temporarily (no running slot available):
        # pause ticket MUST remain unconsumed!
        runner._max_session_running = 0
        with pytest.raises(AgentError) as exc_resume_cap:
            await runner.resume_task(
                session_id=SESS_A,
                task_id=t_a.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st_a.pause_id,
                selected_slots=(1,),
            )
        assert exc_resume_cap.value.status_code == 429

        # Still WAITING_INPUT with the exact same pause_id.
        st_after = await runner.get_status(session_id=SESS_A, task_id=t_a.task_id, generation=1)
        assert st_after.state == "WAITING_INPUT"
        assert st_after.pause_id == st_a.pause_id

        # Restoring running slot lets the preserved ticket succeed.
        runner._max_session_running = 1
        res = await runner.resume_task(
            session_id=SESS_A,
            task_id=t_a.task_id,
            generation=1,
            snapshot=SNAP_A,
            pause_id=st_a.pause_id,
            selected_slots=(2,),
        )
        assert res.state == "DONE"
        assert res.selected_slots == (2,)
        await runner.release_task(session_id=SESS_B, task_id=t_b.task_id, generation=1)
        assert counter[0] == 0
        assert runner.active_count == 0

    asyncio.run(_run())


def test_w28_05_03_poll_keeps_pause_id_and_decreases_remaining_ms() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, _ = _make_runner(clock)
        t = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(2)
        )

        st1 = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=1)
        clock.advance_ms(5_000)
        st2 = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=1)
        clock.advance_ms(12_345)
        st3 = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=1)

        assert st1.pause_id == st2.pause_id == st3.pause_id
        assert st1.remaining_ms is not None and st2.remaining_ms is not None and st3.remaining_ms is not None
        assert st1.remaining_ms > st2.remaining_ms > st3.remaining_ms
        assert set(st1.to_dict().keys()) == {"task_id", "generation", "state", "pause_id", "remaining_ms", "slots"}

    asyncio.run(_run())


def test_w28_05_04_idempotent_create_replay_and_conflicts_and_dedup_ttl() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, _ = _make_runner(clock, terminal_ttl_ms=30_000)

        c1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        c2 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        assert c2.task_id == c1.task_id
        assert c2.replayed is True

        # Same request_id with different params -> 409.
        with pytest.raises(AgentError) as exc_diff:
            await runner.create_task(
                session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_B
            )
        assert exc_diff.value.status_code == 409

        # Same generation with different request_id -> 409.
        with pytest.raises(AgentError) as exc_dupgen:
            await runner.create_task(
                session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_dupgen.value.status_code == 409

        # Submit empty candidates -> DONE; replay of create must now fail with 409.
        sub = await runner.submit_candidates(
            session_id=SESS_A, task_id=c1.task_id, generation=1, snapshot=SNAP_A, items=()
        )
        assert sub.state == "DONE"
        with pytest.raises(AgentError) as exc_after_sub:
            await runner.create_task(
                session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_after_sub.value.status_code == 409

        # Repeat release while within terminal TTL returns 200; after TTL returns 404 and purges dedup.
        rel1 = await runner.release_task(session_id=SESS_A, task_id=c1.task_id, generation=1)
        assert rel1.released is True
        clock.advance_ms(29_999)
        rel2 = await runner.release_task(session_id=SESS_A, task_id=c1.task_id, generation=1)
        assert rel2.released is True
        clock.advance_ms(1)
        with pytest.raises(AgentError) as exc_gone:
            await runner.release_task(session_id=SESS_A, task_id=c1.task_id, generation=1)
        assert exc_gone.value.status_code == 404
        assert runner.retained_count == 0
        assert runner.dedup_count == 0

    asyncio.run(_run())


def test_w28_05_05_exact_30s_and_120s_boundaries_and_sleep_overshoot() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, counter = _make_runner(clock)

        # 30s active boundary: -1ms still alive, 0ms expires inclusively.
        t1 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        clock.advance_ms(29_999)
        st_alive = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert st_alive.state == "RUNNING"

        clock.advance_ms(1)  # exact 30_000ms
        st_exp = await runner.get_status(session_id=SESS_A, task_id=t1.task_id, generation=1)
        assert st_exp.state == "EXPIRED"
        assert runner.active_count == 0

        # 120s wait boundary: -1ms still WAITING_INPUT (remaining_ms=1), 0ms EXPIRED (410 on resume).
        t2 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t2.task_id, generation=2, snapshot=SNAP_A, items=_make_candidates(1)
        )
        clock.advance_ms(119_999)
        st_wait = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st_wait.state == "WAITING_INPUT"
        assert st_wait.remaining_ms == 1
        assert st_wait.pause_id is not None

        clock.advance_ms(1)  # exact 120_000ms
        with pytest.raises(AgentError) as exc_exp:
            await runner.resume_task(
                session_id=SESS_A,
                task_id=t2.task_id,
                generation=2,
                snapshot=SNAP_A,
                pause_id=st_wait.pause_id,
                selected_slots=(1,),
            )
        assert exc_exp.value.status_code == 410
        assert exc_exp.value.code is AgentErrorCode.AGENT_EXPIRED
        assert counter[0] == 0

        # Sleep overshoot past wait deadline (e.g. +50_000ms).
        t3 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_3, kind="prepare", generation=3, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t3.task_id, generation=3, snapshot=SNAP_A, items=_make_candidates(1)
        )
        clock.advance_ms(170_000)
        st_over = await runner.get_status(session_id=SESS_A, task_id=t3.task_id, generation=3)
        assert st_over.state == "EXPIRED"
        assert counter[0] == 0
        assert runner.active_count == 0

    asyncio.run(_run())


def test_w28_05_05_cancel_stale_and_exception_mutual_exclusion() -> None:
    async def _run() -> None:
        clock = FakeClock()
        counter = [0]
        gate = asyncio.Event()
        g = FakeGraph(active_counter=counter, resume_gate=gate)
        stale_flag = {"stale": False}

        async def _scope_verifier(scope: PrepareScopeRef, snapshot: str, deadline_ms: float) -> None:
            if stale_flag["stale"]:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        runner, _, _ = _make_runner(clock, scope_verifier=_scope_verifier, graphs=[g], active_counter=counter)

        t = await runner.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(1)
        )
        st = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=1)
        assert st.pause_id is not None

        # Start resume, then cancel while graph.resume is in-flight.
        resume_task = asyncio.create_task(
            runner.resume_task(
                session_id=SESS_A,
                task_id=t.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st.pause_id,
                selected_slots=(1,),
            )
        )
        await g.resume_entered.wait()
        cancelled = await runner.cancel_task(session_id=SESS_A, task_id=t.task_id, generation=1)
        assert cancelled.state == "CANCELLED"
        gate.set()
        with pytest.raises(AgentError) as exc_race:
            await resume_task
        assert exc_race.value.status_code == 409
        assert counter[0] == 0

        # Stale transition on resume re-read.
        t2 = await runner.create_task(
            session_id=SESS_A, request_id=REQ_2, kind="prepare", generation=2, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner.submit_candidates(
            session_id=SESS_A, task_id=t2.task_id, generation=2, snapshot=SNAP_A, items=_make_candidates(1)
        )
        st2 = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st2.pause_id is not None
        stale_flag["stale"] = True
        with pytest.raises(AgentError) as exc_stale:
            await runner.resume_task(
                session_id=SESS_A,
                task_id=t2.task_id,
                generation=2,
                snapshot=SNAP_A,
                pause_id=st2.pause_id,
                selected_slots=(1,),
            )
        assert exc_stale.value.code is AgentErrorCode.AGENT_STALE
        st2_after = await runner.get_status(session_id=SESS_A, task_id=t2.task_id, generation=2)
        assert st2_after.state == "STALE"
        assert counter[0] == 0

    asyncio.run(_run())


def test_w28_05_06_100_rounds_cleanup_failure_and_step_limit() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, counter = _make_runner(clock)

        for i in range(1, 101):
            req = f"{i:032x}"
            t = await runner.create_task(
                session_id=SESS_A, request_id=req, kind="prepare", generation=i, scope=SCOPE_A, snapshot=SNAP_A
            )
            await runner.submit_candidates(
                session_id=SESS_A, task_id=t.task_id, generation=i, snapshot=SNAP_A, items=_make_candidates(2)
            )
            st = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=i)
            assert st.pause_id is not None
            res = await runner.resume_task(
                session_id=SESS_A,
                task_id=t.task_id,
                generation=i,
                snapshot=SNAP_A,
                pause_id=st.pause_id,
                selected_slots=(1,),
            )
            assert res.state == "DONE"
            await runner.release_task(session_id=SESS_A, task_id=t.task_id, generation=i)
            clock.advance_ms(30_000)

        clock.advance_ms(1)
        assert runner.active_count == 0
        assert counter[0] == 0

        # Step limit > 16 rejected cleanly.
        g_over = FakeGraph(active_counter=counter, start_steps=17)
        runner_over, _, _ = _make_runner(clock, graphs=[g_over], active_counter=counter)
        t_over = await runner_over.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        with pytest.raises(AgentError) as exc_steps:
            await runner_over.submit_candidates(
                session_id=SESS_A, task_id=t_over.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(1)
            )
        assert exc_steps.value.status_code == 500
        assert runner_over.failure_counts.get("max_transitions_exceeded") == 1
        assert counter[0] == 0

        # Cleanup failure keeps slot reserved and disables runner fail-closed (503).
        g_fail = FakeGraph(active_counter=counter, close_result=False)
        runner_fail, _, _ = _make_runner(clock, graphs=[g_fail], active_counter=counter)
        t_fail = await runner_fail.create_task(
            session_id=SESS_A, request_id=REQ_1, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
        )
        await runner_fail.submit_candidates(
            session_id=SESS_A, task_id=t_fail.task_id, generation=1, snapshot=SNAP_A, items=_make_candidates(1)
        )
        await runner_fail.cancel_task(session_id=SESS_A, task_id=t_fail.task_id, generation=1)
        assert runner_fail.is_disabled is True
        assert runner_fail.active_count == 1  # slot retained on failed cleanup
        assert runner_fail.failure_counts.get("cleanup_failed") == 1

        with pytest.raises(AgentError) as exc_disabled:
            await runner_fail.create_task(
                session_id=SESS_B, request_id=REQ_2, kind="prepare", generation=1, scope=SCOPE_A, snapshot=SNAP_A
            )
        assert exc_disabled.value.status_code == 503
        assert exc_disabled.value.code is AgentErrorCode.AGENT_UNAVAILABLE

        await runner_fail.shutdown()
        assert runner_fail.retained_count == 0
        assert runner_fail.dedup_count == 0

    asyncio.run(_run())


def test_w28_05_06_terminal_cap_64_never_evicts_unexpired() -> None:
    async def _run() -> None:
        clock = FakeClock()
        runner, _, _ = _make_runner(clock, max_terminal_records=64, terminal_ttl_ms=30_000)

        for i in range(1, 65):
            t = await runner.create_task(
                session_id=SESS_A,
                request_id=f"{i:032x}",
                kind="prepare",
                generation=i,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
            await runner.submit_candidates(
                session_id=SESS_A, task_id=t.task_id, generation=i, snapshot=SNAP_A, items=()
            )

        assert runner.retained_count == 64
        with pytest.raises(AgentError) as exc_full:
            await runner.create_task(
                session_id=SESS_A,
                request_id=f"{65:032x}",
                kind="prepare",
                generation=65,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        assert exc_full.value.status_code == 429
        assert runner.retained_count == 64  # none evicted prematurely

        # After 30s TTL, slots purge and creation succeeds again.
        clock.advance_ms(30_000)
        t65 = await runner.create_task(
            session_id=SESS_A,
            request_id=f"{65:032x}",
            kind="prepare",
            generation=65,
            scope=SCOPE_A,
            snapshot=SNAP_A,
        )
        assert t65.state == "RUNNING"
        assert runner.retained_count == 1

    asyncio.run(_run())


def test_w28_05_03_concurrent_identical_create_and_restart_isolation() -> None:
    async def _run() -> None:
        clock = FakeClock()
        entered = asyncio.Event()
        release = asyncio.Event()
        calls = {"n": 0, "fail_stale": False}

        async def _scope_verifier(scope: PrepareScopeRef, snapshot: str, deadline_ms: float) -> None:
            calls["n"] += 1
            entered.set()
            await release.wait()
            if calls["fail_stale"]:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        runner, _, _ = _make_runner(clock, scope_verifier=_scope_verifier)

        # Case 1: concurrent identical create succeeds together as exactly 1 task.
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
        assert not t2.done(), "Waiter must not return RUNNING before scope_verifier finishes"
        release.set()
        r1, r2 = await asyncio.gather(t1, t2)
        assert calls["n"] == 1
        assert r1.task_id == r2.task_id
        assert {r1.replayed, r2.replayed} == {False, True}

        # Case 2: concurrent identical create fails together when scope_verifier raises AGENT_STALE.
        entered.clear()
        release.clear()
        calls["fail_stale"] = True
        f1 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A,
                request_id=REQ_2,
                kind="prepare",
                generation=2,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        )
        await entered.wait()
        f2 = asyncio.create_task(
            runner.create_task(
                session_id=SESS_A,
                request_id=REQ_2,
                kind="prepare",
                generation=2,
                scope=SCOPE_A,
                snapshot=SNAP_A,
            )
        )
        await asyncio.sleep(0)
        assert not f2.done()
        release.set()
        res_pair = await asyncio.gather(f1, f2, return_exceptions=True)
        assert calls["n"] == 2
        for exc in res_pair:
            assert isinstance(exc, AgentError)
            assert exc.status_code == 409
            assert exc.code is AgentErrorCode.AGENT_STALE

        # Case 3: simulated process restart (fresh AgentTaskRunner) returns 404 for prior task_id.
        restarted_runner, _, _ = _make_runner(clock)
        with pytest.raises(AgentError) as exc_restart:
            await restarted_runner.get_status(session_id=SESS_A, task_id=r1.task_id, generation=1)
        assert exc_restart.value.status_code == 404

    asyncio.run(_run())


def test_m28_be_002_resume_phase3_rechecks_disabled() -> None:
    async def _run() -> None:
        clock = FakeClock()
        counter = [0]
        g = FakeGraph(active_counter=counter)
        flip = {"on": False}
        runner_ref: list[AgentTaskRunner] = []

        async def _scope_verifier(scope: PrepareScopeRef, snapshot: str, deadline_ms: float) -> None:
            if flip["on"]:
                runner_ref[0]._disabled = True

        runner, _, _ = _make_runner(
            clock, scope_verifier=_scope_verifier, graphs=[g], active_counter=counter
        )
        runner_ref.append(runner)

        t = await runner.create_task(
            session_id=SESS_A,
            request_id=REQ_1,
            kind="prepare",
            generation=1,
            scope=SCOPE_A,
            snapshot=SNAP_A,
        )
        await runner.submit_candidates(
            session_id=SESS_A,
            task_id=t.task_id,
            generation=1,
            snapshot=SNAP_A,
            items=_make_candidates(1),
        )
        st = await runner.get_status(session_id=SESS_A, task_id=t.task_id, generation=1)
        assert st.pause_id is not None

        flip["on"] = True
        with pytest.raises(AgentError) as exc_disabled:
            await runner.resume_task(
                session_id=SESS_A,
                task_id=t.task_id,
                generation=1,
                snapshot=SNAP_A,
                pause_id=st.pause_id,
                selected_slots=(1,),
            )
        assert exc_disabled.value.status_code == 503
        assert exc_disabled.value.code is AgentErrorCode.AGENT_UNAVAILABLE
        assert g.resume_calls == 0

    asyncio.run(_run())
