"""Read-only, re-verifiable history scope adapter & canonical SHA-256 (M28-BE-003).

Strictly implements `planning/ccr/CCR-035/HTTP.md §3` and matches all 8 cross-end
vectors in `planning/ccr/CCR-035/source-vectors.json`:
- Uses injected read-only `list_meetings(limit=50, offset=offset)` and
  `list_meeting_utterances(meeting_id)` callables via `asyncio.to_thread`.
- Zero direct SQLite or cross-domain imports.
- Zero raw text, titles, or meeting IDs in raised error messages.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
import unicodedata

from app.agent.state import (
    HANDOFF_ALLOWED_DRAFT_VERSIONS,
    HANDOFF_MAX_GAP_CODES,
    HANDOFF_MAX_ITEMS,
    HANDOFF_MAX_REFS_PER_KIND,
    HANDOFF_SECTIONS,
    LINEAGE_MAX_PRIOR,
    LINEAGE_MAX_REFS_PER_SLOT,
    LINEAGE_MAX_SLOTS,
    LINEAGE_MAX_TOPIC_CODE_POINTS,
    LINEAGE_STATUSES,
    VALIDATION_CATEGORIES,
    VALIDATION_MAX_CASES,
    VALIDATION_MAX_GAP_CODES,
    VALIDATION_MAX_REFS_PER_KIND,
    AgentError,
    AgentErrorCode,
    CandidateSpec,
    HandoffCandidateSpec,
    HandoffScopeRef,
    LineageCandidateSpec,
    LineageScopeRef,
    PrepareScopeRef,
    ValidationCandidateSpec,
    ValidationScopeRef,
)
from app.core.errors import AppError

CANONICAL_VERSION = "w28.1"
PAGE_LIMIT = 50
MAX_OFFSET = 2_147_483_600
MAX_UTTERANCES = 6_000
MAX_UTF16_UNITS = 240_000
MAX_SAFE_INT = 9_007_199_254_740_991

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_VALID_CHANNELS = frozenset({"loopback", "mic"})

ListMeetingsFn = Callable[..., tuple[Sequence[Any], int]]
ListUtterancesFn = Callable[[str], Sequence[Any]]
UtcNowFn = Callable[[], datetime]


@dataclass(frozen=True)
class VerifiedSnapshot:
    digest: str
    utf16_units: int
    utterance_ids: tuple[str, ...]


def has_lone_surrogate(value: str) -> bool:
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def _require_clean_str(value: object, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    if not allow_empty and not value:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    if has_lone_surrogate(value):
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    return value


def _require_safe_int(value: object, *, minimum: int = 0, maximum: int = MAX_SAFE_INT) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    if value < minimum or value > maximum:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    return value


def _utf16_units(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _parse_aware_iso(raw: object) -> datetime:
    text = _require_clean_str(raw, allow_empty=False)
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    return dt


def validate_scope_ref(scope: PrepareScopeRef) -> None:
    if not isinstance(scope.meeting_id, str) or not _ID_RE.fullmatch(scope.meeting_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if (
        not isinstance(scope.offset, int)
        or isinstance(scope.offset, bool)
        or scope.offset < 0
        or scope.offset > MAX_OFFSET
        or scope.offset % PAGE_LIMIT != 0
    ):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _assert_no_surrogates_recursive(obj: object) -> None:
    if isinstance(obj, str):
        if has_lone_surrogate(obj):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    elif isinstance(obj, list | tuple):
        for item in obj:
            _assert_no_surrogates_recursive(item)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_surrogates_recursive(k)
            _assert_no_surrogates_recursive(v)


def compute_canonical_digest(projection: list[object]) -> str:
    """Serialize canonical nested-array projection and return lowercase SHA-256 hex."""
    _assert_no_surrogates_recursive(projection)
    encoded = json.dumps(
        projection,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _extract_meta_tuple(meta: Any, meeting_id: str, now_utc: datetime) -> list[object]:
    if getattr(meta, "is_mock", None) is True:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    mid = _require_clean_str(getattr(meta, "id", None), allow_empty=False)
    if mid != meeting_id:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    title = _require_clean_str(getattr(meta, "title", None), allow_empty=True)
    status = _require_clean_str(getattr(meta, "status", None), allow_empty=False)
    source_mode = _require_clean_str(getattr(meta, "source_mode", None), allow_empty=False)
    if status != "ended" or source_mode != "live":
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    started_raw = getattr(meta, "started_at", None)
    ended_raw = getattr(meta, "ended_at", None)
    started_dt = _parse_aware_iso(started_raw)
    ended_dt = _parse_aware_iso(ended_raw)
    if not (started_dt <= ended_dt <= now_utc):
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    utt_count = _require_safe_int(
        getattr(meta, "utterance_count", None),
        minimum=1,
        maximum=MAX_UTTERANCES,
    )
    return [mid, title, status, source_mode, str(started_raw), str(ended_raw), utt_count]


def _find_unique_meeting(page_items: Sequence[Any], meeting_id: str) -> Any:
    matches = [item for item in page_items if getattr(item, "id", None) == meeting_id]
    if len(matches) != 1:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)
    return matches[0]


def _build_verified_snapshot(
    meta_before: Any,
    utterances: Sequence[Any],
    meta_after: Any,
    meeting_id: str,
    now_utc: datetime,
) -> VerifiedSnapshot:
    meta_tuple_1 = _extract_meta_tuple(meta_before, meeting_id, now_utc)
    meta_tuple_2 = _extract_meta_tuple(meta_after, meeting_id, now_utc)
    if meta_tuple_1 != meta_tuple_2:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    expected_count = meta_tuple_1[6]
    if len(utterances) != expected_count:
        raise AgentError(409, AgentErrorCode.AGENT_STALE)

    seen_ids: set[str] = set()
    utt_rows: list[list[object]] = []
    utt_ids: list[str] = []
    total_units = 0

    for row in utterances:
        if getattr(row, "is_mock", None) is True:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        uid = _require_clean_str(getattr(row, "utterance_id", None), allow_empty=False)
        if not _ID_RE.fullmatch(uid) or uid in seen_ids:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        seen_ids.add(uid)

        row_mid = _require_clean_str(getattr(row, "meeting_id", None), allow_empty=False)
        if row_mid != meeting_id:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        speaker_id = _require_clean_str(getattr(row, "speaker_id", None), allow_empty=False)
        speaker_name = _require_clean_str(getattr(row, "speaker_name", None), allow_empty=True)
        channel = _require_clean_str(getattr(row, "channel", None), allow_empty=False)
        if channel not in _VALID_CHANNELS:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        start_ms = _require_safe_int(getattr(row, "start_ms", None), minimum=0)
        end_ms = _require_safe_int(getattr(row, "end_ms", None), minimum=start_ms)
        text = _require_clean_str(getattr(row, "text", None), allow_empty=True)

        total_units += _utf16_units(text)
        if total_units > MAX_UTF16_UNITS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        utt_rows.append(
            [uid, row_mid, speaker_id, speaker_name, channel, start_ms, end_ms, text]
        )
        utt_ids.append(uid)

    projection: list[object] = [CANONICAL_VERSION, meta_tuple_1, utt_rows]
    digest = compute_canonical_digest(projection)
    return VerifiedSnapshot(
        digest=digest,
        utf16_units=total_units,
        utterance_ids=tuple(utt_ids),
    )


def verify_candidate_citations(
    items: tuple[CandidateSpec, ...],
    utterance_ids: tuple[str, ...],
) -> None:
    """Verify slots are 1..N contiguous ascending and every ref matches exact (row, utterance_id)."""
    if len(items) > 6:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    total_rows = len(utterance_ids)
    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (1 <= len(item.refs) <= 32):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        seen_refs: set[tuple[int, str]] = set()
        for ref in item.refs:
            key = (ref.row, ref.utterance_id)
            if key in seen_refs:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_refs.add(key)
            if (
                not isinstance(ref.row, int)
                or isinstance(ref.row, bool)
                or ref.row < 0
                or ref.row >= total_rows
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if utterance_ids[ref.row] != ref.utterance_id:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)


class ReadOnlyScopeAdapter:
    """Bounded async adapter enforcing `HTTP.md §3` using injected read-only readers."""

    def __init__(
        self,
        *,
        list_meetings: ListMeetingsFn,
        list_meeting_utterances: ListUtterancesFn,
        utc_now: UtcNowFn | None = None,
        monotonic_ms: Callable[[], float] | None = None,
    ) -> None:
        self._list_meetings = list_meetings
        self._list_meeting_utterances = list_meeting_utterances
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self._monotonic_ms = monotonic_ms

    def _remaining_s(self, deadline_ms: float) -> float:
        import time

        now_ms = self._monotonic_ms() if self._monotonic_ms is not None else time.monotonic() * 1000.0
        rem_s = (deadline_ms - now_ms) / 1000.0
        if rem_s <= 0:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        return rem_s

    async def _call_bounded(
        self,
        fn: Callable[[], Any],
        deadline_ms: float,
    ) -> Any:
        rem_s = self._remaining_s(deadline_ms)
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=rem_s)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def read_and_verify(
        self,
        scope: PrepareScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> VerifiedSnapshot:
        validate_scope_ref(scope)
        now_utc = self._utc_now()

        # 1. Read specified page metadata
        page_1, _total_1 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.offset),
            deadline_ms,
        )
        meta_before = _find_unique_meeting(page_1, scope.meeting_id)
        # Pre-check metadata eligibility before reading potentially large utterances.
        _extract_meta_tuple(meta_before, scope.meeting_id, now_utc)

        # 2. Read full utterances in repository order
        try:
            utterances = await self._call_bounded(
                lambda: self._list_meeting_utterances(scope.meeting_id),
                deadline_ms,
            )
        except AgentError:
            raise
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise

        # 3. Re-read exact same page metadata after reading utterances
        page_2, _total_2 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.offset),
            deadline_ms,
        )
        meta_after = _find_unique_meeting(page_2, scope.meeting_id)

        verified = _build_verified_snapshot(meta_before, utterances, meta_after, scope.meeting_id, now_utc)
        if verified.digest != expected_snapshot:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        return verified

    async def verify_scope(
        self,
        scope: PrepareScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms)

    async def verify_candidates(
        self,
        scope: PrepareScopeRef,
        expected_snapshot: str,
        items: tuple[CandidateSpec, ...],
        deadline_ms: float,
    ) -> None:
        verified = await self.read_and_verify(scope, expected_snapshot, deadline_ms)
        verify_candidate_citations(items, verified.utterance_ids)


# ---------------------------------------------------------------------------
# Wave 29 — Three-role `w29.1` canonical digest & read-only audit adapter
# ---------------------------------------------------------------------------

AUDIT_CANONICAL_VERSION = "w29.1"
AUDIT_MAX_DOC_CHUNKS = 400
AUDIT_MAX_TOTAL_UTF16_UNITS = 600_000
AUDIT_MAX_CLAUSES = 120
AUDIT_MAX_WEAK_CLUES = 3

ListKnowledgeBasesFn = Callable[[], Any]
ListKbDocumentsFn = Callable[[str], Sequence[Any]]
GetDocumentDetailFn = Callable[[str], Any]


def _sha256_utf8_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_audit_scope_ref(scope: Any) -> None:
    """Validate `AuditScopeRef` structure & three-role mutual exclusion before any read."""
    from app.agent.state import AuditScopeRef

    if not isinstance(scope, AuditScopeRef):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.kb_id, str) or not _ID_RE.fullmatch(scope.kb_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.doc_id, str) or not _ID_RE.fullmatch(scope.old_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.doc_id, str) or not _ID_RE.fullmatch(scope.new_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if scope.old_doc.doc_id == scope.new_doc.doc_id:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.version, str) or has_lone_surrogate(scope.old_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.version, str) or has_lone_surrogate(scope.new_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    validate_scope_ref(scope.meeting)


def _attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _build_doc_projection(doc_id: str, version: str, chunks: Sequence[Any]) -> tuple[list[object], tuple[str, ...], int]:
    """Build `[doc_id, version, [[chunk_id, heading_path, content_sha256], ...]]` per AUDIT_HTTP.md §2."""
    norm_ver = _require_clean_str(version if version is not None else "", allow_empty=True)
    seen_cids: set[str] = set()
    proj_chunks: list[list[str]] = []
    utf16_total = 0

    for ch in chunks:
        raw_cid = _attr(ch, "chunk_id", None) or _attr(ch, "id", None)
        cid = _require_clean_str(raw_cid, allow_empty=False)
        if cid in seen_cids:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        seen_cids.add(cid)

        raw_heading = _attr(ch, "heading_path", "")
        heading = _require_clean_str("" if raw_heading is None else raw_heading, allow_empty=True)

        raw_content = _attr(ch, "content", None)
        content = _require_clean_str(raw_content, allow_empty=True)
        utf16_total += _utf16_units(content)

        proj_chunks.append([cid, heading, _sha256_utf8_text(content)])

    proj_chunks.sort(key=lambda item: (item[0], item[1]))
    chunk_ids = tuple(item[0] for item in proj_chunks)
    return [doc_id, norm_ver, proj_chunks], chunk_ids, utf16_total


def compute_w29_canonical_digest(
    *,
    kb_id: str,
    old_doc_proj: list[object],
    meeting_proj: list[object],
    new_doc_proj: list[object],
) -> str:
    """Compute exact `w29.1` SHA-256 digest matching `AUDIT_HTTP.md §2` across Python and TS."""
    return compute_canonical_digest(
        [AUDIT_CANONICAL_VERSION, kb_id, old_doc_proj, meeting_proj, new_doc_proj]
    )


@dataclass(frozen=True)
class VerifiedAuditSnapshot:
    digest: str
    old_doc_id: str
    new_doc_id: str
    old_chunk_ids: frozenset[str]
    new_chunk_ids: frozenset[str]
    utterance_ids: tuple[str, ...]
    total_chunks: int
    total_utf16_units: int


def verify_audit_candidate_citations(
    items: tuple[Any, ...],
    verified: VerifiedAuditSnapshot,
) -> None:
    """Enforce closed roles, chunk/utterance ownership, slot contiguity, and weak clue cap."""
    from app.agent.state import AUDIT_DIMENSIONS, AUDIT_VERDICTS

    if len(items) > AUDIT_MAX_CLAUSES:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

    total_rows = len(verified.utterance_ids)
    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.verdict not in AUDIT_VERDICTS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if (
            not isinstance(item.weak_clue_count, int)
            or isinstance(item.weak_clue_count, bool)
            or not (0 <= item.weak_clue_count <= AUDIT_MAX_WEAK_CLUES)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not item.dimensions or len(item.dimensions) != len(set(item.dimensions)):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not set(item.dimensions).issubset(AUDIT_DIMENSIONS):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        if len(item.old_refs) > 32 or len(item.new_refs) > 32 or len(item.meeting_refs) > 32:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (item.old_refs or item.new_refs or item.meeting_refs):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        for ref in item.old_refs:
            if ref.doc_id != verified.old_doc_id or ref.chunk_id not in verified.old_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for ref in item.new_refs:
            if ref.doc_id != verified.new_doc_id or ref.chunk_id not in verified.new_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for mref in item.meeting_refs:
            if (
                not isinstance(mref.row, int)
                or isinstance(mref.row, bool)
                or mref.row < 0
                or mref.row >= total_rows
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if verified.utterance_ids[mref.row] != mref.utterance_id:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _extract_kbs(kbs_raw: Any) -> list[Any]:
    """Extract KB records from real `KBService.list_kbs()` tuples or mock views."""
    if isinstance(kbs_raw, tuple) and len(kbs_raw) == 2 and isinstance(kbs_raw[0], (list, tuple)):
        raw_list: Any = kbs_raw[0]
    elif isinstance(kbs_raw, dict):
        raw_list = kbs_raw.get("items", [])
    else:
        raw_list = _attr(kbs_raw, "items", kbs_raw) or []

    out: list[Any] = []
    for entry in raw_list:
        if _attr(entry, "id", None) is None and _attr(entry, "kb", None) is not None:
            out.append(_attr(entry, "kb", None))
        else:
            out.append(entry)
    return out


class ReadOnlyAuditScopeAdapter:
    """Bounded read-only verifier for Wave 29 `kind="audit"` three-role scopes."""

    def __init__(
        self,
        *,
        list_meetings: ListMeetingsFn,
        list_meeting_utterances: ListUtterancesFn,
        list_knowledge_bases: ListKnowledgeBasesFn,
        list_kb_documents: ListKbDocumentsFn,
        get_document_detail: GetDocumentDetailFn,
        utc_now: UtcNowFn | None = None,
        monotonic_ms: Callable[[], float] | None = None,
    ) -> None:
        self._list_meetings = list_meetings
        self._list_meeting_utterances = list_meeting_utterances
        self._list_kbs = list_knowledge_bases
        self._list_kb_docs = list_kb_documents
        self._get_doc_detail = get_document_detail
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self._monotonic_ms = monotonic_ms

    def _remaining_s(self, deadline_ms: float) -> float:
        import time

        now_ms = self._monotonic_ms() if self._monotonic_ms is not None else time.monotonic() * 1000.0
        rem_s = (deadline_ms - now_ms) / 1000.0
        if rem_s <= 0:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        return rem_s

    async def _call_bounded(self, fn: Callable[[], Any], deadline_ms: float) -> Any:
        rem_s = self._remaining_s(deadline_ms)
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=rem_s)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def read_and_verify(
        self,
        scope: Any,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> VerifiedAuditSnapshot:
        validate_audit_scope_ref(scope)
        now_utc = self._utc_now()

        # 1. Verify KB exists, is enabled, and is not mock.
        kbs_raw = await self._call_bounded(lambda: self._list_kbs(), deadline_ms)
        kbs = _extract_kbs(kbs_raw)
        kb_matches = [k for k in kbs if _attr(k, "id", None) == scope.kb_id]
        if len(kb_matches) != 1:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        kb = kb_matches[0]
        if _attr(kb, "enabled", None) is not True or _attr(kb, "is_mock", False) is True:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # 2. Verify both documents belong to the exact same KB, are enabled, ready, and non-mock.
        try:
            docs = await self._call_bounded(lambda: self._list_kb_docs(scope.kb_id), deadline_ms)
        except AppError as exc:
            if exc.status_code == 404:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR) from exc
            raise
        by_doc_id = {_attr(d, "id", None): d for d in docs}
        old_meta = by_doc_id.get(scope.old_doc.doc_id)
        new_meta = by_doc_id.get(scope.new_doc.doc_id)
        for meta in (old_meta, new_meta):
            if meta is None:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if (
                _attr(meta, "kb_id", None) != scope.kb_id
                or _attr(meta, "enabled", None) is not True
                or _attr(meta, "status", None) != "ready"
                or _attr(meta, "is_mock", False) is True
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        # Pre-check document chunk count budget before reading full bodies.
        old_cnt = _attr(old_meta, "chunk_count", 0)
        new_cnt = _attr(new_meta, "chunk_count", 0)
        if not (isinstance(old_cnt, int) and not isinstance(old_cnt, bool) and old_cnt > 0):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (isinstance(new_cnt, int) and not isinstance(new_cnt, bool) and new_cnt > 0):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if old_cnt + new_cnt > AUDIT_MAX_DOC_CHUNKS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        # 3. Verify meeting metadata (ended live non-mock, utterance_count in 1..6000).
        page_1, _total_1 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.meeting.offset),
            deadline_ms,
        )
        meta_before = _find_unique_meeting(page_1, scope.meeting.meeting_id)
        raw_utt_count = _attr(meta_before, "utterance_count", None)
        if isinstance(raw_utt_count, int) and not isinstance(raw_utt_count, bool) and raw_utt_count > MAX_UTTERANCES:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
        meta_tuple_1 = _extract_meta_tuple(meta_before, scope.meeting.meeting_id, now_utc)

        # 4. Read full doc bodies and meeting utterances.
        try:
            old_detail = await self._call_bounded(lambda: self._get_doc_detail(scope.old_doc.doc_id), deadline_ms)
            new_detail = await self._call_bounded(lambda: self._get_doc_detail(scope.new_doc.doc_id), deadline_ms)
            utterances = await self._call_bounded(
                lambda: self._list_meeting_utterances(scope.meeting.meeting_id),
                deadline_ms,
            )
        except AppError as exc:
            if exc.status_code == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise

        # 5. Re-read KB, document metadata, and meeting metadata after body reads.
        kbs_after_raw = await self._call_bounded(lambda: self._list_kbs(), deadline_ms)
        kbs_after = _extract_kbs(kbs_after_raw)
        kb_after_matches = [k for k in kbs_after if _attr(k, "id", None) == scope.kb_id]
        if (
            len(kb_after_matches) != 1
            or _attr(kb_after_matches[0], "enabled", None) is not True
            or _attr(kb_after_matches[0], "is_mock", False) is True
        ):
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        try:
            docs_after = await self._call_bounded(lambda: self._list_kb_docs(scope.kb_id), deadline_ms)
        except AppError as exc:
            if exc.status_code == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise
        by_doc_after = {_attr(d, "id", None): d for d in docs_after}
        for role_doc, pre_meta, expected_cnt, detail in (
            (scope.old_doc, old_meta, old_cnt, old_detail),
            (scope.new_doc, new_meta, new_cnt, new_detail),
        ):
            after_meta = by_doc_after.get(role_doc.doc_id)
            if (
                after_meta is None
                or _attr(after_meta, "kb_id", None) != scope.kb_id
                or _attr(after_meta, "enabled", None) is not True
                or _attr(after_meta, "status", None) != "ready"
                or _attr(after_meta, "is_mock", False) is True
                or _attr(after_meta, "chunk_count", None) != expected_cnt
            ):
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            stored_ver = _attr(pre_meta, "version", None)
            if stored_ver is not None and str(stored_ver) != role_doc.version:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            after_ver = _attr(after_meta, "version", None)
            if after_ver is not None and str(after_ver) != role_doc.version:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            detail_doc = _attr(detail, "document", None)
            detail_kb = _attr(detail, "kb_id", None)
            if detail_kb is None and detail_doc is not None:
                detail_kb = _attr(detail_doc, "kb_id", None)
            if detail_kb is not None and detail_kb != scope.kb_id:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            if detail_doc is not None and (
                _attr(detail_doc, "id", None) != role_doc.doc_id
                or _attr(detail_doc, "enabled", None) is not True
                or _attr(detail_doc, "status", None) != "ready"
                or _attr(detail_doc, "is_mock", False) is True
                or (
                    _attr(detail_doc, "version", None) is not None
                    and str(_attr(detail_doc, "version", None)) != role_doc.version
                )
            ):
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        page_2, _total_2 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.meeting.offset),
            deadline_ms,
        )
        meta_after = _find_unique_meeting(page_2, scope.meeting.meeting_id)
        raw_utt_after = _attr(meta_after, "utterance_count", None)
        if isinstance(raw_utt_after, int) and not isinstance(raw_utt_after, bool) and raw_utt_after > MAX_UTTERANCES:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
        meta_tuple_2 = _extract_meta_tuple(meta_after, scope.meeting.meeting_id, now_utc)
        if meta_tuple_1 != meta_tuple_2:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        old_chunks = _attr(old_detail, "chunks", ()) or ()
        new_chunks = _attr(new_detail, "chunks", ()) or ()
        if len(old_chunks) != old_cnt or len(new_chunks) != new_cnt:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        total_chunks = len(old_chunks) + len(new_chunks)
        if total_chunks > AUDIT_MAX_DOC_CHUNKS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        old_doc_proj, old_chunk_ids, old_utf16 = _build_doc_projection(
            scope.old_doc.doc_id, scope.old_doc.version, old_chunks
        )
        new_doc_proj, new_chunk_ids, new_utf16 = _build_doc_projection(
            scope.new_doc.doc_id, scope.new_doc.version, new_chunks
        )

        if len(utterances) != meta_tuple_1[6]:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        seen_utts: set[str] = set()
        utt_ids: list[str] = []
        meeting_rows: list[list[object]] = []
        transcript_utf16 = 0
        for idx, row in enumerate(utterances):
            if _attr(row, "is_mock", False) is True:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            uid = _require_clean_str(_attr(row, "utterance_id", None), allow_empty=False)
            if not _ID_RE.fullmatch(uid) or uid in seen_utts:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            seen_utts.add(uid)
            row_mid = _require_clean_str(_attr(row, "meeting_id", None), allow_empty=False)
            if row_mid != scope.meeting.meeting_id:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            speaker_raw = _attr(row, "speaker_id", "")
            speaker_id = _require_clean_str("" if speaker_raw is None else speaker_raw, allow_empty=True)
            start_ms = _require_safe_int(_attr(row, "start_ms", None), minimum=0)
            end_ms = _require_safe_int(_attr(row, "end_ms", None), minimum=start_ms)
            text = _require_clean_str(_attr(row, "text", ""), allow_empty=True)
            transcript_utf16 += _utf16_units(text)
            if transcript_utf16 > MAX_UTF16_UNITS:
                raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
            meeting_rows.append([idx, uid, speaker_id, start_ms, end_ms, _sha256_utf8_text(text)])
            utt_ids.append(uid)

        total_utf16 = transcript_utf16 + old_utf16 + new_utf16
        if total_utf16 > AUDIT_MAX_TOTAL_UTF16_UNITS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        meeting_proj: list[object] = [scope.meeting.meeting_id, scope.meeting.offset, len(meeting_rows), meeting_rows]
        digest = compute_w29_canonical_digest(
            kb_id=scope.kb_id,
            old_doc_proj=old_doc_proj,
            meeting_proj=meeting_proj,
            new_doc_proj=new_doc_proj,
        )
        if digest != expected_snapshot:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        return VerifiedAuditSnapshot(
            digest=digest,
            old_doc_id=scope.old_doc.doc_id,
            new_doc_id=scope.new_doc.doc_id,
            old_chunk_ids=frozenset(old_chunk_ids),
            new_chunk_ids=frozenset(new_chunk_ids),
            utterance_ids=tuple(utt_ids),
            total_chunks=total_chunks,
            total_utf16_units=total_utf16,
        )

    async def verify_scope(self, scope: Any, expected_snapshot: str, deadline_ms: float) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms)

    async def verify_candidates(
        self,
        scope: Any,
        expected_snapshot: str,
        items: tuple[Any, ...],
        deadline_ms: float,
    ) -> None:
        verified = await self.read_and_verify(scope, expected_snapshot, deadline_ms)
        verify_audit_candidate_citations(items, verified)


# ---------------------------------------------------------------------------
# Wave 30 — Multi-meeting `w30.1` canonical digest & read-only lineage adapter
# ---------------------------------------------------------------------------

LINEAGE_CANONICAL_VERSION = "w30.1"
EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _to_epoch_ms(dt: datetime) -> int:
    """Convert aware datetime to integer epoch milliseconds (truncated, zero float error)."""
    d = dt.astimezone(timezone.utc) - EPOCH_UTC
    return ((d.days * 86_400 + d.seconds) * 1_000) + (d.microseconds // 1_000)


def _format_utc_ms_iso(epoch_ms: int) -> str:
    """Format integer epoch milliseconds as UTC ISO-8601 `YYYY-MM-DDTHH:MM:SS.sssZ`."""
    sec, ms = divmod(epoch_ms, 1_000)
    dt = EPOCH_UTC + timedelta(seconds=sec)
    return f"{dt.strftime('%Y-%m-%dT%H:%M:%S')}.{ms:03d}Z"


def normalize_lineage_topic(topic: str, *, has_prior: bool) -> str:
    """Normalize topic via NFKC + trim and validate Unicode code point length."""
    if not isinstance(topic, str) or has_lone_surrogate(topic):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    norm = unicodedata.normalize("NFKC", topic).strip()
    if has_lone_surrogate(norm):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    min_len = 1 if has_prior else 0
    if not (min_len <= len(norm) <= LINEAGE_MAX_TOPIC_CODE_POINTS):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    return norm


def validate_lineage_scope_ref(scope: Any) -> str:
    """Validate `LineageScopeRef` structure (1..8 unique meetings, offsets, NFKC topic)."""
    if not isinstance(scope, LineageScopeRef):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.current, PrepareScopeRef):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.prior, tuple) or len(scope.prior) > LINEAGE_MAX_PRIOR:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    validate_scope_ref(scope.current)
    seen_ids: set[str] = {scope.current.meeting_id}
    for ref in scope.prior:
        if not isinstance(ref, PrepareScopeRef):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        validate_scope_ref(ref)
        if ref.meeting_id in seen_ids:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        seen_ids.add(ref.meeting_id)
    return normalize_lineage_topic(scope.topic, has_prior=bool(scope.prior))


@dataclass(frozen=True)
class VerifiedLineageSnapshot:
    digest: str
    utterance_ids_by_meeting: dict[str, tuple[str, ...]]
    total_utterances: int
    total_utf16_units: int


def compute_w30_canonical_digest(
    topic_norm: str,
    current_proj: list[object],
    sorted_prior_projs: list[list[object]],
) -> str:
    """Compute exact `w30.1` SHA-256 digest matching `LINEAGE_HTTP.md §2` across Python and TS."""
    return compute_canonical_digest(
        [LINEAGE_CANONICAL_VERSION, topic_norm, current_proj, sorted_prior_projs]
    )


def _validate_lineage_candidate_structure(
    items: tuple[LineageCandidateSpec, ...],
    selected_meeting_ids: frozenset[str],
) -> None:
    if not items or len(items) > LINEAGE_MAX_SLOTS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.status not in LINEAGE_STATUSES:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.has_unverified_premise, bool) or not isinstance(
            item.same_name_distinct_object, bool
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (1 <= len(item.refs) <= LINEAGE_MAX_REFS_PER_SLOT):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        seen_refs: set[tuple[str, int, str]] = set()
        for ref in item.refs:
            if not isinstance(ref.meeting_id, str) or not _ID_RE.fullmatch(ref.meeting_id):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if ref.meeting_id not in selected_meeting_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if not isinstance(ref.utterance_id, str) or not _ID_RE.fullmatch(ref.utterance_id):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            if (
                not isinstance(ref.row, int)
                or isinstance(ref.row, bool)
                or ref.row < 0
                or ref.row >= MAX_UTTERANCES
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            key = (ref.meeting_id, ref.row, ref.utterance_id)
            if key in seen_refs:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_refs.add(key)


def verify_lineage_candidate_citations(
    items: tuple[LineageCandidateSpec, ...],
    verified: VerifiedLineageSnapshot,
) -> None:
    """Enforce slot contiguity, opaque schema, meeting ownership, and exact (row, utterance_id)."""
    _validate_lineage_candidate_structure(items, frozenset(verified.utterance_ids_by_meeting.keys()))
    for item in items:
        for ref in item.refs:
            utts = verified.utterance_ids_by_meeting.get(ref.meeting_id)
            if utts is None or ref.row >= len(utts) or utts[ref.row] != ref.utterance_id:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _lineage_error(*, is_reread: bool) -> AgentError:
    if is_reread:
        return AgentError(409, AgentErrorCode.AGENT_STALE)
    return AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def _find_unique_lineage_meeting(
    page_items: Sequence[Any],
    meeting_id: str,
    *,
    is_reread: bool,
) -> Any:
    matches = [item for item in page_items if _attr(item, "id", None) == meeting_id]
    if len(matches) != 1:
        raise _lineage_error(is_reread=is_reread)
    return matches[0]


def _extract_lineage_meta(
    meta: Any,
    meeting_id: str,
    now_ms: int,
    *,
    is_reread: bool,
) -> tuple[str, str, str, str, str, str, int, int, int, str, str]:
    err = lambda: _lineage_error(is_reread=is_reread)
    if _attr(meta, "is_mock", None) is True:
        raise err()

    mid = _attr(meta, "id", None)
    if not isinstance(mid, str) or not mid or has_lone_surrogate(mid) or mid != meeting_id:
        raise err()

    raw_title = _attr(meta, "title", "")
    title = "" if raw_title is None else raw_title
    if not isinstance(title, str) or has_lone_surrogate(title):
        raise err()

    status = _attr(meta, "status", None)
    source_mode = _attr(meta, "source_mode", None)
    if status != "ended" or source_mode != "live":
        raise err()

    started_raw = _attr(meta, "started_at", None)
    ended_raw = _attr(meta, "ended_at", None)
    if (
        not isinstance(started_raw, str)
        or not started_raw
        or has_lone_surrogate(started_raw)
        or not isinstance(ended_raw, str)
        or not ended_raw
        or has_lone_surrogate(ended_raw)
    ):
        raise err()
    try:
        started_dt = datetime.fromisoformat(started_raw)
        ended_dt = datetime.fromisoformat(ended_raw)
    except ValueError as exc:
        raise err() from exc
    if (
        started_dt.tzinfo is None
        or started_dt.utcoffset() is None
        or ended_dt.tzinfo is None
        or ended_dt.utcoffset() is None
    ):
        raise err()

    started_ms = _to_epoch_ms(started_dt)
    ended_ms = _to_epoch_ms(ended_dt)
    if not (started_ms <= ended_ms <= now_ms):
        raise err()

    utt_count = _attr(meta, "utterance_count", None)
    if (
        not isinstance(utt_count, int)
        or isinstance(utt_count, bool)
        or utt_count < 1
        or utt_count > MAX_SAFE_INT
    ):
        raise err()

    started_iso = _format_utc_ms_iso(started_ms)
    ended_iso = _format_utc_ms_iso(ended_ms)
    return (
        mid,
        title,
        status,
        source_mode,
        started_iso,
        ended_iso,
        utt_count,
        started_ms,
        ended_ms,
        started_raw,
        ended_raw,
    )


class ReadOnlyLineageScopeAdapter:
    """Bounded read-only verifier for Wave 30 `kind="lineage"` multi-meeting scopes."""

    def __init__(
        self,
        *,
        list_meetings: ListMeetingsFn,
        list_meeting_utterances: ListUtterancesFn,
        utc_now: UtcNowFn | None = None,
        monotonic_ms: Callable[[], float] | None = None,
    ) -> None:
        self._list_meetings = list_meetings
        self._list_meeting_utterances = list_meeting_utterances
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self._monotonic_ms = monotonic_ms

    def _remaining_s(self, deadline_ms: float) -> float:
        import time

        now_ms = self._monotonic_ms() if self._monotonic_ms is not None else time.monotonic() * 1000.0
        rem_s = (deadline_ms - now_ms) / 1000.0
        if rem_s <= 0:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        return rem_s

    async def _call_bounded(self, fn: Callable[[], Any], deadline_ms: float) -> Any:
        rem_s = self._remaining_s(deadline_ms)
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=rem_s)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def read_and_verify(
        self,
        scope: LineageScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
        *,
        is_reread: bool = False,
    ) -> VerifiedLineageSnapshot:
        topic_norm = validate_lineage_scope_ref(scope)
        now_ms = _to_epoch_ms(self._utc_now())
        selected_refs = [scope.current, *scope.prior]

        # 1. Pre-read metadata pages (deduplicated by offset).
        unique_offsets = list(dict.fromkeys(ref.offset for ref in selected_refs))
        pages_before: dict[int, Sequence[Any]] = {}
        for off in unique_offsets:
            page_items, _total = await self._call_bounded(
                lambda o=off: self._list_meetings(limit=PAGE_LIMIT, offset=o),
                deadline_ms,
            )
            pages_before[off] = page_items

        metas_before: dict[str, tuple[str, str, str, str, str, str, int, int, int, str, str]] = {}
        for ref in selected_refs:
            raw_meta = _find_unique_lineage_meeting(
                pages_before[ref.offset], ref.meeting_id, is_reread=is_reread
            )
            metas_before[ref.meeting_id] = _extract_lineage_meta(
                raw_meta, ref.meeting_id, now_ms, is_reread=is_reread
            )

        # Enforce strict chronological precedence: every prior.started_ms < current.started_ms.
        current_started_ms = metas_before[scope.current.meeting_id][7]
        for ref in scope.prior:
            if metas_before[ref.meeting_id][7] >= current_started_ms:
                raise _lineage_error(is_reread=is_reread)

        # 2. Pre-read total utterance count budget check (ZERO utterance reads if exceeded).
        total_expected_utts = sum(metas_before[ref.meeting_id][6] for ref in selected_refs)
        if total_expected_utts > MAX_UTTERANCES:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        # 3. Read utterances ONLY for explicitly selected [current, *prior].
        utterances_by_mid: dict[str, Sequence[Any]] = {}
        for ref in selected_refs:
            try:
                utts = await self._call_bounded(
                    lambda mid=ref.meeting_id: self._list_meeting_utterances(mid),
                    deadline_ms,
                )
            except AgentError:
                raise
            except Exception as exc:
                if getattr(exc, "status_code", None) == 404:
                    raise _lineage_error(is_reread=is_reread) from exc
                raise
            utterances_by_mid[ref.meeting_id] = utts

        # 4. Post-read metadata re-read (always 409 AGENT_STALE on drift/disappearance).
        pages_after: dict[int, Sequence[Any]] = {}
        for off in unique_offsets:
            page_items, _total = await self._call_bounded(
                lambda o=off: self._list_meetings(limit=PAGE_LIMIT, offset=o),
                deadline_ms,
            )
            pages_after[off] = page_items

        for ref in selected_refs:
            raw_after = _find_unique_lineage_meeting(
                pages_after[ref.offset], ref.meeting_id, is_reread=True
            )
            meta_after = _extract_lineage_meta(
                raw_after, ref.meeting_id, now_ms, is_reread=True
            )
            if meta_after != metas_before[ref.meeting_id]:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        # 5. Build canonical projections & verify UTF-16 budget.
        total_utf16 = 0
        total_rows = 0
        utt_ids_by_meeting: dict[str, tuple[str, ...]] = {}
        projs_by_mid: dict[str, list[object]] = {}

        for ref in selected_refs:
            meta = metas_before[ref.meeting_id]
            expected_cnt = meta[6]
            utts = utterances_by_mid[ref.meeting_id]
            if len(utts) != expected_cnt:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

            seen_utts: set[str] = set()
            utt_ids: list[str] = []
            rows: list[list[object]] = []
            for idx, row in enumerate(utts):
                if _attr(row, "is_mock", False) is True:
                    raise AgentError(409, AgentErrorCode.AGENT_STALE)
                uid = _require_clean_str(_attr(row, "utterance_id", None), allow_empty=False)
                if not _ID_RE.fullmatch(uid) or uid in seen_utts:
                    raise AgentError(409, AgentErrorCode.AGENT_STALE)
                seen_utts.add(uid)
                row_mid = _require_clean_str(_attr(row, "meeting_id", None), allow_empty=False)
                if row_mid != ref.meeting_id:
                    raise AgentError(409, AgentErrorCode.AGENT_STALE)
                speaker_raw = _attr(row, "speaker_id", "")
                speaker_id = _require_clean_str(
                    "" if speaker_raw is None else speaker_raw, allow_empty=True
                )
                start_ms = _require_safe_int(_attr(row, "start_ms", None), minimum=0)
                end_ms = _require_safe_int(_attr(row, "end_ms", None), minimum=start_ms)
                text = _require_clean_str(_attr(row, "text", ""), allow_empty=True)
                total_utf16 += _utf16_units(text)
                if total_utf16 > MAX_UTF16_UNITS:
                    raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
                rows.append([idx, uid, speaker_id, start_ms, end_ms, _sha256_utf8_text(text)])
                utt_ids.append(uid)

            total_rows += len(rows)
            utt_ids_by_meeting[ref.meeting_id] = tuple(utt_ids)
            projs_by_mid[ref.meeting_id] = [
                ref.meeting_id,
                ref.offset,
                meta[1],  # title
                meta[4],  # started_iso_ms
                meta[5],  # ended_iso_ms
                len(rows),
                rows,
            ]

        current_proj = projs_by_mid[scope.current.meeting_id]
        sorted_prior_refs = sorted(
            scope.prior,
            key=lambda r: (metas_before[r.meeting_id][7], r.meeting_id),
        )
        sorted_prior_projs = [projs_by_mid[r.meeting_id] for r in sorted_prior_refs]
        digest = compute_w30_canonical_digest(topic_norm, current_proj, sorted_prior_projs)
        if digest != expected_snapshot:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        return VerifiedLineageSnapshot(
            digest=digest,
            utterance_ids_by_meeting=utt_ids_by_meeting,
            total_utterances=total_rows,
            total_utf16_units=total_utf16,
        )

    async def verify_scope(
        self,
        scope: LineageScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=False)

    async def verify_reread_scope(
        self,
        scope: LineageScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=True)

    async def verify_candidates(
        self,
        scope: LineageScopeRef,
        expected_snapshot: str,
        items: tuple[LineageCandidateSpec, ...],
        deadline_ms: float,
    ) -> None:
        validate_lineage_scope_ref(scope)
        selected_mids = frozenset(
            [scope.current.meeting_id, *(ref.meeting_id for ref in scope.prior)]
        )
        _validate_lineage_candidate_structure(items, selected_mids)
        verified = await self.read_and_verify(
            scope, expected_snapshot, deadline_ms, is_reread=True
        )
        verify_lineage_candidate_citations(items, verified)


# ---------------------------------------------------------------------------
# Wave 31 — Three-role `w31.1` canonical digest & read-only validation adapter
# ---------------------------------------------------------------------------

VALIDATION_CANONICAL_VERSION = "w31.1"
VALIDATION_MAX_DOC_CHUNKS = AUDIT_MAX_DOC_CHUNKS
VALIDATION_MAX_TOTAL_UTF16_UNITS = AUDIT_MAX_TOTAL_UTF16_UNITS


def _validation_error(*, is_reread: bool) -> AgentError:
    if is_reread:
        return AgentError(409, AgentErrorCode.AGENT_STALE)
    return AgentError(422, AgentErrorCode.VALIDATION_ERROR)


def validate_validation_scope_ref(scope: Any) -> None:
    """Validate `ValidationScopeRef` structure, mutual exclusion, and zero-code/path guards."""
    if not isinstance(scope, ValidationScopeRef):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.kb_id, str) or not _ID_RE.fullmatch(scope.kb_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.doc_id, str) or not _ID_RE.fullmatch(scope.old_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.doc_id, str) or not _ID_RE.fullmatch(scope.new_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if scope.old_doc.doc_id == scope.new_doc.doc_id:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.version, str) or has_lone_surrogate(scope.old_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.version, str) or has_lone_surrogate(scope.new_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    validate_scope_ref(scope.meeting)
    # Lazy-import Wave 31 guards so W28/W29/W30 frozen builds never import `app.agent.guards`.
    from app.agent.guards import guard_validation_scope

    guard_validation_scope(scope)


def compute_w31_canonical_digest(
    *,
    kb_id: str,
    old_doc_proj: list[object],
    meeting_proj: list[object],
    new_doc_proj: list[object],
) -> str:
    """Compute exact `w31.1` SHA-256 digest matching `VALIDATION_HTTP.md §2`."""
    return compute_canonical_digest(
        [VALIDATION_CANONICAL_VERSION, kb_id, old_doc_proj, meeting_proj, new_doc_proj]
    )


@dataclass(frozen=True)
class VerifiedValidationSnapshot:
    digest: str
    old_doc_id: str
    new_doc_id: str
    old_chunk_ids: frozenset[str]
    new_chunk_ids: frozenset[str]
    utterance_ids: tuple[str, ...]
    total_chunks: int
    total_utf16_units: int


def _validate_validation_candidate_structure(
    items: tuple[ValidationCandidateSpec, ...],
    *,
    old_doc_id: str,
    new_doc_id: str,
) -> None:
    """Validate candidate slots, anti-trust contradiction, refs uniqueness, and guards."""
    from app.agent.guards import guard_validation_candidates, validate_gap_codes

    if not items or len(items) > VALIDATION_MAX_CASES:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    guard_validation_candidates(items)

    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.category not in VALIDATION_CATEGORIES:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.determinable, bool) or not isinstance(item.four_tuple_complete, bool):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        gaps = validate_gap_codes(item.gap_codes, max_items=VALIDATION_MAX_GAP_CODES)
        if item.determinable and (
            not item.four_tuple_complete or item.category == "pending" or bool(gaps)
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        if (
            len(item.old_refs) > VALIDATION_MAX_REFS_PER_KIND
            or len(item.meeting_refs) > VALIDATION_MAX_REFS_PER_KIND
            or len(item.new_refs) > VALIDATION_MAX_REFS_PER_KIND
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not (item.old_refs or item.meeting_refs or item.new_refs):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        seen_old: set[tuple[str, str]] = set()
        for ref in item.old_refs:
            if (
                not isinstance(ref.doc_id, str)
                or not _ID_RE.fullmatch(ref.doc_id)
                or not isinstance(ref.chunk_id, str)
                or not _ID_RE.fullmatch(ref.chunk_id)
                or ref.doc_id != old_doc_id
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            key = (ref.doc_id, ref.chunk_id)
            if key in seen_old:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_old.add(key)

        seen_new: set[tuple[str, str]] = set()
        for ref in item.new_refs:
            if (
                not isinstance(ref.doc_id, str)
                or not _ID_RE.fullmatch(ref.doc_id)
                or not isinstance(ref.chunk_id, str)
                or not _ID_RE.fullmatch(ref.chunk_id)
                or ref.doc_id != new_doc_id
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            key = (ref.doc_id, ref.chunk_id)
            if key in seen_new:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_new.add(key)

        seen_mrefs: set[tuple[int, str]] = set()
        for mref in item.meeting_refs:
            if (
                not isinstance(mref.row, int)
                or isinstance(mref.row, bool)
                or mref.row < 0
                or mref.row >= MAX_UTTERANCES
                or not isinstance(mref.utterance_id, str)
                or not _ID_RE.fullmatch(mref.utterance_id)
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            mkey = (mref.row, mref.utterance_id)
            if mkey in seen_mrefs:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_mrefs.add(mkey)


def verify_validation_candidate_citations(
    items: tuple[ValidationCandidateSpec, ...],
    verified: VerifiedValidationSnapshot,
) -> None:
    """Enforce closed roles, chunk/utterance ownership, slot contiguity, and anti-trust rules."""
    _validate_validation_candidate_structure(
        items,
        old_doc_id=verified.old_doc_id,
        new_doc_id=verified.new_doc_id,
    )
    total_rows = len(verified.utterance_ids)
    for item in items:
        for ref in item.old_refs:
            if ref.doc_id != verified.old_doc_id or ref.chunk_id not in verified.old_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for ref in item.new_refs:
            if ref.doc_id != verified.new_doc_id or ref.chunk_id not in verified.new_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for mref in item.meeting_refs:
            if mref.row < 0 or mref.row >= total_rows or verified.utterance_ids[mref.row] != mref.utterance_id:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)


class _ThreeRoleScopeAdapterBase:
    """Shared bounded read-only three-role reader for Wave 31 validation and Wave 32 handoff."""

    def __init__(
        self,
        *,
        list_meetings: ListMeetingsFn,
        list_meeting_utterances: ListUtterancesFn,
        list_knowledge_bases: ListKnowledgeBasesFn,
        list_kb_documents: ListKbDocumentsFn,
        get_document_detail: GetDocumentDetailFn,
        utc_now: UtcNowFn | None = None,
        monotonic_ms: Callable[[], float] | None = None,
    ) -> None:
        self._list_meetings = list_meetings
        self._list_meeting_utterances = list_meeting_utterances
        self._list_kbs = list_knowledge_bases
        self._list_kb_docs = list_kb_documents
        self._get_doc_detail = get_document_detail
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self._monotonic_ms = monotonic_ms

    def _remaining_s(self, deadline_ms: float) -> float:
        import time

        now_ms = self._monotonic_ms() if self._monotonic_ms is not None else time.monotonic() * 1000.0
        rem_s = (deadline_ms - now_ms) / 1000.0
        if rem_s <= 0:
            raise AgentError(410, AgentErrorCode.AGENT_EXPIRED)
        return rem_s

    async def _call_bounded(self, fn: Callable[[], Any], deadline_ms: float) -> Any:
        rem_s = self._remaining_s(deadline_ms)
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=rem_s)
        except asyncio.TimeoutError as exc:
            raise AgentError(504, AgentErrorCode.AGENT_TIMEOUT) from exc

    async def _read_three_role_materials(
        self,
        scope: ValidationScopeRef | HandoffScopeRef,
        deadline_ms: float,
        *,
        is_reread: bool,
    ) -> tuple[
        list[object],
        list[object],
        list[object],
        frozenset[str],
        frozenset[str],
        tuple[str, ...],
        int,
        int,
    ]:
        now_ms = _to_epoch_ms(self._utc_now())

        # 1. Verify KB exists, is enabled, and is not mock.
        kbs_raw = await self._call_bounded(lambda: self._list_kbs(), deadline_ms)
        kbs = _extract_kbs(kbs_raw)
        kb_matches = [k for k in kbs if _attr(k, "id", None) == scope.kb_id]
        if len(kb_matches) != 1:
            raise _validation_error(is_reread=is_reread)
        kb = kb_matches[0]
        if _attr(kb, "enabled", None) is not True or _attr(kb, "is_mock", False) is True:
            raise _validation_error(is_reread=is_reread)

        # 2. Verify both documents belong to the exact same KB, are enabled, ready, and non-mock.
        try:
            docs = await self._call_bounded(lambda: self._list_kb_docs(scope.kb_id), deadline_ms)
        except AppError as exc:
            if exc.status_code == 404:
                raise _validation_error(is_reread=is_reread) from exc
            raise
        by_doc_id = {_attr(d, "id", None): d for d in docs}
        old_meta = by_doc_id.get(scope.old_doc.doc_id)
        new_meta = by_doc_id.get(scope.new_doc.doc_id)
        for meta in (old_meta, new_meta):
            if meta is None:
                raise _validation_error(is_reread=is_reread)
            if (
                _attr(meta, "kb_id", None) != scope.kb_id
                or _attr(meta, "enabled", None) is not True
                or _attr(meta, "status", None) != "ready"
                or _attr(meta, "is_mock", False) is True
            ):
                raise _validation_error(is_reread=is_reread)

        # Pre-check document chunk count budget BEFORE reading full bodies.
        old_cnt = _attr(old_meta, "chunk_count", 0)
        new_cnt = _attr(new_meta, "chunk_count", 0)
        if not (isinstance(old_cnt, int) and not isinstance(old_cnt, bool) and old_cnt > 0):
            raise _validation_error(is_reread=is_reread)
        if not (isinstance(new_cnt, int) and not isinstance(new_cnt, bool) and new_cnt > 0):
            raise _validation_error(is_reread=is_reread)
        if old_cnt + new_cnt > VALIDATION_MAX_DOC_CHUNKS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        # 3. Verify meeting metadata & utterance budget BEFORE reading full bodies.
        page_1, _total_1 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.meeting.offset),
            deadline_ms,
        )
        meta_before = _find_unique_lineage_meeting(
            page_1, scope.meeting.meeting_id, is_reread=is_reread
        )
        raw_utt_count = _attr(meta_before, "utterance_count", None)
        if (
            isinstance(raw_utt_count, int)
            and not isinstance(raw_utt_count, bool)
            and raw_utt_count > MAX_UTTERANCES
        ):
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
        meta_tuple_1 = _extract_lineage_meta(
            meta_before, scope.meeting.meeting_id, now_ms, is_reread=is_reread
        )

        # 4. Read full doc bodies and meeting utterances.
        try:
            old_detail = await self._call_bounded(
                lambda: self._get_doc_detail(scope.old_doc.doc_id), deadline_ms
            )
            new_detail = await self._call_bounded(
                lambda: self._get_doc_detail(scope.new_doc.doc_id), deadline_ms
            )
            utterances = await self._call_bounded(
                lambda: self._list_meeting_utterances(scope.meeting.meeting_id),
                deadline_ms,
            )
        except AppError as exc:
            if exc.status_code == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise

        # 5. Re-read KB, document metadata, and meeting metadata AFTER body reads (always 409 on drift).
        kbs_after_raw = await self._call_bounded(lambda: self._list_kbs(), deadline_ms)
        kbs_after = _extract_kbs(kbs_after_raw)
        kb_after_matches = [k for k in kbs_after if _attr(k, "id", None) == scope.kb_id]
        if (
            len(kb_after_matches) != 1
            or _attr(kb_after_matches[0], "enabled", None) is not True
            or _attr(kb_after_matches[0], "is_mock", False) is True
        ):
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        try:
            docs_after = await self._call_bounded(lambda: self._list_kb_docs(scope.kb_id), deadline_ms)
        except AppError as exc:
            if exc.status_code == 404:
                raise AgentError(409, AgentErrorCode.AGENT_STALE) from exc
            raise
        by_doc_after = {_attr(d, "id", None): d for d in docs_after}
        for role_doc, pre_meta, expected_cnt, detail in (
            (scope.old_doc, old_meta, old_cnt, old_detail),
            (scope.new_doc, new_meta, new_cnt, new_detail),
        ):
            after_meta = by_doc_after.get(role_doc.doc_id)
            if (
                after_meta is None
                or _attr(after_meta, "kb_id", None) != scope.kb_id
                or _attr(after_meta, "enabled", None) is not True
                or _attr(after_meta, "status", None) != "ready"
                or _attr(after_meta, "is_mock", False) is True
                or _attr(after_meta, "chunk_count", None) != expected_cnt
            ):
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            stored_ver = _attr(pre_meta, "version", None)
            if stored_ver is not None and str(stored_ver) != role_doc.version:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            after_ver = _attr(after_meta, "version", None)
            if after_ver is not None and str(after_ver) != role_doc.version:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            detail_doc = _attr(detail, "document", None)
            detail_kb = _attr(detail, "kb_id", None)
            if detail_kb is None and detail_doc is not None:
                detail_kb = _attr(detail_doc, "kb_id", None)
            if detail_kb is not None and detail_kb != scope.kb_id:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            if detail_doc is not None and (
                _attr(detail_doc, "id", None) != role_doc.doc_id
                or _attr(detail_doc, "enabled", None) is not True
                or _attr(detail_doc, "status", None) != "ready"
                or _attr(detail_doc, "is_mock", False) is True
                or (
                    _attr(detail_doc, "version", None) is not None
                    and str(_attr(detail_doc, "version", None)) != role_doc.version
                )
            ):
                raise AgentError(409, AgentErrorCode.AGENT_STALE)

        page_2, _total_2 = await self._call_bounded(
            lambda: self._list_meetings(limit=PAGE_LIMIT, offset=scope.meeting.offset),
            deadline_ms,
        )
        meta_after = _find_unique_lineage_meeting(
            page_2, scope.meeting.meeting_id, is_reread=True
        )
        raw_utt_after = _attr(meta_after, "utterance_count", None)
        if (
            isinstance(raw_utt_after, int)
            and not isinstance(raw_utt_after, bool)
            and raw_utt_after > MAX_UTTERANCES
        ):
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
        meta_tuple_2 = _extract_lineage_meta(
            meta_after, scope.meeting.meeting_id, now_ms, is_reread=True
        )
        if meta_tuple_1 != meta_tuple_2:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        old_chunks = _attr(old_detail, "chunks", ()) or ()
        new_chunks = _attr(new_detail, "chunks", ()) or ()
        if len(old_chunks) != old_cnt or len(new_chunks) != new_cnt:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)
        total_chunks = len(old_chunks) + len(new_chunks)
        if total_chunks > VALIDATION_MAX_DOC_CHUNKS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        old_doc_proj, old_chunk_ids, old_utf16 = _build_doc_projection(
            scope.old_doc.doc_id, scope.old_doc.version, old_chunks
        )
        new_doc_proj, new_chunk_ids, new_utf16 = _build_doc_projection(
            scope.new_doc.doc_id, scope.new_doc.version, new_chunks
        )

        if len(utterances) != meta_tuple_1[6]:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        seen_utts: set[str] = set()
        utt_ids: list[str] = []
        meeting_rows: list[list[object]] = []
        transcript_utf16 = 0
        for idx, row in enumerate(utterances):
            if _attr(row, "is_mock", False) is True:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            uid = _require_clean_str(_attr(row, "utterance_id", None), allow_empty=False)
            if not _ID_RE.fullmatch(uid) or uid in seen_utts:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            seen_utts.add(uid)
            row_mid = _require_clean_str(_attr(row, "meeting_id", None), allow_empty=False)
            if row_mid != scope.meeting.meeting_id:
                raise AgentError(409, AgentErrorCode.AGENT_STALE)
            speaker_raw = _attr(row, "speaker_id", "")
            speaker_id = _require_clean_str(
                "" if speaker_raw is None else speaker_raw, allow_empty=True
            )
            start_ms = _require_safe_int(_attr(row, "start_ms", None), minimum=0)
            end_ms = _require_safe_int(_attr(row, "end_ms", None), minimum=start_ms)
            text = _require_clean_str(_attr(row, "text", ""), allow_empty=True)
            transcript_utf16 += _utf16_units(text)
            if transcript_utf16 > MAX_UTF16_UNITS:
                raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)
            meeting_rows.append([idx, uid, speaker_id, start_ms, end_ms, _sha256_utf8_text(text)])
            utt_ids.append(uid)

        total_utf16 = transcript_utf16 + old_utf16 + new_utf16
        if total_utf16 > VALIDATION_MAX_TOTAL_UTF16_UNITS:
            raise AgentError(413, AgentErrorCode.AGENT_TOO_LARGE)

        # 7-element meeting_proj: [meeting_id, offset, title, started_at, ended_at, row_count, rows]
        meeting_proj: list[object] = [
            scope.meeting.meeting_id,
            scope.meeting.offset,
            meta_tuple_1[1],
            meta_tuple_1[4],
            meta_tuple_1[5],
            len(meeting_rows),
            meeting_rows,
        ]
        return (
            old_doc_proj,
            meeting_proj,
            new_doc_proj,
            frozenset(old_chunk_ids),
            frozenset(new_chunk_ids),
            tuple(utt_ids),
            total_chunks,
            total_utf16,
        )


class ReadOnlyValidationScopeAdapter(_ThreeRoleScopeAdapterBase):
    """Bounded read-only verifier for Wave 31 `kind="validation"` three-role scopes."""

    async def read_and_verify(
        self,
        scope: ValidationScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
        *,
        is_reread: bool = False,
    ) -> VerifiedValidationSnapshot:
        validate_validation_scope_ref(scope)
        (
            old_doc_proj,
            meeting_proj,
            new_doc_proj,
            old_chunk_ids,
            new_chunk_ids,
            utt_ids,
            total_chunks,
            total_utf16,
        ) = await self._read_three_role_materials(
            scope, deadline_ms, is_reread=is_reread
        )
        digest = compute_w31_canonical_digest(
            kb_id=scope.kb_id,
            old_doc_proj=old_doc_proj,
            meeting_proj=meeting_proj,
            new_doc_proj=new_doc_proj,
        )
        if digest != expected_snapshot:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        return VerifiedValidationSnapshot(
            digest=digest,
            old_doc_id=scope.old_doc.doc_id,
            new_doc_id=scope.new_doc.doc_id,
            old_chunk_ids=old_chunk_ids,
            new_chunk_ids=new_chunk_ids,
            utterance_ids=utt_ids,
            total_chunks=total_chunks,
            total_utf16_units=total_utf16,
        )

    async def verify_scope(
        self,
        scope: ValidationScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=False)

    async def verify_reread_scope(
        self,
        scope: ValidationScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=True)

    async def verify_candidates(
        self,
        scope: ValidationScopeRef,
        expected_snapshot: str,
        items: tuple[ValidationCandidateSpec, ...],
        deadline_ms: float,
    ) -> None:
        validate_validation_scope_ref(scope)
        _validate_validation_candidate_structure(
            items,
            old_doc_id=scope.old_doc.doc_id,
            new_doc_id=scope.new_doc.doc_id,
        )
        verified = await self.read_and_verify(
            scope, expected_snapshot, deadline_ms, is_reread=True
        )
        verify_validation_candidate_citations(items, verified)


# ---------------------------------------------------------------------------
# Wave 32 — Three-role `w32.1` canonical digest & read-only handoff adapter
# ---------------------------------------------------------------------------

HANDOFF_CANONICAL_VERSION = "w32.1"
HANDOFF_MAX_DOC_CHUNKS = AUDIT_MAX_DOC_CHUNKS
HANDOFF_MAX_TOTAL_UTF16_UNITS = AUDIT_MAX_TOTAL_UTF16_UNITS
HandoffScopeSpec = HandoffScopeRef


def validate_handoff_scope_ref(scope: Any) -> None:
    """Validate `HandoffScopeRef` structure, `draft_version`, mutual exclusion, and guards."""
    if not isinstance(scope, HandoffScopeRef):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.kb_id, str) or not _ID_RE.fullmatch(scope.kb_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.doc_id, str) or not _ID_RE.fullmatch(scope.old_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.doc_id, str) or not _ID_RE.fullmatch(scope.new_doc.doc_id):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if scope.old_doc.doc_id == scope.new_doc.doc_id:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.old_doc.version, str) or has_lone_surrogate(scope.old_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.new_doc.version, str) or has_lone_surrogate(scope.new_doc.version):
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    if not isinstance(scope.draft_version, str) or scope.draft_version not in HANDOFF_ALLOWED_DRAFT_VERSIONS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    validate_scope_ref(scope.meeting)
    # Lazy-import Wave 32 guards so W28/W29/W30 frozen builds never import `app.agent.guards`.
    from app.agent.guards import guard_handoff_scope

    guard_handoff_scope(scope)


def canonical_handoff_digest(
    *,
    kb_id: str,
    old_doc_proj: list[object],
    meeting_proj: list[object],
    new_doc_proj: list[object],
    draft_version: str,
) -> str:
    """Compute exact `w32.1` SHA-256 digest matching `HANDOFF_HTTP.md §2`."""
    return compute_canonical_digest(
        [HANDOFF_CANONICAL_VERSION, kb_id, old_doc_proj, meeting_proj, new_doc_proj, draft_version]
    )


compute_w32_canonical_digest = canonical_handoff_digest


@dataclass(frozen=True)
class VerifiedHandoffSnapshot:
    digest: str
    old_doc_id: str
    new_doc_id: str
    old_chunk_ids: frozenset[str]
    new_chunk_ids: frozenset[str]
    utterance_ids: tuple[str, ...]
    total_chunks: int
    total_utf16_units: int
    draft_version: str


def _validate_handoff_candidate_structure(
    items: tuple[HandoffCandidateSpec, ...],
    *,
    old_doc_id: str,
    new_doc_id: str,
) -> None:
    """Validate handoff candidate slots, anti-trust contradiction, refs uniqueness, and guards."""
    from app.agent.guards import guard_handoff_candidates, validate_gap_codes

    if not items or len(items) > HANDOFF_MAX_ITEMS:
        raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
    guard_handoff_candidates(items)

    for idx, item in enumerate(items, start=1):
        if item.slot != idx:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if item.section not in HANDOFF_SECTIONS:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(item.verified, bool) or not isinstance(item.user_edited, bool):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        gaps = validate_gap_codes(item.gap_codes, max_items=HANDOFF_MAX_GAP_CODES)
        if (
            len(item.old_refs) > HANDOFF_MAX_REFS_PER_KIND
            or len(item.meeting_refs) > HANDOFF_MAX_REFS_PER_KIND
            or len(item.new_refs) > HANDOFF_MAX_REFS_PER_KIND
        ):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        has_any_ref = bool(item.old_refs or item.meeting_refs or item.new_refs)
        if item.verified and (item.section == "pending" or bool(gaps) or not has_any_ref):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not has_any_ref and not (item.section == "pending" and (not item.verified) and bool(gaps)):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        seen_old: set[tuple[str, str]] = set()
        for ref in item.old_refs:
            if (
                not isinstance(ref.doc_id, str)
                or not _ID_RE.fullmatch(ref.doc_id)
                or not isinstance(ref.chunk_id, str)
                or not _ID_RE.fullmatch(ref.chunk_id)
                or ref.doc_id != old_doc_id
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            key = (ref.doc_id, ref.chunk_id)
            if key in seen_old:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_old.add(key)

        seen_new: set[tuple[str, str]] = set()
        for ref in item.new_refs:
            if (
                not isinstance(ref.doc_id, str)
                or not _ID_RE.fullmatch(ref.doc_id)
                or not isinstance(ref.chunk_id, str)
                or not _ID_RE.fullmatch(ref.chunk_id)
                or ref.doc_id != new_doc_id
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            key = (ref.doc_id, ref.chunk_id)
            if key in seen_new:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_new.add(key)

        seen_mrefs: set[tuple[int, str]] = set()
        for mref in item.meeting_refs:
            if (
                not isinstance(mref.row, int)
                or isinstance(mref.row, bool)
                or mref.row < 0
                or mref.row >= MAX_UTTERANCES
                or not isinstance(mref.utterance_id, str)
                or not _ID_RE.fullmatch(mref.utterance_id)
            ):
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            mkey = (mref.row, mref.utterance_id)
            if mkey in seen_mrefs:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
            seen_mrefs.add(mkey)


def verify_handoff_candidate_citations(
    items: tuple[HandoffCandidateSpec, ...],
    verified: VerifiedHandoffSnapshot,
) -> None:
    """Enforce closed roles, chunk/utterance ownership, slot contiguity, and anti-trust rules."""
    _validate_handoff_candidate_structure(
        items,
        old_doc_id=verified.old_doc_id,
        new_doc_id=verified.new_doc_id,
    )
    total_rows = len(verified.utterance_ids)
    for item in items:
        for ref in item.old_refs:
            if ref.doc_id != verified.old_doc_id or ref.chunk_id not in verified.old_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for ref in item.new_refs:
            if ref.doc_id != verified.new_doc_id or ref.chunk_id not in verified.new_chunk_ids:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        for mref in item.meeting_refs:
            if mref.row < 0 or mref.row >= total_rows or verified.utterance_ids[mref.row] != mref.utterance_id:
                raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)


class ReadOnlyHandoffScopeAdapter(_ThreeRoleScopeAdapterBase):
    """Bounded read-only verifier for Wave 32 `kind="handoff"` three-role scopes."""

    async def read_and_verify(
        self,
        scope: HandoffScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
        *,
        is_reread: bool = False,
    ) -> VerifiedHandoffSnapshot:
        validate_handoff_scope_ref(scope)
        (
            old_doc_proj,
            meeting_proj,
            new_doc_proj,
            old_chunk_ids,
            new_chunk_ids,
            utt_ids,
            total_chunks,
            total_utf16,
        ) = await self._read_three_role_materials(
            scope, deadline_ms, is_reread=is_reread
        )
        digest = canonical_handoff_digest(
            kb_id=scope.kb_id,
            old_doc_proj=old_doc_proj,
            meeting_proj=meeting_proj,
            new_doc_proj=new_doc_proj,
            draft_version=scope.draft_version,
        )
        if digest != expected_snapshot:
            raise AgentError(409, AgentErrorCode.AGENT_STALE)

        return VerifiedHandoffSnapshot(
            digest=digest,
            old_doc_id=scope.old_doc.doc_id,
            new_doc_id=scope.new_doc.doc_id,
            old_chunk_ids=old_chunk_ids,
            new_chunk_ids=new_chunk_ids,
            utterance_ids=utt_ids,
            total_chunks=total_chunks,
            total_utf16_units=total_utf16,
            draft_version=scope.draft_version,
        )

    async def verify_scope(
        self,
        scope: HandoffScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=False)

    async def verify_reread_scope(
        self,
        scope: HandoffScopeRef,
        expected_snapshot: str,
        deadline_ms: float,
    ) -> None:
        await self.read_and_verify(scope, expected_snapshot, deadline_ms, is_reread=True)

    async def verify_candidates(
        self,
        scope: HandoffScopeRef,
        expected_snapshot: str,
        items: tuple[HandoffCandidateSpec, ...],
        deadline_ms: float,
    ) -> None:
        validate_handoff_scope_ref(scope)
        _validate_handoff_candidate_structure(
            items,
            old_doc_id=scope.old_doc.doc_id,
            new_doc_id=scope.new_doc.doc_id,
        )
        verified = await self.read_and_verify(
            scope, expected_snapshot, deadline_ms, is_reread=True
        )
        verify_handoff_candidate_citations(items, verified)
