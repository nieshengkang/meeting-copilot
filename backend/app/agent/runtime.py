"""Minimal in-memory LangGraph runtime wrapper for Wave 28 Batch I (M28-BE-001).

Design guarantees (T35-1 / T35-2):
- Blocks and clears LangSmith / LangChain tracing & telemetry env vars BEFORE
  importing `langgraph` and disables callbacks on every invocation.
- Uses a real `StateGraph` + pure `interrupt()` node + `Command(resume=...)`
  and a per-task exclusive `InMemorySaver` with a server-random `thread_id`.
- Graph state & checkpoints contain ONLY opaque slot indices, finite status
  codes, integer counters, and generation numbers — NEVER raw text, titles,
  secrets, session IDs, pause tokens, or exception objects.
- Cumulative transition counter is enforced across pause/resume (max 16).
- Explicit thread cleanup via `adelete_thread` verifies zero checkpoint,
  pending-write, and blob remnants.
- Missing optional dependency (`langgraph` or `langgraph.checkpoint.memory`)
  fails closed as unavailable with ZERO mock fallback.
"""

from __future__ import annotations

import importlib
import os
import secrets
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal, TypedDict

MAX_CUMULATIVE_TRANSITIONS = 16
MAX_SLOTS = 6

# Environment variables that could trigger external tracing / telemetry / uploads
TRACING_ENV_KEYS: tuple[str, ...] = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGSMITH_ENDPOINT",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_ENDPOINT",
    "LANGCHAIN_API_KEY",
    "LANGCHAIN_PROJECT",
    "LANGCHAIN_CALLBACKS_BACKGROUND",
    "LANGCHAIN_VERBOSE",
    "LANGCHAIN_DEBUG",
)

FORBIDDEN_TRACE_SENTINEL_KEYS: tuple[str, ...] = (
    "raw_text",
    "text",
    "title",
    "secret",
    "api_key",
    "token",
    "session_id",
    "pause_id",
    "exception",
)


class GraphStatus(str, Enum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    WAITING_INPUT = "WAITING_INPUT"
    DONE = "DONE"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


class GraphUnavailableError(RuntimeError):
    """Raised when optional LangGraph dependencies are absent (fail-closed)."""


class GraphLimitError(RuntimeError):
    """Raised when cumulative node transitions exceed MAX_CUMULATIVE_TRANSITIONS."""


class ProbeState(TypedDict, total=False):
    candidate_slots: list[int]
    selected_slots: list[int]
    decision: str
    status: str
    generation: int
    steps: int
    reason_code: str


@dataclass(frozen=True)
class GraphRunResult:
    status: GraphStatus
    selected_slots: tuple[int, ...]
    steps: int
    reason_code: str
    pause_slots: tuple[int, ...] = ()
    cleanup_verified: bool = False


def disable_tracing_env() -> None:
    """Force-disable all LangSmith/LangChain tracing & telemetry env vars."""
    for key in TRACING_ENV_KEYS:
        os.environ.pop(key, None)
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGCHAIN_TRACING"] = "false"
    os.environ["LANGCHAIN_CALLBACKS_BACKGROUND"] = "false"


def _load_langgraph() -> tuple[Any, Any, Any, Any, Any]:
    """Import real LangGraph primitives with tracing forced off. Never mocks."""
    disable_tracing_env()
    try:
        lg_graph = importlib.import_module("langgraph.graph")
        lg_types = importlib.import_module("langgraph.types")
        lg_ckpt = importlib.import_module("langgraph.checkpoint.memory")
    except Exception as exc:
        raise GraphUnavailableError(
            f"langgraph_unavailable:{type(exc).__name__}"
        ) from exc

    required = (
        (lg_graph, "StateGraph"),
        (lg_graph, "START"),
        (lg_graph, "END"),
        (lg_types, "Command"),
        (lg_types, "interrupt"),
        (lg_ckpt, "InMemorySaver"),
    )
    for mod, attr in required:
        if not hasattr(mod, attr):
            raise GraphUnavailableError(f"langgraph_missing_attr:{attr}")

    return (
        lg_graph.StateGraph,
        lg_graph.START,
        lg_graph.END,
        lg_types.Command,
        lg_types.interrupt,
        lg_ckpt.InMemorySaver,
    )


def check_runtime_availability() -> tuple[bool, str]:
    """Probe whether the real LangGraph runtime & InMemorySaver are importable."""
    try:
        _load_langgraph()
        return True, "ok"
    except GraphUnavailableError as exc:
        return False, str(exc)


def _validate_slots(slots: list[int] | tuple[int, ...]) -> list[int]:
    if len(slots) > MAX_SLOTS:
        raise ValueError("slot_count_exceeded")
    seen: set[int] = set()
    normalized: list[int] = []
    for slot in slots:
        if not isinstance(slot, int) or isinstance(slot, bool) or slot < 0 or slot >= MAX_SLOTS:
            raise ValueError("slot_out_of_range")
        if slot in seen:
            raise ValueError("duplicate_slot")
        seen.add(slot)
        normalized.append(slot)
    return normalized


def _check_step_budget(current: int) -> int:
    nxt = current + 1
    if nxt > MAX_CUMULATIVE_TRANSITIONS:
        raise GraphLimitError("max_transitions_exceeded")
    return nxt


def _inspect_saver_empty(saver: Any, thread_id: str) -> bool:
    """Verify no checkpoints, blobs, or pending writes remain for `thread_id`."""
    storage = getattr(saver, "storage", None)
    if isinstance(storage, dict) and thread_id in storage:
        return False
    writes = getattr(saver, "writes", None)
    if isinstance(writes, dict):
        for key in writes:
            if isinstance(key, tuple) and key and key[0] == thread_id:
                return False
    blobs = getattr(saver, "blobs", None)
    if isinstance(blobs, dict):
        for key in blobs:
            if isinstance(key, tuple) and key and key[0] == thread_id:
                return False
    return True


def _serialize_saver_debug(saver: Any, thread_id: str) -> str:
    """Return a textual dump of all checkpoints, writes, and blobs for sentinel scanning."""
    parts: list[str] = []
    storage = getattr(saver, "storage", None)
    if isinstance(storage, dict) and thread_id in storage:
        parts.append(repr(storage[thread_id]))
    writes = getattr(saver, "writes", None)
    if isinstance(writes, dict):
        for key, val in writes.items():
            if isinstance(key, tuple) and key and key[0] == thread_id:
                parts.append(repr((key, val)))
    blobs = getattr(saver, "blobs", None)
    if isinstance(blobs, dict):
        for key, val in blobs.items():
            if isinstance(key, tuple) and key and key[0] == thread_id:
                parts.append(repr((key, val)))
    return "\n".join(parts)


class ProbeTaskSession:
    """Single-task isolated LangGraph execution with exclusive InMemorySaver."""

    def __init__(self, *, generation: int = 1) -> None:
        (
            state_graph_cls,
            start_node,
            end_node,
            command_cls,
            interrupt_fn,
            saver_cls,
        ) = _load_langgraph()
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

        def validate_node(state: ProbeState) -> dict[str, Any]:
            steps = _check_step_budget(int(state.get("steps", 0)))
            slots = _validate_slots(list(state.get("candidate_slots", [])))
            return {
                "candidate_slots": slots,
                "steps": steps,
                "status": GraphStatus.RUNNING.value,
                "reason_code": "validated",
            }

        def route_after_validate(state: ProbeState) -> Literal["empty_done", "await_review"]:
            return "empty_done" if not state.get("candidate_slots") else "await_review"

        def empty_done_node(state: ProbeState) -> dict[str, Any]:
            steps = _check_step_budget(int(state.get("steps", 0)))
            return {
                "selected_slots": [],
                "steps": steps,
                "status": GraphStatus.DONE.value,
                "reason_code": "empty_candidates",
            }

        def await_review_node(state: ProbeState) -> dict[str, Any]:
            # Pure interrupt node: no I/O, no token minting, only JSON-serializable minimal payload.
            slots = list(state.get("candidate_slots", []))
            payload = interrupt_fn({"slots": slots, "gen": int(state.get("generation", 1))})
            steps = _check_step_budget(int(state.get("steps", 0)))
            if not isinstance(payload, dict):
                return {
                    "selected_slots": [],
                    "steps": steps,
                    "status": GraphStatus.FAILED.value,
                    "reason_code": "invalid_resume",
                }
            action = payload.get("action")
            if action == "accept":
                chosen = _validate_slots(list(payload.get("selected_slots", [])))
                allowed = set(slots)
                if not chosen or not set(chosen).issubset(allowed):
                    return {
                        "selected_slots": [],
                        "steps": steps,
                        "status": GraphStatus.CANCELLED.value,
                        "reason_code": "empty_or_invalid_selection",
                    }
                return {
                    "selected_slots": chosen,
                    "decision": "accept",
                    "steps": steps,
                    "status": GraphStatus.DONE.value,
                    "reason_code": "accepted",
                }
            if action == "reject":
                return {
                    "selected_slots": [],
                    "decision": "reject",
                    "steps": steps,
                    "status": GraphStatus.CANCELLED.value,
                    "reason_code": "rejected",
                }
            if action == "expire":
                return {
                    "selected_slots": [],
                    "decision": "expire",
                    "steps": steps,
                    "status": GraphStatus.EXPIRED.value,
                    "reason_code": "expired",
                }
            return {
                "selected_slots": [],
                "steps": steps,
                "status": GraphStatus.FAILED.value,
                "reason_code": "unknown_action",
            }

        builder = state_graph_cls(ProbeState)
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

    @property
    def is_waiting(self) -> bool:
        return self._waiting and not self._closed

    def start(self, candidate_slots: list[int]) -> GraphRunResult:
        if self._closed:
            return GraphRunResult(GraphStatus.FAILED, (), 0, "session_closed")
        disable_tracing_env()
        clean_slots = _validate_slots(candidate_slots)
        init_state: ProbeState = {
            "candidate_slots": clean_slots,
            "selected_slots": [],
            "status": GraphStatus.RUNNING.value,
            "generation": self._generation,
            "steps": 0,
            "reason_code": "init",
        }
        out = self._graph.invoke(init_state, config=self._config)
        interrupts = out.get("__interrupt__")
        if interrupts:
            self._waiting = True
            return GraphRunResult(
                status=GraphStatus.WAITING_INPUT,
                selected_slots=(),
                steps=int(out.get("steps", 0)),
                reason_code="awaiting_input",
                pause_slots=tuple(clean_slots),
            )
        self._waiting = False
        return GraphRunResult(
            status=GraphStatus(out.get("status", GraphStatus.FAILED.value)),
            selected_slots=tuple(out.get("selected_slots", [])),
            steps=int(out.get("steps", 0)),
            reason_code=str(out.get("reason_code", "done")),
        )

    def resume(self, *, action: str, selected_slots: list[int] | None = None) -> GraphRunResult:
        if self._closed:
            return GraphRunResult(GraphStatus.FAILED, (), 0, "session_closed")
        if not self._waiting:
            return GraphRunResult(GraphStatus.FAILED, (), 0, "not_waiting")
        # Single-use pause: consume waiting state BEFORE invoking resume.
        self._waiting = False
        disable_tracing_env()
        resume_payload: dict[str, Any] = {"action": str(action)}
        if selected_slots is not None:
            resume_payload["selected_slots"] = _validate_slots(list(selected_slots))
        out = self._graph.invoke(self._command_cls(resume=resume_payload), config=self._config)
        status = GraphStatus(out.get("status", GraphStatus.FAILED.value))
        selected = tuple(out.get("selected_slots", [])) if status is GraphStatus.DONE else ()
        return GraphRunResult(
            status=status,
            selected_slots=selected,
            steps=int(out.get("steps", 0)),
            reason_code=str(out.get("reason_code", "resumed")),
        )

    def dump_checkpoint_text(self) -> str:
        """Inspect serialized saver internals for Batch I sentinel leakage checks."""
        return _serialize_saver_debug(self._saver, self._thread_id)

    def close(self) -> bool:
        """Delete the exclusive thread and verify zero checkpoint/write/blob remnants."""
        self._waiting = False
        self._closed = True
        delete_fn = getattr(self._saver, "delete_thread", None)
        if callable(delete_fn):
            delete_fn(self._thread_id)
        return _inspect_saver_empty(self._saver, self._thread_id)
