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

from app.agent.scope import (
    has_lone_surrogate,
    validate_audit_scope_ref,
    validate_handoff_scope_ref,
    validate_lineage_scope_ref,
    validate_scope_ref,
    validate_validation_scope_ref,
)
from app.agent.state import (
    AUDIT_DIMENSIONS,
    AUDIT_MAX_CLAUSES,
    AUDIT_MAX_WEAK_CLUES,
    AUDIT_RESUME_ACTIONS,
    AUDIT_VERDICTS,
    HANDOFF_ACTIONS,
    HANDOFF_ALLOWED_DRAFT_VERSIONS,
    HANDOFF_MAX_GAP_CODES,
    HANDOFF_MAX_ITEMS,
    HANDOFF_MAX_REFS_PER_KIND,
    HANDOFF_SECTIONS,
    LINEAGE_MAX_PRIOR,
    LINEAGE_MAX_REFS_PER_SLOT,
    LINEAGE_MAX_SLOTS,
    LINEAGE_RESUME_ACTIONS,
    LINEAGE_STATUSES,
    MAX_GENERATION,
    VALIDATION_CATEGORIES,
    VALIDATION_MAX_CASES,
    VALIDATION_MAX_GAP_CODES,
    VALIDATION_MAX_REFS_PER_KIND,
    VALIDATION_RESUME_ACTIONS,
    AgentError,
    AgentErrorCode,
    AuditCandidateSpec,
    AuditDocCitationRef,
    AuditDocRef,
    AuditScopeRef,
    CandidateRef,
    CandidateSpec,
    HandoffCandidateSpec,
    HandoffScopeRef,
    LineageCandidateSpec,
    LineageCitationRef,
    LineageScopeRef,
    PrepareScopeRef,
    ValidationCandidateSpec,
    ValidationScopeRef,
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


@dataclass(frozen=True)
class AuditCreatePayload:
    request_id: str
    kind: Literal["audit"]
    generation: int
    scope: AuditScopeRef
    snapshot: str


@dataclass(frozen=True)
class AuditCandidatesPayload:
    generation: int
    snapshot: str
    items: tuple[AuditCandidateSpec, ...]


@dataclass(frozen=True)
class AuditResumePayload:
    generation: int
    snapshot: str
    pause_id: str
    action: Literal["reselect", "keep_pending", "cancel"]


@dataclass(frozen=True)
class LineageCreatePayload:
    request_id: str
    kind: Literal["lineage"]
    generation: int
    scope: LineageScopeRef
    snapshot: str


@dataclass(frozen=True)
class LineageCandidatesPayload:
    generation: int
    snapshot: str
    items: tuple[LineageCandidateSpec, ...]


@dataclass(frozen=True)
class LineageResumePayload:
    generation: int
    snapshot: str
    pause_id: str
    action: Literal["reselect", "keep_pending", "cancel"]


@dataclass(frozen=True)
class ValidationCreatePayload:
    request_id: str
    kind: Literal["validation"]
    generation: int
    scope: ValidationScopeRef
    snapshot: str


@dataclass(frozen=True)
class ValidationCandidatesPayload:
    generation: int
    snapshot: str
    items: tuple[ValidationCandidateSpec, ...]


@dataclass(frozen=True)
class ValidationResumePayload:
    generation: int
    snapshot: str
    pause_id: str
    action: Literal["reselect", "keep_pending", "cancel"]


@dataclass(frozen=True)
class HandoffCreatePayload:
    request_id: str
    kind: Literal["handoff"]
    generation: int
    scope: HandoffScopeRef
    snapshot: str


@dataclass(frozen=True)
class HandoffCandidatesPayload:
    generation: int
    snapshot: str
    preview_digest: str
    items: tuple[HandoffCandidateSpec, ...]


@dataclass(frozen=True)
class HandoffResumePayload:
    generation: int
    snapshot: str
    pause_id: str
    action: Literal["issue_copy_permit", "reselect", "cancel"]
    preview_digest: str


def parse_create_payload(
    data: Any,
    *,
    allow_audit: bool = False,
    allow_lineage: bool = False,
    allow_validation: bool = False,
    allow_handoff: bool = False,
) -> (
    CreatePayload
    | AuditCreatePayload
    | LineageCreatePayload
    | ValidationCreatePayload
    | HandoffCreatePayload
):
    obj = _require_exact_keys(
        data,
        frozenset({"request_id", "kind", "generation", "scope", "snapshot"}),
    )
    request_id = _require_str(obj["request_id"], _HEX32_RE)
    kind = _require_str(obj["kind"])
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)

    if kind == "prepare":
        scope_obj = _require_exact_keys(obj["scope"], frozenset({"meeting_id", "offset"}))
        meeting_id = _require_str(scope_obj["meeting_id"], _ID_RE)
        offset = _require_int(scope_obj["offset"], minimum=0, maximum=2_147_483_600)
        scope = PrepareScopeRef(meeting_id=meeting_id, offset=offset)
        validate_scope_ref(scope)
        return CreatePayload(
            request_id=request_id,
            kind="prepare",
            generation=generation,
            scope=scope,
            snapshot=snapshot,
        )

    if kind == "audit":
        if not allow_audit:
            raise _val_err()
        scope_obj = _require_exact_keys(obj["scope"], frozenset({"kb_id", "old_doc", "meeting", "new_doc"}))
        kb_id = _require_str(scope_obj["kb_id"], _ID_RE)
        old_obj = _require_exact_keys(scope_obj["old_doc"], frozenset({"doc_id", "version"}))
        new_obj = _require_exact_keys(scope_obj["new_doc"], frozenset({"doc_id", "version"}))
        mtg_obj = _require_exact_keys(scope_obj["meeting"], frozenset({"meeting_id", "offset"}))
        old_doc = AuditDocRef(
            doc_id=_require_str(old_obj["doc_id"], _ID_RE),
            version=_require_str(old_obj["version"]),
        )
        new_doc = AuditDocRef(
            doc_id=_require_str(new_obj["doc_id"], _ID_RE),
            version=_require_str(new_obj["version"]),
        )
        mtg = PrepareScopeRef(
            meeting_id=_require_str(mtg_obj["meeting_id"], _ID_RE),
            offset=_require_int(mtg_obj["offset"], minimum=0, maximum=2_147_483_600),
        )
        audit_scope = AuditScopeRef(kb_id=kb_id, old_doc=old_doc, meeting=mtg, new_doc=new_doc)
        validate_audit_scope_ref(audit_scope)
        return AuditCreatePayload(
            request_id=request_id,
            kind="audit",
            generation=generation,
            scope=audit_scope,
            snapshot=snapshot,
        )

    if kind == "lineage":
        if not allow_lineage:
            raise _val_err()
        scope_obj = _require_exact_keys(obj["scope"], frozenset({"current", "prior", "topic"}))
        cur_obj = _require_exact_keys(scope_obj["current"], frozenset({"meeting_id", "offset"}))
        current = PrepareScopeRef(
            meeting_id=_require_str(cur_obj["meeting_id"], _ID_RE),
            offset=_require_int(cur_obj["offset"], minimum=0, maximum=2_147_483_600),
        )
        raw_prior = scope_obj["prior"]
        if not isinstance(raw_prior, list) or len(raw_prior) > LINEAGE_MAX_PRIOR:
            raise _val_err()
        prior_list: list[PrepareScopeRef] = []
        for entry in raw_prior:
            p_obj = _require_exact_keys(entry, frozenset({"meeting_id", "offset"}))
            prior_list.append(
                PrepareScopeRef(
                    meeting_id=_require_str(p_obj["meeting_id"], _ID_RE),
                    offset=_require_int(p_obj["offset"], minimum=0, maximum=2_147_483_600),
                )
            )
        topic = _require_str(scope_obj["topic"])
        lineage_scope = LineageScopeRef(current=current, prior=tuple(prior_list), topic=topic)
        validate_lineage_scope_ref(lineage_scope)
        return LineageCreatePayload(
            request_id=request_id,
            kind="lineage",
            generation=generation,
            scope=lineage_scope,
            snapshot=snapshot,
        )

    if kind == "validation":
        if not allow_validation:
            raise _val_err()
        from app.agent.guards import guard_validation_value

        guard_validation_value(obj)
        scope_obj = _require_exact_keys(
            obj["scope"], frozenset({"kb_id", "old_doc", "meeting", "new_doc"})
        )
        kb_id = _require_str(scope_obj["kb_id"], _ID_RE)
        old_obj = _require_exact_keys(scope_obj["old_doc"], frozenset({"doc_id", "version"}))
        new_obj = _require_exact_keys(scope_obj["new_doc"], frozenset({"doc_id", "version"}))
        mtg_obj = _require_exact_keys(scope_obj["meeting"], frozenset({"meeting_id", "offset"}))
        old_doc = AuditDocRef(
            doc_id=_require_str(old_obj["doc_id"], _ID_RE),
            version=_require_str(old_obj["version"]),
        )
        new_doc = AuditDocRef(
            doc_id=_require_str(new_obj["doc_id"], _ID_RE),
            version=_require_str(new_obj["version"]),
        )
        mtg = PrepareScopeRef(
            meeting_id=_require_str(mtg_obj["meeting_id"], _ID_RE),
            offset=_require_int(mtg_obj["offset"], minimum=0, maximum=2_147_483_600),
        )
        val_scope = ValidationScopeRef(
            kb_id=kb_id, old_doc=old_doc, meeting=mtg, new_doc=new_doc
        )
        validate_validation_scope_ref(val_scope)
        return ValidationCreatePayload(
            request_id=request_id,
            kind="validation",
            generation=generation,
            scope=val_scope,
            snapshot=snapshot,
        )

    if kind == "handoff":
        if not allow_handoff:
            raise _val_err()
        from app.agent.guards import guard_handoff_value

        guard_handoff_value(obj)
        scope_obj = _require_exact_keys(
            obj["scope"],
            frozenset({"kb_id", "old_doc", "meeting", "new_doc", "draft_version"}),
        )
        kb_id = _require_str(scope_obj["kb_id"], _ID_RE)
        old_obj = _require_exact_keys(scope_obj["old_doc"], frozenset({"doc_id", "version"}))
        new_obj = _require_exact_keys(scope_obj["new_doc"], frozenset({"doc_id", "version"}))
        mtg_obj = _require_exact_keys(scope_obj["meeting"], frozenset({"meeting_id", "offset"}))
        draft_version = _require_str(scope_obj["draft_version"])
        if draft_version not in HANDOFF_ALLOWED_DRAFT_VERSIONS:
            raise _val_err()
        old_doc = AuditDocRef(
            doc_id=_require_str(old_obj["doc_id"], _ID_RE),
            version=_require_str(old_obj["version"]),
        )
        new_doc = AuditDocRef(
            doc_id=_require_str(new_obj["doc_id"], _ID_RE),
            version=_require_str(new_obj["version"]),
        )
        mtg = PrepareScopeRef(
            meeting_id=_require_str(mtg_obj["meeting_id"], _ID_RE),
            offset=_require_int(mtg_obj["offset"], minimum=0, maximum=2_147_483_600),
        )
        handoff_scope = HandoffScopeRef(
            kb_id=kb_id,
            old_doc=old_doc,
            meeting=mtg,
            new_doc=new_doc,
            draft_version=draft_version,  # type: ignore[arg-type]
        )
        validate_handoff_scope_ref(handoff_scope)
        return HandoffCreatePayload(
            request_id=request_id,
            kind="handoff",
            generation=generation,
            scope=handoff_scope,
            snapshot=snapshot,
        )

    raise _val_err()


def parse_lineage_candidates_payload(data: Any) -> LineageCandidatesPayload:
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "items"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    raw_items = obj["items"]
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > LINEAGE_MAX_SLOTS:
        raise _val_err()

    expected_item_keys = frozenset(
        {"slot", "status", "refs", "has_unverified_premise", "same_name_distinct_object"}
    )
    items: list[LineageCandidateSpec] = []
    for expected_slot, raw_item in enumerate(raw_items, start=1):
        item_obj = _require_exact_keys(raw_item, expected_item_keys)
        slot = _require_int(item_obj["slot"], minimum=1, maximum=LINEAGE_MAX_SLOTS)
        if slot != expected_slot:
            raise _val_err()
        status = _require_str(item_obj["status"])
        if status not in LINEAGE_STATUSES:
            raise _val_err()
        has_unverified = item_obj["has_unverified_premise"]
        same_name = item_obj["same_name_distinct_object"]
        if not isinstance(has_unverified, bool) or not isinstance(same_name, bool):
            raise _val_err()

        raw_refs = item_obj["refs"]
        if not isinstance(raw_refs, list) or not (1 <= len(raw_refs) <= LINEAGE_MAX_REFS_PER_SLOT):
            raise _val_err()
        refs: list[LineageCitationRef] = []
        seen_refs: set[tuple[str, int, str]] = set()
        for raw_ref in raw_refs:
            ro = _require_exact_keys(raw_ref, frozenset({"meeting_id", "row", "utterance_id"}))
            mid = _require_str(ro["meeting_id"], _ID_RE)
            row = _require_int(ro["row"], minimum=0, maximum=5999)
            uid = _require_str(ro["utterance_id"], _ID_RE)
            key = (mid, row, uid)
            if key in seen_refs:
                raise _val_err()
            seen_refs.add(key)
            refs.append(LineageCitationRef(meeting_id=mid, row=row, utterance_id=uid))

        items.append(
            LineageCandidateSpec(
                slot=slot,
                status=status,  # type: ignore[arg-type]
                refs=tuple(refs),
                has_unverified_premise=has_unverified,
                same_name_distinct_object=same_name,
            )
        )
    return LineageCandidatesPayload(generation=generation, snapshot=snapshot, items=tuple(items))


def parse_lineage_resume_payload(data: Any) -> LineageResumePayload:
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "pause_id", "action"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    pause_id = _require_str(obj["pause_id"], _HEX32_RE)
    action = _require_str(obj["action"])
    if action not in LINEAGE_RESUME_ACTIONS:
        raise _val_err()
    return LineageResumePayload(
        generation=generation,
        snapshot=snapshot,
        pause_id=pause_id,
        action=action,  # type: ignore[arg-type]
    )


def _parse_doc_citation_refs(
    raw_list: Any,
    *,
    max_items: int = 32,
) -> tuple[AuditDocCitationRef, ...]:
    if not isinstance(raw_list, list) or len(raw_list) > max_items:
        raise _val_err()
    out: list[AuditDocCitationRef] = []
    seen: set[tuple[str, str]] = set()
    for r in raw_list:
        ro = _require_exact_keys(r, frozenset({"doc_id", "chunk_id"}))
        did = _require_str(ro["doc_id"], _ID_RE)
        cid = _require_str(ro["chunk_id"], _ID_RE)
        key = (did, cid)
        if key in seen:
            raise _val_err()
        seen.add(key)
        out.append(AuditDocCitationRef(doc_id=did, chunk_id=cid))
    return tuple(out)


def _parse_meeting_citation_refs(
    raw_list: Any,
    *,
    max_items: int = 32,
) -> tuple[CandidateRef, ...]:
    if not isinstance(raw_list, list) or len(raw_list) > max_items:
        raise _val_err()
    mrefs: list[CandidateRef] = []
    seen_mrefs: set[tuple[int, str]] = set()
    for mr in raw_list:
        mro = _require_exact_keys(mr, frozenset({"row", "utterance_id"}))
        row = _require_int(mro["row"], minimum=0, maximum=5999)
        utt_id = _require_str(mro["utterance_id"], _ID_RE)
        key = (row, utt_id)
        if key in seen_mrefs:
            raise _val_err()
        seen_mrefs.add(key)
        mrefs.append(CandidateRef(row=row, utterance_id=utt_id))
    return tuple(mrefs)


def parse_validation_candidates_payload(data: Any) -> ValidationCandidatesPayload:
    from app.agent.guards import guard_validation_value, validate_gap_codes

    guard_validation_value(data)
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "items"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    raw_items = obj["items"]
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > VALIDATION_MAX_CASES:
        raise _val_err()

    expected_item_keys = frozenset(
        {
            "slot",
            "category",
            "determinable",
            "four_tuple_complete",
            "old_refs",
            "meeting_refs",
            "new_refs",
            "gap_codes",
        }
    )
    items: list[ValidationCandidateSpec] = []
    for expected_slot, raw_item in enumerate(raw_items, start=1):
        item_obj = _require_exact_keys(raw_item, expected_item_keys)
        slot = _require_int(item_obj["slot"], minimum=1, maximum=VALIDATION_MAX_CASES)
        if slot != expected_slot:
            raise _val_err()
        category = _require_str(item_obj["category"])
        if category not in VALIDATION_CATEGORIES:
            raise _val_err()
        determinable = item_obj["determinable"]
        four_tuple_complete = item_obj["four_tuple_complete"]
        if not isinstance(determinable, bool) or not isinstance(four_tuple_complete, bool):
            raise _val_err()

        old_refs = _parse_doc_citation_refs(
            item_obj["old_refs"], max_items=VALIDATION_MAX_REFS_PER_KIND
        )
        meeting_refs = _parse_meeting_citation_refs(
            item_obj["meeting_refs"], max_items=VALIDATION_MAX_REFS_PER_KIND
        )
        new_refs = _parse_doc_citation_refs(
            item_obj["new_refs"], max_items=VALIDATION_MAX_REFS_PER_KIND
        )
        if not (old_refs or meeting_refs or new_refs):
            raise _val_err()

        gap_codes = validate_gap_codes(item_obj["gap_codes"], max_items=VALIDATION_MAX_GAP_CODES)
        if determinable and (not four_tuple_complete or category == "pending" or bool(gap_codes)):
            raise _val_err()

        items.append(
            ValidationCandidateSpec(
                slot=slot,
                category=category,  # type: ignore[arg-type]
                determinable=determinable,
                four_tuple_complete=four_tuple_complete,
                old_refs=old_refs,
                meeting_refs=meeting_refs,
                new_refs=new_refs,
                gap_codes=gap_codes,
            )
        )

    return ValidationCandidatesPayload(
        generation=generation,
        snapshot=snapshot,
        items=tuple(items),
    )


def parse_validation_resume_payload(data: Any) -> ValidationResumePayload:
    from app.agent.guards import guard_validation_value

    guard_validation_value(data)
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "pause_id", "action"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    pause_id = _require_str(obj["pause_id"], _HEX32_RE)
    action = _require_str(obj["action"])
    if action not in VALIDATION_RESUME_ACTIONS:
        raise _val_err()
    return ValidationResumePayload(
        generation=generation,
        snapshot=snapshot,
        pause_id=pause_id,
        action=action,  # type: ignore[arg-type]
    )


def parse_handoff_candidates_payload(data: Any) -> HandoffCandidatesPayload:
    from app.agent.guards import guard_handoff_value, validate_gap_codes

    guard_handoff_value(data)
    obj = _require_exact_keys(
        data, frozenset({"generation", "snapshot", "preview_digest", "items"})
    )
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    preview_digest = _require_str(obj["preview_digest"], _HEX64_RE)
    raw_items = obj["items"]
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > HANDOFF_MAX_ITEMS:
        raise _val_err()

    expected_item_keys = frozenset(
        {
            "slot",
            "section",
            "verified",
            "user_edited",
            "old_refs",
            "meeting_refs",
            "new_refs",
            "gap_codes",
        }
    )
    items: list[HandoffCandidateSpec] = []
    for expected_slot, raw_item in enumerate(raw_items, start=1):
        item_obj = _require_exact_keys(raw_item, expected_item_keys)
        slot = _require_int(item_obj["slot"], minimum=1, maximum=HANDOFF_MAX_ITEMS)
        if slot != expected_slot:
            raise _val_err()
        section = _require_str(item_obj["section"])
        if section not in HANDOFF_SECTIONS:
            raise _val_err()
        verified = item_obj["verified"]
        user_edited = item_obj["user_edited"]
        if not isinstance(verified, bool) or not isinstance(user_edited, bool):
            raise _val_err()

        old_refs = _parse_doc_citation_refs(
            item_obj["old_refs"], max_items=HANDOFF_MAX_REFS_PER_KIND
        )
        meeting_refs = _parse_meeting_citation_refs(
            item_obj["meeting_refs"], max_items=HANDOFF_MAX_REFS_PER_KIND
        )
        new_refs = _parse_doc_citation_refs(
            item_obj["new_refs"], max_items=HANDOFF_MAX_REFS_PER_KIND
        )
        gap_codes = validate_gap_codes(item_obj["gap_codes"], max_items=HANDOFF_MAX_GAP_CODES)

        has_any_ref = bool(old_refs or meeting_refs or new_refs)
        if verified and (section == "pending" or bool(gap_codes) or not has_any_ref):
            raise _val_err()
        if not has_any_ref and not (section == "pending" and (not verified) and bool(gap_codes)):
            raise _val_err()

        items.append(
            HandoffCandidateSpec(
                slot=slot,
                section=section,  # type: ignore[arg-type]
                verified=verified,
                user_edited=user_edited,
                old_refs=old_refs,
                meeting_refs=meeting_refs,
                new_refs=new_refs,
                gap_codes=gap_codes,
            )
        )

    return HandoffCandidatesPayload(
        generation=generation,
        snapshot=snapshot,
        preview_digest=preview_digest,
        items=tuple(items),
    )


def parse_handoff_resume_payload(data: Any) -> HandoffResumePayload:
    from app.agent.guards import guard_handoff_value

    guard_handoff_value(data)
    obj = _require_exact_keys(
        data, frozenset({"generation", "snapshot", "pause_id", "action", "preview_digest"})
    )
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    pause_id = _require_str(obj["pause_id"], _HEX32_RE)
    action = _require_str(obj["action"])
    if action not in HANDOFF_ACTIONS:
        raise _val_err()
    preview_digest = _require_str(obj["preview_digest"], _HEX64_RE)
    return HandoffResumePayload(
        generation=generation,
        snapshot=snapshot,
        pause_id=pause_id,
        action=action,  # type: ignore[arg-type]
        preview_digest=preview_digest,
    )


def parse_audit_candidates_payload(data: Any) -> AuditCandidatesPayload:
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "items"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    raw_items = obj["items"]
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > AUDIT_MAX_CLAUSES:
        raise _val_err()

    expected_item_keys = frozenset(
        {"slot", "verdict", "dimensions", "old_refs", "meeting_refs", "new_refs", "weak_clue_count", "gap_codes"}
    )
    items: list[AuditCandidateSpec] = []
    for expected_slot, raw_item in enumerate(raw_items, start=1):
        item_obj = _require_exact_keys(raw_item, expected_item_keys)
        slot = _require_int(item_obj["slot"], minimum=1, maximum=AUDIT_MAX_CLAUSES)
        if slot != expected_slot:
            raise _val_err()
        verdict = _require_str(item_obj["verdict"])
        if verdict not in AUDIT_VERDICTS:
            raise _val_err()

        raw_dims = item_obj["dimensions"]
        if not isinstance(raw_dims, list) or not raw_dims:
            raise _val_err()
        dims: list[str] = []
        seen_dims: set[str] = set()
        for d in raw_dims:
            ds = _require_str(d)
            if ds not in AUDIT_DIMENSIONS or ds in seen_dims:
                raise _val_err()
            seen_dims.add(ds)
            dims.append(ds)

        old_refs = _parse_doc_citation_refs(item_obj["old_refs"])
        new_refs = _parse_doc_citation_refs(item_obj["new_refs"])
        mrefs = _parse_meeting_citation_refs(item_obj["meeting_refs"])

        weak_clue_count = _require_int(item_obj["weak_clue_count"], minimum=0, maximum=AUDIT_MAX_WEAK_CLUES)

        raw_gaps = item_obj["gap_codes"]
        if not isinstance(raw_gaps, list) or len(raw_gaps) > 16:
            raise _val_err()
        gaps: list[str] = []
        for g in raw_gaps:
            gaps.append(_require_str(g, _ID_RE))

        items.append(
            AuditCandidateSpec(
                slot=slot,
                verdict=verdict,  # type: ignore[arg-type]
                dimensions=tuple(dims),
                old_refs=old_refs,
                meeting_refs=mrefs,
                new_refs=new_refs,
                weak_clue_count=weak_clue_count,
                gap_codes=tuple(gaps),
            )
        )

    return AuditCandidatesPayload(generation=generation, snapshot=snapshot, items=tuple(items))


def parse_audit_resume_payload(data: Any) -> AuditResumePayload:
    obj = _require_exact_keys(data, frozenset({"generation", "snapshot", "pause_id", "action"}))
    generation = _require_int(obj["generation"], minimum=1, maximum=MAX_GENERATION)
    snapshot = _require_str(obj["snapshot"], _HEX64_RE)
    pause_id = _require_str(obj["pause_id"], _HEX32_RE)
    action = _require_str(obj["action"])
    if action not in AUDIT_RESUME_ACTIONS:
        raise _val_err()
    return AuditResumePayload(
        generation=generation,
        snapshot=snapshot,
        pause_id=pause_id,
        action=action,  # type: ignore[arg-type]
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
