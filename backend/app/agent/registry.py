"""Wave 28 agent capability registry (M28-BE-003).

Fail-closed guarantees:
- Only `kind="prepare"` is registered in Wave 28.
- Default/production/J4 builds keep `is_w28_agent_build() == False` with zero env-var bypass.
- Capabilities payload strictly matches `planning/ccr/CCR-035/openapi.json#/components/schemas/Capabilities`.
"""

from __future__ import annotations

from dataclasses import dataclass

CAPABILITIES_PAYLOAD: dict[str, object] = {
    "version": "w28.1",
    "prepare": True,
    "watch": True,
    "max_topics": 6,
}

SUPPORTED_KINDS: frozenset[str] = frozenset({"prepare"})


def is_w28_agent_build() -> bool:
    """Return whether this binary was explicitly built as a Wave 28 candidate.

    Always False by default in ordinary/production/J4 builds. Tests and dedicated
    candidate entrypoints pass `w28_agent_enabled=True` explicitly to `create_app()`.
    Never driven by environment variables.
    """
    return False


@dataclass(frozen=True)
class AgentRegistryEntry:
    kind: str
    version: str = "w28.1"


def get_registered_entry(kind: str) -> AgentRegistryEntry | None:
    if kind in SUPPORTED_KINDS:
        return AgentRegistryEntry(kind=kind)
    return None


def get_capabilities_payload() -> dict[str, object]:
    return dict(CAPABILITIES_PAYLOAD)
