"""Wave 28/29 agent capability registry (M28-BE-003 / M29-BE-001).

Fail-closed guarantees:
- Default/production/J4 builds keep `is_w28_agent_build() == False` and `is_w29_audit_build() == False`.
- W28-only builds keep `version="w28.1"` and ONLY register `kind="prepare"` (do NOT expose `audit`).
- W29 candidate builds (`W28_AGENT_BUILD=true` AND `W29_AUDIT_BUILD=true`) evolve backwards-compatibly
  to `version="w29.1"` with `audit=True`, `audit_max_clauses=120`, `audit_max_weak_clues=3`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.agent import is_w28_agent_build as _pkg_is_w28_agent_build
from app.agent import is_w29_audit_build as _pkg_is_w29_audit_build

AUDIT_MAX_CLAUSES = 120
AUDIT_MAX_WEAK_CLUES = 3
PREPARE_MAX_SLOTS = 6

CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w28.1",
    "prepare": True,
    "watch": True,
    "max_topics": PREPARE_MAX_SLOTS,
}

W29_CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w29.1",
    "prepare": True,
    "watch": True,
    "max_topics": PREPARE_MAX_SLOTS,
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


@dataclass(frozen=True)
class AssembledTaskDescriptor:
    """Immutable per-kind runtime descriptor bound once at app startup (M29-BE-501)."""

    kind: str
    version: str
    max_slots: int
    scope_verifier: Callable[..., Any] | None = None
    candidate_verifier: Callable[..., Any] | None = None
    graph_factory: Callable[..., Any] | None = None
    runtime_probe: Callable[[], bool] | None = None

    @property
    def dependencies_complete(self) -> bool:
        return (
            callable(self.scope_verifier)
            and callable(self.candidate_verifier)
            and callable(self.graph_factory)
            and callable(self.runtime_probe)
        )

    def is_available(self) -> bool:
        if not self.dependencies_complete:
            return False
        probe = self.runtime_probe
        assert probe is not None
        try:
            return bool(probe())
        except Exception:
            return False

    def to_entry(self) -> AgentRegistryEntry:
        return AgentRegistryEntry(kind=self.kind, version=self.version)


@dataclass(frozen=True)
class AssembledAgentRegistry:
    """Immutable startup assembly shared by capabilities projection and route/runner wiring."""

    prepare_enabled: bool
    audit_enabled: bool
    _descriptors: tuple[tuple[str, AssembledTaskDescriptor], ...]

    def enabled_kinds(self) -> frozenset[str]:
        return frozenset(kind for kind, _ in self._descriptors)

    def is_kind_enabled(self, kind: str) -> bool:
        return any(k == kind for k, _ in self._descriptors)

    def get_descriptor(self, kind: str) -> AssembledTaskDescriptor | None:
        for k, desc in self._descriptors:
            if k == kind:
                return desc
        return None

    def is_kind_available(self, kind: str) -> bool:
        desc = self.get_descriptor(kind)
        if desc is None:
            return False
        return desc.is_available()

    def is_runtime_available(self) -> bool:
        if not self.prepare_enabled or not self.is_kind_available("prepare"):
            return False
        if self.audit_enabled and not self.is_kind_available("audit"):
            return False
        return True

    def capabilities_payload(self) -> dict[str, object] | None:
        if not self.is_runtime_available():
            return None
        return dict(W29_CAPABILITIES_PAYLOAD if self.audit_enabled else CAPABILITIES_PAYLOAD)

    def build_runner_kwargs(self) -> dict[str, Any]:
        prep = self.get_descriptor("prepare")
        kwargs: dict[str, Any] = {
            "scope_verifier": prep.scope_verifier if prep is not None else None,
            "candidate_verifier": prep.candidate_verifier if prep is not None else None,
            "graph_factory": prep.graph_factory if prep is not None else None,
            "audit_enabled": bool(self.audit_enabled),
        }
        if self.audit_enabled:
            aud = self.get_descriptor("audit")
            kwargs["audit_scope_verifier"] = aud.scope_verifier if aud is not None else None
            kwargs["audit_candidate_verifier"] = aud.candidate_verifier if aud is not None else None
            kwargs["audit_graph_factory"] = aud.graph_factory if aud is not None else None
        return kwargs


def assemble_agent_registry(
    *,
    prepare_enabled: bool,
    audit_enabled: bool = False,
    prepare_scope_verifier: Callable[..., Any] | None = None,
    prepare_candidate_verifier: Callable[..., Any] | None = None,
    prepare_graph_factory: Callable[..., Any] | None = None,
    prepare_runtime_probe: Callable[[], bool] | None = None,
    audit_scope_verifier: Callable[..., Any] | None = None,
    audit_candidate_verifier: Callable[..., Any] | None = None,
    audit_graph_factory: Callable[..., Any] | None = None,
    audit_runtime_probe: Callable[[], bool] | None = None,
) -> AssembledAgentRegistry:
    """Construct the single immutable runtime descriptor set for enabled task kinds."""
    use_prepare = bool(prepare_enabled)
    use_audit = bool(audit_enabled)
    if use_audit and not use_prepare:
        raise ValueError("audit cannot be enabled without prepare")

    items: list[tuple[str, AssembledTaskDescriptor]] = []
    if use_prepare:
        items.append(
            (
                "prepare",
                AssembledTaskDescriptor(
                    kind="prepare",
                    version="w29.1" if use_audit else "w28.1",
                    max_slots=PREPARE_MAX_SLOTS,
                    scope_verifier=prepare_scope_verifier,
                    candidate_verifier=prepare_candidate_verifier,
                    graph_factory=prepare_graph_factory,
                    runtime_probe=prepare_runtime_probe,
                ),
            )
        )
    if use_audit:
        items.append(
            (
                "audit",
                AssembledTaskDescriptor(
                    kind="audit",
                    version="w29.1",
                    max_slots=AUDIT_MAX_CLAUSES,
                    scope_verifier=audit_scope_verifier,
                    candidate_verifier=audit_candidate_verifier,
                    graph_factory=audit_graph_factory,
                    runtime_probe=audit_runtime_probe,
                ),
            )
        )
    return AssembledAgentRegistry(
        prepare_enabled=use_prepare,
        audit_enabled=use_audit,
        _descriptors=tuple(items),
    )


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
