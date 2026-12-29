"""In-memory task lifecycle and single-use human-review pause runner (M28-BE-002).

Key invariants (T35-2 / HTTP.md / RUNTIME.md):
- Never performs external I/O or awaits `scope_reader` / graph execution while holding `_lock`.
- Enforces per-session slots (1 running, 1 waiting), process active cap (2), and bounded
  dedup/terminal metadata table (64, TTL 30s — never evicts live/unexpired entries).
- Monotonic clocks: 30s per active operation, 120s per pause wait; expiry checks are inclusive
  (`now_ms >= deadline_ms`). Polling never mints a new `pause_id` or extends deadline.
- Resume does atomic compare-and-claim after re-reading source outside the lock; if no running
  slot is available, returns 429 WITHOUT consuming a valid pause ticket.
- Only the winning `resume` response carries `selected_slots`; terminal `GET` never returns them.
- Failed thread cleanup keeps slot reserved, disables runner (`503 AGENT_UNAVAILABLE`), and
  records an anonymous failure counter — never fakes success.
- Zero persistence across process restarts.
"""

from __future__ import annotations

import asyncio
import math
import secrets
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.agent.state import (
    AUDIT_DIMENSIONS,
    AUDIT_RESUME_ACTIONS,
    MAX_CUMULATIVE_TRANSITIONS,
    MAX_GLOBAL_ACTIVE,
    MAX_SESSION_RUNNING,
    MAX_SESSION_WAITING,
    MAX_TERMINAL_RECORDS,
    OP_TIMEOUT_MS,
    TERMINAL_STATES,
    TERMINAL_TTL_MS,
    WAIT_TIMEOUT_MS,
    AgentError,
    AgentErrorCode,
    AuditCandidateSpec,
    AuditResumedResult,
    AuditScopeRef,
    CandidateSpec,
    CreateTaskResult,
    PrepareScopeRef,
    ReleasedResult,
    ResumedResult,
    StatusResult,
    SubmittedResult,
    TaskState,
    TerminalResult,
)


class GraphHandle(Protocol):
    """Minimal protocol implemented by injected prepare graphs (and test doubles)."""

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, selected_or_pause_slots, cumulative_steps)`."""

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, selected_slots, cumulative_steps)`."""

    async def aclose(self) -> bool:
        """Delete thread checkpoints/writes/blobs and return True iff completely empty."""


GraphFactory = Callable[[int], GraphHandle]
ScopeVerifier = Callable[[PrepareScopeRef, str, float], Awaitable[None]]
CandidateVerifier = Callable[[PrepareScopeRef, str, tuple[CandidateSpec, ...], float], Awaitable[None]]
AuditScopeVerifier = Callable[[AuditScopeRef, str, float], Awaitable[None]]
AuditCandidateVerifier = Callable[[AuditScopeRef, str, tuple[AuditCandidateSpec, ...], float], Awaitable[None]]


@dataclass
class _TaskRecord:
    task_id: str
    session_id: str
    request_id: str
    kind: str
    generation: int
    scope: PrepareScopeRef | AuditScopeRef
    snapshot: str
    state: TaskState
    created_ms: float
    op_deadline_ms: float
    create_fingerprint: tuple[object, ...]
    submitted: bool = False
    slots: tuple[int, ...] = ()
    pause_id: str | None = None
    wait_deadline_ms: float | None = None
    steps: int = 0
    cancel_fence: bool = False
    resuming: bool = False
    terminal_at_ms: float | None = None
    released: bool = False
    graph: GraphHandle | None = None
    cleanup_failed: bool = False
    active_slot_kind: str | None = "running"  # "running" | "waiting" | None
    inflight_tasks: set[asyncio.Task[Any]] = field(default_factory=set)
    wait_timer: asyncio.TimerHandle | None = None
    op_timer: asyncio.TimerHandle | None = None
    create_done: asyncio.Event = field(default_factory=asyncio.Event)
    create_error: AgentError | None = None


def _is_valid_hex32(val: str) -> bool:
    return (
        isinstance(val, str)
        and len(val) == 32
        and all(ch in "0123456789abcdef" for ch in val)
    )


def _is_valid_hex64(val: str) -> bool:
    return (
        isinstance(val, str)
        and len(val) == 64
        and all(ch in "0123456789abcdef" for ch in val)
    )


def _is_valid_generation(val: int) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 2_147_483_647


def _remaining_ms(deadline_ms: float, now_ms: float, max_ms: int = WAIT_TIMEOUT_MS) -> int:
    diff = deadline_ms - now_ms
    if diff <= 0:
        return 0
    return min(int(max_ms), int(math.ceil(diff)))


class AgentTaskRunner:
    """Process-local, bounded, race-safe task runner for Wave 28 prepare tasks."""

    def __init__(
        self,
        *,
        scope_verifier: ScopeVerifier,
        candidate_verifier: CandidateVerifier,
        graph_factory: GraphFactory,
        audit_scope_verifier: AuditScopeVerifier | None = None,
        audit_candidate_verifier: AuditCandidateVerifier | None = None,
        audit_graph_factory: GraphFactory | None = None,
        audit_enabled: bool = False,
        clock: Callable[[], float] = time.monotonic,
        op_timeout_ms: int = OP_TIMEOUT_MS,
        wait_timeout_ms: int = WAIT_TIMEOUT_MS,
        terminal_ttl_ms: int = TERMINAL_TTL_MS,
        max_terminal_records: int = MAX_TERMINAL_RECORDS,
        max_global_active: int = MAX_GLOBAL_ACTIVE,
        max_session_running: int = MAX_SESSION_RUNNING,
        max_session_waiting: int = MAX_SESSION_WAITING,
        max_transitions: int = MAX_CUMULATIVE_TRANSITIONS,
    ) -> None:
        self._scope_verifier = scope_verifier
        self._candidate_verifier = candidate_verifier
        self._graph_factory = graph_factory
        self._audit_scope_verifier = audit_scope_verifier
        self._audit_candidate_verifier = audit_candidate_verifier
        self._audit_graph_factory = audit_graph_factory
        self._audit_enabled = bool(audit_enabled)
        self._clock = clock
        self._op_timeout_ms = int(op_timeout_ms)
        self._wait_timeout_ms = int(wait_timeout_ms)
        self._terminal_ttl_ms = int(terminal_ttl_ms)
        self._max_terminal_records = int(max_terminal_records)
        self._max_global_active = int(max_global_active)
        self._max_session_running = int(max_session_running)
        self._max_session_waiting = int(max_session_waiting)
        self._max_transitions = int(max_transitions)

        self._lock = asyncio.Lock()
        self._tasks: dict[str, _TaskRecord] = {}
        self._dedup: dict[tuple[str, str], str] = {}
        self._session_max_gen: dict[str, int] = {}
        self._disabled = False
        self._shutting_down = False
        self._cleanup_tasks: set[asyncio.Task[None]] = set()
        self._failure_counts: Counter[str] = Counter()

    @property
    def is_disabled(self) -> bool:
        return self._disabled

    def get_task_kind(self, session_id: str, task_id: str) -> str | None:
        """Return task kind for an owned non-released task (used by ASGI route dispatch)."""
        rec = self._tasks.get(task_id)
        if rec is None or rec.session_id != session_id or rec.released:
            return None
        return rec.kind

    @property
    def failure_counts(self) -> dict[str, int]:
        return dict(self._failure_counts)

    @property
    def active_count(self) -> int:
        return sum(1 for r in self._tasks.values() if r.active_slot_kind is not None)

    @property
    def retained_count(self) -> int:
        return len(self._tasks)

    @property
    def dedup_count(self) -> int:
        return len(self._dedup)

    def _now_ms(self) -> float:
        return float(self._clock()) * 1000.0

    def _check_enabled(self) -> None:
        if self._disabled or self._shutting_down:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)

    def _cancel_timers(self, rec: _TaskRecord) -> None:
        if rec.wait_timer is not None:
            rec.wait_timer.cancel()
            rec.wait_timer = None
        if rec.op_timer is not None:
            rec.op_timer.cancel()
            rec.op_timer = None

    def _schedule_cleanup(self, rec: _TaskRecord) -> None:
        graph = rec.graph
        if graph is None:
            # No graph attached: slot can be freed immediately (unless prior cleanup failed).
            if not rec.cleanup_failed:
                rec.active_slot_kind = None
            return
        # Keep slot occupied until cleanup completes and confirms empty state.
        rec.graph = None

        async def _do_cleanup() -> None:
            ok = False
            try:
                ok = bool(await graph.aclose())
            except Exception:
                ok = False
            async with self._lock:
                if ok:
                    rec.active_slot_kind = None
                else:
                    rec.cleanup_failed = True
                    self._disabled = True
                    self._failure_counts["cleanup_failed"] += 1

        try:
            loop = asyncio.get_running_loop()
            t = loop.create_task(_do_cleanup())
            self._cleanup_tasks.add(t)
            t.add_done_callback(self._cleanup_tasks.discard)
        except RuntimeError:
            self._disabled = True
            rec.cleanup_failed = True
            self._failure_counts["cleanup_no_loop"] += 1

    async def _run_cleanup_sync(self, rec: _TaskRecord) -> None:
        """Await cleanup directly so callers see deterministic post-cleanup state."""
        graph = rec.graph
        if graph is None:
            if not rec.cleanup_failed:
                rec.active_slot_kind = None
            return
        rec.graph = None
        ok = False
        try:
            ok = bool(await graph.aclose())
        except Exception:
            ok = False
        async with self._lock:
            if ok:
                rec.active_slot_kind = None
            else:
                rec.cleanup_failed = True
                self._disabled = True
                self._failure_counts["cleanup_failed"] += 1

    def _transition_terminal_locked(
        self,
        rec: _TaskRecord,
        new_state: TaskState,
        now_ms: float,
    ) -> bool:
        """Mutually-exclusive transition into a terminal state. Must hold `_lock`."""
        if rec.state in TERMINAL_STATES:
            return False
        rec.state = new_state
        rec.cancel_fence = True
        rec.resuming = False
        rec.pause_id = None
        rec.wait_deadline_ms = None
        rec.slots = ()
        rec.terminal_at_ms = now_ms
        rec.create_done.set()
        self._cancel_timers(rec)
        return True

    def _prune_locked(self, now_ms: float) -> list[_TaskRecord]:
        """Expire overdue active tasks and purge expired terminal records. Must hold `_lock`."""
        to_cleanup: list[_TaskRecord] = []
        purge_ids: list[str] = []

        for tid, rec in self._tasks.items():
            if rec.state not in TERMINAL_STATES:
                if rec.state is TaskState.WAITING_INPUT:
                    if rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms:
                        self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                        to_cleanup.append(rec)
                else:
                    if now_ms >= rec.op_deadline_ms:
                        self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                        to_cleanup.append(rec)
            else:
                if (
                    rec.active_slot_kind is None
                    and not rec.cleanup_failed
                    and rec.terminal_at_ms is not None
                    and now_ms >= rec.terminal_at_ms + self._terminal_ttl_ms
                ):
                    purge_ids.append(tid)

        for tid in purge_ids:
            rec = self._tasks.pop(tid, None)
            if rec is not None:
                dedup_key = (rec.session_id, rec.request_id)
                if self._dedup.get(dedup_key) == tid:
                    del self._dedup[dedup_key]
        return to_cleanup

    def _schedule_timer(self, delay_ms: float, cb: Callable[[], None]) -> asyncio.TimerHandle | None:
        try:
            loop = asyncio.get_running_loop()
            return loop.call_later(max(0.0, delay_ms / 1000.0), cb)
        except RuntimeError:
            return None

    def _on_op_timeout(self, task_id: str) -> None:
        async def _expire() -> None:
            cleanup_rec: _TaskRecord | None = None
            async with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None or rec.state in TERMINAL_STATES or rec.state is TaskState.WAITING_INPUT:
                    return
                if self._now_ms() >= rec.op_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, self._now_ms())
                    cleanup_rec = rec
            if cleanup_rec is not None:
                await self._run_cleanup_sync(cleanup_rec)

        try:
            t = asyncio.get_running_loop().create_task(_expire())
            self._cleanup_tasks.add(t)
            t.add_done_callback(self._cleanup_tasks.discard)
        except RuntimeError:
            pass

    def _on_wait_timeout(self, task_id: str) -> None:
        async def _expire() -> None:
            cleanup_rec: _TaskRecord | None = None
            async with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None or rec.state is not TaskState.WAITING_INPUT:
                    return
                if rec.wait_deadline_ms is not None and self._now_ms() >= rec.wait_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, self._now_ms())
                    cleanup_rec = rec
            if cleanup_rec is not None:
                await self._run_cleanup_sync(cleanup_rec)

        try:
            t = asyncio.get_running_loop().create_task(_expire())
            self._cleanup_tasks.add(t)
            t.add_done_callback(self._cleanup_tasks.discard)
        except RuntimeError:
            pass

    def _count_slots_locked(self, session_id: str) -> tuple[int, int, int]:
        global_active = 0
        sess_running = 0
        sess_waiting = 0
        for rec in self._tasks.values():
            if rec.active_slot_kind is None:
                continue
            global_active += 1
            if rec.session_id == session_id:
                if rec.active_slot_kind == "running":
                    sess_running += 1
                elif rec.active_slot_kind == "waiting":
                    sess_waiting += 1
        return global_active, sess_running, sess_waiting

    def _get_owned_locked(self, session_id: str, task_id: str) -> _TaskRecord:
        rec = self._tasks.get(task_id)
        if rec is None or rec.session_id != session_id or rec.released:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        return rec

    async def _finalize_pending_cleanups(self, recs: list[_TaskRecord]) -> None:
        for r in recs:
            await self._run_cleanup_sync(r)

    async def _verify_with_deadline(
        self,
        fn: Callable[[], Awaitable[None]],
        deadline_ms: float,
    ) -> None:
        remaining = (deadline_ms - self._now_ms()) / 1000.0
        if remaining <= 0:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        try:
            await asyncio.wait_for(fn(), timeout=remaining)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def create_task(
        self,
        *,
        session_id: str,
        request_id: str,
        kind: str,
        generation: int,
        scope: PrepareScopeRef | AuditScopeRef,
        snapshot: str,
    ) -> CreateTaskResult:
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(request_id)
            or kind != "prepare"
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        fingerprint = (kind, generation, scope.meeting_id, scope.offset, snapshot)
        to_cleanup: list[_TaskRecord] = []
        replayed_rec: _TaskRecord | None = None
        new_rec: _TaskRecord | None = None
        lock_err: AgentError | None = None

        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))

            # Idempotency check on (session_id, request_id)
            dedup_key = (session_id, request_id)
            existing_id = self._dedup.get(dedup_key)
            if existing_id is not None:
                existing = self._tasks.get(existing_id)
                if existing is None:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif existing.create_fingerprint != fingerprint:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif (
                    existing.state in (TaskState.CREATED, TaskState.RUNNING)
                    and not existing.submitted
                    and not existing.released
                ):
                    replayed_rec = existing
                else:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            else:
                max_gen = self._session_max_gen.get(session_id, 0)
                if generation <= max_gen:
                    # Reject stale generation and duplicate generation with a different request_id.
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif len(self._tasks) >= self._max_terminal_records:
                    lock_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                else:
                    # Check whether higher-gen replacement will free slots in the same session.
                    # Never cancel existing tasks if capacity still cannot fit the new task.
                    same_session_active = [
                        old
                        for old in self._tasks.values()
                        if old.session_id == session_id and old.state not in TERMINAL_STATES
                    ]
                    global_active, sess_running, _sess_waiting = self._count_slots_locked(session_id)
                    freed_global = sum(1 for old in same_session_active if old.active_slot_kind is not None)
                    freed_running = sum(1 for old in same_session_active if old.active_slot_kind == "running")
                    if (global_active - freed_global) >= self._max_global_active or (
                        sess_running - freed_running
                    ) >= self._max_session_running:
                        lock_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                    else:
                        # Higher generation cancels older active tasks in the same workspace session.
                        for old in same_session_active:
                            self._transition_terminal_locked(old, TaskState.CANCELLED, now_ms)
                            to_cleanup.append(old)

                        task_id = secrets.token_hex(16)
                        op_deadline_ms = now_ms + self._op_timeout_ms
                        new_rec = _TaskRecord(
                            task_id=task_id,
                            session_id=session_id,
                            request_id=request_id,
                            kind=kind,
                            generation=generation,
                            scope=scope,
                            snapshot=snapshot,
                            state=TaskState.CREATED,
                            created_ms=now_ms,
                            op_deadline_ms=op_deadline_ms,
                            create_fingerprint=fingerprint,
                            active_slot_kind="running",
                        )
                        self._tasks[task_id] = new_rec
                        self._dedup[dedup_key] = task_id
                        self._session_max_gen[session_id] = generation

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err

        if replayed_rec is not None:
            if replayed_rec.state is TaskState.CREATED:
                await replayed_rec.create_done.wait()
            async with self._lock:
                if (
                    replayed_rec.state is TaskState.RUNNING
                    and not replayed_rec.submitted
                    and not replayed_rec.released
                    and not replayed_rec.cancel_fence
                ):
                    return CreateTaskResult(
                        task_id=replayed_rec.task_id,
                        generation=replayed_rec.generation,
                        state="RUNNING",
                        snapshot=replayed_rec.snapshot,
                        replayed=True,
                    )
                if replayed_rec.create_error is not None:
                    raise replayed_rec.create_error
                raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)

        assert new_rec is not None
        # Perform scope verification strictly outside the lock.
        try:
            try:
                await self._verify_with_deadline(
                    lambda: self._scope_verifier(scope, snapshot, new_rec.op_deadline_ms),
                    new_rec.op_deadline_ms,
                )
            except AgentError as exc:
                new_rec.create_error = exc
                term_state = (
                    TaskState.STALE
                    if exc.code is AgentErrorCode.AGENT_STALE
                    else TaskState.EXPIRED
                    if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                    else TaskState.FAILED
                )
                async with self._lock:
                    self._transition_terminal_locked(new_rec, term_state, self._now_ms())
                await self._run_cleanup_sync(new_rec)
                raise
            except Exception as exc:
                err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
                new_rec.create_error = err
                self._failure_counts["scope_verify_error"] += 1
                async with self._lock:
                    self._transition_terminal_locked(new_rec, TaskState.FAILED, self._now_ms())
                await self._run_cleanup_sync(new_rec)
                raise err from exc

            async with self._lock:
                now_ms = self._now_ms()
                if new_rec.cancel_fence or new_rec.state in TERMINAL_STATES:
                    conflict_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                    new_rec.create_error = conflict_err
                    raise conflict_err
                if now_ms >= new_rec.op_deadline_ms:
                    self._transition_terminal_locked(new_rec, TaskState.EXPIRED, now_ms)
                    expired_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                    new_rec.create_error = expired_err
                    expired = True
                else:
                    expired = False
                    new_rec.state = TaskState.RUNNING
                    new_rec.op_timer = self._schedule_timer(
                        new_rec.op_deadline_ms - now_ms,
                        lambda tid=new_rec.task_id: self._on_op_timeout(tid),
                    )
            if expired:
                await self._run_cleanup_sync(new_rec)
                raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        finally:
            new_rec.create_done.set()

        return CreateTaskResult(
            task_id=new_rec.task_id,
            generation=new_rec.generation,
            state="RUNNING",
            snapshot=new_rec.snapshot,
            replayed=False,
        )

    async def submit_candidates(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        items: tuple[CandidateSpec, ...],
    ) -> SubmittedResult:
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Validate slot monotonicity: 1..N contiguous ascending
        for idx, item in enumerate(items, start=1):
            if item.slot != idx:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.generation != generation or rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif rec.state is not TaskState.RUNNING or rec.submitted or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                else:
                    # Mark submitted before releasing lock to prevent concurrent double-submit.
                    rec.submitted = True
                    scope = rec.scope
                    op_deadline_ms = rec.op_deadline_ms

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err

        # Re-read source and verify candidate citations strictly outside the lock.
        try:
            await self._verify_with_deadline(
                lambda: self._candidate_verifier(scope, snapshot, items, op_deadline_ms),
                op_deadline_ms,
            )
        except AgentError as exc:
            term_state = (
                TaskState.STALE
                if exc.code is AgentErrorCode.AGENT_STALE
                else TaskState.EXPIRED
                if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                else TaskState.FAILED
            )
            async with self._lock:
                self._transition_terminal_locked(rec, term_state, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["candidate_verify_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        # Instantiate and start the real (or injected) graph outside the lock.
        slots = tuple(item.slot for item in items)
        try:
            graph = self._graph_factory(generation)
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["graph_init_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE) from exc

        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                rec.graph = graph
                discard_cancelled = True
                discard_expired = rec.state is TaskState.EXPIRED
            elif now_ms >= rec.op_deadline_ms:
                rec.graph = graph
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                discard_cancelled = True
                discard_expired = True
            else:
                rec.graph = graph
                discard_cancelled = False
                discard_expired = False
        if discard_cancelled:
            await self._run_cleanup_sync(rec)
            raise AgentError(
                410 if discard_expired else 409,
                AgentErrorCode.AGENT_EXPIRED if discard_expired else AgentErrorCode.AGENT_CONFLICT,
            )

        try:
            status_str, out_slots, steps = await graph.start(slots=slots, generation=generation)
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["graph_start_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        if steps > self._max_transitions:
            self._failure_counts["max_transitions_exceeded"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        cleanup_now = False
        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                cleanup_now = True
                result_error = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            elif now_ms >= rec.op_deadline_ms:
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                cleanup_now = True
                result_error = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
            elif not slots and status_str == TaskState.DONE.value:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                cleanup_now = True
                result_error = None
                ret = SubmittedResult(task_id=rec.task_id, generation=rec.generation, state="DONE")
            elif slots and status_str == TaskState.WAITING_INPUT.value:
                # Check per-session waiting slot cap before transitioning.
                _, _, sess_waiting = self._count_slots_locked(session_id)
                if sess_waiting >= self._max_session_waiting:
                    self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                    cleanup_now = True
                    result_error = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                else:
                    self._cancel_timers(rec)
                    rec.steps = steps
                    rec.state = TaskState.WAITING_INPUT
                    rec.active_slot_kind = "waiting"
                    rec.slots = tuple(out_slots) if out_slots else slots
                    # Mint opaque single-use pause ticket ONLY AFTER graph confirms interrupt.
                    rec.pause_id = secrets.token_hex(16)
                    rec.wait_deadline_ms = now_ms + self._wait_timeout_ms
                    rec.wait_timer = self._schedule_timer(
                        self._wait_timeout_ms,
                        lambda tid=rec.task_id: self._on_wait_timeout(tid),
                    )
                    result_error = None
                    ret = SubmittedResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state="WAITING_INPUT",
                    )
            else:
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                cleanup_now = True
                result_error = AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        if cleanup_now:
            await self._run_cleanup_sync(rec)
        if result_error is not None:
            raise result_error
        return ret

    async def get_status(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
    ) -> StatusResult:
        if not _is_valid_hex32(session_id) or not _is_valid_hex32(task_id) or not _is_valid_generation(generation):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        async with self._lock:
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.generation != generation:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is TaskState.WAITING_INPUT and rec.wait_deadline_ms is not None:
                    rem = _remaining_ms(rec.wait_deadline_ms, now_ms, self._wait_timeout_ms)
                    if rem <= 0:
                        self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                        to_cleanup.append(rec)
                        res = StatusResult(task_id=rec.task_id, generation=rec.generation, state=TaskState.EXPIRED.value)
                    else:
                        res = StatusResult(
                            task_id=rec.task_id,
                            generation=rec.generation,
                            state=TaskState.WAITING_INPUT.value,
                            pause_id=rec.pause_id,
                            remaining_ms=rem,
                            slots=rec.slots,
                        )
                else:
                    res = StatusResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state=rec.state.value,
                    )

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err
        return res

    async def resume_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        selected_slots: tuple[int, ...],
    ) -> ResumedResult:
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex32(pause_id)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Resume operation gets its own 30s active budget (never extends wait_deadline_ms).
        resume_op_deadline_ms = self._now_ms() + self._op_timeout_ms
        to_cleanup: list[_TaskRecord] = []

        # Phase 1: pre-check ownership, generation, ticket, wait deadline, and subset.
        lock_err: AgentError | None = None
        expired_early = False
        empty_cancel = False
        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.generation != generation or rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif rec.state is not TaskState.WAITING_INPUT or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                    to_cleanup.append(rec)
                    expired_early = True
                elif rec.pause_id != pause_id:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif (
                    len(selected_slots) != len(set(selected_slots))
                    or tuple(sorted(selected_slots)) != selected_slots
                    or not set(selected_slots).issubset(set(rec.slots))
                ):
                    lock_err = AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                elif not selected_slots:
                    # Empty selection cancels immediately without re-reading source.
                    self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                    to_cleanup.append(rec)
                    empty_cancel = True
                else:
                    scope = rec.scope

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err
        if expired_early:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        if empty_cancel:
            return ResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                selected_slots=(),
            )

        # Phase 2: re-read source strictly outside the lock.
        try:
            await self._verify_with_deadline(
                lambda: self._scope_verifier(scope, snapshot, resume_op_deadline_ms),
                resume_op_deadline_ms,
            )
        except AgentError as exc:
            if exc.code is AgentErrorCode.AGENT_STALE:
                async with self._lock:
                    if (
                        rec.generation == generation
                        and rec.state is TaskState.WAITING_INPUT
                        and not rec.cancel_fence
                    ):
                        self._transition_terminal_locked(rec, TaskState.STALE, self._now_ms())
                        stale_cleanup = True
                    else:
                        stale_cleanup = False
                if stale_cleanup:
                    await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["resume_verify_error"] += 1
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        # Phase 3: atomic compare-and-claim in short critical section.
        # If no running slot is available, raise 429 WITHOUT consuming the valid pause ticket.
        async with self._lock:
            now_ms = self._now_ms()
            if self._disabled or self._shutting_down:
                claim_err: AgentError | None = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
                claim_cleanup = False
            elif rec.state is TaskState.EXPIRED or (rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms):
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                claim_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                claim_cleanup = True
            elif rec.state is TaskState.STALE:
                claim_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                claim_cleanup = False
            elif (
                rec.state is not TaskState.WAITING_INPUT
                or rec.cancel_fence
                or rec.resuming
                or rec.pause_id != pause_id
                or rec.generation != generation
            ):
                claim_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                claim_cleanup = False
            else:
                _, sess_running, _ = self._count_slots_locked(session_id)
                if sess_running >= self._max_session_running:
                    # Leave pause_id, waiting state, and deadline completely intact!
                    claim_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                    claim_cleanup = False
                elif now_ms >= resume_op_deadline_ms:
                    claim_err = AgentError(504, AgentErrorCode.AGENT_TIMEOUT)
                    claim_cleanup = False
                else:
                    # Atomic claim: consume pause ticket and move waiting -> running.
                    self._cancel_timers(rec)
                    rec.pause_id = None
                    rec.wait_deadline_ms = None
                    rec.resuming = True
                    rec.state = TaskState.RUNNING
                    rec.active_slot_kind = "running"
                    rec.op_deadline_ms = resume_op_deadline_ms
                    graph = rec.graph
                    claim_err = None
                    claim_cleanup = False

        if claim_cleanup:
            await self._run_cleanup_sync(rec)
        if claim_err is not None:
            raise claim_err

        if graph is None:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)

        # Phase 4: invoke graph resume strictly outside lock.
        try:
            status_str, out_slots, steps = await graph.resume(
                selected_slots=selected_slots,
                action="accept",
            )
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["graph_resume_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        if steps > self._max_transitions:
            self._failure_counts["max_transitions_exceeded"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        # Phase 5: final fence & deadline check before returning selected_slots.
        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                final_err: AgentError | None = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            elif now_ms >= resume_op_deadline_ms:
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                final_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
            elif status_str != TaskState.DONE.value or tuple(out_slots) != selected_slots:
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                final_err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
            else:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                final_err = None

        await self._run_cleanup_sync(rec)
        if final_err is not None:
            raise final_err

        return ResumedResult(
            task_id=task_id,
            generation=generation,
            state="DONE",
            selected_slots=selected_slots,
        )

    async def cancel_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
    ) -> TerminalResult:
        if not _is_valid_hex32(session_id) or not _is_valid_hex32(task_id) or not _is_valid_generation(generation):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        async with self._lock:
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.generation != generation:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                else:
                    if rec.state not in TERMINAL_STATES:
                        self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                        to_cleanup.append(rec)
                    res = TerminalResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state=rec.state.value,
                    )

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err
        return res

    async def release_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
    ) -> ReleasedResult:
        if not _is_valid_hex32(session_id) or not _is_valid_hex32(task_id) or not _is_valid_generation(generation):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        async with self._lock:
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            rec = self._tasks.get(task_id)
            if rec is None or rec.session_id != session_id:
                lock_err = AgentError(404, AgentErrorCode.NOT_FOUND)
            elif rec.generation != generation:
                lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            else:
                if rec.state not in TERMINAL_STATES:
                    self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                    to_cleanup.append(rec)
                rec.released = True

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err
        return ReleasedResult(released=True)

    async def shutdown(self) -> None:
        """Cancel every active task and await full thread cleanup."""
        recs: list[_TaskRecord] = []
        async with self._lock:
            self._shutting_down = True
            now_ms = self._now_ms()
            for rec in list(self._tasks.values()):
                if rec.state not in TERMINAL_STATES:
                    self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                recs.append(rec)
        for rec in recs:
            await self._run_cleanup_sync(rec)
        pending = list(self._cleanup_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        async with self._lock:
            self._tasks.clear()
            self._dedup.clear()
            self._session_max_gen.clear()

    # -----------------------------------------------------------------------
    # Wave 29 `kind="audit"` task lifecycle (fail-closed, zero persistence)
    # -----------------------------------------------------------------------

    def _require_audit_ready(self) -> tuple[AuditScopeVerifier, AuditCandidateVerifier, GraphFactory]:
        if not self._audit_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if (
            self._audit_scope_verifier is None
            or self._audit_candidate_verifier is None
            or self._audit_graph_factory is None
        ):
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return self._audit_scope_verifier, self._audit_candidate_verifier, self._audit_graph_factory

    async def create_audit_task(
        self,
        *,
        session_id: str,
        request_id: str,
        generation: int,
        scope: AuditScopeRef,
        snapshot: str,
    ) -> CreateTaskResult:
        audit_scope_verifier, _cand_ver, _graph_fac = self._require_audit_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(request_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not isinstance(scope, AuditScopeRef)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        fingerprint = (
            "audit",
            generation,
            scope.kb_id,
            scope.old_doc.doc_id,
            scope.old_doc.version,
            scope.meeting.meeting_id,
            scope.meeting.offset,
            scope.new_doc.doc_id,
            scope.new_doc.version,
            snapshot,
        )
        to_cleanup: list[_TaskRecord] = []
        replayed_rec: _TaskRecord | None = None
        new_rec: _TaskRecord | None = None
        lock_err: AgentError | None = None

        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))

            dedup_key = (session_id, request_id)
            existing_id = self._dedup.get(dedup_key)
            if existing_id is not None:
                existing = self._tasks.get(existing_id)
                if existing is None or existing.create_fingerprint != fingerprint:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif (
                    existing.state in (TaskState.CREATED, TaskState.RUNNING)
                    and not existing.submitted
                    and not existing.released
                ):
                    replayed_rec = existing
                else:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            else:
                max_gen = self._session_max_gen.get(session_id, 0)
                if generation <= max_gen:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif len(self._tasks) >= self._max_terminal_records:
                    lock_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                else:
                    same_session_active = [
                        old
                        for old in self._tasks.values()
                        if old.session_id == session_id and old.state not in TERMINAL_STATES
                    ]
                    global_active, sess_running, _sess_waiting = self._count_slots_locked(session_id)
                    freed_global = sum(1 for old in same_session_active if old.active_slot_kind is not None)
                    freed_running = sum(1 for old in same_session_active if old.active_slot_kind == "running")
                    if (global_active - freed_global) >= self._max_global_active or (
                        sess_running - freed_running
                    ) >= self._max_session_running:
                        lock_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                    else:
                        for old in same_session_active:
                            self._transition_terminal_locked(old, TaskState.CANCELLED, now_ms)
                            to_cleanup.append(old)
                        task_id = secrets.token_hex(16)
                        op_deadline_ms = now_ms + self._op_timeout_ms
                        new_rec = _TaskRecord(
                            task_id=task_id,
                            session_id=session_id,
                            request_id=request_id,
                            kind="audit",
                            generation=generation,
                            scope=scope,
                            snapshot=snapshot,
                            state=TaskState.CREATED,
                            created_ms=now_ms,
                            op_deadline_ms=op_deadline_ms,
                            create_fingerprint=fingerprint,
                            active_slot_kind="running",
                        )
                        self._tasks[task_id] = new_rec
                        self._dedup[dedup_key] = task_id
                        self._session_max_gen[session_id] = generation

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err

        if replayed_rec is not None:
            if replayed_rec.state is TaskState.CREATED:
                await replayed_rec.create_done.wait()
            async with self._lock:
                if (
                    replayed_rec.state is TaskState.RUNNING
                    and not replayed_rec.submitted
                    and not replayed_rec.released
                    and not replayed_rec.cancel_fence
                ):
                    return CreateTaskResult(
                        task_id=replayed_rec.task_id,
                        generation=replayed_rec.generation,
                        state="RUNNING",
                        snapshot=replayed_rec.snapshot,
                        replayed=True,
                    )
                if replayed_rec.create_error is not None:
                    raise replayed_rec.create_error
                raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)

        assert new_rec is not None
        try:
            try:
                await self._verify_with_deadline(
                    lambda: audit_scope_verifier(scope, snapshot, new_rec.op_deadline_ms),
                    new_rec.op_deadline_ms,
                )
            except AgentError as exc:
                new_rec.create_error = exc
                term_state = (
                    TaskState.STALE
                    if exc.code is AgentErrorCode.AGENT_STALE
                    else TaskState.EXPIRED
                    if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                    else TaskState.FAILED
                )
                async with self._lock:
                    self._transition_terminal_locked(new_rec, term_state, self._now_ms())
                await self._run_cleanup_sync(new_rec)
                raise
            except Exception as exc:
                err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
                new_rec.create_error = err
                self._failure_counts["audit_scope_verify_error"] += 1
                async with self._lock:
                    self._transition_terminal_locked(new_rec, TaskState.FAILED, self._now_ms())
                await self._run_cleanup_sync(new_rec)
                raise err from exc

            async with self._lock:
                now_ms = self._now_ms()
                if new_rec.cancel_fence or new_rec.state in TERMINAL_STATES:
                    conflict_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                    new_rec.create_error = conflict_err
                    raise conflict_err
                if now_ms >= new_rec.op_deadline_ms:
                    self._transition_terminal_locked(new_rec, TaskState.EXPIRED, now_ms)
                    expired_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                    new_rec.create_error = expired_err
                    expired = True
                else:
                    expired = False
                    new_rec.state = TaskState.RUNNING
                    new_rec.op_timer = self._schedule_timer(
                        new_rec.op_deadline_ms - now_ms,
                        lambda tid=new_rec.task_id: self._on_op_timeout(tid),
                    )
            if expired:
                await self._run_cleanup_sync(new_rec)
                raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        finally:
            new_rec.create_done.set()

        return CreateTaskResult(
            task_id=new_rec.task_id,
            generation=new_rec.generation,
            state="RUNNING",
            snapshot=new_rec.snapshot,
            replayed=False,
        )

    async def submit_audit_candidates(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        items: tuple[AuditCandidateSpec, ...],
    ) -> SubmittedResult:
        _scope_ver, audit_candidate_verifier, audit_graph_factory = self._require_audit_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        if not items:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Lazy-import Wave 29 audit helpers only after `_require_audit_ready()` so W28-only
        # frozen builds (which exclude `app.agent.audit`) never fail when importing `runner`.
        from app.agent.audit import VERDICT_VERIFIED, classify_verdict_code

        # Pre-compute opaque integer verdict codes (strict anti-trust reclassification).
        slots = tuple(item.slot for item in items)
        raw_verdicts = tuple(
            classify_verdict_code(
                client_verdict=item.verdict,
                dimensions=item.dimensions,
                gap_codes=item.gap_codes,
                weak_clue_count=item.weak_clue_count,
            )
            for item in items
        )
        has_gap_flags = tuple(bool(item.gap_codes) for item in items)
        complete_dims_flags = tuple(set(item.dimensions) == AUDIT_DIMENSIONS for item in items)
        weak_clue_counts = tuple(item.weak_clue_count for item in items)

        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.kind != "audit":
                    lock_err = AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.generation != generation:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is not TaskState.RUNNING or rec.submitted or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                else:
                    rec.submitted = True
                    assert isinstance(rec.scope, AuditScopeRef)
                    scope = rec.scope
                    op_deadline_ms = rec.op_deadline_ms

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err

        try:
            await self._verify_with_deadline(
                lambda: audit_candidate_verifier(scope, snapshot, items, op_deadline_ms),
                op_deadline_ms,
            )
        except AgentError as exc:
            term_state = (
                TaskState.STALE
                if exc.code is AgentErrorCode.AGENT_STALE
                else TaskState.EXPIRED
                if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                else TaskState.FAILED
            )
            async with self._lock:
                self._transition_terminal_locked(rec, term_state, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["audit_candidate_verify_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        try:
            graph = audit_graph_factory(generation)
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["audit_graph_init_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE) from exc

        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                rec.graph = graph
                discard_cancelled = True
                discard_expired = rec.state is TaskState.EXPIRED
            elif now_ms >= rec.op_deadline_ms:
                rec.graph = graph
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                discard_cancelled = True
                discard_expired = True
            else:
                rec.graph = graph
                discard_cancelled = False
                discard_expired = False
        if discard_cancelled:
            await self._run_cleanup_sync(rec)
            raise AgentError(
                410 if discard_expired else 409,
                AgentErrorCode.AGENT_EXPIRED if discard_expired else AgentErrorCode.AGENT_CONFLICT,
            )

        try:
            start_fn: Any = graph.start
            status_str, out_slots, steps = await start_fn(
                slots=slots,
                generation=generation,
                raw_verdicts=raw_verdicts,
                has_gap_flags=has_gap_flags,
                complete_dims_flags=complete_dims_flags,
                weak_clue_counts=weak_clue_counts,
            )
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["audit_graph_start_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        if steps > self._max_transitions:
            self._failure_counts["max_transitions_exceeded"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        all_clean = all(v == VERDICT_VERIFIED for v in raw_verdicts)
        cleanup_now = False
        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                cleanup_now = True
                result_error = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            elif now_ms >= rec.op_deadline_ms:
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                cleanup_now = True
                result_error = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
            elif all_clean and status_str == TaskState.DONE.value:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                cleanup_now = True
                result_error = None
                ret = SubmittedResult(task_id=rec.task_id, generation=rec.generation, state="DONE")
            elif status_str == TaskState.WAITING_INPUT.value and out_slots:
                _, _, sess_waiting = self._count_slots_locked(session_id)
                if sess_waiting >= self._max_session_waiting:
                    self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                    cleanup_now = True
                    result_error = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                else:
                    self._cancel_timers(rec)
                    rec.steps = steps
                    rec.state = TaskState.WAITING_INPUT
                    rec.active_slot_kind = "waiting"
                    rec.slots = tuple(out_slots)
                    rec.pause_id = secrets.token_hex(16)
                    rec.wait_deadline_ms = now_ms + self._wait_timeout_ms
                    rec.wait_timer = self._schedule_timer(
                        self._wait_timeout_ms,
                        lambda tid=rec.task_id: self._on_wait_timeout(tid),
                    )
                    result_error = None
                    ret = SubmittedResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state="WAITING_INPUT",
                    )
            else:
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                cleanup_now = True
                result_error = AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        if cleanup_now:
            await self._run_cleanup_sync(rec)
        if result_error is not None:
            raise result_error
        return ret

    async def resume_audit_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        action: str,
    ) -> AuditResumedResult:
        audit_scope_verifier, _cand_ver, _graph_fac = self._require_audit_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex32(pause_id)
            or action not in AUDIT_RESUME_ACTIONS
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        resume_op_deadline_ms = self._now_ms() + self._op_timeout_ms
        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        expired_early = False
        cancel_now = False
        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.kind != "audit":
                    lock_err = AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms and rec.state is TaskState.WAITING_INPUT:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                    to_cleanup.append(rec)
                    expired_early = True
                elif rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.generation != generation or rec.state is not TaskState.WAITING_INPUT or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.pause_id != pause_id:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif action in ("reselect", "cancel"):
                    self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                    to_cleanup.append(rec)
                    cancel_now = True
                else:
                    assert isinstance(rec.scope, AuditScopeRef)
                    scope = rec.scope
                    expected_pending = rec.slots

        await self._finalize_pending_cleanups(to_cleanup)
        if lock_err is not None:
            raise lock_err
        if expired_early:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        if cancel_now:
            return AuditResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                action=action,  # type: ignore[arg-type]
                pending_slots=(),
            )

        # `keep_pending`: re-read all three sources strictly outside the lock.
        try:
            await self._verify_with_deadline(
                lambda: audit_scope_verifier(scope, snapshot, resume_op_deadline_ms),
                resume_op_deadline_ms,
            )
        except AgentError as exc:
            if exc.code is AgentErrorCode.AGENT_STALE:
                async with self._lock:
                    if rec.generation == generation and rec.state is TaskState.WAITING_INPUT and not rec.cancel_fence:
                        self._transition_terminal_locked(rec, TaskState.STALE, self._now_ms())
                        stale_cleanup = True
                    else:
                        stale_cleanup = False
                if stale_cleanup:
                    await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["audit_resume_verify_error"] += 1
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        async with self._lock:
            now_ms = self._now_ms()
            if self._disabled or self._shutting_down:
                claim_err: AgentError | None = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
                claim_cleanup = False
            elif rec.state is TaskState.EXPIRED or (rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms):
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                claim_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                claim_cleanup = True
            elif rec.state is TaskState.STALE:
                claim_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                claim_cleanup = False
            elif (
                rec.state is not TaskState.WAITING_INPUT
                or rec.cancel_fence
                or rec.resuming
                or rec.pause_id != pause_id
                or rec.generation != generation
            ):
                claim_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                claim_cleanup = False
            else:
                _, sess_running, _ = self._count_slots_locked(session_id)
                if sess_running >= self._max_session_running:
                    claim_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                    claim_cleanup = False
                elif now_ms >= resume_op_deadline_ms:
                    claim_err = AgentError(504, AgentErrorCode.AGENT_TIMEOUT)
                    claim_cleanup = False
                else:
                    self._cancel_timers(rec)
                    rec.pause_id = None
                    rec.wait_deadline_ms = None
                    rec.resuming = True
                    rec.state = TaskState.RUNNING
                    rec.active_slot_kind = "running"
                    rec.op_deadline_ms = resume_op_deadline_ms
                    graph = rec.graph
                    claim_err = None
                    claim_cleanup = False

        if claim_cleanup:
            await self._run_cleanup_sync(rec)
        if claim_err is not None:
            raise claim_err

        if graph is None:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)

        try:
            status_str, out_pending, steps = await graph.resume(selected_slots=(), action="keep_pending")
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts["audit_graph_resume_error"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        if steps > self._max_transitions:
            self._failure_counts["max_transitions_exceeded"] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)

        async with self._lock:
            now_ms = self._now_ms()
            if rec.cancel_fence or rec.state in TERMINAL_STATES:
                final_err: AgentError | None = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            elif now_ms >= resume_op_deadline_ms:
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                final_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
            elif status_str != TaskState.DONE.value or tuple(out_pending) != expected_pending:
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                final_err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
            else:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                final_err = None

        await self._run_cleanup_sync(rec)
        if final_err is not None:
            raise final_err

        return AuditResumedResult(
            task_id=task_id,
            generation=generation,
            state="DONE",
            action="keep_pending",
            pending_slots=expected_pending,
        )
