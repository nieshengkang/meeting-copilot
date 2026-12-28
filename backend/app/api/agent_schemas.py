"""Strict JSON body & header validators for Wave 28 Agent routes (M28-BE-003).

Strictly enforces `planning/ccr/CCR-035/openapi.json` and `HTTP.md §1`:
- Streaming byte cap of 65_536 bytes (413 AGENT_TOO_LARGE immediately).
- Rejects `Content-Encoding` (compressed bodies).
- Requires `Content-Type: application/json` (optional `; charset=utf-8`).
- Rejects duplicate JSON keys, lone surrogates, NaN/Infinity, coercion, and extra fields.
- Zero FastAPI default 422 echo (never leaks input values or `loc`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from starlette.requests import Request

from app.agent.scope import has_lone_surrogate, validate_scope_ref
from app.agent.state import (
    MAX_GENERATION,
    AgentError,
    AgentErrorCode,
    CandidateRef,
    CandidateSpec,
    PrepareScopeRef,
)

MAX_BODY_BYTES = 65_536

_HEX32_RE = re.compile(r"^[a-f0-9]{32}$")
_HEX64_RE = re.compile(r"^[a-f0-9]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_GEN_HDR_RE = re.compile(r"^[1-9][0-9]{0,9}$")
_JSON_CT_RE = re.compile(
    r"^application/json(?:[ \t]*;[ \t]*charset=utf-8)?$",
    re.IGNORECASE | re.ASCII,
)
_CATEGORIES = frozenset({"disagreement", "pending", "revisit", "recap"})


def _val_err() -> AgentError:
    return AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _require_exact_keys(obj: object, expected: frozenset[str]) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise _val_err()
    if frozenset(obj.keys()) != expected:
        raise _val_err()
    return obj


def _require_str(val: object, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(val, str) or has_lone_surrogate(val):
        raise _val_err()
    if pattern is not None and not pattern.fullmatch(val):
        raise _val_err()
    return val


def _require_int(val: object, *, minimum: int, maximum: int) -> int:
    if not isinstance(val, int) or isinstance(val, bool):
        raise _val_err()
    if val < minimum or val > maximum:
        raise _val_err()
    return val


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out or has_lone_surrogate(k):
            raise _val_err()
        out[k] = v
    return out


def _reject_constant(_token: str) -> Any:
    raise _val_err()


def _check_no_surrogates(value: object) -> None:
    if isinstance(value, str):
        if has_lone_surrogate(value):
            raise _val_err()
    elif isinstance(value, list):
        for item in value:
            _check_no_surrogates(item)
    elif isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str) or has_lone_surrogate(k):
                raise _val_err()
            _check_no_surrogates(v)


def parse_session_header(request: Request) -> str:
    values = request.headers.getlist("x-mc-agent-session")
    if len(values) != 1:
        raise _val_err()
    return _require_str(values[0], _HEX32_RE)


def parse_generation_header(request: Request) -> int:
    values = request.headers.getlist("x-mc-agent-generation")
    if len(values) != 1:
        raise _val_err()
    raw = values[0]
    if not _GEN_HDR_RE.fullmatch(raw):
        raise _val_err()
    gen = int(raw)
    if not (1 <= gen <= MAX_GENERATION):
        raise _val_err()
    return gen


async def ensure_empty_body(request: Request) -> None:
    """Reject any non-empty body on GET/DELETE endpoints."""
    if request.headers.get("content-encoding"):
        raise _val_err()
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > 0:
                raise _val_err()
        except ValueError as exc:
            raise _val_err() from exc
    async for chunk in request.stream():
        if chunk:
            raise _val_err()


async def read_strict_json(request: Request) -> Any:
    """Read strictly bounded UTF-8 JSON with no compression, dup keys, or NaN."""
    if request.headers.getlist("content-encoding"):
        raise _val_err()
    ct_values = request.headers.getlist("content-type")
    if len(ct_values) != 1 or not _JSON_CT_RE.fullmatch(ct_values[0].strip()):
        raise _val_err()

    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > MAX_BODY_BYTES:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
        buf.extend(chunk)

    if not buf:
        raise _val_err()

    try:
        text = bytes(buf).decode("utf-8", errors="strict")
        # Reject UTF-8 BOM
        if text.startswith("\ufeff"):
            raise _val_err()
        data = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except AgentError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise _val_err() from exc

    _check_no_surrogates(data)
    return data


@dataclass(frozen=True)
class CreatePayload:
    request_id: str
    kind: Literal["prepare"]
    generation: int
    scope: PrepareScopeRef
    snapshot: str


@dataclass(frozen=True)
class CandidatesPayload:
    generation: int
    snapshot: str
    items: tuple[CandidateSpec, ...]


@dataclass(frozen=True)
class ResumePayload:
    generation: int
    snapshot: str
    pause_id: str
    selected_slots: tuple[int, ...]


@dataclass(frozen=True)
class CancelPayload:
    generation: int


def parse_create_payload(data: Any) -> CreatePayload:
    obj = _require_exact_keys(
        data,
        frozenset({"request_id", "kind", "generation", "scope", "snapshot"}),
    )
    request_id = _require_str(obj["request_id"], _HEX32_RE)
    kind = _require_str(obj["kind"])
    if kind != "prepare":
        raise _val_err()
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    scope_obj = _require_exact_keys(obj["scope"], frozenset({"meeting_id", "offset"}))
    meeting_id = _require_str(scope_obj["meeting_id"], _ID_RE)
    offset = _require_int(scope_obj["offset"], minimum=0, maximum=2_147_483_600)
    scope = PrepareScopeRef(meeting_id=meeting_id, offset=offset)
    validate_scope_ref(scope)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    return CreatePayload(
        request_id=request_id,
        kind="prepare",
        generation=generation,
        scope=scope,
        snapshot=snapshot,
    )


def parse_candidates_payload(data: Any) -> CandidatesPayload:
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "items"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    raw_items = obj["items"]
    if not isinstance(raw_items, list) or len(raw_items) > 6:
        raise _val_err()

    items: list[CandidateSpec] = []
    seen_slots: set[int] = set()
    for expected_slot, raw_item in enumerate(raw_items, start=1):
        item_obj = _require_exact_keys(raw_item, frozenset({"slot", "category", "refs"}))
        slot = _require_int(item_obj["slot"], minimum=1, maximum=6)
        if slot != expected_slot or slot in seen_slots:
            raise _val_err()
        seen_slots.add(slot)
        category = _require_str(item_obj["category"])
        if category not in _CATEGORIES:
            raise _val_err()
        raw_refs = item_obj["refs"]
        if not isinstance(raw_refs, list) or not (1 <= len(raw_refs) <= 32):
            raise _val_err()
        refs: list[CandidateRef] = []
        seen_refs: set[tuple[int, str]] = set()
        for raw_ref in raw_refs:
            ref_obj = _require_exact_keys(raw_ref, frozenset({"row", "utterance_id"}))
            row = _require_int(ref_obj["row"], minimum=0, maximum=5999)
            utt_id = _require_str(ref_obj["utterance_id"], _ID_RE)
            key = (row, utt_id)
            if key in seen_refs:
                raise _val_err()
            seen_refs.add(key)
            refs.append(CandidateRef(row=row, utterance_id=utt_id))
        items.append(
            CandidateSpec(
                slot=slot,
                category=category,  # type: ignore[arg-type]
                refs=tuple(refs),
            )
        )
    return CandidatesPayload(
        generation=generation,
        snapshot=snapshot,
        items=tuple(items),
    )


def parse_resume_payload(data: Any) -> ResumePayload:
    obj = _require_exact_keys(
        data,
        frozenset({"generation", "snapshot", "pause_id", "selected_slots"}),
    )
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    pause_id = _require_str(obj["pause_id"], _HEX32_RE)
    raw_slots = obj["selected_slots"]
    if not isinstance(raw_slots, list) or len(raw_slots) > 6:
        raise _val_err()
    slots: list[int] = []
    seen: set[int] = set()
    for s in raw_slots:
        slot = _require_int(s, minimum=1, maximum=6)
        if slot in seen:
            raise _val_err()
        seen.add(slot)
        slots.append(slot)
    if slots != sorted(slots):
        raise _val_err()
    return ResumePayload(
        generation=generation,
        snapshot=snapshot,
        pause_id=pause_id,
        selected_slots=tuple(slots),
    )


def parse_cancel_payload(data: Any) -> CancelPayload:
    obj = _require_exact_keys(data, frozenset({"generation"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    return CancelPayload(generation=generation)
