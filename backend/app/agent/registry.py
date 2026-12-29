"""Wave 28/29 agent capability registry (M28-BE-003 / M29-BE-001).

Fail-closed guarantees:
- Default/production/J4 builds keep `is_w28_agent_build() == False` and `is_w29_audit_build() == False`.
- W28-only builds keep `version="w28.1"` and ONLY register `kind="prepare"` (do NOT expose `audit`).
- W29 candidate builds (`W28_AGENT_BUILD=true` AND `W29_AUDIT_BUILD=true`) evolve backwards-compatibly
  to `version="w29.1"` with `audit=True`, `audit_max_clauses=120`, `audit_max_weak_clues=3`.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.agent import is_w28_agent_build as _pkg_is_w28_agent_build
from app.agent import is_w29_audit_build as _pkg_is_w29_audit_build

AUDIT_MAX_CLAUSES = 120
AUDIT_MAX_WEAK_CLUES = 3

CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w28.1",
    "prepare": True,
    "watch": True,
    "max_topics": 6,
}

W29_CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w29.1",
    "prepare": True,
    "watch": True,
    "max_topics": 6,
    "audit": True,
    "audit_max_clauses": AUDIT_MAX_CLAUSES,
    "audit_max_weak_clues": AUDIT_MAX_WEAK_CLUES,
}

SUPPORTED_KINDS: frozenset[str] = frozenset({"prepare"})
SUPPORTED_KINDS_W29: frozenset[str] = frozenset({"prepare", "audit"})


def is_w28_agent_build() -> bool:
    """Delegate to `app.agent.is_w28_agent_build()` (reads frozen PYZ `_w28_build_flags`)."""
    return _pkg_is_w28_agent_build()


def is_w29_audit_build() -> bool:
    """Delegate to `app.agent.is_w29_audit_build()` (requires W28 + frozen PYZ `_w29_build_flags`)."""
    return _pkg_is_w29_audit_build()


@dataclass(frozen=True)
class AgentRegistryEntry:
    kind: str
    version: str = "w28.1"


def get_registered_entry(kind: str, *, audit_enabled: bool | None = None) -> AgentRegistryEntry | None:
    use_audit = is_w29_audit_build() if audit_enabled is None else bool(audit_enabled)
    if kind == "prepare":
        return AgentRegistryEntry(kind="prepare", version="w29.1" if use_audit else "w28.1")
    if kind == "audit" and use_audit:
        return AgentRegistryEntry(kind="audit", version="w29.1")
    return None


def get_capabilities_payload(*, audit_enabled: bool | None = None) -> dict[str, object]:
    use_audit = is_w29_audit_build() if audit_enabled is None else bool(audit_enabled)
    return dict(W29_CAPABILITIES_PAYLOAD if use_audit else CAPABILITIES_PAYLOAD)
