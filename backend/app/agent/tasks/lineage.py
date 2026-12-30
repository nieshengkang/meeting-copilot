"""Real async LangGraph `lineage` task graph & classifier for Wave 30 (M30-BE-001).

Strictly implements `planning/ccr/CCR-038/LINEAGE_HTTP.md §3–§4`:
- 4 nodes: `validate_selection` -> `build_dependencies_and_classify` ->
  (`human_review_interrupt` -> `apply_resolution` | END)
- Uses exclusive per-task `InMemorySaver` and pure `interrupt()` + `Command(resume=...)`
- Forces tracing/telemetry off via `disable_tracing_env()` before importing `langgraph`
- Stores ONLY opaque integer slot indices, status codes, binary flags, counters, and
  generation numbers in graph state and checkpoints — NEVER raw text, titles, topics,
  meeting IDs, utterance IDs, tokens, or exceptions
- Cross-slot conflict rule: if the same `(meeting_id, utterance_id)` appears in distinct
  slots as `active` and `withdrawn`/`superseded`, ALL involved slots are marked
  `cross_conflict=True` and forced into `pending_slots`
- Allowed resume actions: ONLY `reselect` | `keep_pending` | `cancel`
- `keep_pending` returns `DONE` with `pending_slots` — never promotes to confirmed facts
- Missing optional `langgraph` fails closed with `503 AGENT_UNAVAILABLE` (zero mock fallback)
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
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
    LINEAGE_MAX_MEETINGS,
    LINEAGE_MAX_REFS_PER_SLOT,
    LINEAGE_MAX_SLOTS,
    LINEAGE_MAX_TOPIC_CODE_POINTS,
    LINEAGE_RESUME_ACTIONS,
    LINEAGE_STATUSES,
    AgentError,
    AgentErrorCode,
    LineageCandidateSpec,
)

# Opaque integer status codes carried inside graph state (never raw strings/IDs).
STATUS_ACTIVE = 0
STATUS_SUPERSEDED = 1
STATUS_WITHDRAWN = 2
STATUS_AMBIGUOUS = 3
STATUS_CONFLICT = 4

_STATUS_TO_CODE: dict[str, int] = {
    "active": STATUS_ACTIVE,
    "superseded": STATUS_SUPERSEDED,
    "withdrawn": STATUS_WITHDRAWN,
    "ambiguous": STATUS_AMBIGUOUS,
    "conflict": STATUS_CONFLICT,
}
_VALID_STATUS_CODES = frozenset(_STATUS_TO_CODE.values())
_PENDING_STATUS_CODES = frozenset({STATUS_AMBIGUOUS, STATUS_CONFLICT})


@dataclass(frozen=True)
class LineageTaskConfig:
    kind: str = "lineage"
    version: str = "w30.1"
    max_meetings: int = LINEAGE_MAX_MEETINGS
    max_slots: int = LINEAGE_MAX_SLOTS
    max_refs_per_slot: int = LINEAGE_MAX_REFS_PER_SLOT
    max_topic_code_points: int = LINEAGE_MAX_TOPIC_CODE_POINTS


class _LineageState(TypedDict, total=False):
    slots: list[int]
    status_codes: list[int]
    premise_flags: list[int]
    same_name_flags: list[int]
    cross_conflict_flags: list[int]
    pending_slots: list[int]
    clean_slots: list[int]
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


def classify_lineage_items(
    items: tuple[LineageCandidateSpec, ...],
) -> tuple[
    tuple[int, ...],
    tuple[int, ...],
    tuple[bool, ...],
    tuple[bool, ...],
    tuple[bool, ...],
]:
    """Validate opaque lineage items and compute cross-slot conflict flags."""
    if not items or len(items) > LINEAGE_MAX_SLOTS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

    slots: list[int] = []
    status_codes: list[int] = []
    premise_flags: list[bool] = []
    same_name_flags: list[bool] = []

    active_by_utt: dict[tuple[str, str], set[int]] = {}
    negated_by_utt: dict[tuple[str, str], set[int]] = {}

    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.status not in LINEAGE_STATUSES:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (1 <= len(item.refs) <= LINEAGE_MAX_REFS_PER_SLOT):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.has_unverified_premise, bool) or not isinstance(
            item.same_name_distinct_object, bool
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        slots.append(item.slot)
        status_codes.append(_STATUS_TO_CODE[item.status])
        premise_flags.append(item.has_unverified_premise)
        same_name_flags.append(item.same_name_distinct_object)

        if item.status == "active":
            for ref in item.refs:
                active_by_utt.setdefault((ref.meeting_id, ref.utterance_id), set()).add(item.slot)
        elif item.status in ("withdrawn", "superseded"):
            for ref in item.refs:
                negated_by_utt.setdefault((ref.meeting_id, ref.utterance_id), set()).add(item.slot)

    conflict_slots: set[int] = set()
    for utt_key, act_slots in active_by_utt.items():
        neg_slots = negated_by_utt.get(utt_key)
        if not neg_slots:
            continue
        if act_slots != neg_slots or len(act_slots | neg_slots) > 1:
            conflict_slots.update(act_slots)
            conflict_slots.update(neg_slots)

    cross_conflict_flags = [slot in conflict_slots for slot in slots]
    return (
        tuple(slots),
        tuple(status_codes),
        tuple(premise_flags),
        tuple(same_name_flags),
        tuple(cross_conflict_flags),
    )


class LineageGraphSession:
    """Per-task async LangGraph session for Wave 30 `kind="lineage"` workflows."""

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

        def validate_selection_node(state: _LineageState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            status_codes = list(state.get("status_codes", []))
            premise_flags = list(state.get("premise_flags", []))
            same_name_flags = list(state.get("same_name_flags", []))
            cross_conflict_flags = list(state.get("cross_conflict_flags", []))

            n = len(slots)
            if (
                n == 0
                or n > LINEAGE_MAX_SLOTS
                or len(status_codes) != n
                or len(premise_flags) != n
                or len(same_name_flags) != n
                or len(cross_conflict_flags) != n
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            for idx, s in enumerate(slots, start=1):
                if not isinstance(s, int) or isinstance(s, bool) or s != idx:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            for sc in status_codes:
                if not isinstance(sc, int) or isinstance(sc, bool) or sc not in _VALID_STATUS_CODES:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            return {
                "steps": steps,
                "status": "RUNNING",
                "reason_code": "selection_validated",
            }

        def build_dependencies_and_classify_node(state: _LineageState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            status_codes = list(state.get("status_codes", []))
            premise_flags = list(state.get("premise_flags", []))
            same_name_flags = list(state.get("same_name_flags", []))
            cross_conflict_flags = list(state.get("cross_conflict_flags", []))

            clean: list[int] = []
            pending: list[int] = []
            for i, slot in enumerate(slots):
                sc = status_codes[i]
                prem = bool(premise_flags[i])
                same_name = bool(same_name_flags[i])
                cross = bool(cross_conflict_flags[i])
                if sc in _PENDING_STATUS_CODES or prem or same_name or cross:
                    pending.append(slot)
                else:
                    clean.append(slot)

            pending_sorted = sorted(set(pending))
            return {
                "steps": steps,
                "clean_slots": clean,
                "pending_slots": pending_sorted,
                "status": "DONE" if not pending_sorted else "WAITING_INPUT",
                "reason_code": "lineage_done" if not pending_sorted else "needs_human_review",
            }

        def route_after_classify(state: _LineageState) -> Literal["human_review_interrupt", "done"]:
            return "human_review_interrupt" if state.get("pending_slots") else "done"

        def human_review_interrupt_node(state: _LineageState) -> dict[str, Any]:
            pending = list(state.get("pending_slots", []))
            payload = interrupt_fn({"pending_slots": pending, "gen": int(state.get("generation", 1))})
            steps = _next_step(int(state.get("steps", 0)))
            act = payload.get("action") if isinstance(payload, dict) else ""
            if act not in LINEAGE_RESUME_ACTIONS:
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

        def apply_resolution_node(state: _LineageState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            act = state.get("action", "")
            pending = list(state.get("pending_slots", []))
            if act == "keep_pending":
                # Explicitly preserves pending_slots — never promotes to confirmed facts.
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

        builder = state_graph_cls(_LineageState)
        builder.add_node("validate_selection", validate_selection_node)
        builder.add_node("build_dependencies_and_classify", build_dependencies_and_classify_node)
        builder.add_node("human_review_interrupt", human_review_interrupt_node)
        builder.add_node("apply_resolution", apply_resolution_node)
        builder.add_edge(start_node, "validate_selection")
        builder.add_edge("validate_selection", "build_dependencies_and_classify")
        builder.add_conditional_edges(
            "build_dependencies_and_classify",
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
        status_codes: tuple[int, ...] = (),
        premise_flags: tuple[bool, ...] = (),
        same_name_flags: tuple[bool, ...] = (),
        cross_conflict_flags: tuple[bool, ...] = (),
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed:
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
        disable_tracing_env()
        n = len(slots)
        codes = list(status_codes) if status_codes else [STATUS_AMBIGUOUS] * n
        prems = [1 if x else 0 for x in premise_flags] if premise_flags else [0] * n
        same_names = [1 if x else 0 for x in same_name_flags] if same_name_flags else [0] * n
        crosses = [1 if x else 0 for x in cross_conflict_flags] if cross_conflict_flags else [0] * n

        init_state: _LineageState = {
            "slots": list(slots),
            "status_codes": codes,
            "premise_flags": prems,
            "same_name_flags": same_names,
            "cross_conflict_flags": crosses,
            "pending_slots": [],
            "clean_slots": [],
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
        if action not in LINEAGE_RESUME_ACTIONS:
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


def create_lineage_graph(generation: int) -> LineageGraphSession:
    """Factory passed to `AgentTaskRunner`; fails closed with 503 if unavailable."""
    return LineageGraphSession(generation=generation)


def probe_lineage_runtime() -> bool:
    """Return True iff the real LangGraph runtime is importable right now."""
    try:
        _load_langgraph()
        return True
    except GraphUnavailableError:
        return False
