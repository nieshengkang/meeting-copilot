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
from datetime import datetime, timezone
from typing import Any

from app.agent.state import (
    AgentError,
    AgentErrorCode,
    CandidateSpec,
    PrepareScopeRef,
)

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
