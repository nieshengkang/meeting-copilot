"""Real async LangGraph `audit` graph wrapper for Wave 29 Batch II (M29-BE-001).

Strictly implements `planning/ccr/CCR-036/AUDIT_HTTP.md §4`:
- Nodes: `validate_roles` -> `classify_findings` -> (`all_verified_done` | `human_review_interrupt` -> `apply_decision`)
- Uses exclusive per-task `InMemorySaver` and pure `interrupt()` + `Command(resume=...)`
- Forces tracing/telemetry off via `disable_tracing_env()` before importing `langgraph`
- Stores ONLY opaque integer slot indices, verdict codes, status codes, counters, and generation numbers
  in graph state and checkpoints — NEVER raw text, titles, doc/meeting IDs, tokens, or exceptions
- Never trusts client `verdict="verified"` when dimensions are incomplete or `gap_codes` is non-empty
- Allowed resume actions: ONLY `reselect` | `keep_pending` | `cancel` (NO force-confirm / ignore-conflict)
- `keep_pending` returns `DONE` with `pending_slots` — never promotes weak/conflicting findings to confirmed facts
- Missing optional `langgraph` fails closed with `503 AGENT_UNAVAILABLE` (ZERO mock fallback)
"""

from __future__ import annotations

import secrets
from typing import Any, Literal, TypedDict

from app.agent.runtime import (
    MAX_CUMULATIVE_TRANSITIONS,
    GraphUnavailableError,
    _inspect_saver_empty,
    _load_langgraph,
    _serialize_saver_debug,
    disable_tracing_env,
)
from app.agent.state import (
    AUDIT_DIMENSIONS,
    AUDIT_MAX_CLAUSES,
    AUDIT_MAX_WEAK_CLUES,
    AUDIT_RESUME_ACTIONS,
    AUDIT_VERDICTS,
    AgentError,
    AgentErrorCode,
)

# Minimum opaque integer classification summary carried inside the graph (no text/IDs).
# verdict_code: 0=verified, 1=insufficient, 2=conflict
VERDICT_VERIFIED = 0
VERDICT_INSUFFICIENT = 1
VERDICT_CONFLICT = 2


class _AuditState(TypedDict, total=False):
    slots: list[int]
    raw_verdicts: list[int]
    has_gap_flags: list[int]
    complete_dims_flags: list[int]
    weak_clue_counts: list[int]
    pending_slots: list[int]
    conflict_slots: list[int]
    verified_slots: list[int]
    action: str
    status: str
    generation: int
    steps: int
    reason_code: str


def _next_step(current: int) -> int:
    nxt = current + 1
    if nxt > MAX_CUMULATIVE_TRANSITIONS:
        raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
    return nxt


def classify_verdict_code(
    *,
    client_verdict: str,
    dimensions: tuple[str, ...],
    gap_codes: tuple[str, ...],
    weak_clue_count: int,
) -> int:
    """Server-side anti-trust reclassification using ONLY opaque structural signals."""
    if client_verdict not in AUDIT_VERDICTS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not (isinstance(weak_clue_count, int) and not isinstance(weak_clue_count, bool) and 0 <= weak_clue_count <= AUDIT_MAX_WEAK_CLUES):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not dimensions or not set(dimensions).issubset(AUDIT_DIMENSIONS):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

    if client_verdict == "conflict":
        return VERDICT_CONFLICT
    if client_verdict == "insufficient":
        return VERDICT_INSUFFICIENT
    # Never blindly accept client `verified` when any gap exists or ANY of the 6 dimensions is missing.
    if gap_codes or set(dimensions) != AUDIT_DIMENSIONS:
        return VERDICT_INSUFFICIENT
    return VERDICT_VERIFIED


class AuditGraphSession:
    """Per-task async LangGraph session for Wave 29 `kind="audit"` workflows."""

    def __init__(self, generation: int) -> None:
        disable_tracing_env()
        try:
            (
                state_graph_cls,
                start_node,
                end_node,
                command_cls,
                interrupt_fn,
                saver_cls,
            ) = _load_langgraph()
        except GraphUnavailableError as exc:
            raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE) from exc

        self._command_cls = command_cls
        self._saver = saver_cls()
        self._thread_id = secrets.token_hex(16)
        self._generation = int(generation)
        self._closed = False
        self._waiting = False
        self._config: dict[str, Any] = {
            "configurable": {"thread_id": self._thread_id},
            "callbacks": [],
            "recursion_limit": MAX_CUMULATIVE_TRANSITIONS + 4,
            "tags": [],
            "metadata": {},
        }

        def validate_roles_node(state: _AuditState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            raw_verdicts = list(state.get("raw_verdicts", []))
            weak_counts = list(state.get("weak_clue_counts", []))
            if len(slots) > AUDIT_MAX_CLAUSES or len(slots) != len(raw_verdicts) or len(slots) != len(weak_counts):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            for idx, s in enumerate(slots, start=1):
                if not isinstance(s, int) or isinstance(s, bool) or s != idx:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            for wc in weak_counts:
                if not isinstance(wc, int) or isinstance(wc, bool) or not (0 <= wc <= AUDIT_MAX_WEAK_CLUES):
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            return {
                "steps": steps,
                "status": "RUNNING",
                "reason_code": "roles_validated",
            }

        def classify_findings_node(state: _AuditState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            raw_verdicts = list(state.get("raw_verdicts", []))
            has_gaps = list(state.get("has_gap_flags", []))
            complete_dims = list(state.get("complete_dims_flags", []))

            verified: list[int] = []
            insufficient: list[int] = []
            conflict: list[int] = []
            for i, slot in enumerate(slots):
                v = raw_verdicts[i]
                gap_flag = bool(has_gaps[i]) if i < len(has_gaps) else False
                dims_ok = bool(complete_dims[i]) if i < len(complete_dims) else False
                if v == VERDICT_CONFLICT:
                    conflict.append(slot)
                elif v == VERDICT_INSUFFICIENT or gap_flag or not dims_ok:
                    insufficient.append(slot)
                else:
                    verified.append(slot)

            pending = sorted(set(insufficient) | set(conflict))
            return {
                "steps": steps,
                "verified_slots": verified,
                "conflict_slots": conflict,
                "pending_slots": pending,
                "status": "DONE" if not pending else "WAITING_INPUT",
                "reason_code": "all_verified" if not pending else "needs_human_review",
            }

        def route_after_classify(state: _AuditState) -> Literal["human_review_interrupt", "all_verified_done"]:
            return "human_review_interrupt" if state.get("pending_slots") else "all_verified_done"

        def all_verified_done_node(state: _AuditState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            return {
                "steps": steps,
                "pending_slots": [],
                "status": "DONE",
                "reason_code": "verified_done",
            }

        def human_review_interrupt_node(state: _AuditState) -> dict[str, Any]:
            pending = list(state.get("pending_slots", []))
            payload = interrupt_fn({"pending_slots": pending, "gen": int(state.get("generation", 1))})
            steps = _next_step(int(state.get("steps", 0)))
            act = payload.get("action") if isinstance(payload, dict) else ""
            if act not in AUDIT_RESUME_ACTIONS:
                return {
                    "steps": steps,
                    "action": "invalid",
                    "status": "FAILED",
                    "reason_code": "invalid_action",
                }
            return {
                "steps": steps,
                "action": str(act),
                "status": "RUNNING",
                "reason_code": "resume_received",
            }

        def apply_decision_node(state: _AuditState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            act = state.get("action", "")
            pending = list(state.get("pending_slots", []))
            if act == "keep_pending":
                # Explicitly stays pending_slots — NEVER promoted to verified_slots!
                return {
                    "steps": steps,
                    "pending_slots": pending,
                    "status": "DONE",
                    "reason_code": "kept_pending",
                }
            if act in ("reselect", "cancel"):
                return {
                    "steps": steps,
                    "pending_slots": [],
                    "status": "CANCELLED",
                    "reason_code": act,
                }
            return {
                "steps": steps,
                "pending_slots": [],
                "status": "FAILED",
                "reason_code": "invalid_action",
            }

        builder = state_graph_cls(_AuditState)
        builder.add_node("validate_roles", validate_roles_node)
        builder.add_node("classify_findings", classify_findings_node)
        builder.add_node("all_verified_done", all_verified_done_node)
        builder.add_node("human_review_interrupt", human_review_interrupt_node)
        builder.add_node("apply_decision", apply_decision_node)
        builder.add_edge(start_node, "validate_roles")
        builder.add_edge("validate_roles", "classify_findings")
        builder.add_conditional_edges(
            "classify_findings",
            route_after_classify,
            {
                "human_review_interrupt": "human_review_interrupt",
                "all_verified_done": "all_verified_done",
            },
        )
        builder.add_edge("all_verified_done", end_node)
        builder.add_edge("human_review_interrupt", "apply_decision")
        builder.add_edge("apply_decision", end_node)
        self._graph = builder.compile(checkpointer=self._saver)

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        raw_verdicts: tuple[int, ...] = (),
        has_gap_flags: tuple[bool, ...] = (),
        complete_dims_flags: tuple[bool, ...] = (),
        weak_clue_counts: tuple[int, ...] = (),
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed:
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
        disable_tracing_env()
        n = len(slots)
        verdicts = list(raw_verdicts) if raw_verdicts else [VERDICT_INSUFFICIENT] * n
        gaps = [1 if x else 0 for x in has_gap_flags] if has_gap_flags else [0] * n
        dims = [1 if x else 0 for x in complete_dims_flags] if complete_dims_flags else [0] * n
        weaks = list(weak_clue_counts) if weak_clue_counts else [0] * n

        init_state: _AuditState = {
            "slots": list(slots),
            "raw_verdicts": verdicts,
            "has_gap_flags": gaps,
            "complete_dims_flags": dims,
            "weak_clue_counts": weaks,
            "pending_slots": [],
            "conflict_slots": [],
            "verified_slots": [],
            "action": "",
            "status": "RUNNING",
            "generation": int(generation),
            "steps": 0,
            "reason_code": "init",
        }
        out = await self._graph.ainvoke(init_state, config=self._config)
        if out.get("__interrupt__"):
            self._waiting = True
            pending = tuple(int(s) for s in out.get("pending_slots", ()))
            return ("WAITING_INPUT", pending, int(out.get("steps", 0)))
        self._waiting = False
        return (str(out.get("status", "FAILED")), (), int(out.get("steps", 0)))

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed or not self._waiting:
            raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)
        if action not in AUDIT_RESUME_ACTIONS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        self._waiting = False
        disable_tracing_env()
        out = await self._graph.ainvoke(
            self._command_cls(resume={"action": str(action)}),
            config=self._config,
        )
        status = str(out.get("status", "FAILED"))
        pending = tuple(int(s) for s in out.get("pending_slots", ())) if (status == "DONE" and action == "keep_pending") else ()
        return (status, pending, int(out.get("steps", 0)))

    def dump_checkpoint_text(self) -> str:
        """Internal test helper for sentinel scanning of checkpoint storage."""
        return _serialize_saver_debug(self._saver, self._thread_id)

    async def aclose(self) -> bool:
        """Delete the exclusive LangGraph thread and verify zero remnants."""
        self._waiting = False
        self._closed = True
        adelete = getattr(self._saver, "adelete_thread", None)
        if callable(adelete):
            await adelete(self._thread_id)
        else:
            delete_fn = getattr(self._saver, "delete_thread", None)
            if callable(delete_fn):
                delete_fn(self._thread_id)
        return _inspect_saver_empty(self._saver, self._thread_id)
