"""Wave 28/29/30 agent capability registry (M28-BE-003 / M29-BE-001 / M30-BE-001).

Fail-closed guarantees:
- Default/production/J4 builds keep `is_w28_agent_build() == False`, `is_w29_audit_build() == False`,
  and `is_w30_lineage_build() == False`.
- W28-only builds keep `version="w28.1"` and ONLY register `kind="prepare"` (do NOT expose `audit` or `lineage`).
- W29 candidate builds (`W28_AGENT_BUILD=true` AND `W29_AUDIT_BUILD=true`) evolve backwards-compatibly
  to `version="w29.1"` with `audit=True`, `audit_max_clauses=120`, `audit_max_weak_clues=3`.
- W30 candidate builds (`W28=true`, `W29=true`, `W30=true`) evolve backwards-compatibly to
  `version="w30.1"` with `lineage=True`, `coach=True`, `lineage_max_meetings=8`, `lineage_max_slots=64`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.agent import is_w28_agent_build as _pkg_is_w28_agent_build
from app.agent import is_w29_audit_build as _pkg_is_w29_audit_build
from app.agent import is_w30_lineage_build as _pkg_is_w30_lineage_build
from app.agent import is_w31_validation_build as _pkg_is_w31_validation_build
from app.agent import is_w32_handoff_build as _pkg_is_w32_handoff_build

AUDIT_MAX_CLAUSES = 120
AUDIT_MAX_WEAK_CLUES = 3
PREPARE_MAX_SLOTS = 6
LINEAGE_MAX_MEETINGS = 8
LINEAGE_MAX_SLOTS = 64
VALIDATION_MAX_CASES = 64
HANDOFF_MAX_ITEMS = 64
HANDOFF_PERMIT_TTL_SEC = 10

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

W30_CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w30.1",
    "prepare": True,
    "watch": True,
    "max_topics": PREPARE_MAX_SLOTS,
    "audit": True,
    "audit_max_clauses": AUDIT_MAX_CLAUSES,
    "audit_max_weak_clues": AUDIT_MAX_WEAK_CLUES,
    "lineage": True,
    "coach": True,
    "lineage_max_meetings": LINEAGE_MAX_MEETINGS,
    "lineage_max_slots": LINEAGE_MAX_SLOTS,
}

W31_CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w31.1",
    "prepare": True,
    "watch": True,
    "max_topics": PREPARE_MAX_SLOTS,
    "audit": True,
    "audit_max_clauses": AUDIT_MAX_CLAUSES,
    "audit_max_weak_clues": AUDIT_MAX_WEAK_CLUES,
    "lineage": True,
    "coach": True,
    "lineage_max_meetings": LINEAGE_MAX_MEETINGS,
    "lineage_max_slots": LINEAGE_MAX_SLOTS,
    "checks": True,
    "impact": True,
    "validation_max_cases": VALIDATION_MAX_CASES,
}

W32_CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w32.1",
    "prepare": True,
    "watch": True,
    "max_topics": PREPARE_MAX_SLOTS,
    "audit": True,
    "audit_max_clauses": AUDIT_MAX_CLAUSES,
    "audit_max_weak_clues": AUDIT_MAX_WEAK_CLUES,
    "lineage": True,
    "coach": True,
    "lineage_max_meetings": LINEAGE_MAX_MEETINGS,
    "lineage_max_slots": LINEAGE_MAX_SLOTS,
    "checks": True,
    "impact": True,
    "validation_max_cases": VALIDATION_MAX_CASES,
    "handoff": True,
    "handoff_max_items": HANDOFF_MAX_ITEMS,
    "handoff_permit_ttl_sec": HANDOFF_PERMIT_TTL_SEC,
}

SUPPORTED_KINDS: frozenset[str] = frozenset({"prepare"})
SUPPORTED_KINDS_W29: frozenset[str] = frozenset({"prepare", "audit"})
SUPPORTED_KINDS_W30: frozenset[str] = frozenset({"prepare", "audit", "lineage"})
SUPPORTED_KINDS_W31: frozenset[str] = frozenset({"prepare", "audit", "lineage", "validation"})
SUPPORTED_KINDS_W32: frozenset[str] = frozenset(
    {"prepare", "audit", "lineage", "validation", "handoff"}
)


def is_w28_agent_build() -> bool:
    """Delegate to `app.agent.is_w28_agent_build()` (reads frozen PYZ `_w28_build_flags`)."""
    return _pkg_is_w28_agent_build()


def is_w29_audit_build() -> bool:
    """Delegate to `app.agent.is_w29_audit_build()` (requires W28 + frozen PYZ `_w29_build_flags`)."""
    return _pkg_is_w29_audit_build()


def is_w30_lineage_build() -> bool:
    """Delegate to `app.agent.is_w30_lineage_build()` (requires W28 + W29 + frozen PYZ `_w30_build_flags`)."""
    return _pkg_is_w30_lineage_build()


def is_w31_validation_build() -> bool:
    """Delegate to `app.agent.is_w31_validation_build()` (requires W28+W29+W30 + frozen PYZ `_w31_build_flags`)."""
    return _pkg_is_w31_validation_build()


def is_w32_handoff_build() -> bool:
    """Delegate to `app.agent.is_w32_handoff_build()` (requires W28..W31 + frozen PYZ `_w32_build_flags`)."""
    return _pkg_is_w32_handoff_build()


@dataclass(frozen=True)
class AgentRegistryEntry:
    kind: str
    version: str = "w28.1"


@dataclass(frozen=True)
class AssembledTaskDescriptor:
    """Immutable per-kind runtime descriptor bound once at app startup (M29-BE-501 / M30-BE-001)."""

    kind: str
    version: str
    max_slots: int
    scope_verifier: Callable[..., Any] | None = None
    candidate_verifier: Callable[..., Any] | None = None
    graph_factory: Callable[..., Any] | None = None
    runtime_probe: Callable[[], bool] | None = None
    reread_scope_verifier: Callable[..., Any] | None = None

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
    lineage_enabled: bool = False
    validation_enabled: bool = False
    handoff_enabled: bool = False
    dependency_tracker: Any | None = None
    handoff_receipt_store: Any | None = None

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
        if kind == "handoff" and (
            self.handoff_receipt_store is None
            or getattr(self.handoff_receipt_store, "is_closed", False)
        ):
            return False
        return desc.is_available()

    def is_runtime_available(self) -> bool:
        if not self.prepare_enabled or not self.is_kind_available("prepare"):
            return False
        if self.audit_enabled and not self.is_kind_available("audit"):
            return False
        if self.lineage_enabled and not self.is_kind_available("lineage"):
            return False
        if self.validation_enabled and not self.is_kind_available("validation"):
            return False
        if self.handoff_enabled and not self.is_kind_available("handoff"):
            return False
        return True

    def capabilities_payload(self) -> dict[str, object] | None:
        if not self.is_runtime_available():
            return None
        if self.handoff_enabled:
            return dict(W32_CAPABILITIES_PAYLOAD)
        if self.validation_enabled:
            return dict(W31_CAPABILITIES_PAYLOAD)
        if self.lineage_enabled:
            return dict(W30_CAPABILITIES_PAYLOAD)
        return dict(W29_CAPABILITIES_PAYLOAD if self.audit_enabled else CAPABILITIES_PAYLOAD)

    def build_runner_kwargs(self) -> dict[str, Any]:
        prep = self.get_descriptor("prepare")
        kwargs: dict[str, Any] = {
            "scope_verifier": prep.scope_verifier if prep is not None else None,
            "candidate_verifier": prep.candidate_verifier if prep is not None else None,
            "graph_factory": prep.graph_factory if prep is not None else None,
            "audit_enabled": bool(self.audit_enabled),
            "lineage_enabled": bool(self.lineage_enabled),
            "validation_enabled": bool(self.validation_enabled),
            "handoff_enabled": bool(self.handoff_enabled),
        }
        if self.audit_enabled:
            aud = self.get_descriptor("audit")
            kwargs["audit_scope_verifier"] = aud.scope_verifier if aud is not None else None
            kwargs["audit_candidate_verifier"] = aud.candidate_verifier if aud is not None else None
            kwargs["audit_graph_factory"] = aud.graph_factory if aud is not None else None
        if self.lineage_enabled:
            lin = self.get_descriptor("lineage")
            kwargs["lineage_scope_verifier"] = lin.scope_verifier if lin is not None else None
            kwargs["lineage_reread_scope_verifier"] = (
                lin.reread_scope_verifier if lin is not None else None
            )
            kwargs["lineage_candidate_verifier"] = lin.candidate_verifier if lin is not None else None
            kwargs["lineage_graph_factory"] = lin.graph_factory if lin is not None else None
            kwargs["dependency_tracker"] = self.dependency_tracker
        if self.validation_enabled:
            val = self.get_descriptor("validation")
            kwargs["validation_scope_verifier"] = val.scope_verifier if val is not None else None
            kwargs["validation_reread_scope_verifier"] = (
                val.reread_scope_verifier if val is not None else None
            )
            kwargs["validation_candidate_verifier"] = (
                val.candidate_verifier if val is not None else None
            )
            kwargs["validation_graph_factory"] = val.graph_factory if val is not None else None
            kwargs["dependency_tracker"] = self.dependency_tracker
        if self.handoff_enabled:
            hnd = self.get_descriptor("handoff")
            kwargs["handoff_scope_verifier"] = hnd.scope_verifier if hnd is not None else None
            kwargs["handoff_reread_scope_verifier"] = (
                hnd.reread_scope_verifier if hnd is not None else None
            )
            kwargs["handoff_candidate_verifier"] = (
                hnd.candidate_verifier if hnd is not None else None
            )
            kwargs["handoff_graph_factory"] = hnd.graph_factory if hnd is not None else None
            kwargs["handoff_receipt_store"] = self.handoff_receipt_store
            kwargs["dependency_tracker"] = self.dependency_tracker
        return kwargs


def assemble_agent_registry(
    *,
    prepare_enabled: bool,
    audit_enabled: bool = False,
    lineage_enabled: bool = False,
    validation_enabled: bool = False,
    handoff_enabled: bool = False,
    prepare_scope_verifier: Callable[..., Any] | None = None,
    prepare_candidate_verifier: Callable[..., Any] | None = None,
    prepare_graph_factory: Callable[..., Any] | None = None,
    prepare_runtime_probe: Callable[[], bool] | None = None,
    audit_scope_verifier: Callable[..., Any] | None = None,
    audit_candidate_verifier: Callable[..., Any] | None = None,
    audit_graph_factory: Callable[..., Any] | None = None,
    audit_runtime_probe: Callable[[], bool] | None = None,
    lineage_scope_verifier: Callable[..., Any] | None = None,
    lineage_reread_scope_verifier: Callable[..., Any] | None = None,
    lineage_candidate_verifier: Callable[..., Any] | None = None,
    lineage_graph_factory: Callable[..., Any] | None = None,
    lineage_runtime_probe: Callable[[], bool] | None = None,
    validation_scope_verifier: Callable[..., Any] | None = None,
    validation_reread_scope_verifier: Callable[..., Any] | None = None,
    validation_candidate_verifier: Callable[..., Any] | None = None,
    validation_graph_factory: Callable[..., Any] | None = None,
    validation_runtime_probe: Callable[[], bool] | None = None,
    handoff_scope_verifier: Callable[..., Any] | None = None,
    handoff_reread_scope_verifier: Callable[..., Any] | None = None,
    handoff_candidate_verifier: Callable[..., Any] | None = None,
    handoff_graph_factory: Callable[..., Any] | None = None,
    handoff_runtime_probe: Callable[[], bool] | None = None,
    handoff_receipt_store: Any | None = None,
    dependency_tracker: Any | None = None,
) -> AssembledAgentRegistry:
    """Construct the single immutable runtime descriptor set for enabled task kinds."""
    use_prepare = bool(prepare_enabled)
    use_audit = bool(audit_enabled)
    use_lineage = bool(lineage_enabled)
    use_validation = bool(validation_enabled)
    use_handoff = bool(handoff_enabled)
    if use_audit and not use_prepare:
        raise ValueError("audit cannot be enabled without prepare")
    if use_lineage and not (use_prepare and use_audit):
        raise ValueError("lineage cannot be enabled without prepare and audit")
    if use_validation and not (use_prepare and use_audit and use_lineage):
        raise ValueError("validation cannot be enabled without prepare, audit, and lineage")
    if use_handoff and not (use_prepare and use_audit and use_lineage and use_validation):
        raise ValueError("handoff cannot be enabled without prepare, audit, lineage, and validation")

    version = (
        "w32.1"
        if use_handoff
        else (
            "w31.1"
            if use_validation
            else ("w30.1" if use_lineage else ("w29.1" if use_audit else "w28.1"))
        )
    )
    items: list[tuple[str, AssembledTaskDescriptor]] = []
    if use_prepare:
        items.append(
            (
                "prepare",
                AssembledTaskDescriptor(
                    kind="prepare",
                    version=version,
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
                    version=version,
                    max_slots=AUDIT_MAX_CLAUSES,
                    scope_verifier=audit_scope_verifier,
                    candidate_verifier=audit_candidate_verifier,
                    graph_factory=audit_graph_factory,
                    runtime_probe=audit_runtime_probe,
                ),
            )
        )
    if use_lineage:
        items.append(
            (
                "lineage",
                AssembledTaskDescriptor(
                    kind="lineage",
                    version="w30.1",
                    max_slots=LINEAGE_MAX_SLOTS,
                    scope_verifier=lineage_scope_verifier,
                    candidate_verifier=lineage_candidate_verifier,
                    graph_factory=lineage_graph_factory,
                    runtime_probe=lineage_runtime_probe,
                    reread_scope_verifier=lineage_reread_scope_verifier,
                ),
            )
        )
    if use_validation:
        items.append(
            (
                "validation",
                AssembledTaskDescriptor(
                    kind="validation",
                    version="w31.1",
                    max_slots=VALIDATION_MAX_CASES,
                    scope_verifier=validation_scope_verifier,
                    candidate_verifier=validation_candidate_verifier,
                    graph_factory=validation_graph_factory,
                    runtime_probe=validation_runtime_probe,
                    reread_scope_verifier=validation_reread_scope_verifier,
                ),
            )
        )
    if use_handoff:
        items.append(
            (
                "handoff",
                AssembledTaskDescriptor(
                    kind="handoff",
                    version="w32.1",
                    max_slots=HANDOFF_MAX_ITEMS,
                    scope_verifier=handoff_scope_verifier,
                    candidate_verifier=handoff_candidate_verifier,
                    graph_factory=handoff_graph_factory,
                    runtime_probe=handoff_runtime_probe,
                    reread_scope_verifier=handoff_reread_scope_verifier,
                ),
            )
        )
    return AssembledAgentRegistry(
        prepare_enabled=use_prepare,
        audit_enabled=use_audit,
        _descriptors=tuple(items),
        lineage_enabled=use_lineage,
        validation_enabled=use_validation,
        handoff_enabled=use_handoff,
        dependency_tracker=dependency_tracker if (use_lineage or use_validation or use_handoff) else None,
        handoff_receipt_store=handoff_receipt_store if use_handoff else None,
    )


def get_registered_entry(
    kind: str,
    *,
    audit_enabled: bool | None = None,
    lineage_enabled: bool | None = None,
    validation_enabled: bool | None = None,
    handoff_enabled: bool | None = None,
) -> AgentRegistryEntry | None:
    use_audit = is_w29_audit_build() if audit_enabled is None else bool(audit_enabled)
    use_lineage = (
        (is_w30_lineage_build() if lineage_enabled is None else bool(lineage_enabled))
        if use_audit
        else False
    )
    use_validation = (
        (is_w31_validation_build() if validation_enabled is None else bool(validation_enabled))
        if use_lineage
        else False
    )
    use_handoff = (
        (is_w32_handoff_build() if handoff_enabled is None else bool(handoff_enabled))
        if use_validation
        else False
    )
    version = (
        "w32.1"
        if use_handoff
        else (
            "w31.1"
            if use_validation
            else ("w30.1" if use_lineage else ("w29.1" if use_audit else "w28.1"))
        )
    )
    if kind == "prepare":
        return AgentRegistryEntry(kind="prepare", version=version)
    if kind == "audit" and use_audit:
        return AgentRegistryEntry(kind="audit", version=version)
    if kind == "lineage" and use_lineage:
        return AgentRegistryEntry(kind="lineage", version="w30.1")
    if kind == "validation" and use_validation:
        return AgentRegistryEntry(kind="validation", version="w31.1")
    if kind == "handoff" and use_handoff:
        return AgentRegistryEntry(kind="handoff", version="w32.1")
    return None


def get_capabilities_payload(
    *,
    audit_enabled: bool | None = None,
    lineage_enabled: bool | None = None,
    validation_enabled: bool | None = None,
    handoff_enabled: bool | None = None,
) -> dict[str, object]:
    use_audit = is_w29_audit_build() if audit_enabled is None else bool(audit_enabled)
    use_lineage = (
        (is_w30_lineage_build() if lineage_enabled is None else bool(lineage_enabled))
        if use_audit
        else False
    )
    use_validation = (
        (is_w31_validation_build() if validation_enabled is None else bool(validation_enabled))
        if use_lineage
        else False
    )
    use_handoff = (
        (is_w32_handoff_build() if handoff_enabled is None else bool(handoff_enabled))
        if use_validation
        else False
    )
    if use_handoff:
        return dict(W32_CAPABILITIES_PAYLOAD)
    if use_validation:
        return dict(W31_CAPABILITIES_PAYLOAD)
    if use_lineage:
        return dict(W30_CAPABILITIES_PAYLOAD)
    return dict(W29_CAPABILITIES_PAYLOAD if use_audit else CAPABILITIES_PAYLOAD)
