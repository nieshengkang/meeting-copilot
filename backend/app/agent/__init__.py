"""Meeting Copilot Wave 28 agent package (isolated Batch I prototype).

Lightweight package init: importing `app.agent` MUST NOT import `langgraph`,
`langchain_core`, `langsmith`, or any optional orchestration dependency.
`is_w28_agent_build()` defaults to `False` and can only be enabled inside a
frozen PyInstaller candidate build via a top-level compiled `_w28_build_flags`
module embedded in the PYZ archive (never via runtime env vars, CLI flags,
settings, or loose external `.py` files in the working directory).
"""

from __future__ import annotations

import importlib
import sys

W28_AGENT_BUILD_DEFAULT = False


def is_w28_agent_build() -> bool:
    """Return True only when baked into a frozen controlled W28 candidate PYZ."""
    if not getattr(sys, "frozen", False):
        return W28_AGENT_BUILD_DEFAULT
    try:
        mod = importlib.import_module("_w28_build_flags")
    except Exception:
        return W28_AGENT_BUILD_DEFAULT
    spec = getattr(mod, "__spec__", None)
    loader = getattr(spec, "loader", None)
    if loader is None or type(loader).__name__ == "SourceFileLoader":
        return W28_AGENT_BUILD_DEFAULT
    return getattr(mod, "W28_AGENT_BUILD", False) is True
