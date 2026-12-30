"""Zero-code / zero-path / zero-command input guards for Wave 31 `kind="validation"` (M31-BE-001).

Strictly enforces `planning/ccr/CCR-039/VALIDATION_HTTP.md §3`:
- MUST ONLY run on the `kind="validation"` branch (AFTER the unenabled-build 404 gate)
  and inside `ReadOnlyValidationScopeAdapter`. NEVER attach globally to `read_strict_json`.
- Rejects forbidden code/desktop-bridge keys, Windows drive paths, UNC/device paths,
  `file://` URLs, POSIX host path prefixes, Markdown code fences, command-injection
  patterns, and invalid/duplicate `gap_codes`.
- Every rejection raises `AgentError(422, AgentErrorCode.VALIDATION_ERROR)` with a fixed
  safe message, empty `details: {}`, and zero caller-input echo.
"""

from __future__ import annotations

import re
from typing import Any

from app.agent.state import (
    HANDOFF_MAX_GAP_CODES,
    VALIDATION_MAX_GAP_CODES,
    AgentError,
    AgentErrorCode,
)

VALIDATION_GAP_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")

FORBIDDEN_VALIDATION_KEYS: frozenset[str] = frozenset(
    {
        "code",
        "snippet",
        "source_code",
        "sourcecode",
        "file_path",
        "filepath",
        "path",
        "local_path",
        "localpath",
        "grant_id",
        "grantid",
        "material_ref",
        "materialref",
        "command",
        "script",
        "shell",
    }
)

FORBIDDEN_HANDOFF_KEYS: frozenset[str] = FORBIDDEN_VALIDATION_KEYS | frozenset(
    {
        "handoff_text",
        "draft_text",
        "preview_text",
        "text",
        "body",
        "content",
        "markdown",
        "prompt",
        "clipboard",
        "codex_target",
        "mcp_payload",
        "user_name",
        "email",
        "phone",
    }
)

_HANDOFF_CREDENTIAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_])sk-(?:proj-)?[A-Za-z0-9_-]{16,}", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{8,}", re.IGNORECASE),
)

_SENTINEL_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Windows drive paths: C:\ or C:/
    re.compile(r"[a-z]:[\\/]", re.IGNORECASE),
    # UNC / device paths: \\server\share, \\.\, \\?\
    re.compile(r"\\\\(?:[.?]\\)?"),
    # File URL scheme
    re.compile(r"file://", re.IGNORECASE),
    # POSIX host path prefixes
    re.compile(r"/(?:users|home|etc|var|proc)(?:/|$)", re.IGNORECASE),
    # Markdown code fences
    re.compile(r"```"),
    # Common command-injection / code-execution signatures
    re.compile(
        r"\brm\s+-rf\b|\bpowershell(?:\s|\.exe\b)|\bcmd\.exe\b|\bsubprocess\b|\bos\.system\b|\beval\s*\(",
        re.IGNORECASE,
    ),
)

_MAX_GUARD_DEPTH = 32


def _guard_err() -> AgentError:
    return AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _has_lone_surrogate(value: str) -> bool:
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def guard_validation_string(value: object) -> str:
    """Reject non-strings, lone surrogates, and any code/path/command sentinel (case-insensitive)."""
    if not isinstance(value, str) or _has_lone_surrogate(value):
        raise _guard_err()
    for pat in _SENTINEL_PATTERNS:
        if pat.search(value) is not None:
            raise _guard_err()
    return value


def guard_validation_value(value: object, *, _depth: int = 0) -> None:
    """Recursively enforce forbidden-key and decoded-string sentinel rules on parsed JSON."""
    if _depth > _MAX_GUARD_DEPTH:
        raise _guard_err()
    if isinstance(value, str):
        guard_validation_string(value)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            guard_validation_value(item, _depth=_depth + 1)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str) or _has_lone_surrogate(k):
                raise _guard_err()
            if k.lower() in FORBIDDEN_VALIDATION_KEYS:
                raise _guard_err()
            guard_validation_string(k)
            guard_validation_value(v, _depth=_depth + 1)
        return


def validate_gap_codes(raw_gaps: object, *, max_items: int = VALIDATION_MAX_GAP_CODES) -> tuple[str, ...]:
    """Enforce bounded unique `^[a-z][a-z0-9_]{1,63}$` identifiers for `gap_codes`."""
    if not isinstance(raw_gaps, (list, tuple)) or len(raw_gaps) > max_items:
        raise _guard_err()
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_gaps:
        g = guard_validation_string(raw)
        if not VALIDATION_GAP_CODE_RE.fullmatch(g):
            raise _guard_err()
        if g in seen:
            raise _guard_err()
        seen.add(g)
        out.append(g)
    return tuple(out)


def guard_validation_scope(scope: Any) -> None:
    """Enforce zero-code/zero-path sentinels across a `ValidationScopeRef` instance."""
    guard_validation_string(getattr(scope, "kb_id", None))
    old_doc = getattr(scope, "old_doc", None)
    new_doc = getattr(scope, "new_doc", None)
    meeting = getattr(scope, "meeting", None)
    guard_validation_string(getattr(old_doc, "doc_id", None))
    guard_validation_string(getattr(old_doc, "version", None))
    guard_validation_string(getattr(new_doc, "doc_id", None))
    guard_validation_string(getattr(new_doc, "version", None))
    guard_validation_string(getattr(meeting, "meeting_id", None))


def guard_validation_candidates(items: tuple[Any, ...]) -> None:
    """Enforce zero-code/zero-path sentinels and controlled `gap_codes` on `ValidationCandidateSpec` items."""
    for item in items:
        guard_validation_string(getattr(item, "category", None))
        validate_gap_codes(getattr(item, "gap_codes", None), max_items=VALIDATION_MAX_GAP_CODES)
        for ref in getattr(item, "old_refs", ()) or ():
            guard_validation_string(getattr(ref, "doc_id", None))
            guard_validation_string(getattr(ref, "chunk_id", None))
        for ref in getattr(item, "new_refs", ()) or ():
            guard_validation_string(getattr(ref, "doc_id", None))
            guard_validation_string(getattr(ref, "chunk_id", None))
        for mref in getattr(item, "meeting_refs", ()) or ():
            guard_validation_string(getattr(mref, "utterance_id", None))


def guard_handoff_string(value: object) -> str:
    """Reject code/path/command sentinels AND private-key / credential patterns for Wave 32 handoff."""
    text = guard_validation_string(value)
    for pat in _HANDOFF_CREDENTIAL_PATTERNS:
        if pat.search(text) is not None:
            raise _guard_err()
    return text


def guard_handoff_value(value: object, *, _depth: int = 0) -> None:
    """Recursively enforce `FORBIDDEN_HANDOFF_KEYS` and handoff string guards on parsed JSON."""
    if _depth > _MAX_GUARD_DEPTH:
        raise _guard_err()
    if isinstance(value, str):
        guard_handoff_string(value)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            guard_handoff_value(item, _depth=_depth + 1)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str) or _has_lone_surrogate(k):
                raise _guard_err()
            if k.lower() in FORBIDDEN_HANDOFF_KEYS:
                raise _guard_err()
            guard_handoff_string(k)
            guard_handoff_value(v, _depth=_depth + 1)
        return


def guard_handoff_scope(scope: Any) -> None:
    """Enforce zero-text/zero-path/zero-secret sentinels across a `HandoffScopeRef` instance."""
    guard_handoff_string(getattr(scope, "kb_id", None))
    old_doc = getattr(scope, "old_doc", None)
    new_doc = getattr(scope, "new_doc", None)
    meeting = getattr(scope, "meeting", None)
    guard_handoff_string(getattr(old_doc, "doc_id", None))
    guard_handoff_string(getattr(old_doc, "version", None))
    guard_handoff_string(getattr(new_doc, "doc_id", None))
    guard_handoff_string(getattr(new_doc, "version", None))
    guard_handoff_string(getattr(meeting, "meeting_id", None))
    guard_handoff_string(getattr(scope, "draft_version", None))


def guard_handoff_candidates(items: tuple[Any, ...]) -> None:
    """Enforce zero-text/zero-secret sentinels and controlled `gap_codes` on `HandoffCandidateSpec` items."""
    for item in items:
        guard_handoff_string(getattr(item, "section", None))
        gaps = validate_gap_codes(getattr(item, "gap_codes", None), max_items=HANDOFF_MAX_GAP_CODES)
        for g in gaps:
            guard_handoff_string(g)
        for ref in getattr(item, "old_refs", ()) or ():
            guard_handoff_string(getattr(ref, "doc_id", None))
            guard_handoff_string(getattr(ref, "chunk_id", None))
        for ref in getattr(item, "new_refs", ()) or ():
            guard_handoff_string(getattr(ref, "doc_id", None))
            guard_handoff_string(getattr(ref, "chunk_id", None))
        for mref in getattr(item, "meeting_refs", ()) or ():
            guard_handoff_string(getattr(mref, "utterance_id", None))
