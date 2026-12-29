"""Wave 29 `audit` task factory & runtime probe (M29-BE-001).

Fail-closed: never falls back to mock orchestration if `langgraph` is absent.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.audit import AuditGraphSession
from app.agent.runtime import GraphUnavailableError, _load_langgraph
from app.agent.state import AUDIT_MAX_CLAUSES, AUDIT_MAX_WEAK_CLUES


@dataclass(frozen=True)
class AuditTaskConfig:
    kind: str = "audit"
    version: str = "w29.1"
    max_clauses: int = AUDIT_MAX_CLAUSES
    max_weak_clues: int = AUDIT_MAX_WEAK_CLUES


def create_audit_graph(generation: int) -> AuditGraphSession:
    """Factory passed to `AgentTaskRunner`; fails closed with 503 if unavailable."""
    return AuditGraphSession(generation=generation)


def probe_audit_runtime() -> bool:
    """Return True iff the real LangGraph runtime is importable right now."""
    try:
        _load_langgraph()
        return True
    except GraphUnavailableError:
        return False
