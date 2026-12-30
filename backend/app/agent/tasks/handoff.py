"""Real async LangGraph `handoff` task graph & classifier for Wave 32 (M32-BE-001).

Strictly implements `planning/ccr/CCR-040/HANDOFF_HTTP.md §4–§5`:
- 4 nodes: `validate_handoff_items` -> `await_human_confirmation` ->
  `human_confirm_interrupt` -> `apply_handoff_resolution` -> END
- Uses exclusive per-task `InMemorySaver` and pure `interrupt()` + `Command(resume=...)`
- Forces tracing/telemetry off via `disable_tracing_env()` before importing `langgraph`
- Stores ONLY opaque integer slot indices, section codes, binary flags, counters, and
  generation numbers in graph state and checkpoints — NEVER draft text, `preview_digest`,
  `receipt_id`, doc/meeting/utterance IDs, file names, local paths, tokens, or exceptions
- Always pauses at `WAITING_INPUT` (`allow_direct_done=False` on runner) regardless of `verified`
- Allowed resume actions: ONLY `issue_copy_permit` | `reselect` | `cancel`
- Missing optional `langgraph` fails closed with `503 AGENT_UNAVAILABLE` (zero mock fallback)
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, TypedDict

from app.agent.guards import guard_handoff_candidates, validate_gap_codes
from app.agent.runtime import (
    MAX_CUMULATIVE_TRANSITIONS,
    GraphUnavailableError,
    _inspect_saver_empty,
    _load_langgraph,
    _serialize_saver_debug,
    disable_tracing_env,
)
from app.agent.state import (
    HANDOFF_ACTIONS,
    HANDOFF_MAX_GAP_CODES,
    HANDOFF_MAX_ITEMS,
    HANDOFF_MAX_REFS_PER_KIND,
    HANDOFF_PERMIT_TTL_SEC,
    HANDOFF_SECTIONS,
    AgentError,
    AgentErrorCode,
    HandoffCandidateSpec,
)

# Opaque integer section codes carried inside graph state (never raw strings/IDs/text/digests).
SECTION_GOAL = 0
SECTION_RULE = 1
SECTION_ACCEPTANCE = 2
SECTION_PENDING = 3

_SECTION_TO_CODE: dict[str, int] = {
    "goal": SECTION_GOAL,
    "rule": SECTION_RULE,
    "acceptance": SECTION_ACCEPTANCE,
    "pending": SECTION_PENDING,
}
_VALID_SECTION_CODES = frozenset(_SECTION_TO_CODE.values())


@dataclass(frozen=True)
class HandoffTaskConfig:
    kind: str = "handoff"
    version: str = "w32.1"
    max_items: int = HANDOFF_MAX_ITEMS
    permit_ttl_sec: int = HANDOFF_PERMIT_TTL_SEC


class _HandoffState(TypedDict, total=False):
    slots: list[int]
    section_codes: list[int]
    verified_flags: list[int]
    user_edited_flags: list[int]
    has_gap_flags: list[int]
    has_ref_flags: list[int]
    wait_slots: list[int]
    pending_slots: list[int]
    preview_digest_bound: int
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


def classify_handoff_items(
    items: tuple[HandoffCandidateSpec, ...],
) -> tuple[
    tuple[int, ...],
    tuple[int, ...],
    tuple[bool, ...],
    tuple[bool, ...],
    tuple[bool, ...],
    tuple[bool, ...],
]:
    """Validate opaque handoff items and enforce structural + anti-trust invariants."""
    if not items or len(items) > HANDOFF_MAX_ITEMS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

    guard_handoff_candidates(items)

    slots: list[int] = []
    section_codes: list[int] = []
    verified_flags: list[bool] = []
    user_edited_flags: list[bool] = []
    has_gap_flags: list[bool] = []
    has_ref_flags: list[bool] = []

    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.section not in HANDOFF_SECTIONS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.verified, bool) or not isinstance(item.user_edited, bool):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if (
            len(item.old_refs) > HANDOFF_MAX_REFS_PER_KIND
            or len(item.meeting_refs) > HANDOFF_MAX_REFS_PER_KIND
            or len(item.new_refs) > HANDOFF_MAX_REFS_PER_KIND
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        gaps = validate_gap_codes(item.gap_codes, max_items=HANDOFF_MAX_GAP_CODES)
        has_any_ref = bool(item.old_refs or item.meeting_refs or item.new_refs)

        # Anti-trust contradiction rule: `verified=True` cannot coexist with `pending`, `gap_codes`, or zero refs.
        if item.verified and (item.section == "pending" or bool(gaps) or not has_any_ref):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        # All-empty refs allowed ONLY when `section == "pending" and verified is False and len(gap_codes) > 0`.
        if not has_any_ref and not (item.section == "pending" and (not item.verified) and bool(gaps)):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        slots.append(item.slot)
        section_codes.append(_SECTION_TO_CODE[item.section])
        verified_flags.append(item.verified)
        user_edited_flags.append(item.user_edited)
        has_gap_flags.append(bool(gaps))
        has_ref_flags.append(has_any_ref)

    return (
        tuple(slots),
        tuple(section_codes),
        tuple(verified_flags),
        tuple(user_edited_flags),
        tuple(has_gap_flags),
        tuple(has_ref_flags),
    )


class HandoffGraphSession:
    """Per-task async LangGraph session for Wave 32 `kind="handoff"` workflows."""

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

        def validate_handoff_items_node(state: _HandoffState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            section_codes = list(state.get("section_codes", []))
            verified_flags = list(state.get("verified_flags", []))
            user_edited_flags = list(state.get("user_edited_flags", []))
            has_gap_flags = list(state.get("has_gap_flags", []))
            has_ref_flags = list(state.get("has_ref_flags", []))
            bound_flag = int(state.get("preview_digest_bound", 0))

            n = len(slots)
            if (
                bound_flag != 1
                or n == 0
                or n > HANDOFF_MAX_ITEMS
                or len(section_codes) != n
                or len(verified_flags) != n
                or len(user_edited_flags) != n
                or len(has_gap_flags) != n
                or len(has_ref_flags) != n
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            for idx, s in enumerate(slots, start=1):
                if not isinstance(s, int) or isinstance(s, bool) or s != idx:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            for i in range(n):
                sc = section_codes[i]
                if not isinstance(sc, int) or isinstance(sc, bool) or sc not in _VALID_SECTION_CODES:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                ver = bool(verified_flags[i])
                has_gap = bool(has_gap_flags[i])
                has_ref = bool(has_ref_flags[i])
                if ver and (sc == SECTION_PENDING or has_gap or not has_ref):
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
                if not has_ref and not (sc == SECTION_PENDING and (not ver) and has_gap):
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

            return {
                "steps": steps,
                "status": "RUNNING",
                "reason_code": "handoff_items_validated",
            }

        def await_human_confirmation_node(state: _HandoffState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = list(state.get("slots", []))
            return {
                "steps": steps,
                "wait_slots": slots,
                "status": "WAITING_INPUT",
                "reason_code": "awaiting_human_confirmation",
            }

        def human_confirm_interrupt_node(state: _HandoffState) -> dict[str, Any]:
            wait_slots = list(state.get("wait_slots", []))
            payload = interrupt_fn(
                {"wait_slots": wait_slots, "gen": int(state.get("generation", 1))}
            )
            steps = _next_step(int(state.get("steps", 0)))
            act = payload.get("action") if isinstance(payload, dict) else ""
            if act not in HANDOFF_ACTIONS:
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

        def apply_handoff_resolution_node(state: _HandoffState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            act = state.get("action", "")
            if act == "issue_copy_permit":
                return {
                    "steps": steps,
                    "pending_slots": [],
                    "status": "DONE",
                    "reason_code": "permit_issued",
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

        builder = state_graph_cls(_HandoffState)
        builder.add_node("validate_handoff_items", validate_handoff_items_node)
        builder.add_node("await_human_confirmation", await_human_confirmation_node)
        builder.add_node("human_confirm_interrupt", human_confirm_interrupt_node)
        builder.add_node("apply_handoff_resolution", apply_handoff_resolution_node)
        builder.add_edge(start_node, "validate_handoff_items")
        builder.add_edge("validate_handoff_items", "await_human_confirmation")
        builder.add_edge("await_human_confirmation", "human_confirm_interrupt")
        builder.add_edge("human_confirm_interrupt", "apply_handoff_resolution")
        builder.add_edge("apply_handoff_resolution", end_node)
        self._graph = builder.compile(checkpointer=self._saver)

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
        section_codes: tuple[int, ...] = (),
        verified_flags: tuple[bool, ...] = (),
        user_edited_flags: tuple[bool, ...] = (),
        has_gap_flags: tuple[bool, ...] = (),
        has_ref_flags: tuple[bool, ...] = (),
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed:
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
        disable_tracing_env()
        n = len(slots)
        secs = list(section_codes) if section_codes else [SECTION_PENDING] * n
        vers = [1 if x else 0 for x in verified_flags] if verified_flags else [0] * n
        edits = [1 if x else 0 for x in user_edited_flags] if user_edited_flags else [0] * n
        gaps = [1 if x else 0 for x in has_gap_flags] if has_gap_flags else [1] * n
        refs = [1 if x else 0 for x in has_ref_flags] if has_ref_flags else [0] * n

        init_state: _HandoffState = {
            "slots": list(slots),
            "section_codes": secs,
            "verified_flags": vers,
            "user_edited_flags": edits,
            "has_gap_flags": gaps,
            "has_ref_flags": refs,
            "wait_slots": [],
            "pending_slots": [],
            "preview_digest_bound": 1,
            "action": "",
            "status": "RUNNING",
            "generation": int(generation),
            "steps": 0,
            "reason_code": "init",
        }
        out = await self._graph.ainvoke(init_state, config=self._config)
        if out.get("__interrupt__"):
            self._waiting = True
            wait_slots = tuple(int(s) for s in out.get("wait_slots", slots))
            return ("WAITING_INPUT", wait_slots, int(out.get("steps", 0)))
        self._waiting = False
        return ("FAILED", (), int(out.get("steps", 0)))

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed or not self._waiting:
            raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)
        if action not in HANDOFF_ACTIONS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        self._waiting = False
        disable_tracing_env()
        out = await self._graph.ainvoke(
            self._command_cls(resume={"action": str(action)}),
            config=self._config,
        )
        status = str(out.get("status", "FAILED"))
        return (status, (), int(out.get("steps", 0)))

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


def create_handoff_graph(generation: int) -> HandoffGraphSession:
    """Factory passed to `AgentTaskRunner`; fails closed with 503 if unavailable."""
    return HandoffGraphSession(generation=generation)


def probe_handoff_runtime() -> bool:
    """Return True iff the real LangGraph runtime is importable right now."""
    try:
        _load_langgraph()
        return True
    except GraphUnavailableError:
        return False
