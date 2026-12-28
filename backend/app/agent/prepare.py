"""Real async LangGraph prepare graph wrapper for Wave 28 Batch II (M28-BE-003).

Uses the exact primitives verified in Batch I (`app.agent.runtime`):
- Real async `StateGraph` + pure `interrupt()` + `Command(resume=...)` + `InMemorySaver`
- `ainvoke` and `adelete_thread` (falling back to `delete_thread` only if `adelete_thread` absent)
- Forces tracing/telemetry off via `disable_tracing_env()` before importing `langgraph`
- Stores ONLY opaque integer slot indices, status codes, counters, and generation numbers
  in graph state and checkpoints — NEVER text, titles, IDs, tokens, or exceptions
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
from app.agent.state import AgentError, AgentErrorCode

MAX_PREPARE_SLOTS = 6


class _PrepareState(TypedDict, total=False):
    candidate_slots: list[int]
    selected_slots: list[int]
    status: str
    generation: int
    steps: int
    reason_code: str


def _validate_prepare_slots(slots: list[int] | tuple[int, ...]) -> list[int]:
    if len(slots) > MAX_PREPARE_SLOTS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    seen: set[int] = set()
    out: list[int] = []
    for s in slots:
        if not isinstance(s, int) or isinstance(s, bool) or not (1 <= s <= MAX_PREPARE_SLOTS):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if s in seen:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        seen.add(s)
        out.append(s)
    return out


def _next_step(current: int) -> int:
    nxt = current + 1
    if nxt > MAX_CUMULATIVE_TRANSITIONS:
        raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
    return nxt


class PrepareGraphSession:
    """Per-task async LangGraph handle conforming to `runner.GraphHandle`."""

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

        def validate_node(state: _PrepareState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            slots = _validate_prepare_slots(list(state.get("candidate_slots", [])))
            for idx, val in enumerate(slots, start=1):
                if val != idx:
                    raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            return {
                "candidate_slots": slots,
                "steps": steps,
                "status": "RUNNING",
                "reason_code": "validated",
            }

        def route_after_validate(state: _PrepareState) -> Literal["empty_done", "await_review"]:
            return "empty_done" if not state.get("candidate_slots") else "await_review"

        def empty_done_node(state: _PrepareState) -> dict[str, Any]:
            steps = _next_step(int(state.get("steps", 0)))
            return {
                "selected_slots": [],
                "steps": steps,
                "status": "DONE",
                "reason_code": "empty_candidates",
            }

        def await_review_node(state: _PrepareState) -> dict[str, Any]:
            slots = list(state.get("candidate_slots", []))
            payload = interrupt_fn({"slots": slots, "gen": int(state.get("generation", 1))})
            steps = _next_step(int(state.get("steps", 0)))
            if not isinstance(payload, dict):
                return {
                    "selected_slots": [],
                    "steps": steps,
                    "status": "FAILED",
                    "reason_code": "invalid_resume",
                }
            action = payload.get("action")
            if action == "accept":
                chosen = _validate_prepare_slots(list(payload.get("selected_slots", [])))
                if not chosen or not set(chosen).issubset(set(slots)):
                    return {
                        "selected_slots": [],
                        "steps": steps,
                        "status": "CANCELLED",
                        "reason_code": "invalid_selection",
                    }
                return {
                    "selected_slots": chosen,
                    "steps": steps,
                    "status": "DONE",
                    "reason_code": "accepted",
                }
            return {
                "selected_slots": [],
                "steps": steps,
                "status": "CANCELLED",
                "reason_code": "cancelled",
            }

        builder = state_graph_cls(_PrepareState)
        builder.add_node("validate", validate_node)
        builder.add_node("empty_done", empty_done_node)
        builder.add_node("await_review", await_review_node)
        builder.add_edge(start_node, "validate")
        builder.add_conditional_edges(
            "validate",
            route_after_validate,
            {"empty_done": "empty_done", "await_review": "await_review"},
        )
        builder.add_edge("empty_done", end_node)
        builder.add_edge("await_review", end_node)
        self._graph = builder.compile(checkpointer=self._saver)

    async def start(
        self,
        *,
        slots: tuple[int, ...],
        generation: int,
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed:
            raise AgentError(500, AgentErrorCode.INTERNAL_ERROR)
        disable_tracing_env()
        clean_slots = _validate_prepare_slots(slots)
        init_state: _PrepareState = {
            "candidate_slots": clean_slots,
            "selected_slots": [],
            "status": "RUNNING",
            "generation": int(generation),
            "steps": 0,
            "reason_code": "init",
        }
        out = await self._graph.ainvoke(init_state, config=self._config)
        if out.get("__interrupt__"):
            self._waiting = True
            return ("WAITING_INPUT", tuple(clean_slots), int(out.get("steps", 0)))
        self._waiting = False
        return (
            str(out.get("status", "FAILED")),
            tuple(out.get("selected_slots", ())),
            int(out.get("steps", 0)),
        )

    async def resume(
        self,
        *,
        selected_slots: tuple[int, ...],
        action: str,
    ) -> tuple[str, tuple[int, ...], int]:
        if self._closed or not self._waiting:
            raise AgentError(409, AgentErrorCode.AGENT_CONFLICT)
        self._waiting = False
        disable_tracing_env()
        clean_slots = _validate_prepare_slots(selected_slots)
        out = await self._graph.ainvoke(
            self._command_cls(resume={"action": str(action), "selected_slots": clean_slots}),
            config=self._config,
        )
        status = str(out.get("status", "FAILED"))
        chosen = tuple(out.get("selected_slots", ())) if status == "DONE" else ()
        return (status, chosen, int(out.get("steps", 0)))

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


def create_prepare_graph(generation: int) -> PrepareGraphSession:
    """Factory passed to `AgentTaskRunner`; fails closed with 503 if unavailable."""
    return PrepareGraphSession(generation=generation)


def probe_prepare_runtime() -> bool:
    """Return True iff the real LangGraph runtime is importable right now."""
    try:
        _load_langgraph()
        return True
    except GraphUnavailableError:
        return False
