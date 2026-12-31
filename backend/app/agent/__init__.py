"""Meeting Copilot Wave 28/29/30/31/32 agent package (fail-closed isolated build).

Lightweight package init: importing `app.agent` MUST NOT import `langgraph`,
`langchain_core`, `langsmith`, or any optional orchestration dependency.
`is_w28_agent_build()`, `is_w29_audit_build()`, `is_w30_lineage_build()`,
`is_w31_validation_build()`, and `is_w32_handoff_build()` default to `False` and can
only be enabled inside controlled frozen PyInstaller candidate builds via top-level
compiled `_w28_build_flags` / `_w29_build_flags` / `_w30_build_flags` /
`_w31_build_flags` / `_w32_build_flags` modules embedded in the PYZ archive (never via
runtime env vars, CLI flags, settings, or loose external `.py` files in the working
directory).
"""

from __future__ import annotations

import importlib
import sys

W28_AGENT_BUILD_DEFAULT = False
W29_AUDIT_BUILD_DEFAULT = False
W30_LINEAGE_BUILD_DEFAULT = False
W31_VALIDATION_BUILD_DEFAULT = False
W32_HANDOFF_BUILD_DEFAULT = False


def _read_compiled_flag(module_name: str, attr_name: str, default: bool = False) -> bool:
    """Return True only when baked into a frozen controlled candidate PYZ."""
    if not getattr(sys, "frozen", False):
        return default
    try:
        mod = importlib.import_module(module_name)
    except Exception:
        return default
    spec = getattr(mod, "__spec__", None)
    loader = getattr(spec, "loader", None)
    if loader is None or type(loader).__name__ == "SourceFileLoader":
        return default
    return getattr(mod, attr_name, False) is True


def is_w28_agent_build() -> bool:
    """Return True only when baked into a frozen controlled W28 candidate PYZ."""
    return _read_compiled_flag("_w28_build_flags", "W28_AGENT_BUILD", W28_AGENT_BUILD_DEFAULT)


def is_w29_audit_build() -> bool:
    """Return True only when BOTH W28 agent build and W29 audit build are baked in."""
    if not is_w28_agent_build():
        return W29_AUDIT_BUILD_DEFAULT
    return _read_compiled_flag("_w29_build_flags", "W29_AUDIT_BUILD", W29_AUDIT_BUILD_DEFAULT)


def is_w30_lineage_build() -> bool:
    """Return True only when W28, W29 audit, and W30 lineage builds are ALL baked in."""
    if not is_w29_audit_build():
        return W30_LINEAGE_BUILD_DEFAULT
    return _read_compiled_flag("_w30_build_flags", "W30_LINEAGE_BUILD", W30_LINEAGE_BUILD_DEFAULT)


def is_w31_validation_build() -> bool:
    """Return True only when W28, W29 audit, W30 lineage, and W31 validation builds are ALL baked in."""
    if not is_w30_lineage_build():
        return W31_VALIDATION_BUILD_DEFAULT
    return _read_compiled_flag(
        "_w31_build_flags",
        "W31_VALIDATION_BUILD",
        W31_VALIDATION_BUILD_DEFAULT,
    )


def is_w32_handoff_build() -> bool:
    """Return True only when W28, W29 audit, W30 lineage, W31 validation, and W32 handoff builds are ALL baked in."""
    if not is_w31_validation_build():
        return W32_HANDOFF_BUILD_DEFAULT
    return _read_compiled_flag(
        "_w32_build_flags",
        "W32_HANDOFF_BUILD",
        W32_HANDOFF_BUILD_DEFAULT,
    )
