"""Meeting Copilot Wave 28 agent package (isolated Batch I prototype).

Lightweight package init: importing `app.agent` MUST NOT import `langgraph`,
`langchain_core`, `langsmith`, or any optional orchestration dependency.
`is_w28_agent_build()` defaults to `False` and can only be enabled by a
controlled build-time `_build_flags.py` module generated inside an isolated
PyInstaller candidate work directory — never via runtime env vars, CLI flags,
settings, or external files.
"""

from __future__ import annotations

W28_AGENT_BUILD_DEFAULT = False


def is_w28_agent_build() -> bool:
    """Return True only when baked into a controlled W28 candidate build."""
    try:
        from app.agent import _build_flags  # type: ignore[attr-defined]
    except Exception:
        return W28_AGENT_BUILD_DEFAULT
    return getattr(_build_flags, "W28_AGENT_BUILD", False) is True
