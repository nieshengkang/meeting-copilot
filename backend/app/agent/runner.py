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
from typing import Any, Literal, Protocol, TypeVar, cast

from app.agent.state import (
    AUDIT_DIMENSIONS,
    AUDIT_RESUME_ACTIONS,
    HANDOFF_ACTIONS,
    HANDOFF_PERMIT_TTL_SEC,
    LINEAGE_RESUME_ACTIONS,
    MAX_CUMULATIVE_TRANSITIONS,
    MAX_GLOBAL_ACTIVE,
    MAX_SESSION_RUNNING,
    MAX_SESSION_WAITING,
    MAX_TERMINAL_RECORDS,
    OP_TIMEOUT_MS,
    TERMINAL_STATES,
    TERMINAL_TTL_MS,
    VALIDATION_RESUME_ACTIONS,
    WAIT_TIMEOUT_MS,
    AgentError,
    AgentErrorCode,
    AuditCandidateSpec,
    AuditResumedResult,
    AuditScopeRef,
    CandidateSpec,
    CopyPermitSpec,
    CreateTaskResult,
    HandoffCandidateSpec,
    HandoffResumedResult,
    HandoffScopeRef,
    LineageCandidateSpec,
    LineageResumedResult,
    LineageScopeRef,
    PrepareScopeRef,
    ReleasedResult,
    ResumedResult,
    StatusResult,
    SubmittedResult,
    TaskState,
    TerminalResult,
    ValidationCandidateSpec,
    ValidationResumedResult,
    ValidationScopeRef,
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


@dataclass(frozen=True)
class _AuditStartPayload:
    slots: tuple[int, ...]
    generation: int
    raw_verdicts: tuple[int, ...]
    has_gap_flags: tuple[bool, ...]
    complete_dims_flags: tuple[bool, ...]
    weak_clue_counts: tuple[int, ...]


class AuditGraphHandle(Protocol):
    """Minimal protocol implemented by injected audit graphs (and test doubles)."""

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
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def aclose(self) -> bool:
        """Delete thread checkpoints/writes/blobs and return True iff completely empty."""


class LineageGraphHandle(Protocol):
    """Minimal protocol implemented by injected lineage graphs (and test doubles)."""

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        status_codes: tuple[int, ...],
        premise_flags: tuple[bool, ...],
        same_name_flags: tuple[bool, ...],
        cross_conflict_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def aclose(self) -> bool:
        """Delete thread checkpoints/writes/blobs and return True iff completely empty."""


class ValidationGraphHandle(Protocol):
    """Minimal protocol implemented by injected validation graphs (and test doubles)."""

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        category_codes: tuple[int, ...],
        determinable_flags: tuple[bool, ...],
        four_tuple_flags: tuple[bool, ...],
        has_gap_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def aclose(self) -> bool:
        """Delete thread checkpoints/writes/blobs and return True iff completely empty."""


class HandoffGraphHandle(Protocol):
    """Minimal protocol implemented by injected handoff graphs (and test doubles)."""

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        section_codes: tuple[int, ...],
        verified_flags: tuple[bool, ...],
        user_edited_flags: tuple[bool, ...],
        has_gap_flags: tuple[bool, ...],
        has_ref_flags: tuple[bool, ...],
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, wait_slots, cumulative_steps)`."""

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        """Return `(status, pending_slots, cumulative_steps)`."""

    async def aclose(self) -> bool:
        """Delete thread checkpoints/writes/blobs and return True iff completely empty."""


GraphFactory = Callable[[int], GraphHandle]
AuditGraphFactory = Callable[[int], AuditGraphHandle]
LineageGraphFactory = Callable[[int], LineageGraphHandle]
ValidationGraphFactory = Callable[[int], ValidationGraphHandle]
HandoffGraphFactory = Callable[[int], HandoffGraphHandle]
_GraphT = TypeVar(
    "_GraphT",
    GraphHandle,
    AuditGraphHandle,
    LineageGraphHandle,
    ValidationGraphHandle,
    HandoffGraphHandle,
)
_ResumeResT = TypeVar("_ResumeResT")
ScopeVerifier = Callable[[PrepareScopeRef, str, float], Awaitable[None]]
CandidateVerifier = Callable[[PrepareScopeRef, str, tuple[CandidateSpec, ...], float], Awaitable[None]]
AuditScopeVerifier = Callable[[AuditScopeRef, str, float], Awaitable[None]]
AuditCandidateVerifier = Callable[[AuditScopeRef, str, tuple[AuditCandidateSpec, ...], float], Awaitable[None]]
LineageScopeVerifier = Callable[[LineageScopeRef, str, float], Awaitable[None]]
LineageCandidateVerifier = Callable[[LineageScopeRef, str, tuple[LineageCandidateSpec, ...], float], Awaitable[None]]
ValidationScopeVerifier = Callable[[ValidationScopeRef, str, float], Awaitable[None]]
ValidationCandidateVerifier = Callable[[ValidationScopeRef, str, tuple[ValidationCandidateSpec, ...], float], Awaitable[None]]
HandoffScopeVerifier = Callable[[HandoffScopeRef, str, float], Awaitable[None]]
HandoffCandidateVerifier = Callable[[HandoffScopeRef, str, tuple[HandoffCandidateSpec, ...], float], Awaitable[None]]

_DEPENDENCY_TRACKED_KINDS: frozenset[str] = frozenset({"lineage", "validation", "handoff"})


@dataclass
class _TaskRecord:
    task_id: str
    session_id: str
    request_id: str
    kind: str
    generation: int
    scope: PrepareScopeRef | AuditScopeRef | LineageScopeRef | ValidationScopeRef | HandoffScopeRef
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
    graph: (
        GraphHandle
        | AuditGraphHandle
        | LineageGraphHandle
        | ValidationGraphHandle
        | HandoffGraphHandle
        | None
    ) = None
    cleanup_failed: bool = False
    active_slot_kind: str | None = "running"  # "running" | "waiting" | None
    inflight_tasks: set[asyncio.Task[Any]] = field(default_factory=set)
    wait_timer: asyncio.TimerHandle | None = None
    op_timer: asyncio.TimerHandle | None = None
    retention_timer: asyncio.TimerHandle | None = None
    cleanup_in_flight: bool = False
    cleanup_done: asyncio.Event = field(default_factory=asyncio.Event)
    create_done: asyncio.Event = field(default_factory=asyncio.Event)
    create_error: AgentError | None = None
    preview_digest: str | None = None
    permit_blocked: bool = False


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
        audit_graph_factory: AuditGraphFactory | None = None,
        audit_enabled: bool = False,
        lineage_scope_verifier: LineageScopeVerifier | None = None,
        lineage_reread_scope_verifier: LineageScopeVerifier | None = None,
        lineage_candidate_verifier: LineageCandidateVerifier | None = None,
        lineage_graph_factory: LineageGraphFactory | None = None,
        lineage_enabled: bool = False,
        validation_scope_verifier: ValidationScopeVerifier | None = None,
        validation_reread_scope_verifier: ValidationScopeVerifier | None = None,
        validation_candidate_verifier: ValidationCandidateVerifier | None = None,
        validation_graph_factory: ValidationGraphFactory | None = None,
        validation_enabled: bool = False,
        handoff_scope_verifier: HandoffScopeVerifier | None = None,
        handoff_reread_scope_verifier: HandoffScopeVerifier | None = None,
        handoff_candidate_verifier: HandoffCandidateVerifier | None = None,
        handoff_graph_factory: HandoffGraphFactory | None = None,
        handoff_receipt_store: Any | None = None,
        handoff_enabled: bool = False,
        dependency_tracker: Any | None = None,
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
        self._lineage_scope_verifier = lineage_scope_verifier
        self._lineage_reread_scope_verifier = lineage_reread_scope_verifier
        self._lineage_candidate_verifier = lineage_candidate_verifier
        self._lineage_graph_factory = lineage_graph_factory
        self._lineage_enabled = bool(lineage_enabled)
        self._validation_scope_verifier = validation_scope_verifier
        self._validation_reread_scope_verifier = validation_reread_scope_verifier
        self._validation_candidate_verifier = validation_candidate_verifier
        self._validation_graph_factory = validation_graph_factory
        self._validation_enabled = bool(validation_enabled)
        self._handoff_scope_verifier = handoff_scope_verifier
        self._handoff_reread_scope_verifier = handoff_reread_scope_verifier
        self._handoff_candidate_verifier = handoff_candidate_verifier
        self._handoff_graph_factory = handoff_graph_factory
        self._handoff_receipt_store = handoff_receipt_store
        self._handoff_enabled = bool(handoff_enabled)
        if (
            self._lineage_enabled or self._validation_enabled or self._handoff_enabled
        ) and dependency_tracker is None:
            from app.agent.dependencies import SelectionDependencyTracker

            self._dependency_tracker: Any | None = SelectionDependencyTracker()
        else:
            self._dependency_tracker = dependency_tracker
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
        self._pending_replace_sessions: dict[str, asyncio.Event] = {}
        self._disabled = False
        self._shutting_down = False
        self._cleanup_tasks: set[asyncio.Task[None]] = set()
        self._failure_counts: Counter[str] = Counter()

    @property
    def is_disabled(self) -> bool:
        return self._disabled

    @property
    def dependency_tracker(self) -> Any | None:
        return self._dependency_tracker

    @property
    def handoff_receipt_store(self) -> Any | None:
        return self._handoff_receipt_store

    def _unregister_dependency(self, task_id: str) -> None:
        if self._dependency_tracker is not None:
            self._dependency_tracker.unregister(task_id)

    def _revoke_handoff_task(self, task_id: str) -> None:
        if self._handoff_receipt_store is not None:
            self._handoff_receipt_store.revoke_task(task_id)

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

    @property
    def session_index_count(self) -> int:
        return len(self._session_max_gen)

    @property
    def active_timer_count(self) -> int:
        total = 0
        for rec in self._tasks.values():
            if rec.wait_timer is not None:
                total += 1
            if rec.op_timer is not None:
                total += 1
            if rec.retention_timer is not None:
                total += 1
        return total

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
        if rec.retention_timer is not None:
            rec.retention_timer.cancel()
            rec.retention_timer = None

    async def _run_cleanup_sync(self, rec: _TaskRecord) -> bool:
        """Single-flight cleanup: concurrent callers wait for in-flight aclose() (B1/H2)."""
        while True:
            async with self._lock:
                if rec.cleanup_in_flight:
                    wait_ev = rec.cleanup_done
                elif rec.graph is not None:
                    graph = rec.graph
                    rec.graph = None
                    rec.cleanup_in_flight = True
                    rec.cleanup_done = asyncio.Event()
                    if rec.active_slot_kind is None:
                        rec.active_slot_kind = "running"
                    if rec.retention_timer is not None:
                        rec.retention_timer.cancel()
                        rec.retention_timer = None
                    wait_ev = None
                else:
                    if not rec.cleanup_failed:
                        rec.active_slot_kind = None
                        self._arm_retention_or_purge_single_locked(rec, self._now_ms())
                    return not rec.cleanup_failed

            if wait_ev is not None:
                await wait_ev.wait()
                continue

            ok = False
            try:
                ok = bool(await graph.aclose())
            except asyncio.CancelledError:
                rec.cleanup_in_flight = False
                rec.cleanup_failed = True
                if rec.state is TaskState.DONE:
                    rec.state = TaskState.FAILED
                    if rec.kind == "handoff":
                        self._revoke_handoff_task(rec.task_id)
                if rec.active_slot_kind is None:
                    rec.active_slot_kind = "running"
                self._disabled = True
                self._failure_counts["cleanup_failed"] += 1
                rec.cleanup_done.set()
                raise
            except Exception:
                ok = False

            done_ev: asyncio.Event
            need_loop = False
            async with self._lock:
                rec.cleanup_in_flight = False
                done_ev = rec.cleanup_done
                if not ok:
                    rec.cleanup_failed = True
                    if rec.state is TaskState.DONE:
                        rec.state = TaskState.FAILED
                        if rec.kind == "handoff":
                            self._revoke_handoff_task(rec.task_id)
                    if rec.active_slot_kind is None:
                        rec.active_slot_kind = "running"
                    self._disabled = True
                    self._failure_counts["cleanup_failed"] += 1
                    if rec.graph is not None:
                        need_loop = True
                elif rec.graph is not None:
                    need_loop = True
                elif not rec.cleanup_failed:
                    rec.active_slot_kind = None
                    self._arm_retention_or_purge_single_locked(rec, self._now_ms())
                done_ev.set()

            if need_loop:
                continue
            return ok and not rec.cleanup_failed

    def _purge_single_record_locked(self, tid: str) -> None:
        """Remove a single expired terminal record and its idle session high-water entry (B2/C4)."""
        rec = self._tasks.pop(tid, None)
        if rec is None:
            return
        self._cancel_timers(rec)
        dedup_key = (rec.session_id, rec.request_id)
        if self._dedup.get(dedup_key) == tid:
            del self._dedup[dedup_key]
        if not any(r.session_id == rec.session_id for r in self._tasks.values()):
            self._session_max_gen.pop(rec.session_id, None)
        self._unregister_dependency(tid)
        if rec.kind == "handoff" and rec.state is not TaskState.DONE:
            self._revoke_handoff_task(tid)

    def _arm_retention_or_purge_single_locked(self, rec: _TaskRecord, now_ms: float) -> None:
        """Ensure a cleaned-up terminal record is silently evicted after TTL without touching other tasks (B2/C4)."""
        if (
            rec.state not in TERMINAL_STATES
            or rec.active_slot_kind is not None
            or rec.cleanup_failed
            or rec.cleanup_in_flight
            or rec.graph is not None
        ):
            return
        if rec.terminal_at_ms is None:
            rec.terminal_at_ms = now_ms
        rem_ms = (rec.terminal_at_ms + self._terminal_ttl_ms) - now_ms
        if rem_ms <= 0:
            self._purge_single_record_locked(rec.task_id)
        elif rec.retention_timer is None:
            rec.retention_timer = self._schedule_timer(
                rem_ms,
                lambda tid=rec.task_id: self._on_retention_timeout(tid),
            )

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
        self._unregister_dependency(rec.task_id)
        if rec.kind == "handoff" and new_state is not TaskState.DONE:
            self._revoke_handoff_task(rec.task_id)
        rec.cancel_fence = True
        rec.resuming = False
        rec.pause_id = None
        rec.wait_deadline_ms = None
        rec.slots = ()
        rec.terminal_at_ms = now_ms
        rec.create_done.set()
        self._cancel_timers(rec)
        if rec.graph is None and not rec.cleanup_failed and not rec.cleanup_in_flight:
            rec.retention_timer = self._schedule_timer(
                self._terminal_ttl_ms,
                lambda tid=rec.task_id: self._on_retention_timeout(tid),
            )
        return True

    def _prune_locked(self, now_ms: float) -> list[_TaskRecord]:
        """Expire overdue active tasks and purge expired terminal records + idle session indices (C4)."""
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
                    and not rec.cleanup_in_flight
                    and rec.graph is None
                    and rec.terminal_at_ms is not None
                    and now_ms >= rec.terminal_at_ms + self._terminal_ttl_ms
                ):
                    purge_ids.append(tid)

        for tid in purge_ids:
            self._purge_single_record_locked(tid)
        return to_cleanup

    def _on_retention_timeout(self, task_id: str) -> None:
        async def _purge() -> None:
            to_cleanup: list[_TaskRecord] = []
            async with self._lock:
                now_ms = self._now_ms()
                rec = self._tasks.get(task_id)
                if rec is not None:
                    rec.retention_timer = None
                to_cleanup.extend(self._prune_locked(now_ms))
                rec_after = self._tasks.get(task_id)
                if rec_after is not None:
                    self._arm_retention_or_purge_single_locked(rec_after, now_ms)
            if to_cleanup:
                await self._finalize_pending_cleanups(to_cleanup)

        try:
            t = asyncio.get_running_loop().create_task(_purge())
            self._cleanup_tasks.add(t)
            t.add_done_callback(self._cleanup_tasks.discard)
        except RuntimeError:
            pass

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
                now_ms = self._now_ms()
                rec = self._tasks.get(task_id)
                if rec is None or rec.state in TERMINAL_STATES or rec.state is TaskState.WAITING_INPUT:
                    return
                rec.op_timer = None
                if now_ms >= rec.op_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                    cleanup_rec = rec
                else:
                    rec.op_timer = self._schedule_timer(
                        rec.op_deadline_ms - now_ms,
                        lambda tid=task_id: self._on_op_timeout(tid),
                    )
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
                now_ms = self._now_ms()
                rec = self._tasks.get(task_id)
                if rec is None or rec.state is not TaskState.WAITING_INPUT:
                    return
                rec.wait_timer = None
                if rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                    cleanup_rec = rec
                elif rec.wait_deadline_ms is not None:
                    rec.wait_timer = self._schedule_timer(
                        rec.wait_deadline_ms - now_ms,
                        lambda tid=task_id: self._on_wait_timeout(tid),
                    )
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
        occupied_sessions: set[str] = set()
        for rec in self._tasks.values():
            if rec.active_slot_kind is None:
                continue
            global_active += 1
            occupied_sessions.add(rec.session_id)
            if rec.session_id == session_id:
                if rec.active_slot_kind == "running":
                    sess_running += 1
                elif rec.active_slot_kind == "waiting":
                    sess_waiting += 1
        # Include reserved replacement slots so other sessions cannot steal them during cleanup (M3).
        for rsess in self._pending_replace_sessions:
            if rsess not in occupied_sessions:
                global_active += 1
                if rsess == session_id:
                    sess_running += 1
        return global_active, sess_running, sess_waiting

    def _get_owned_locked(self, session_id: str, task_id: str) -> _TaskRecord:
        rec = self._tasks.get(task_id)
        if rec is None or rec.session_id != session_id or rec.released:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        return rec

    async def _finalize_pending_cleanups(self, recs: list[_TaskRecord]) -> bool:
        all_ok = True
        for r in recs:
            if not await self._run_cleanup_sync(r):
                all_ok = False
        return all_ok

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

    async def _call_graph_bounded(
        self,
        coro_fn: Callable[[], Awaitable[Any]],
        deadline_ms: float,
    ) -> Any:
        remaining = (deadline_ms - self._now_ms()) / 1000.0
        if remaining <= 0:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT)
        try:
            return await asyncio.wait_for(coro_fn(), timeout=remaining)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def _execute_create(
        self,
        *,
        session_id: str,
        request_id: str,
        kind: str,
        generation: int,
        scope: PrepareScopeRef | AuditScopeRef | LineageScopeRef | ValidationScopeRef | HandoffScopeRef,
        snapshot: str,
        fingerprint: tuple[object, ...],
        scope_verifier: Callable[[Any, str, float], Awaitable[None]],
        error_metric_key: str,
        register_meeting_ids: frozenset[str] | None = None,
    ) -> CreateTaskResult:
        replayed_rec: _TaskRecord | None = None
        new_rec: _TaskRecord | None = None
        lock_err: AgentError | None = None
        dedup_key = (session_id, request_id)
        holding_replace_ev: asyncio.Event | None = None

        try:
            while True:
                to_cleanup: list[_TaskRecord] = []
                wait_replace_ev: asyncio.Event | None = None
                replacing_old = False
                async with self._lock:
                    self._check_enabled()
                    cur_replace = self._pending_replace_sessions.get(session_id)
                    if cur_replace is not None and cur_replace is not holding_replace_ev:
                        wait_replace_ev = cur_replace
                    else:
                        now_ms = self._now_ms()
                        to_cleanup.extend(self._prune_locked(now_ms))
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
                                # Wait for both active AND terminal-but-still-cleaning-up same-session tasks (H1).
                                same_session_busy = [
                                    old
                                    for old in self._tasks.values()
                                    if old.session_id == session_id
                                    and (
                                        old.state not in TERMINAL_STATES
                                        or old.active_slot_kind is not None
                                        or old.cleanup_in_flight
                                    )
                                ]
                                global_active, sess_running, _sess_waiting = self._count_slots_locked(session_id)
                                freed_global = sum(1 for old in same_session_busy if old.active_slot_kind is not None)
                                freed_running = sum(1 for old in same_session_busy if old.active_slot_kind == "running")
                                if holding_replace_ev is not None and freed_global == 0:
                                    # Our own reservation already accounts for 1 slot; do not double-count.
                                    freed_global = 1
                                    freed_running = 1
                                if (global_active - freed_global) >= self._max_global_active or (
                                    sess_running - freed_running
                                ) >= self._max_session_running:
                                    lock_err = AgentError(429, AgentErrorCode.AGENT_CAPACITY)
                                elif same_session_busy:
                                    for old in same_session_busy:
                                        if old.state not in TERMINAL_STATES:
                                            self._transition_terminal_locked(old, TaskState.CANCELLED, now_ms)
                                        to_cleanup.append(old)
                                    if holding_replace_ev is None:
                                        holding_replace_ev = asyncio.Event()
                                        self._pending_replace_sessions[session_id] = holding_replace_ev
                                    replacing_old = True
                                else:
                                    if holding_replace_ev is not None:
                                        if self._pending_replace_sessions.get(session_id) is holding_replace_ev:
                                            del self._pending_replace_sessions[session_id]
                                        holding_replace_ev.set()
                                        holding_replace_ev = None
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
                                    new_rec.op_timer = self._schedule_timer(
                                        self._op_timeout_ms,
                                        lambda tid=task_id: self._on_op_timeout(tid),
                                    )
                                    self._tasks[task_id] = new_rec
                                    self._dedup[dedup_key] = task_id
                                    self._session_max_gen[session_id] = generation
                                    if (
                                        kind in _DEPENDENCY_TRACKED_KINDS
                                        and register_meeting_ids is not None
                                        and self._dependency_tracker is not None
                                    ):
                                        self._dependency_tracker.register(
                                            session_id, task_id, register_meeting_ids
                                        )

                if wait_replace_ev is not None:
                    await wait_replace_ev.wait()
                    continue

                clean_ok = await self._finalize_pending_cleanups(to_cleanup)
                if not clean_ok:
                    err_503 = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
                    if new_rec is not None:
                        async with self._lock:
                            if self._transition_terminal_locked(new_rec, TaskState.FAILED, self._now_ms()):
                                new_rec.create_error = err_503
                            new_rec.create_done.set()
                        await self._run_cleanup_sync(new_rec)
                    raise err_503
                if replacing_old:
                    continue
                break
        finally:
            if holding_replace_ev is not None:
                if self._pending_replace_sessions.get(session_id) is holding_replace_ev:
                    del self._pending_replace_sessions[session_id]
                holding_replace_ev.set()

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
                    lambda: scope_verifier(scope, snapshot, new_rec.op_deadline_ms),
                    new_rec.op_deadline_ms,
                )
            except asyncio.CancelledError:
                async with self._lock:
                    self._transition_terminal_locked(new_rec, TaskState.CANCELLED, self._now_ms())
                    new_rec.create_done.set()
                await asyncio.shield(self._run_cleanup_sync(new_rec))
                raise
            except AgentError as exc:
                term_state = (
                    TaskState.STALE
                    if exc.code is AgentErrorCode.AGENT_STALE
                    else TaskState.EXPIRED
                    if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                    else TaskState.FAILED
                )
                async with self._lock:
                    if self._transition_terminal_locked(new_rec, term_state, self._now_ms()):
                        new_rec.create_error = exc
                await self._run_cleanup_sync(new_rec)
                raise
            except Exception as exc:
                err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
                async with self._lock:
                    if self._transition_terminal_locked(new_rec, TaskState.FAILED, self._now_ms()):
                        new_rec.create_error = err
                        self._failure_counts[error_metric_key] += 1
                await self._run_cleanup_sync(new_rec)
                raise err from exc

            async with self._lock:
                now_ms = self._now_ms()
                stale_after_verify = False
                if self._disabled or self._shutting_down:
                    unavail_err = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
                    if self._transition_terminal_locked(new_rec, TaskState.FAILED, now_ms):
                        new_rec.create_error = unavail_err
                    disabled_after_verify = True
                    expired = False
                elif (
                    new_rec.kind in _DEPENDENCY_TRACKED_KINDS
                    and new_rec.state not in TERMINAL_STATES
                    and self._dependency_tracker is not None
                    and self._dependency_tracker.is_invalidated(new_rec.task_id)
                ):
                    stale_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                    if self._transition_terminal_locked(new_rec, TaskState.STALE, now_ms):
                        new_rec.create_error = stale_err
                    disabled_after_verify = False
                    expired = False
                    stale_after_verify = True
                elif new_rec.cancel_fence or new_rec.state in TERMINAL_STATES:
                    conflict_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                    if new_rec.create_error is None:
                        new_rec.create_error = conflict_err
                    raise conflict_err
                elif now_ms >= new_rec.op_deadline_ms:
                    expired_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                    if self._transition_terminal_locked(new_rec, TaskState.EXPIRED, now_ms):
                        new_rec.create_error = expired_err
                    disabled_after_verify = False
                    expired = True
                else:
                    disabled_after_verify = False
                    expired = False
                    new_rec.state = TaskState.RUNNING
                    if new_rec.op_timer is None:
                        new_rec.op_timer = self._schedule_timer(
                            new_rec.op_deadline_ms - now_ms,
                            lambda tid=new_rec.task_id: self._on_op_timeout(tid),
                        )
            if disabled_after_verify:
                await self._run_cleanup_sync(new_rec)
                raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
            if stale_after_verify:
                await self._run_cleanup_sync(new_rec)
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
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

    async def _execute_submit(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        expected_kind: str,
        candidate_verify_fn: Callable[[Any, float], Awaitable[None]],
        graph_factory: Callable[[int], _GraphT],
        start_graph_fn: Callable[[_GraphT], Awaitable[tuple[str, tuple[int, ...], int]]],
        allow_direct_done: bool,
        fallback_wait_slots: tuple[int, ...],
        mismatch_snapshot_stale: bool,
        verify_error_metric: str,
        init_error_metric: str,
        start_error_metric: str,
        preview_digest: str | None = None,
    ) -> SubmittedResult:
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
                if rec.kind != expected_kind:
                    lock_err = AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                elif rec.kind in _DEPENDENCY_TRACKED_KINDS and rec.state is TaskState.STALE:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif (
                    rec.kind in _DEPENDENCY_TRACKED_KINDS
                    and rec.state not in TERMINAL_STATES
                    and self._dependency_tracker is not None
                    and self._dependency_tracker.is_invalidated(rec.task_id)
                ):
                    self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                    to_cleanup.append(rec)
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif mismatch_snapshot_stale and rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.generation != generation or rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is not TaskState.RUNNING or rec.submitted or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                else:
                    rec.submitted = True
                    if preview_digest is not None:
                        rec.preview_digest = preview_digest
                    scope = rec.scope
                    op_deadline_ms = rec.op_deadline_ms

        clean_ok = await self._finalize_pending_cleanups(to_cleanup)
        if not clean_ok:
            if lock_err is None:
                async with self._lock:
                    self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
                await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        if lock_err is not None:
            raise lock_err

        try:
            await self._verify_with_deadline(
                lambda: candidate_verify_fn(scope, op_deadline_ms),
                op_deadline_ms,
            )
        except asyncio.CancelledError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.CANCELLED, self._now_ms())
            await asyncio.shield(self._run_cleanup_sync(rec))
            raise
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
            self._failure_counts[verify_error_metric] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR) from exc

        try:
            graph = graph_factory(generation)
        except AgentError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts[init_error_metric] += 1
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.FAILED, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE) from exc

        async with self._lock:
            now_ms = self._now_ms()
            discard_err: AgentError | None = None
            if self._disabled or self._shutting_down:
                rec.graph = graph
                if rec.task_id not in self._tasks:
                    self._tasks[rec.task_id] = rec
                if rec.retention_timer is not None:
                    rec.retention_timer.cancel()
                    rec.retention_timer = None
                if rec.active_slot_kind is None:
                    rec.active_slot_kind = "running"
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                discard_err = AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
            elif rec.cancel_fence or rec.state in TERMINAL_STATES:
                rec.graph = graph
                if rec.task_id not in self._tasks:
                    self._tasks[rec.task_id] = rec
                if rec.retention_timer is not None:
                    rec.retention_timer.cancel()
                    rec.retention_timer = None
                if rec.active_slot_kind is None:
                    rec.active_slot_kind = "running"
                discard_err = AgentError(
                    410 if rec.state is TaskState.EXPIRED else 409,
                    AgentErrorCode.AGENT_EXPIRED if rec.state is TaskState.EXPIRED else AgentErrorCode.AGENT_CONFLICT,
                )
            elif (
                rec.kind in _DEPENDENCY_TRACKED_KINDS
                and self._dependency_tracker is not None
                and self._dependency_tracker.is_invalidated(rec.task_id)
            ):
                rec.graph = graph
                self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                discard_err = AgentError(409, AgentErrorCode.AGENT_STALE)
            elif now_ms >= rec.op_deadline_ms:
                rec.graph = graph
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                discard_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
            else:
                rec.graph = graph
        if discard_err is not None:
            await self._run_cleanup_sync(rec)
            raise discard_err

        try:
            status_str, out_slots, steps = await self._call_graph_bounded(
                lambda: start_graph_fn(graph),
                rec.op_deadline_ms,
            )
        except asyncio.CancelledError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.CANCELLED, self._now_ms())
            await asyncio.shield(self._run_cleanup_sync(rec))
            raise
        except AgentError as exc:
            term_state = (
                TaskState.EXPIRED
                if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                else TaskState.FAILED
            )
            async with self._lock:
                self._transition_terminal_locked(rec, term_state, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts[start_error_metric] += 1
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
                result_error: AgentError | None = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            elif (
                rec.kind in _DEPENDENCY_TRACKED_KINDS
                and self._dependency_tracker is not None
                and self._dependency_tracker.is_invalidated(rec.task_id)
            ):
                self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                cleanup_now = True
                result_error = AgentError(409, AgentErrorCode.AGENT_STALE)
            elif now_ms >= rec.op_deadline_ms:
                self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                cleanup_now = True
                result_error = AgentError(504, AgentErrorCode.AGENT_TIMEOUT)
            elif allow_direct_done and status_str == TaskState.DONE.value:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                cleanup_now = True
                result_error = None
                ret = SubmittedResult(task_id=rec.task_id, generation=rec.generation, state="DONE")
            elif status_str == TaskState.WAITING_INPUT.value and (out_slots or fallback_wait_slots):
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
                    rec.slots = tuple(out_slots) if out_slots else fallback_wait_slots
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

        clean_ok = True
        if cleanup_now:
            clean_ok = await self._run_cleanup_sync(rec)
        if result_error is not None:
            raise result_error
        if not clean_ok:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return ret

    async def _execute_resume(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        expected_kind: str,
        validate_waiting_fn: Callable[[_TaskRecord], None] | None,
        is_immediate_cancel: bool,
        scope_verifier: Callable[[Any, str, float], Awaitable[None]],
        resume_graph_fn: Callable[
            [
                GraphHandle
                | AuditGraphHandle
                | LineageGraphHandle
                | ValidationGraphHandle
                | HandoffGraphHandle
            ],
            Awaitable[tuple[str, tuple[int, ...], int]],
        ],
        validate_resume_output_fn: Callable[[str, tuple[int, ...], tuple[int, ...]], bool],
        build_cancel_result: Callable[[], _ResumeResT],
        build_done_result: Callable[[tuple[int, ...]], _ResumeResT],
        mismatch_snapshot_stale: bool,
        verify_error_metric: str,
        resume_error_metric: str,
    ) -> _ResumeResT:
        resume_op_deadline_ms = self._now_ms() + self._op_timeout_ms
        to_cleanup: list[_TaskRecord] = []
        lock_err: AgentError | None = None
        expired_early = False
        cancel_now = False
        expected_slots: tuple[int, ...] = ()

        async with self._lock:
            self._check_enabled()
            now_ms = self._now_ms()
            to_cleanup.extend(self._prune_locked(now_ms))
            try:
                rec = self._get_owned_locked(session_id, task_id)
            except AgentError as exc:
                lock_err = exc
            else:
                if rec.kind != expected_kind:
                    lock_err = AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                elif rec.kind in _DEPENDENCY_TRACKED_KINDS and rec.state is TaskState.STALE:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.state is TaskState.EXPIRED:
                    lock_err = AgentError(410, AgentErrorCode.AGENT_EXPIRED)
                elif rec.state is TaskState.WAITING_INPUT and rec.wait_deadline_ms is not None and now_ms >= rec.wait_deadline_ms:
                    self._transition_terminal_locked(rec, TaskState.EXPIRED, now_ms)
                    to_cleanup.append(rec)
                    expired_early = True
                elif (
                    not is_immediate_cancel
                    and rec.kind in _DEPENDENCY_TRACKED_KINDS
                    and rec.state is TaskState.WAITING_INPUT
                    and self._dependency_tracker is not None
                    and self._dependency_tracker.is_invalidated(rec.task_id)
                ):
                    self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                    to_cleanup.append(rec)
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif mismatch_snapshot_stale and rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                elif rec.generation != generation or rec.snapshot != snapshot:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.state is not TaskState.WAITING_INPUT or rec.cancel_fence:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                elif rec.pause_id != pause_id:
                    lock_err = AgentError(409, AgentErrorCode.AGENT_CONFLICT)
                else:
                    if validate_waiting_fn is not None:
                        try:
                            validate_waiting_fn(rec)
                        except AgentError as exc:
                            lock_err = exc
                    if lock_err is None:
                        if is_immediate_cancel:
                            self._transition_terminal_locked(rec, TaskState.CANCELLED, now_ms)
                            to_cleanup.append(rec)
                            cancel_now = True
                        else:
                            scope = rec.scope
                            expected_slots = rec.slots

        clean_ok = await self._finalize_pending_cleanups(to_cleanup)
        if not clean_ok:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        if lock_err is not None:
            raise lock_err
        if expired_early:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        if cancel_now:
            return build_cancel_result()

        try:
            await self._verify_with_deadline(
                lambda: scope_verifier(scope, snapshot, resume_op_deadline_ms),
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
            self._failure_counts[verify_error_metric] += 1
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
                rec.kind in _DEPENDENCY_TRACKED_KINDS
                and self._dependency_tracker is not None
                and self._dependency_tracker.is_invalidated(rec.task_id)
            ):
                self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                claim_err = AgentError(409, AgentErrorCode.AGENT_STALE)
                claim_cleanup = True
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
                    rec.op_timer = self._schedule_timer(
                        resume_op_deadline_ms - now_ms,
                        lambda tid=rec.task_id: self._on_op_timeout(tid),
                    )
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
            status_str, out_slots, steps = await self._call_graph_bounded(
                lambda: resume_graph_fn(graph),
                resume_op_deadline_ms,
            )
        except asyncio.CancelledError:
            async with self._lock:
                self._transition_terminal_locked(rec, TaskState.CANCELLED, self._now_ms())
            await asyncio.shield(self._run_cleanup_sync(rec))
            raise
        except AgentError as exc:
            term_state = (
                TaskState.EXPIRED
                if exc.code in (AgentErrorCode.AGENT_EXPIRED, AgentErrorCode.AGENT_TIMEOUT)
                else TaskState.FAILED
            )
            async with self._lock:
                self._transition_terminal_locked(rec, term_state, self._now_ms())
            await self._run_cleanup_sync(rec)
            raise
        except Exception as exc:
            self._failure_counts[resume_error_metric] += 1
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
                final_err = AgentError(504, AgentErrorCode.AGENT_TIMEOUT)
            elif (
                rec.kind in _DEPENDENCY_TRACKED_KINDS
                and self._dependency_tracker is not None
                and self._dependency_tracker.is_invalidated(rec.task_id)
            ):
                self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                final_err = AgentError(409, AgentErrorCode.AGENT_STALE)
            elif not validate_resume_output_fn(status_str, tuple(out_slots), expected_slots):
                self._transition_terminal_locked(rec, TaskState.FAILED, now_ms)
                final_err = AgentError(500, AgentErrorCode.INTERNAL_ERROR)
            else:
                rec.steps = steps
                self._transition_terminal_locked(rec, TaskState.DONE, now_ms)
                final_err = None

        clean_ok = await self._run_cleanup_sync(rec)
        if final_err is not None:
            raise final_err
        if not clean_ok:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)

        return build_done_result(expected_slots)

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
            or not isinstance(scope, PrepareScopeRef)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        fingerprint = (kind, generation, scope.meeting_id, scope.offset, snapshot)
        return await self._execute_create(
            session_id=session_id,
            request_id=request_id,
            kind=kind,
            generation=generation,
            scope=scope,
            snapshot=snapshot,
            fingerprint=fingerprint,
            scope_verifier=self._scope_verifier,
            error_metric_key="scope_verify_error",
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

        for idx, item in enumerate(items, start=1):
            if item.slot != idx:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        slots = tuple(item.slot for item in items)
        return await self._execute_submit(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            expected_kind="prepare",
            candidate_verify_fn=lambda scope, deadline_ms: self._candidate_verifier(
                scope, snapshot, items, deadline_ms
            ),
            graph_factory=self._graph_factory,
            start_graph_fn=lambda graph: graph.start(slots=slots, generation=generation),
            allow_direct_done=not slots,
            fallback_wait_slots=slots,
            mismatch_snapshot_stale=False,
            verify_error_metric="candidate_verify_error",
            init_error_metric="graph_init_error",
            start_error_metric="graph_start_error",
        )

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
                elif (
                    rec.kind in _DEPENDENCY_TRACKED_KINDS
                    and rec.state not in TERMINAL_STATES
                    and self._dependency_tracker is not None
                    and self._dependency_tracker.is_invalidated(rec.task_id)
                ):
                    self._transition_terminal_locked(rec, TaskState.STALE, now_ms)
                    to_cleanup.append(rec)
                    res = StatusResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state=TaskState.STALE.value,
                    )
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
                    if rec.state is TaskState.DONE and rec.cleanup_failed:
                        status_state = TaskState.FAILED.value
                    elif rec.state is TaskState.DONE and (rec.cleanup_in_flight or rec.graph is not None):
                        status_state = TaskState.RUNNING.value
                    else:
                        status_state = rec.state.value
                    res = StatusResult(
                        task_id=rec.task_id,
                        generation=rec.generation,
                        state=status_state,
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

        def _validate_selected(rec: _TaskRecord) -> None:
            if (
                len(selected_slots) != len(set(selected_slots))
                or tuple(sorted(selected_slots)) != selected_slots
                or not set(selected_slots).issubset(set(rec.slots))
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        return await self._execute_resume(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            pause_id=pause_id,
            expected_kind="prepare",
            validate_waiting_fn=_validate_selected,
            is_immediate_cancel=not selected_slots,
            scope_verifier=self._scope_verifier,
            resume_graph_fn=lambda graph: graph.resume(
                selected_slots=selected_slots,
                action="accept",
            ),
            validate_resume_output_fn=lambda status_str, out_slots, _exp: (
                status_str == TaskState.DONE.value and out_slots == selected_slots
            ),
            build_cancel_result=lambda: ResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                selected_slots=(),
            ),
            build_done_result=lambda _exp: ResumedResult(
                task_id=task_id,
                generation=generation,
                state="DONE",
                selected_slots=selected_slots,
            ),
            mismatch_snapshot_stale=False,
            verify_error_metric="resume_verify_error",
            resume_error_metric="graph_resume_error",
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
                    if rec.kind == "handoff":
                        rec.permit_blocked = True
                        self._revoke_handoff_task(rec.task_id)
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
                if rec.kind == "handoff":
                    rec.permit_blocked = True
                    self._revoke_handoff_task(rec.task_id)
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
            if self._handoff_receipt_store is not None:
                self._handoff_receipt_store.close()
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
            for tid, rec in list(self._tasks.items()):
                self._cancel_timers(rec)
                self._unregister_dependency(tid)
            if self._handoff_receipt_store is not None:
                self._handoff_receipt_store.close()
            self._tasks.clear()
            self._dedup.clear()
            self._session_max_gen.clear()

    # -----------------------------------------------------------------------
    # Wave 29 `kind="audit"` task lifecycle (typed adapter on shared runner)
    # -----------------------------------------------------------------------

    def _require_audit_ready(self) -> tuple[AuditScopeVerifier, AuditCandidateVerifier, AuditGraphFactory]:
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
        return await self._execute_create(
            session_id=session_id,
            request_id=request_id,
            kind="audit",
            generation=generation,
            scope=scope,
            snapshot=snapshot,
            fingerprint=fingerprint,
            scope_verifier=audit_scope_verifier,
            error_metric_key="audit_scope_verify_error",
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
            or not items
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Lazy-import Wave 29 audit helpers only after `_require_audit_ready()` so W28-only
        # frozen builds (which exclude `app.agent.audit`) never fail when importing `runner`.
        from app.agent.audit import VERDICT_VERIFIED, classify_verdict_code

        # Pre-compute opaque typed payload (strict server-side anti-trust reclassification).
        payload = _AuditStartPayload(
            slots=tuple(item.slot for item in items),
            generation=generation,
            raw_verdicts=tuple(
                classify_verdict_code(
                    client_verdict=item.verdict,
                    dimensions=item.dimensions,
                    gap_codes=item.gap_codes,
                    weak_clue_count=item.weak_clue_count,
                )
                for item in items
            ),
            has_gap_flags=tuple(bool(item.gap_codes) for item in items),
            complete_dims_flags=tuple(set(item.dimensions) == AUDIT_DIMENSIONS for item in items),
            weak_clue_counts=tuple(item.weak_clue_count for item in items),
        )
        all_clean = all(v == VERDICT_VERIFIED for v in payload.raw_verdicts)

        def _start_audit(graph: AuditGraphHandle) -> Awaitable[tuple[str, tuple[int, ...], int]]:
            return graph.start(
                slots=payload.slots,
                generation=payload.generation,
                raw_verdicts=payload.raw_verdicts,
                has_gap_flags=payload.has_gap_flags,
                complete_dims_flags=payload.complete_dims_flags,
                weak_clue_counts=payload.weak_clue_counts,
            )

        return await self._execute_submit(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            expected_kind="audit",
            candidate_verify_fn=lambda scope, deadline_ms: audit_candidate_verifier(
                scope, snapshot, items, deadline_ms
            ),
            graph_factory=audit_graph_factory,
            start_graph_fn=_start_audit,
            allow_direct_done=all_clean,
            fallback_wait_slots=(),
            mismatch_snapshot_stale=True,
            verify_error_metric="audit_candidate_verify_error",
            init_error_metric="audit_graph_init_error",
            start_error_metric="audit_graph_start_error",
        )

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

        audit_action = cast(Literal["reselect", "keep_pending", "cancel"], action)
        return await self._execute_resume(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            pause_id=pause_id,
            expected_kind="audit",
            validate_waiting_fn=None,
            is_immediate_cancel=audit_action in ("reselect", "cancel"),
            scope_verifier=audit_scope_verifier,
            resume_graph_fn=lambda graph: graph.resume(
                selected_slots=(),
                action="keep_pending",
            ),
            validate_resume_output_fn=lambda status_str, out_pending, expected_pending: (
                status_str == TaskState.DONE.value and out_pending == expected_pending
            ),
            build_cancel_result=lambda: AuditResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                action=audit_action,
                pending_slots=(),
            ),
            build_done_result=lambda expected_pending: AuditResumedResult(
                task_id=task_id,
                generation=generation,
                state="DONE",
                action="keep_pending",
                pending_slots=expected_pending,
            ),
            mismatch_snapshot_stale=True,
            verify_error_metric="audit_resume_verify_error",
            resume_error_metric="audit_graph_resume_error",
        )

    # -----------------------------------------------------------------------
    # Wave 30 `kind="lineage"` task lifecycle (typed adapter on shared runner)
    # -----------------------------------------------------------------------

    def _require_lineage_ready(
        self,
    ) -> tuple[LineageScopeVerifier, LineageCandidateVerifier, LineageGraphFactory]:
        if not self._lineage_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if (
            self._lineage_scope_verifier is None
            or self._lineage_candidate_verifier is None
            or self._lineage_graph_factory is None
        ):
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return (
            self._lineage_scope_verifier,
            self._lineage_candidate_verifier,
            self._lineage_graph_factory,
        )

    async def create_lineage_task(
        self,
        *,
        session_id: str,
        request_id: str,
        generation: int,
        scope: LineageScopeRef,
        snapshot: str,
    ) -> CreateTaskResult:
        lineage_scope_verifier, _cand_ver, _graph_fac = self._require_lineage_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(request_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not isinstance(scope, LineageScopeRef)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        from app.agent.scope import validate_lineage_scope_ref

        topic_norm = validate_lineage_scope_ref(scope)
        sorted_prior_key = tuple(sorted((p.meeting_id, p.offset) for p in scope.prior))
        meeting_ids = frozenset(
            [scope.current.meeting_id, *(p.meeting_id for p in scope.prior)]
        )
        fingerprint = (
            "lineage",
            generation,
            scope.current.meeting_id,
            scope.current.offset,
            sorted_prior_key,
            topic_norm,
            snapshot,
        )
        return await self._execute_create(
            session_id=session_id,
            request_id=request_id,
            kind="lineage",
            generation=generation,
            scope=scope,
            snapshot=snapshot,
            fingerprint=fingerprint,
            scope_verifier=lineage_scope_verifier,
            error_metric_key="lineage_scope_verify_error",
            register_meeting_ids=meeting_ids,
        )

    async def submit_lineage_candidates(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        items: tuple[LineageCandidateSpec, ...],
    ) -> SubmittedResult:
        _scope_ver, lineage_candidate_verifier, lineage_graph_factory = self._require_lineage_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not items
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Verify task ownership before lazy-importing Wave 30 classifier or inspecting items (L-1).
        async with self._lock:
            self._check_enabled()
            self._get_owned_locked(session_id, task_id)

        # Lazy-import Wave 30 lineage classifier so W28/W29 builds never import `tasks.lineage`.
        from app.agent.tasks.lineage import classify_lineage_items

        slots, status_codes, premise_flags, same_name_flags, cross_conflict_flags = (
            classify_lineage_items(items)
        )
        all_clean = all(
            sc not in (3, 4) and not p and not s and not c
            for sc, p, s, c in zip(status_codes, premise_flags, same_name_flags, cross_conflict_flags)
        )

        def _start_lineage(graph: LineageGraphHandle) -> Awaitable[tuple[str, tuple[int, ...], int]]:
            return graph.start(
                slots=slots,
                generation=generation,
                status_codes=status_codes,
                premise_flags=premise_flags,
                same_name_flags=same_name_flags,
                cross_conflict_flags=cross_conflict_flags,
            )

        return await self._execute_submit(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            expected_kind="lineage",
            candidate_verify_fn=lambda scope, deadline_ms: lineage_candidate_verifier(
                scope, snapshot, items, deadline_ms
            ),
            graph_factory=lineage_graph_factory,
            start_graph_fn=_start_lineage,
            allow_direct_done=all_clean,
            fallback_wait_slots=(),
            mismatch_snapshot_stale=True,
            verify_error_metric="lineage_candidate_verify_error",
            init_error_metric="lineage_graph_init_error",
            start_error_metric="lineage_graph_start_error",
        )

    async def resume_lineage_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        action: str,
    ) -> LineageResumedResult:
        lineage_scope_verifier, _cand_ver, _graph_fac = self._require_lineage_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex32(pause_id)
            or action not in LINEAGE_RESUME_ACTIONS
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        reread_verifier = self._lineage_reread_scope_verifier or lineage_scope_verifier
        lineage_action = cast(Literal["reselect", "keep_pending", "cancel"], action)
        return await self._execute_resume(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            pause_id=pause_id,
            expected_kind="lineage",
            validate_waiting_fn=None,
            is_immediate_cancel=lineage_action in ("reselect", "cancel"),
            scope_verifier=reread_verifier,
            resume_graph_fn=lambda graph: graph.resume(
                selected_slots=(),
                action="keep_pending",
            ),
            validate_resume_output_fn=lambda status_str, out_pending, expected_pending: (
                status_str == TaskState.DONE.value and out_pending == expected_pending
            ),
            build_cancel_result=lambda: LineageResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                action=lineage_action,
                pending_slots=(),
            ),
            build_done_result=lambda expected_pending: LineageResumedResult(
                task_id=task_id,
                generation=generation,
                state="DONE",
                action="keep_pending",
                pending_slots=expected_pending,
            ),
            mismatch_snapshot_stale=True,
            verify_error_metric="lineage_resume_verify_error",
            resume_error_metric="lineage_graph_resume_error",
        )

    # -----------------------------------------------------------------------
    # Wave 31 `kind="validation"` task lifecycle (typed adapter on shared runner)
    # -----------------------------------------------------------------------

    def _require_validation_ready(
        self,
    ) -> tuple[ValidationScopeVerifier, ValidationCandidateVerifier, ValidationGraphFactory]:
        if not self._validation_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if (
            self._validation_scope_verifier is None
            or self._validation_candidate_verifier is None
            or self._validation_graph_factory is None
        ):
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return (
            self._validation_scope_verifier,
            self._validation_candidate_verifier,
            self._validation_graph_factory,
        )

    async def create_validation_task(
        self,
        *,
        session_id: str,
        request_id: str,
        generation: int,
        scope: ValidationScopeRef,
        snapshot: str,
    ) -> CreateTaskResult:
        validation_scope_verifier, _cand_ver, _graph_fac = self._require_validation_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(request_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not isinstance(scope, ValidationScopeRef)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        from app.agent.scope import validate_validation_scope_ref

        validate_validation_scope_ref(scope)
        fingerprint = (
            "validation",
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
        meeting_ids = frozenset({scope.meeting.meeting_id})
        return await self._execute_create(
            session_id=session_id,
            request_id=request_id,
            kind="validation",
            generation=generation,
            scope=scope,
            snapshot=snapshot,
            fingerprint=fingerprint,
            scope_verifier=validation_scope_verifier,
            error_metric_key="validation_scope_verify_error",
            register_meeting_ids=meeting_ids,
        )

    async def submit_validation_candidates(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        items: tuple[ValidationCandidateSpec, ...],
    ) -> SubmittedResult:
        _scope_ver, validation_candidate_verifier, validation_graph_factory = (
            self._require_validation_ready()
        )
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not items
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Verify task ownership before lazy-importing Wave 31 validation classifier.
        async with self._lock:
            self._check_enabled()
            self._get_owned_locked(session_id, task_id)

        # Lazy-import Wave 31 validation classifier so W28/W29/W30 builds never import `tasks.validation`.
        from app.agent.tasks.validation import CATEGORY_PENDING, classify_validation_items

        slots, category_codes, determinable_flags, four_tuple_flags, has_gap_flags = (
            classify_validation_items(items)
        )
        all_determinable = all(
            det and four and (cat != CATEGORY_PENDING) and (not gap)
            for cat, det, four, gap in zip(
                category_codes, determinable_flags, four_tuple_flags, has_gap_flags
            )
        )

        def _start_validation(
            graph: ValidationGraphHandle,
        ) -> Awaitable[tuple[str, tuple[int, ...], int]]:
            return graph.start(
                slots=slots,
                generation=generation,
                category_codes=category_codes,
                determinable_flags=determinable_flags,
                four_tuple_flags=four_tuple_flags,
                has_gap_flags=has_gap_flags,
            )

        return await self._execute_submit(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            expected_kind="validation",
            candidate_verify_fn=lambda scope, deadline_ms: validation_candidate_verifier(
                scope, snapshot, items, deadline_ms
            ),
            graph_factory=validation_graph_factory,
            start_graph_fn=_start_validation,
            allow_direct_done=all_determinable,
            fallback_wait_slots=(),
            mismatch_snapshot_stale=True,
            verify_error_metric="validation_candidate_verify_error",
            init_error_metric="validation_graph_init_error",
            start_error_metric="validation_graph_start_error",
        )

    async def resume_validation_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        action: str,
    ) -> ValidationResumedResult:
        validation_scope_verifier, _cand_ver, _graph_fac = self._require_validation_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex32(pause_id)
            or action not in VALIDATION_RESUME_ACTIONS
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        reread_verifier = self._validation_reread_scope_verifier or validation_scope_verifier
        validation_action = cast(Literal["reselect", "keep_pending", "cancel"], action)
        return await self._execute_resume(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            pause_id=pause_id,
            expected_kind="validation",
            validate_waiting_fn=None,
            is_immediate_cancel=validation_action in ("reselect", "cancel"),
            scope_verifier=reread_verifier,
            resume_graph_fn=lambda graph: graph.resume(
                selected_slots=(),
                action="keep_pending",
            ),
            validate_resume_output_fn=lambda status_str, out_pending, expected_pending: (
                status_str == TaskState.DONE.value and out_pending == expected_pending
            ),
            build_cancel_result=lambda: ValidationResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                action=validation_action,
                pending_slots=(),
            ),
            build_done_result=lambda expected_pending: ValidationResumedResult(
                task_id=task_id,
                generation=generation,
                state="DONE",
                action="keep_pending",
                pending_slots=expected_pending,
            ),
            mismatch_snapshot_stale=True,
            verify_error_metric="validation_resume_verify_error",
            resume_error_metric="validation_graph_resume_error",
        )

    # -----------------------------------------------------------------------
    # Wave 32 `kind="handoff"` task lifecycle (typed adapter on shared runner)
    # -----------------------------------------------------------------------

    def _require_handoff_ready(
        self,
    ) -> tuple[HandoffScopeVerifier, HandoffCandidateVerifier, HandoffGraphFactory, Any]:
        if not self._handoff_enabled:
            raise AgentError(404, AgentErrorCode.NOT_FOUND)
        if (
            self._handoff_scope_verifier is None
            or self._handoff_candidate_verifier is None
            or self._handoff_graph_factory is None
            or self._handoff_receipt_store is None
            or getattr(self._handoff_receipt_store, "is_closed", False)
        ):
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
        return (
            self._handoff_scope_verifier,
            self._handoff_candidate_verifier,
            self._handoff_graph_factory,
            self._handoff_receipt_store,
        )

    async def create_handoff_task(
        self,
        *,
        session_id: str,
        request_id: str,
        generation: int,
        scope: HandoffScopeRef,
        snapshot: str,
    ) -> CreateTaskResult:
        handoff_scope_verifier, _cand_ver, _graph_fac, _receipt_store = self._require_handoff_ready()
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(request_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not isinstance(scope, HandoffScopeRef)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        from app.agent.scope import validate_handoff_scope_ref

        validate_handoff_scope_ref(scope)
        fingerprint = (
            "handoff",
            generation,
            scope.kb_id,
            scope.old_doc.doc_id,
            scope.old_doc.version,
            scope.meeting.meeting_id,
            scope.meeting.offset,
            scope.new_doc.doc_id,
            scope.new_doc.version,
            scope.draft_version,
            snapshot,
        )
        meeting_ids = frozenset({scope.meeting.meeting_id})
        return await self._execute_create(
            session_id=session_id,
            request_id=request_id,
            kind="handoff",
            generation=generation,
            scope=scope,
            snapshot=snapshot,
            fingerprint=fingerprint,
            scope_verifier=handoff_scope_verifier,
            error_metric_key="handoff_scope_verify_error",
            register_meeting_ids=meeting_ids,
        )

    async def submit_handoff_candidates(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        preview_digest: str,
        items: tuple[HandoffCandidateSpec, ...],
    ) -> SubmittedResult:
        _scope_ver, handoff_candidate_verifier, handoff_graph_factory, _receipt_store = (
            self._require_handoff_ready()
        )
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex64(preview_digest)
            or not items
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Verify task ownership before lazy-importing Wave 32 handoff classifier.
        async with self._lock:
            self._check_enabled()
            self._get_owned_locked(session_id, task_id)

        # Lazy-import Wave 32 handoff classifier so W28..W31 builds never import `tasks.handoff`.
        from app.agent.tasks.handoff import classify_handoff_items

        (
            slots,
            section_codes,
            verified_flags,
            user_edited_flags,
            has_gap_flags,
            has_ref_flags,
        ) = classify_handoff_items(items)

        def _start_handoff(
            graph: HandoffGraphHandle,
        ) -> Awaitable[tuple[str, tuple[int, ...], int]]:
            return graph.start(
                slots=slots,
                generation=generation,
                section_codes=section_codes,
                verified_flags=verified_flags,
                user_edited_flags=user_edited_flags,
                has_gap_flags=has_gap_flags,
                has_ref_flags=has_ref_flags,
            )

        return await self._execute_submit(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            expected_kind="handoff",
            candidate_verify_fn=lambda scope, deadline_ms: handoff_candidate_verifier(
                scope, snapshot, items, deadline_ms
            ),
            graph_factory=handoff_graph_factory,
            start_graph_fn=_start_handoff,
            allow_direct_done=False,
            fallback_wait_slots=(),
            mismatch_snapshot_stale=True,
            verify_error_metric="handoff_candidate_verify_error",
            init_error_metric="handoff_graph_init_error",
            start_error_metric="handoff_graph_start_error",
            preview_digest=preview_digest,
        )

    async def resume_handoff_task(
        self,
        *,
        session_id: str,
        task_id: str,
        generation: int,
        snapshot: str,
        pause_id: str,
        action: str,
        preview_digest: str,
    ) -> HandoffResumedResult:
        handoff_scope_verifier, _cand_ver, _graph_fac, receipt_store = (
            self._require_handoff_ready()
        )
        if (
            not _is_valid_hex32(session_id)
            or not _is_valid_hex32(task_id)
            or not _is_valid_generation(generation)
            or not _is_valid_hex64(snapshot)
            or not _is_valid_hex32(pause_id)
            or not _is_valid_hex64(preview_digest)
            or action not in HANDOFF_ACTIONS
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        reread_verifier = self._handoff_reread_scope_verifier or handoff_scope_verifier
        handoff_action = cast(Literal["issue_copy_permit", "reselect", "cancel"], action)
        rec_holder: list[_TaskRecord] = []

        def _validate_handoff_waiting(rec: _TaskRecord) -> None:
            if rec.preview_digest is None or not secrets.compare_digest(
                rec.preview_digest, preview_digest
            ):
                raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            rec_holder.append(rec)

        def _build_cancel() -> HandoffResumedResult:
            receipt_store.revoke_task(task_id)
            return HandoffResumedResult(
                task_id=task_id,
                generation=generation,
                state="CANCELLED",
                action=handoff_action,
                pending_slots=(),
                copy_permit=None,
            )

        def _build_done(_exp: tuple[int, ...]) -> HandoffResumedResult:
            if self._disabled or self._shutting_down:
                raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
            if rec_holder and (rec_holder[0].released or rec_holder[0].permit_blocked):
                raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)
            meeting_id = (
                rec_holder[0].scope.meeting.meeting_id  # type: ignore[union-attr]
                if rec_holder
                else ""
            )
            receipt_id = receipt_store.issue_permit(
                session_id=session_id,
                task_id=task_id,
                generation=generation,
                preview_digest=preview_digest,
                meeting_id=meeting_id,
            )
            ttl_sec = int(getattr(receipt_store, "ttl_sec", HANDOFF_PERMIT_TTL_SEC))
            return HandoffResumedResult(
                task_id=task_id,
                generation=generation,
                state="DONE",
                action="issue_copy_permit",
                pending_slots=(),
                copy_permit=CopyPermitSpec(
                    receipt_id=receipt_id,
                    expires_in_sec=ttl_sec,
                    preview_digest=preview_digest,
                ),
            )

        return await self._execute_resume(
            session_id=session_id,
            task_id=task_id,
            generation=generation,
            snapshot=snapshot,
            pause_id=pause_id,
            expected_kind="handoff",
            validate_waiting_fn=_validate_handoff_waiting,
            is_immediate_cancel=handoff_action in ("reselect", "cancel"),
            scope_verifier=reread_verifier,
            resume_graph_fn=lambda graph: graph.resume(
                selected_slots=(),
                action=handoff_action,
            ),
            validate_resume_output_fn=lambda status_str, out_pending, _exp: (
                status_str == TaskState.DONE.value and out_pending == ()
            ),
            build_cancel_result=_build_cancel,
            build_done_result=_build_done,
            mismatch_snapshot_stale=True,
            verify_error_metric="handoff_resume_verify_error",
            resume_error_metric="handoff_graph_resume_error",
        )
