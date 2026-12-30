"""Real async LangGraph `validation` task graph & classifier for Wave 31 (M31-BE-001).

Strictly implements `planning/ccr/CCR-039/VALIDATION_HTTP.md §4–§5`:
- 4 nodes: `validate_business_inputs` -> `classify_cases` ->
  (`human_review_interrupt` -> `apply_resolution` | END)
- Uses exclusive per-task `InMemorySaver` and pure `interrupt()` + `Command(resume=...)`
- Forces tracing/telemetry off via `disable_tracing_env()` before importing `langgraph`
- Stores ONLY opaque integer slot indices, category codes, binary flags, counters, and
  generation numbers in graph state and checkpoints — NEVER raw text, doc/meeting/utterance
  IDs, code snippets, file names, local paths, `grantId`, tokens, or exceptions
- Anti-trust contradiction rule: `determinable=True` with incomplete four-tuple,
  `category="pending"`, or non-empty `gap_codes` is rejected with `422 VALIDATION_ERROR`
- Non-determinable / `pending` / gap-bearing items are forced into `pending_slots`
  for human review and NEVER silently promoted
- Allowed resume actions: ONLY `reselect` | `keep_pending` | `cancel`
- `keep_pending` returns `DONE` with original `pending_slots` — never promotes to determinable
- Missing optional `langgraph` fails closed with `503 AGENT_UNAVAILABLE` (zero mock fallback)
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from app.agent.guards import validate_gap_codes
from app.agent.runtime import (
    MAX_CUMULATIVE_TRANSITIONS,
    GraphUnavailableError,
    _inspect_saver_empty,
    _load_langgraph,
    _serialize_saver_debug,
    disable_tracing_env,
)
from app.agent.state import (
    VALIDATION_CATEGORIES,
    VALIDATION_MAX_CASES,
    VALIDATION_MAX_GAP_CODES,
    VALIDATION_MAX_REFS_PER_KIND,
    VALIDATION_RESUME_ACTIONS,
    AgentError,
    AgentErrorCode,
    ValidationCandidateSpec,
)

# Opaque integer category codes carried inside graph state (never raw strings/IDs/code).
CATEGORY_POSITIVE = 0
CATEGORY_BOUNDARY = 1
CATEGORY_EXCEPTION = 2
CATEGORY_PENDING = 3

_CATEGORY_TO_CODE: dict[str, int] = {
    "positive": CATEGORY_POSITIVE,
    "boundary": CATEGORY_BOUNDARY,
    "exception": CATEGORY_EXCEPTION,
    "pending": CATEGORY_PENDING,
}
_VALID_CATEGORY_CODES = frozenset(_CATEGORY_TO_CODE.values())


@dataclass(frozen=True)
class ValidationTaskConfig:
    kind: str = "validation"
    version: str = "w31.1"
    max_cases: int = VALIDATION_MAX_CASES
    max_gap_codes: int = VALIDATION_MAX_GAP_CODES


class _ValidationState(TypedDict, total=False):
    slots: list[int]
    category_codes: list[int]
    determinable_flags: list[int]
    four_tuple_flags: list[int]
    has_gap_flags: list[int]
    determinable_slots: list[int]
    pending_slots: list[int]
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


def classify_validation_items(
    items: tuple[ValidationCandidateSpec, ...],
) -> tuple[
    tuple[int, ...],
    tuple[int, ...],
    tuple[bool, ...],
    tuple[bool, ...],
    tuple[bool, ...],
]:
    """Validate opaque validation items and enforce structural anti-trust invariants."""
    if not items or len(items) > VALIDATION_MAX_CASES:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

    slots: list[int] = []
    category_codes: list[int] = []
    determinable_flags: list[bool] = []
    four_tuple_flags: list[bool] = []
    has_gap_flags: list[bool] = []

    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.category not in VALIDATION_CATEGORIES:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.determinable, bool) or not isinstance(item.four_tuple_complete, bool):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if (
            len(item.old_refs) > VALIDATION_MAX_REFS_PER_KIND
            or len(item.meeting_refs) > VALIDATION_MAX_REFS_PER_KIND
            or len(item.new_refs) > VALIDATION_MAX_REFS_PER_KIND
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (item.old_refs or item.meeting_refs or item.new_refs):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        gaps = validate_gap_codes(item.gap_codes, max_items=VALIDATION_MAX_GAP_CODES)

        # Structural anti-trust contradiction gate:
        # `determinable=true` cannot coexist with missing four-tuple, `pending`, or non-empty `gap_codes`.
        if item.determinable and (
            not item.four_tuple_complete or item.category == "pending" or bool(gaps)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        slots.append(item.slot)
        category_codes.append(_CATEGORY_TO_CODE[item.category])
        determinable_flags.append(item.determinable)
        four_tuple_flags.append(item.four_tuple_complete)
        has_gap_flags.append(bool(gaps))

    return (
        tuple(slots),
        tuple(category_codes),
        tuple(determinable_flags),
        tuple(four_tuple_flags),
        tuple(has_gap_flags),
    )


class ValidationGraphSession:
    """Per-task async LangGraph session for Wave 31 `kind="validation"` workflows."""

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

        def validate_business_inputs_node(state: _ValidationState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            category_codes = list(state.get("category_codes", []))
            determinable_flags = list(state.get("determinable_flags", []))
            four_tuple_flags = list(state.get("four_tuple_flags", []))
            has_gap_flags = list(state.get("has_gap_flags", []))

            n = len(slots)
            if (
                n == 0
                or n > VALIDATION_MAX_CASES
                or len(category_codes) != n
                or len(determinable_flags) != n
                or len(four_tuple_flags) != n
                or len(has_gap_flags) != n
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            for idx, s in enumerate(slots, start=1):
                if not isinstance(s, int) or isinstance(s, bool) or s != idx:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            for i in range(n):
                cc = category_codes[i]
                if not isinstance(cc, int) or isinstance(cc, bool) or cc not in _VALID_CATEGORY_CODES:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                det = bool(determinable_flags[i])
                four_ok = bool(four_tuple_flags[i])
                has_gap = bool(has_gap_flags[i])
                if det and (not four_ok or cc == CATEGORY_PENDING or has_gap):
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            return {
                "steps": steps,
                "status": "RUNNING",
                "reason_code": "inputs_validated",
            }

        def classify_cases_node(state: _ValidationState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            category_codes = list(state.get("category_codes", []))
            determinable_flags = list(state.get("determinable_flags", []))
            four_tuple_flags = list(state.get("four_tuple_flags", []))
            has_gap_flags = list(state.get("has_gap_flags", []))

            determinable: list[int] = []
            pending: list[int] = []
            for i, slot in enumerate(slots):
                cc = category_codes[i]
                det = bool(determinable_flags[i])
                four_ok = bool(four_tuple_flags[i])
                has_gap = bool(has_gap_flags[i])
                if (not det) or cc == CATEGORY_PENDING or has_gap or (not four_ok):
                    pending.append(slot)
                else:
                    determinable.append(slot)

            pending_sorted = sorted(set(pending))
            return {
                "steps": steps,
                "determinable_slots": determinable,
                "pending_slots": pending_sorted,
                "status": "DONE" if not pending_sorted else "WAITING_INPUT",
                "reason_code": "all_determinable" if not pending_sorted else "needs_human_review",
            }

        def route_after_classify(state: _ValidationState) -> Literal["human_review_interrupt", "done"]:
            return "human_review_interrupt" if state.get("pending_slots") else "done"

        def human_review_interrupt_node(state: _ValidationState) -> dict[str, Any]:
            pending = list(state.get("pending_slots", []))
            payload = interrupt_fn({"pending_slots": pending, "gen": int(state.get("generation", 1))})
            steps = _next_step(int(state.get("steps", 0)))
            act = payload.get("action") if isinstance(payload, dict) else ""
            if act not in VALIDATION_RESUME_ACTIONS:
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

        def apply_resolution_node(state: _ValidationState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            act = state.get("action", "")
            pending = list(state.get("pending_slots", []))
            if act == "keep_pending":
                # Preserves pending_slots as pending — NEVER promotes to determinable_slots.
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

        builder = state_graph_cls(_ValidationState)
        builder.add_node("validate_business_inputs", validate_business_inputs_node)
        builder.add_node("classify_cases", classify_cases_node)
        builder.add_node("human_review_interrupt", human_review_interrupt_node)
        builder.add_node("apply_resolution", apply_resolution_node)
        builder.add_edge(start_node, "validate_business_inputs")
        builder.add_edge("validate_business_inputs", "classify_cases")
        builder.add_conditional_edges(
            "classify_cases",
            route_after_classify,
            {
                "human_review_interrupt": "human_review_interrupt",
                "done": end_node,
            },
        )
        builder.add_edge("human_review_interrupt", "apply_resolution")
        builder.add_edge("apply_resolution", end_node)
        self._graph = builder.compile(checkpointer=self._saver)

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        category_codes: tuple[int, ...] = (),
        determinable_flags: tuple[bool, ...] = (),
        four_tuple_flags: tuple[bool, ...] = (),
        has_gap_flags: tuple[bool, ...] = (),
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed:
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
        disable_tracing_env()
        n = len(slots)
        cats = list(category_codes) if category_codes else [CATEGORY_PENDING] * n
        dets = [1 if x else 0 for x in determinable_flags] if determinable_flags else [0] * n
        fours = [1 if x else 0 for x in four_tuple_flags] if four_tuple_flags else [0] * n
        gaps = [1 if x else 0 for x in has_gap_flags] if has_gap_flags else [0] * n

        init_state: _ValidationState = {
            "slots": list(slots),
            "category_codes": cats,
            "determinable_flags": dets,
            "four_tuple_flags": fours,
            "has_gap_flags": gaps,
            "determinable_slots": [],
            "pending_slots": [],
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
        if action not in VALIDATION_RESUME_ACTIONS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        self._waiting = False
        disable_tracing_env()
        out = await self._graph.ainvoke(
            self._command_cls(resume={"action": str(action)}),
            config=self._config,
        )
        status = str(out.get("status", "FAILED"))
        pending = (
            tuple(int(s) for s in out.get("pending_slots", ()))
            if (status == "DONE" and action == "keep_pending")
            else ()
        )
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


def create_validation_graph(generation: int) -> ValidationGraphSession:
    """Factory passed to `AgentTaskRunner`; fails closed with 503 if unavailable."""
    return ValidationGraphSession(generation=generation)


def probe_validation_runtime() -> bool:
    """Return True iff the real LangGraph runtime is importable right now."""
    try:
        _load_langgraph()
        return True
    except GraphUnavailableError:
        return False
