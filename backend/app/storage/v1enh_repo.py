"""SQLite repository for M5 Summaries, History Search, Glossary Terms & Usage (Contract 05 §2)."""

from __future__ import annotations

import sqlite3
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.storage.database import Database, utc_now_iso

MAX_ACTION_ITEMS_EXPORT_ROWS = 10_000
MAX_ACTION_ITEM_QUOTE_CHARS = 400
MAX_ACTION_EXTRACT_LEASE_MS = 300_000


def _strip_unicode_ws(value: str) -> str:
    """Strip leading/trailing Unicode whitespace and Cc/Cf characters (incl. BOM/ZWSP)."""
    start = 0
    end = len(value)
    while start < end and (value[start].isspace() or unicodedata.category(value[start]) in ("Cc", "Cf")):
        start += 1
    while end > start and (value[end - 1].isspace() or unicodedata.category(value[end - 1]) in ("Cc", "Cf")):
        end -= 1
    return value[start:end]


class TermConflictError(Exception):
    """Raised when a duplicate term (case-insensitive) exists in the same knowledge base."""

    def __init__(self, kb_id: str, term: str) -> None:
        super().__init__(f"Term {term!r} already exists in knowledge base {kb_id!r}")
        self.kb_id = kb_id
        self.term = term


class SummaryConflictError(Exception):
    """Raised on summary revision or template concurrency conflict (CCR-024 G1-07)."""

    def __init__(self, reason: str, current_revision: int | None = None) -> None:
        super().__init__(f"Summary conflict: {reason}")
        self.reason = reason
        self.current_revision = current_revision


class ActionItemConflictError(Exception):
    """Raised on action-item revision/request/lease/snapshot conflict (CCR-024)."""

    def __init__(
        self,
        reason: str,
        *,
        current_revision: int | None = None,
        meeting_active: bool = False,
    ) -> None:
        super().__init__(f"Action item conflict: {reason}")
        self.reason = reason
        self.current_revision = current_revision
        self.meeting_active = meeting_active


class ActionItemValidationError(Exception):
    """Raised on invalid same-meeting reference or blank utterance binding."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class MeetingNotFoundRepoError(Exception):
    """Raised when a referenced meeting does not exist inside a write transaction."""


class ExportLimitExceededError(Exception):
    """Raised when matching action items exceed the 10,000-row local export cap."""


@dataclass(frozen=True)
class UsageWriteSpec:
    """Usage record payload written atomically inside the caller's write transaction."""

    record_id: str
    meeting_id: str | None
    kind: str
    provider: str
    model: str
    is_mock: bool
    audio_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_cny: float = 0.0
    created_at: str | None = None


@dataclass(frozen=True)
class SummaryRecord:
    meeting_id: str
    content_md: str
    model: str
    provider: str
    is_mock: bool
    used_map_reduce: bool
    created_at: str
    updated_at: str
    template_id: str = "prd_review"
    revision: int = 1


@dataclass(frozen=True)
class ActionItemRecord:
    id: str
    meeting_id: str
    title: str
    owner_speaker_id: str | None
    owner_name: str
    due_text: str
    priority: str
    status: str
    source_utterance_id: str | None
    source_start_ms: int | None
    evidence_quote: str
    evidence_status: str
    origin: str
    edited_by_user: bool
    model: str
    provider: str
    is_mock: bool
    identity_key: str | None
    created_at: str
    updated_at: str
    action_revision: int = 0


@dataclass(frozen=True)
class ActionItemWithMeetingRecord:
    item: ActionItemRecord
    meeting_title: str
    started_at: str
    source_mode: str


@dataclass(frozen=True)
class ExtractAdmissionResult:
    """Outcome of `register_extract_leader_or_joiner` (`[NEW-B-01]`)."""

    role: str  # "leader" | "joiner"
    run_id: str
    owner_instance_id: str
    lease_expires_at_ms: int


@dataclass(frozen=True)
class ActionItemWriteSpec:
    """Validated row to insert/update during extract commit."""

    id: str
    title: str
    owner_speaker_id: str | None
    owner_name: str
    due_text: str
    priority: str
    status: str
    source_utterance_id: str | None
    source_start_ms: int | None
    evidence_quote: str
    evidence_status: str
    origin: str
    edited_by_user: bool
    model: str
    provider: str
    is_mock: bool
    identity_key: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class MeetingHistoryItem:
    id: str
    title: str
    status: str
    source_mode: str
    started_at: str
    ended_at: str | None
    duration_s: int
    speaker_count: int
    utterance_count: int
    segment_count: int
    has_summary: bool


@dataclass(frozen=True)
class MeetingSearchHit:
    meeting_id: str
    meeting_title: str
    started_at: str
    hit_type: str  # "utterance" | "explanation"
    utterance_id: str | None
    segment_id: str | None
    speaker_name: str
    start_ms: int
    snippet: str


@dataclass(frozen=True)
class KBTermRecord:
    id: str
    kb_id: str
    term: str
    definition: str
    source_chunk_id: str | None
    source_doc_id: str | None
    source_doc_name: str
    source_heading_path: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class UsageRecord:
    id: str
    meeting_id: str | None
    kind: str  # "asr" | "llm" | "embedding"
    provider: str
    model: str
    is_mock: bool
    audio_ms: int
    input_tokens: int
    output_tokens: int
    estimated_cost_cny: float
    created_at: str


@dataclass(frozen=True)
class MeetingUsageSummary:
    meeting_id: str
    asr_duration_s: float
    llm_input_tokens: int
    llm_output_tokens: int
    embedding_tokens: int
    estimated_cost_cny: float
    has_mock_usage: bool


@dataclass(frozen=True)
class TotalUsageSummary:
    meeting_count: int
    asr_duration_s: float
    llm_input_tokens: int
    llm_output_tokens: int
    embedding_tokens: int
    estimated_cost_cny: float
    has_mock_usage: bool


@dataclass(frozen=True)
class ProviderUsageRow:
    kind: str
    provider: str
    model: str
    is_mock: bool
    record_count: int
    audio_ms: int
    input_tokens: int
    output_tokens: int
    estimated_cost_cny: float


@dataclass(frozen=True)
class DailyUsageRow:
    date: str
    asr_audio_ms: int
    llm_input_tokens: int
    llm_output_tokens: int
    embedding_tokens: int
    estimated_cost_cny: float
    has_mock_usage: bool


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _build_snippet(text: str, query: str, radius: int = 40) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    lower_text = cleaned.lower()
    lower_q = query.strip().lower()
    pos = lower_text.find(lower_q) if lower_q else -1
    if pos < 0:
        return cleaned[: radius * 2] + ("..." if len(cleaned) > radius * 2 else "")
    start = max(0, pos - radius)
    end = min(len(cleaned), pos + len(lower_q) + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(cleaned) else ""
    return f"{prefix}{cleaned[start:end]}{suffix}"


def _row_to_summary(row: Any) -> SummaryRecord:
    keys = set(row.keys())
    return SummaryRecord(
        meeting_id=str(row["meeting_id"]),
        content_md=str(row["content_md"]),
        model=str(row["model"]),
        provider=str(row["provider"]),
        is_mock=bool(row["is_mock"]),
        used_map_reduce=bool(row["used_map_reduce"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        template_id=(
            str(row["template_id"])
            if "template_id" in keys and row["template_id"] is not None
            else "prd_review"
        ),
        revision=(
            int(row["revision"])
            if "revision" in keys and row["revision"] is not None
            else 1
        ),
    )


def _row_to_action_item(row: Any, *, action_revision: int = 0) -> ActionItemRecord:
    keys = set(row.keys())
    owner_spk = row["owner_speaker_id"]
    src_utt = row["source_utterance_id"]
    src_start = row["source_start_ms"]
    ident = row["identity_key"] if "identity_key" in keys else None
    rev = (
        int(row["action_revision"])
        if "action_revision" in keys and row["action_revision"] is not None
        else int(action_revision)
    )
    return ActionItemRecord(
        id=str(row["id"]),
        meeting_id=str(row["meeting_id"]),
        title=str(row["title"]),
        owner_speaker_id=str(owner_spk) if owner_spk is not None else None,
        owner_name=str(row["owner_name"]),
        due_text=str(row["due_text"]),
        priority=str(row["priority"]),
        status=str(row["status"]),
        source_utterance_id=str(src_utt) if src_utt is not None else None,
        source_start_ms=int(src_start) if src_start is not None else None,
        evidence_quote=str(row["evidence_quote"]),
        evidence_status=str(row["evidence_status"]),
        origin=str(row["origin"]),
        edited_by_user=bool(row["edited_by_user"]),
        model=str(row["model"]),
        provider=str(row["provider"]),
        is_mock=bool(row["is_mock"]),
        identity_key=str(ident) if ident is not None else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        action_revision=rev,
    )


def _insert_usage_in_conn(conn: sqlite3.Connection, spec: UsageWriteSpec) -> None:
    """Idempotently insert one usage record inside an existing transaction."""
    now = spec.created_at or utc_now_iso()
    conn.execute(
        """
        INSERT OR IGNORE INTO usage_records (
            id, meeting_id, kind, provider, model, is_mock,
            audio_ms, input_tokens, output_tokens, estimated_cost_cny, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            spec.record_id,
            spec.meeting_id,
            spec.kind,
            spec.provider,
            spec.model,
            1 if spec.is_mock else 0,
            max(0, int(spec.audio_ms)),
            max(0, int(spec.input_tokens)),
            max(0, int(spec.output_tokens)),
            0.0 if spec.is_mock else float(spec.estimated_cost_cny),
            now,
        ),
    )


def _row_to_term(row: Any) -> KBTermRecord:
    src_chunk = row["source_chunk_id"]
    src_doc = row["source_doc_id"]
    return KBTermRecord(
        id=str(row["id"]),
        kb_id=str(row["kb_id"]),
        term=str(row["term"]),
        definition=str(row["definition"]),
        source_chunk_id=str(src_chunk) if src_chunk is not None else None,
        source_doc_id=str(src_doc) if src_doc is not None else None,
        source_doc_name=str(row["source_doc_name"]),
        source_heading_path=str(row["source_heading_path"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_usage(row: Any) -> UsageRecord:
    mtg_id = row["meeting_id"]
    return UsageRecord(
        id=str(row["id"]),
        meeting_id=str(mtg_id) if mtg_id is not None else None,
        kind=str(row["kind"]),
        provider=str(row["provider"]),
        model=str(row["model"]),
        is_mock=bool(row["is_mock"]),
        audio_ms=int(row["audio_ms"]),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        estimated_cost_cny=float(row["estimated_cost_cny"]),
        created_at=str(row["created_at"]),
    )


class V1EnhRepository:
    """Data-access layer for M5 summaries, history search, glossary terms, and usage records."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Summaries
    # ------------------------------------------------------------------

    def get_summary(self, meeting_id: str) -> SummaryRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            return _row_to_summary(row) if row is not None else None

    def upsert_summary(
        self,
        *,
        meeting_id: str,
        content_md: str,
        model: str,
        provider: str,
        is_mock: bool,
        used_map_reduce: bool,
        template_id: str = "prd_review",
    ) -> SummaryRecord:
        now = utc_now_iso()
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO summaries (
                    meeting_id, content_md, model, provider, is_mock,
                    used_map_reduce, template_id, revision, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(meeting_id) DO UPDATE SET
                    content_md = excluded.content_md,
                    model = excluded.model,
                    provider = excluded.provider,
                    is_mock = excluded.is_mock,
                    used_map_reduce = excluded.used_map_reduce,
                    template_id = excluded.template_id,
                    revision = summaries.revision + 1,
                    updated_at = excluded.updated_at
                """,
                (
                    meeting_id,
                    content_md,
                    model,
                    provider,
                    1 if is_mock else 0,
                    1 if used_map_reduce else 0,
                    template_id,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            assert row is not None
            return _row_to_summary(row)

    def upsert_summary_cas(
        self,
        *,
        meeting_id: str,
        content_md: str,
        template_id: str,
        model: str,
        provider: str,
        is_mock: bool,
        used_map_reduce: bool,
        expected_revision: int | None,
        usage_spec: UsageWriteSpec | None = None,
    ) -> SummaryRecord:
        """Atomically CAS-upsert a summary and write its usage record in ONE transaction (`[NEW-M-02]`).

        - `expected_revision` is `None` or `0`: requires no existing summary (first creation, sets `revision=1`).
        - `expected_revision >= 1`: requires existing summary with matching `revision` (increments `revision+1`).
        """
        now = utc_now_iso()
        with self._db.write_transaction() as conn:
            mtg = conn.execute(
                "SELECT id FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            if mtg is None:
                raise MeetingNotFoundRepoError(meeting_id)
            existing = conn.execute(
                "SELECT revision FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            if expected_revision is None or int(expected_revision) == 0:
                if existing is not None:
                    raise SummaryConflictError(
                        "stale_revision",
                        current_revision=int(existing["revision"]),
                    )
                conn.execute(
                    """
                    INSERT INTO summaries (
                        meeting_id, content_md, model, provider, is_mock,
                        used_map_reduce, template_id, revision, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        meeting_id,
                        content_md,
                        model,
                        provider,
                        1 if is_mock else 0,
                        1 if used_map_reduce else 0,
                        template_id,
                        now,
                        now,
                    ),
                )
            else:
                exp = int(expected_revision)
                if existing is None or int(existing["revision"]) != exp:
                    raise SummaryConflictError(
                        "stale_revision",
                        current_revision=int(existing["revision"]) if existing is not None else None,
                    )
                cur = conn.execute(
                    """
                    UPDATE summaries
                    SET content_md = ?,
                        model = ?,
                        provider = ?,
                        is_mock = ?,
                        used_map_reduce = ?,
                        template_id = ?,
                        revision = revision + 1,
                        updated_at = ?
                    WHERE meeting_id = ? AND revision = ?
                    """,
                    (
                        content_md,
                        model,
                        provider,
                        1 if is_mock else 0,
                        1 if used_map_reduce else 0,
                        template_id,
                        now,
                        meeting_id,
                        exp,
                    ),
                )
                if cur.rowcount == 0:
                    raise SummaryConflictError("stale_revision", current_revision=None)
            if usage_spec is not None:
                _insert_usage_in_conn(conn, usage_spec)
            row = conn.execute(
                "SELECT * FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            assert row is not None
            return _row_to_summary(row)

    def update_summary_content(self, meeting_id: str, content_md: str) -> SummaryRecord | None:
        now = utc_now_iso()
        with self._db.write_transaction() as conn:
            cur = conn.execute(
                "UPDATE summaries SET content_md = ?, revision = revision + 1, updated_at = ? WHERE meeting_id = ?",
                (content_md, now, meeting_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            return _row_to_summary(row) if row is not None else None

    def update_summary_content_cas(
        self,
        meeting_id: str,
        content_md: str,
        *,
        expected_revision: int,
    ) -> SummaryRecord | None:
        """Atomically update summary markdown only when `revision == expected_revision` (`[NEW-M-02]`)."""
        now = utc_now_iso()
        exp = int(expected_revision)
        with self._db.write_transaction() as conn:
            existing = conn.execute(
                "SELECT revision FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            if existing is None:
                return None
            cur_rev = int(existing["revision"])
            if cur_rev != exp:
                raise SummaryConflictError("stale_revision", current_revision=cur_rev)
            cur = conn.execute(
                """
                UPDATE summaries
                SET content_md = ?, revision = revision + 1, updated_at = ?
                WHERE meeting_id = ? AND revision = ?
                """,
                (content_md, now, meeting_id, exp),
            )
            if cur.rowcount == 0:
                raise SummaryConflictError("stale_revision", current_revision=None)
            row = conn.execute(
                "SELECT * FROM summaries WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchone()
            return _row_to_summary(row) if row is not None else None

    # ------------------------------------------------------------------
    # History Meetings, Full-Text Search & Cascade Delete
    # ------------------------------------------------------------------

    def list_meetings(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MeetingHistoryItem], int]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        with self._db.connection() as conn:
            total_row = conn.execute("SELECT COUNT(*) AS cnt FROM meetings").fetchone()
            total = int(total_row["cnt"]) if total_row is not None else 0

            rows = conn.execute(
                """
                SELECT
                    m.id,
                    m.title,
                    m.status,
                    m.source_mode,
                    m.started_at,
                    m.ended_at,
                    m.duration_s,
                    (SELECT COUNT(DISTINCT u.speaker_id) FROM utterances u WHERE u.meeting_id = m.id) AS speaker_count,
                    (SELECT COUNT(*) FROM utterances u WHERE u.meeting_id = m.id) AS utterance_count,
                    (SELECT COUNT(*) FROM segments s WHERE s.meeting_id = m.id) AS segment_count,
                    EXISTS(SELECT 1 FROM summaries sm WHERE sm.meeting_id = m.id) AS has_summary
                FROM meetings m
                ORDER BY m.started_at DESC, m.rowid DESC
                LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()

            items = [
                MeetingHistoryItem(
                    id=str(row["id"]),
                    title=str(row["title"]),
                    status=str(row["status"]),
                    source_mode=str(row["source_mode"]),
                    started_at=str(row["started_at"]),
                    ended_at=str(row["ended_at"]) if row["ended_at"] is not None else None,
                    duration_s=int(row["duration_s"]),
                    speaker_count=int(row["speaker_count"]),
                    utterance_count=int(row["utterance_count"]),
                    segment_count=int(row["segment_count"]),
                    has_summary=bool(row["has_summary"]),
                )
                for row in rows
            ]
            return items, total

    def search_meetings(self, query: str, *, limit: int = 30) -> list[MeetingSearchHit]:
        cleaned = query.strip()
        if not cleaned:
            return []
        safe_limit = max(1, min(100, int(limit)))
        like_pattern = f"%{_escape_like(cleaned.lower())}%"

        with self._db.connection() as conn:
            utt_rows = conn.execute(
                """
                SELECT
                    u.id AS utterance_id,
                    u.meeting_id,
                    m.title AS meeting_title,
                    m.started_at,
                    s.name AS speaker_name,
                    u.start_ms,
                    u.text AS body
                FROM utterances u
                INNER JOIN meetings m ON m.id = u.meeting_id
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE lower(u.text) LIKE ? ESCAPE '\\'
                ORDER BY m.started_at DESC, u.start_ms ASC
                LIMIT ?
                """,
                (like_pattern, safe_limit),
            ).fetchall()

            exp_rows = conn.execute(
                """
                SELECT
                    e.segment_id,
                    e.meeting_id,
                    m.title AS meeting_title,
                    m.started_at,
                    COALESCE(spk.name, seg.speaker_name) AS speaker_name,
                    seg.start_ms,
                    e.content_md AS body
                FROM explanations e
                INNER JOIN segments seg ON seg.id = e.segment_id
                INNER JOIN meetings m ON m.id = e.meeting_id
                LEFT JOIN speakers spk ON spk.id = seg.speaker_id
                WHERE lower(e.content_md) LIKE ? ESCAPE '\\'
                ORDER BY m.started_at DESC, seg.start_ms ASC
                LIMIT ?
                """,
                (like_pattern, safe_limit),
            ).fetchall()

        hits: list[MeetingSearchHit] = []
        for row in utt_rows:
            hits.append(
                MeetingSearchHit(
                    meeting_id=str(row["meeting_id"]),
                    meeting_title=str(row["meeting_title"]),
                    started_at=str(row["started_at"]),
                    hit_type="utterance",
                    utterance_id=str(row["utterance_id"]),
                    segment_id=None,
                    speaker_name=str(row["speaker_name"]),
                    start_ms=int(row["start_ms"]),
                    snippet=_build_snippet(str(row["body"]), cleaned),
                )
            )
        for row in exp_rows:
            hits.append(
                MeetingSearchHit(
                    meeting_id=str(row["meeting_id"]),
                    meeting_title=str(row["meeting_title"]),
                    started_at=str(row["started_at"]),
                    hit_type="explanation",
                    utterance_id=None,
                    segment_id=str(row["segment_id"]),
                    speaker_name=str(row["speaker_name"]),
                    start_ms=int(row["start_ms"]),
                    snippet=_build_snippet(str(row["body"]), cleaned),
                )
            )

        hits.sort(key=lambda h: (h.started_at, -h.start_ms), reverse=True)
        return hits[:safe_limit]

    def delete_meeting_cascade(self, meeting_id: str) -> bool:
        """Delete a meeting and all dependent records in one atomic transaction."""
        with self._db.write_transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            if exists is None:
                return False
            if self._db.decision_memory:
                from .decision_memory_repo import delete_dependencies

                delete_dependencies(conn, meeting_id)
            # Wave 22 (CCR-024 §2.3 #5): explicitly delete action-item tables BEFORE utterances.
            conn.execute("DELETE FROM action_item_requests WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM action_item_suppressions WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM action_items WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM usage_records WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM summaries WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM meeting_qas WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM explanations WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM segments WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM utterances WHERE meeting_id = ?", (meeting_id,))
            cur = conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
            return cur.rowcount > 0

    def record_usage_if_meeting_exists(self, spec: UsageWriteSpec) -> UsageRecord | None:
        """Idempotently record usage only if its meeting still exists (zero billing after delete)."""
        with self._db.write_transaction() as conn:
            if spec.meeting_id is not None:
                mtg = conn.execute(
                    "SELECT 1 FROM meetings WHERE id = ?",
                    (spec.meeting_id,),
                ).fetchone()
                if mtg is None:
                    return None
            _insert_usage_in_conn(conn, spec)
            row = conn.execute(
                "SELECT * FROM usage_records WHERE id = ?",
                (spec.record_id,),
            ).fetchone()
            return _row_to_usage(row) if row is not None else None

    # ------------------------------------------------------------------
    # Wave 22 Structured Action Items (`action_items`, requests, suppressions)
    # ------------------------------------------------------------------

    @staticmethod
    def _build_action_item_filters(
        *,
        meeting_id: str | None,
        status: str,
        owner: str | None,
        q: str | None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if meeting_id is not None:
            cleaned_mid = meeting_id.strip()
            if cleaned_mid:
                clauses.append("a.meeting_id = ?")
                params.append(cleaned_mid)
        if status and status != "all":
            clauses.append("a.status = ?")
            params.append(status)
        if owner is not None:
            cleaned_owner = owner.strip()
            if cleaned_owner:
                clauses.append("a.owner_name = ?")
                params.append(cleaned_owner)
        if q is not None:
            cleaned_q = q.strip()
            if cleaned_q:
                pat = f"%{_escape_like(cleaned_q.lower())}%"
                clauses.append(
                    "(lower(a.title) LIKE ? ESCAPE '\\' "
                    "OR lower(a.due_text) LIKE ? ESCAPE '\\' "
                    "OR lower(m.title) LIKE ? ESCAPE '\\')"
                )
                params.extend((pat, pat, pat))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    @staticmethod
    def _check_meeting_writable(
        conn: sqlite3.Connection,
        meeting_id: str,
        *,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
    ) -> int:
        row = conn.execute(
            "SELECT status, action_revision FROM meetings WHERE id = ?",
            (meeting_id,),
        ).fetchone()
        if row is None:
            raise MeetingNotFoundRepoError(meeting_id)
        is_active_runtime = bool(
            is_meeting_active_fn is not None and is_meeting_active_fn(meeting_id)
        )
        if str(row["status"]) != "ended" or is_active_runtime:
            raise ActionItemConflictError("policy_conflict", meeting_active=True)
        return int(row["action_revision"])

    @staticmethod
    def _verify_owner_speaker_in_meeting(
        conn: sqlite3.Connection,
        meeting_id: str,
        owner_speaker_id: str,
    ) -> str:
        """Verify speaker genuinely spoke in this meeting and return authoritative speaker name."""
        row = conn.execute(
            """
            SELECT s.name
            FROM speakers s
            WHERE s.id = ?
              AND EXISTS (
                  SELECT 1 FROM utterances u
                  WHERE u.meeting_id = ? AND u.speaker_id = s.id
              )
            """,
            (owner_speaker_id, meeting_id),
        ).fetchone()
        if row is None:
            raise ActionItemValidationError("Owner speaker does not participate in this meeting")
        return str(row["name"])

    def get_meeting_action_revision(self, meeting_id: str) -> int | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT action_revision FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            return int(row["action_revision"]) if row is not None else None

    def list_meeting_action_items(self, meeting_id: str) -> tuple[int, list[ActionItemRecord]]:
        with self._db.connection() as conn:
            mtg = conn.execute(
                "SELECT action_revision FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            if mtg is None:
                raise MeetingNotFoundRepoError(meeting_id)
            rev = int(mtg["action_revision"])
            rows = conn.execute(
                """
                SELECT * FROM action_items
                WHERE meeting_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (meeting_id,),
            ).fetchall()
            return rev, [_row_to_action_item(r, action_revision=rev) for r in rows]

    def get_action_item(self, item_id: str) -> ActionItemRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT a.*, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE a.id = ?
                """,
                (item_id,),
            ).fetchone()
            return _row_to_action_item(row) if row is not None else None

    def list_action_items_filtered(
        self,
        *,
        meeting_id: str | None = None,
        status: str = "open",
        owner: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ActionItemWithMeetingRecord], int]:
        safe_limit = max(1, min(200, int(limit)))
        safe_offset = max(0, int(offset))
        where_sql, params = self._build_action_item_filters(
            meeting_id=meeting_id,
            status=status,
            owner=owner,
            q=q,
        )
        with self._db.connection() as conn:
            total_row = conn.execute(
                f"""
                SELECT COUNT(*) AS cnt
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                {where_sql}
                """,
                tuple(params),
            ).fetchone()
            total = int(total_row["cnt"]) if total_row is not None else 0
            if total == 0:
                return [], 0
            rows = conn.execute(
                f"""
                SELECT a.*, m.title AS meeting_title, m.started_at, m.source_mode, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                {where_sql}
                ORDER BY a.updated_at DESC, a.id ASC
                LIMIT ? OFFSET ?
                """,
                (*params, safe_limit, safe_offset),
            ).fetchall()
            return (
                [
                    ActionItemWithMeetingRecord(
                        item=_row_to_action_item(r),
                        meeting_title=str(r["meeting_title"]),
                        started_at=str(r["started_at"]),
                        source_mode=str(r["source_mode"]),
                    )
                    for r in rows
                ],
                total,
            )

    def export_action_items_filtered(
        self,
        *,
        meeting_id: str | None = None,
        status: str = "open",
        owner: str | None = None,
        q: str | None = None,
        max_rows: int = MAX_ACTION_ITEMS_EXPORT_ROWS,
    ) -> list[ActionItemWithMeetingRecord]:
        where_sql, params = self._build_action_item_filters(
            meeting_id=meeting_id,
            status=status,
            owner=owner,
            q=q,
        )
        with self._db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT a.*, m.title AS meeting_title, m.started_at, m.source_mode, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                {where_sql}
                ORDER BY a.updated_at DESC, a.id ASC
                LIMIT ?
                """,
                (*params, int(max_rows) + 1),
            ).fetchall()
            if len(rows) > max_rows:
                raise ExportLimitExceededError()
            return [
                ActionItemWithMeetingRecord(
                    item=_row_to_action_item(r),
                    meeting_title=str(r["meeting_title"]),
                    started_at=str(r["started_at"]),
                    source_mode=str(r["source_mode"]),
                )
                for r in rows
            ]

    def create_action_item_atomic(
        self,
        *,
        item_id: str,
        meeting_id: str,
        request_id: str,
        request_digest: str,
        expected_revision: int,
        owner_instance_id: str,
        title: str,
        owner_name: str,
        owner_speaker_id: str | None,
        due_text: str,
        priority: str,
        source_utterance_id: str | None,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
    ) -> ActionItemRecord:
        now_iso = utc_now_iso()
        now_ms = int(time.time() * 1000)
        with self._db.write_transaction() as conn:
            cur_rev = self._check_meeting_writable(
                conn, meeting_id, is_meeting_active_fn=is_meeting_active_fn
            )
            existing_req = conn.execute(
                "SELECT request_digest, state FROM action_item_requests WHERE meeting_id = ? AND request_id = ?",
                (meeting_id, request_id),
            ).fetchone()
            if existing_req is not None:
                if str(existing_req["request_digest"]) != request_digest:
                    raise ActionItemConflictError("policy_conflict", current_revision=cur_rev)
                raise ActionItemConflictError("already_processed", current_revision=cur_rev)
            if cur_rev != int(expected_revision):
                raise ActionItemConflictError("stale_revision", current_revision=cur_rev)

            resolved_owner_name = owner_name
            if owner_speaker_id is not None:
                auth_name = self._verify_owner_speaker_in_meeting(conn, meeting_id, owner_speaker_id)
                if resolved_owner_name and resolved_owner_name != auth_name:
                    raise ActionItemValidationError("Owner name conflicts with owner_speaker_id")
                resolved_owner_name = auth_name

            src_start_ms: int | None = None
            evidence_quote = ""
            evidence_status = "unverified"
            if source_utterance_id is not None:
                utt = conn.execute(
                    "SELECT text, start_ms FROM utterances WHERE id = ? AND meeting_id = ?",
                    (source_utterance_id, meeting_id),
                ).fetchone()
                if utt is None:
                    raise ActionItemValidationError("Referenced utterance does not belong to this meeting")
                utt_text = str(utt["text"])
                if not _strip_unicode_ws(utt_text):
                    raise ActionItemValidationError("Referenced utterance text must not be blank")
                # Pure contiguous prefix <= 400 chars without appending "..." (REV-L-02).
                prefix = utt_text[:MAX_ACTION_ITEM_QUOTE_CHARS]
                if not _strip_unicode_ws(prefix):
                    raise ActionItemValidationError("Referenced utterance prefix must not be blank")
                src_start_ms = int(utt["start_ms"])
                evidence_quote = prefix
                evidence_status = "verified"

            try:
                conn.execute(
                    """
                    INSERT INTO action_items (
                        id, meeting_id, title, owner_speaker_id, owner_name, due_text,
                        priority, status, source_utterance_id, source_start_ms,
                        evidence_quote, evidence_status, origin, edited_by_user,
                        model, provider, is_mock, identity_key, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, 'manual', 1, '', 'manual', 0, NULL, ?, ?)
                    """,
                    (
                        item_id,
                        meeting_id,
                        title,
                        owner_speaker_id,
                        resolved_owner_name,
                        due_text,
                        priority,
                        source_utterance_id,
                        src_start_ms,
                        evidence_quote,
                        evidence_status,
                        now_iso,
                        now_iso,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ActionItemValidationError("Invalid action item constraints") from exc

            conn.execute(
                """
                INSERT INTO action_item_requests (
                    meeting_id, request_id, operation, run_id, request_digest,
                    state, owner_instance_id, created_at_ms, lease_expires_at_ms
                )
                VALUES (?, ?, 'create', ?, ?, 'committed', ?, ?, ?)
                """,
                (meeting_id, request_id, item_id, request_digest, owner_instance_id, now_ms, now_ms),
            )
            row = conn.execute(
                """
                SELECT a.*, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE a.id = ?
                """,
                (item_id,),
            ).fetchone()
            assert row is not None
            return _row_to_action_item(row)

    def update_action_item_atomic(
        self,
        *,
        item_id: str,
        expected_revision: int,
        updates: dict[str, Any],
        is_meeting_active_fn: Callable[[str], bool] | None = None,
    ) -> ActionItemRecord | None:
        now_iso = utc_now_iso()
        with self._db.write_transaction() as conn:
            existing = conn.execute(
                """
                SELECT a.*, m.status AS meeting_status, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE a.id = ?
                """,
                (item_id,),
            ).fetchone()
            if existing is None:
                return None

            meeting_id = str(existing["meeting_id"])
            cur_rev = int(existing["action_revision"])
            is_active = bool(is_meeting_active_fn is not None and is_meeting_active_fn(meeting_id))
            if str(existing["meeting_status"]) != "ended" or is_active:
                raise ActionItemConflictError("policy_conflict", current_revision=cur_rev, meeting_active=True)
            if cur_rev != int(expected_revision):
                raise ActionItemConflictError("stale_revision", current_revision=cur_rev)

            new_title = updates.get("title", str(existing["title"]))
            new_due = updates.get("due_text", str(existing["due_text"]))
            new_priority = updates.get("priority", str(existing["priority"]))
            new_status = updates.get("status", str(existing["status"]))

            cur_spk = str(existing["owner_speaker_id"]) if existing["owner_speaker_id"] is not None else None
            cur_name = str(existing["owner_name"])
            has_spk_key = "owner_speaker_id" in updates
            has_name_key = "owner_name" in updates
            new_spk = updates["owner_speaker_id"] if has_spk_key else cur_spk
            new_name = updates["owner_name"] if has_name_key else cur_name

            if new_spk is not None and (has_spk_key or has_name_key):
                auth_name = self._verify_owner_speaker_in_meeting(conn, meeting_id, new_spk)
                if has_name_key and new_name and new_name != auth_name:
                    raise ActionItemValidationError("Owner name conflicts with owner_speaker_id")
                if not new_name:
                    new_name = auth_name
                elif new_name != auth_name:
                    raise ActionItemValidationError("Owner name conflicts with owner_speaker_id")
            elif has_spk_key and new_spk is None and not has_name_key:
                # Clearing speaker ID keeps existing owner_name snapshot unless caller passed owner_name.
                new_name = cur_name

            changed_fact = (
                new_title != str(existing["title"])
                or new_name != cur_name
                or new_spk != cur_spk
                or new_due != str(existing["due_text"])
            )
            changed_any = (
                changed_fact
                or new_priority != str(existing["priority"])
                or new_status != str(existing["status"])
            )
            if not changed_any:
                return _row_to_action_item(existing)

            # [REV-H-05] Substantive edits deterministically downgrade evidence_status to 'unverified'
            # without calling LLM, keeping valid source_utterance_id for original-quote navigation.
            new_ev_status = "unverified" if changed_fact else str(existing["evidence_status"])
            try:
                conn.execute(
                    """
                    UPDATE action_items
                    SET title = ?, owner_speaker_id = ?, owner_name = ?,
                        due_text = ?, priority = ?, status = ?,
                        evidence_status = ?, edited_by_user = 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_title,
                        new_spk,
                        new_name,
                        new_due,
                        new_priority,
                        new_status,
                        new_ev_status,
                        now_iso,
                        item_id,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ActionItemValidationError("Invalid action item update") from exc

            row = conn.execute(
                """
                SELECT a.*, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE a.id = ?
                """,
                (item_id,),
            ).fetchone()
            assert row is not None
            return _row_to_action_item(row)

    def delete_action_item_atomic(
        self,
        *,
        item_id: str,
        expected_revision: int,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
    ) -> tuple[str, int] | None:
        """Delete one action item, persisting minimal suppression key (D-7 A). Returns `(id, new_rev)`."""
        with self._db.write_transaction() as conn:
            existing = conn.execute(
                """
                SELECT a.id, a.meeting_id, a.identity_key, m.status AS meeting_status, m.action_revision
                FROM action_items a
                INNER JOIN meetings m ON m.id = a.meeting_id
                WHERE a.id = ?
                """,
                (item_id,),
            ).fetchone()
            if existing is None:
                return None

            meeting_id = str(existing["meeting_id"])
            cur_rev = int(existing["action_revision"])
            is_active = bool(is_meeting_active_fn is not None and is_meeting_active_fn(meeting_id))
            if str(existing["meeting_status"]) != "ended" or is_active:
                raise ActionItemConflictError("policy_conflict", current_revision=cur_rev, meeting_active=True)
            if cur_rev != int(expected_revision):
                raise ActionItemConflictError("stale_revision", current_revision=cur_rev)

            ident = existing["identity_key"]
            if ident is not None and str(ident):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO action_item_suppressions (meeting_id, identity_key)
                    VALUES (?, ?)
                    """,
                    (meeting_id, str(ident)),
                )
            conn.execute("DELETE FROM action_items WHERE id = ?", (item_id,))
            mtg_row = conn.execute(
                "SELECT action_revision FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            return item_id, int(mtg_row["action_revision"]) if mtg_row is not None else cur_rev + 1

    # ------------------------------------------------------------------
    # Extract Request Leases & Single-Flight State (`[NEW-B-01]`)
    # ------------------------------------------------------------------

    def register_extract_leader_or_joiner(
        self,
        *,
        meeting_id: str,
        request_id: str,
        request_digest: str,
        expected_revision: int,
        run_id: str,
        owner_instance_id: str,
        lease_ttl_ms: int,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
        is_instance_alive_fn: Callable[[str], bool] | None = None,
        now_ms: int | None = None,
    ) -> ExtractAdmissionResult:
        """Atomically admit an extract leader (`pending`) or same-process joiner (`joined`).

        - Expired leases (`lease_expires_at_ms < now_ms`) or confirmed-dead local instances
          transition ALL `('pending','joined')` rows for that expired `(meeting_id, run_id)`
          to `'unknown'` atomically without touching any active instance's rows.
        - Cross-process requests (`owner_instance_id` mismatch) NEVER insert `'joined'`
          and fail with `ActionItemConflictError("inflight_conflict")`.
        """
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        clamped_ttl = min(max(1_000, int(lease_ttl_ms)), MAX_ACTION_EXTRACT_LEASE_MS)
        expires_at = ts + clamped_ttl
        with self._db.write_transaction() as conn:
            cur_rev = self._check_meeting_writable(
                conn, meeting_id, is_meeting_active_fn=is_meeting_active_fn
            )
            # Reclaim expired or confirmed-dead local leader runs before checking active state.
            active_leaders = conn.execute(
                """
                SELECT run_id, owner_instance_id, lease_expires_at_ms
                FROM action_item_requests
                WHERE meeting_id = ? AND operation = 'extract' AND state = 'pending'
                """,
                (meeting_id,),
            ).fetchall()
            for ldr in active_leaders:
                ldr_inst = str(ldr["owner_instance_id"])
                ldr_exp = int(ldr["lease_expires_at_ms"])
                dead_local = (
                    is_instance_alive_fn is not None and not bool(is_instance_alive_fn(ldr_inst))
                )
                if ldr_exp < ts or dead_local:
                    conn.execute(
                        """
                        UPDATE action_item_requests
                        SET state = 'unknown'
                        WHERE meeting_id = ? AND run_id = ? AND state IN ('pending', 'joined')
                        """,
                        (meeting_id, str(ldr["run_id"])),
                    )

            existing_req = conn.execute(
                """
                SELECT request_digest, state
                FROM action_item_requests
                WHERE meeting_id = ? AND request_id = ?
                """,
                (meeting_id, request_id),
            ).fetchone()
            if existing_req is not None:
                if str(existing_req["request_digest"]) != request_digest:
                    raise ActionItemConflictError("policy_conflict", current_revision=cur_rev)
                st = str(existing_req["state"])
                if st in ("committed", "failed", "unknown"):
                    raise ActionItemConflictError("already_processed", current_revision=cur_rev)
                raise ActionItemConflictError("inflight_conflict", current_revision=cur_rev)

            if cur_rev != int(expected_revision):
                raise ActionItemConflictError("stale_revision", current_revision=cur_rev)

            live_leader = conn.execute(
                """
                SELECT run_id, request_digest, owner_instance_id, lease_expires_at_ms
                FROM action_item_requests
                WHERE meeting_id = ? AND operation = 'extract' AND state = 'pending'
                """,
                (meeting_id,),
            ).fetchone()
            if live_leader is not None:
                if (
                    str(live_leader["owner_instance_id"]) == owner_instance_id
                    and str(live_leader["request_digest"]) == request_digest
                ):
                    ldr_run_id = str(live_leader["run_id"])
                    ldr_exp = int(live_leader["lease_expires_at_ms"])
                    conn.execute(
                        """
                        INSERT INTO action_item_requests (
                            meeting_id, request_id, operation, run_id, request_digest,
                            state, owner_instance_id, created_at_ms, lease_expires_at_ms
                        )
                        VALUES (?, ?, 'extract', ?, ?, 'joined', ?, ?, ?)
                        """,
                        (meeting_id, request_id, ldr_run_id, request_digest, owner_instance_id, ts, ldr_exp),
                    )
                    return ExtractAdmissionResult(
                        role="joiner",
                        run_id=ldr_run_id,
                        owner_instance_id=owner_instance_id,
                        lease_expires_at_ms=ldr_exp,
                    )
                raise ActionItemConflictError("inflight_conflict", current_revision=cur_rev)

            try:
                conn.execute(
                    """
                    INSERT INTO action_item_requests (
                        meeting_id, request_id, operation, run_id, request_digest,
                        state, owner_instance_id, created_at_ms, lease_expires_at_ms
                    )
                    VALUES (?, ?, 'extract', ?, ?, 'pending', ?, ?, ?)
                    """,
                    (meeting_id, request_id, run_id, request_digest, owner_instance_id, ts, expires_at),
                )
            except sqlite3.IntegrityError as exc:
                raise ActionItemConflictError("inflight_conflict", current_revision=cur_rev) from exc

            return ExtractAdmissionResult(
                role="leader",
                run_id=run_id,
                owner_instance_id=owner_instance_id,
                lease_expires_at_ms=expires_at,
            )

    def renew_extract_lease(
        self,
        *,
        meeting_id: str,
        run_id: str,
        owner_instance_id: str,
        lease_expires_at_ms: int,
    ) -> bool:
        with self._db.write_transaction() as conn:
            cur = conn.execute(
                """
                UPDATE action_item_requests
                SET lease_expires_at_ms = ?
                WHERE meeting_id = ? AND run_id = ? AND owner_instance_id = ?
                  AND state IN ('pending', 'joined')
                """,
                (int(lease_expires_at_ms), meeting_id, run_id, owner_instance_id),
            )
            return cur.rowcount > 0

    def list_suppressions(self, meeting_id: str) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT identity_key FROM action_item_suppressions WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchall()
            return {str(r["identity_key"]) for r in rows}

    def finalize_extract_commit_atomic(
        self,
        *,
        meeting_id: str,
        run_id: str,
        expected_revision: int,
        expected_input_digest: str,
        compute_input_digest_fn: Callable[[sqlite3.Connection, str], str],
        replace_mode: str,
        has_unverified: bool,
        outcome: str,
        rows_to_insert: Sequence[ActionItemWriteSpec],
        rows_to_update: Sequence[ActionItemWriteSpec],
        ids_to_delete: Sequence[str],
        clear_suppressions: bool,
        usage_spec: UsageWriteSpec | None,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
    ) -> tuple[int, list[ActionItemRecord]]:
        """Atomically re-verify CAS/snapshot, apply action-item diff, close leader+joiners, bill usage."""
        with self._db.write_transaction() as conn:
            cur_rev = self._check_meeting_writable(
                conn, meeting_id, is_meeting_active_fn=is_meeting_active_fn
            )
            if cur_rev != int(expected_revision):
                raise ActionItemConflictError("stale_revision", current_revision=cur_rev)
            actual_digest = compute_input_digest_fn(conn, meeting_id)
            if actual_digest != expected_input_digest:
                raise ActionItemConflictError("stale_input", current_revision=cur_rev)

            if outcome != "empty":
                if replace_mode == "replace_all":
                    if has_unverified:
                        raise ActionItemConflictError("replace_not_eligible", current_revision=cur_rev)
                    conn.execute("DELETE FROM action_items WHERE meeting_id = ?", (meeting_id,))
                    if clear_suppressions:
                        conn.execute(
                            "DELETE FROM action_item_suppressions WHERE meeting_id = ?",
                            (meeting_id,),
                        )
                else:
                    for item_id in ids_to_delete:
                        conn.execute(
                            """
                            DELETE FROM action_items
                            WHERE id = ? AND meeting_id = ? AND origin = 'ai' AND edited_by_user = 0
                            """,
                            (item_id, meeting_id),
                        )

                for spec in rows_to_update:
                    conn.execute(
                        """
                        UPDATE action_items
                        SET title = ?, owner_speaker_id = ?, owner_name = ?,
                            due_text = ?, priority = ?,
                            source_utterance_id = ?, source_start_ms = ?,
                            evidence_quote = ?, evidence_status = ?,
                            model = ?, provider = ?, is_mock = ?,
                            updated_at = ?
                        WHERE id = ? AND meeting_id = ? AND origin = 'ai' AND edited_by_user = 0
                        """,
                        (
                            spec.title,
                            spec.owner_speaker_id,
                            spec.owner_name,
                            spec.due_text,
                            spec.priority,
                            spec.source_utterance_id,
                            spec.source_start_ms,
                            spec.evidence_quote,
                            spec.evidence_status,
                            spec.model,
                            spec.provider,
                            1 if spec.is_mock else 0,
                            spec.updated_at,
                            spec.id,
                            meeting_id,
                        ),
                    )
                for spec in rows_to_insert:
                    conn.execute(
                        """
                        INSERT INTO action_items (
                            id, meeting_id, title, owner_speaker_id, owner_name, due_text,
                            priority, status, source_utterance_id, source_start_ms,
                            evidence_quote, evidence_status, origin, edited_by_user,
                            model, provider, is_mock, identity_key, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            spec.id,
                            meeting_id,
                            spec.title,
                            spec.owner_speaker_id,
                            spec.owner_name,
                            spec.due_text,
                            spec.priority,
                            spec.status,
                            spec.source_utterance_id,
                            spec.source_start_ms,
                            spec.evidence_quote,
                            spec.evidence_status,
                            spec.origin,
                            1 if spec.edited_by_user else 0,
                            spec.model,
                            spec.provider,
                            1 if spec.is_mock else 0,
                            spec.identity_key,
                            spec.created_at,
                            spec.updated_at,
                        ),
                    )

            conn.execute(
                """
                UPDATE action_item_requests
                SET state = 'committed'
                WHERE meeting_id = ? AND run_id = ? AND state IN ('pending', 'joined')
                """,
                (meeting_id, run_id),
            )
            if usage_spec is not None:
                _insert_usage_in_conn(conn, usage_spec)

            mtg_row = conn.execute(
                "SELECT action_revision FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            final_rev = int(mtg_row["action_revision"]) if mtg_row is not None else cur_rev
            rows = conn.execute(
                """
                SELECT * FROM action_items
                WHERE meeting_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (meeting_id,),
            ).fetchall()
            return final_rev, [_row_to_action_item(r, action_revision=final_rev) for r in rows]

    def finalize_extract_terminal(
        self,
        *,
        meeting_id: str,
        run_id: str,
        state: str = "failed",
        usage_spec: UsageWriteSpec | None = None,
    ) -> None:
        """Close all leader+joiner rows as failed/unknown and idempotently record known usage if meeting exists."""
        final_state = state if state in ("failed", "unknown") else "failed"
        with self._db.write_transaction() as conn:
            mtg = conn.execute(
                "SELECT 1 FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            if mtg is None:
                return
            conn.execute(
                """
                UPDATE action_item_requests
                SET state = ?
                WHERE meeting_id = ? AND run_id = ? AND state IN ('pending', 'joined')
                """,
                (final_state, meeting_id, run_id),
            )
            if usage_spec is not None:
                _insert_usage_in_conn(conn, usage_spec)

    def finalize_extract_terminal_request(
        self,
        *,
        meeting_id: str,
        request_id: str,
        state: str = "failed",
    ) -> None:
        """Close a single joiner request row if it could not attach to an in-memory task."""
        final_state = state if state in ("failed", "unknown") else "failed"
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                UPDATE action_item_requests
                SET state = ?
                WHERE meeting_id = ? AND request_id = ? AND state = 'joined'
                """,
                (final_state, meeting_id, request_id),
            )

    # ------------------------------------------------------------------
    # Glossary Terms (`kb_terms`)
    # ------------------------------------------------------------------

    def get_chunk_source_meta(self, chunk_id: str) -> tuple[str, str, str, str] | None:
        """Return `(kb_id, doc_id, doc_name, heading_path)` for a chunk, or None."""
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    c.kb_id,
                    c.doc_id,
                    d.filename AS doc_name,
                    c.heading_path
                FROM kb_chunks c
                INNER JOIN kb_documents d ON d.id = c.doc_id
                WHERE c.id = ?
                """,
                (chunk_id,),
            ).fetchone()
            if row is None:
                return None
            return (
                str(row["kb_id"]),
                str(row["doc_id"]),
                str(row["doc_name"]),
                str(row["heading_path"]),
            )

    def list_terms(self, kb_id: str) -> list[KBTermRecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM kb_terms
                WHERE kb_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (kb_id,),
            ).fetchall()
            return [_row_to_term(row) for row in rows]

    def get_term(self, term_id: str) -> KBTermRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM kb_terms WHERE id = ?",
                (term_id,),
            ).fetchone()
            return _row_to_term(row) if row is not None else None

    def create_term(
        self,
        *,
        term_id: str,
        kb_id: str,
        term: str,
        definition: str,
        source_chunk_id: str | None = None,
        source_doc_id: str | None = None,
        source_doc_name: str = "",
        source_heading_path: str = "",
    ) -> KBTermRecord:
        now = utc_now_iso()
        cleaned_term = term.strip()
        try:
            with self._db.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO kb_terms (
                        id, kb_id, term, definition,
                        source_chunk_id, source_doc_id, source_doc_name, source_heading_path,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        term_id,
                        kb_id,
                        cleaned_term,
                        definition.strip(),
                        source_chunk_id,
                        source_doc_id,
                        source_doc_name,
                        source_heading_path,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM kb_terms WHERE id = ?",
                    (term_id,),
                ).fetchone()
                assert row is not None
                return _row_to_term(row)
        except sqlite3.IntegrityError as exc:
            raise TermConflictError(kb_id=kb_id, term=cleaned_term) from exc

    def update_term(
        self,
        term_id: str,
        *,
        term: str | None = None,
        definition: str | None = None,
    ) -> KBTermRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            existing = conn.execute(
                "SELECT * FROM kb_terms WHERE id = ?",
                (term_id,),
            ).fetchone()
            if existing is None:
                return None

            kb_id = str(existing["kb_id"])
            updates: list[str] = []
            params: list[Any] = []
            new_term_val = str(existing["term"])
            if term is not None:
                new_term_val = term.strip()
                updates.append("term = ?")
                params.append(new_term_val)
            if definition is not None:
                updates.append("definition = ?")
                params.append(definition.strip())
            updates.append("updated_at = ?")
            params.append(now)
            params.append(term_id)

            try:
                conn.execute(
                    f"UPDATE kb_terms SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
            except sqlite3.IntegrityError as exc:
                raise TermConflictError(kb_id=kb_id, term=new_term_val) from exc

            row = conn.execute(
                "SELECT * FROM kb_terms WHERE id = ?",
                (term_id,),
            ).fetchone()
            return _row_to_term(row) if row is not None else None

    def delete_term(self, term_id: str) -> bool:
        with self._db.connection() as conn:
            cur = conn.execute("DELETE FROM kb_terms WHERE id = ?", (term_id,))
            return cur.rowcount > 0

    def list_active_terms(self, kb_ids: Sequence[str] | None = None) -> list[KBTermRecord]:
        with self._db.connection() as conn:
            if kb_ids:
                cleaned_ids = [kid.strip() for kid in kb_ids if kid and kid.strip()]
                if not cleaned_ids:
                    return []
                placeholders = ", ".join("?" for _ in cleaned_ids)
                rows = conn.execute(
                    f"""
                    SELECT t.*
                    FROM kb_terms t
                    INNER JOIN knowledge_bases kb ON kb.id = t.kb_id
                    WHERE t.kb_id IN ({placeholders})
                    ORDER BY t.created_at ASC, t.rowid ASC
                    """,
                    tuple(cleaned_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT t.*
                    FROM kb_terms t
                    INNER JOIN knowledge_bases kb ON kb.id = t.kb_id
                    WHERE kb.enabled = 1
                    ORDER BY t.created_at ASC, t.rowid ASC
                    """
                ).fetchall()
            return [_row_to_term(row) for row in rows]

    # ------------------------------------------------------------------
    # Usage Records (`usage_records`)
    # ------------------------------------------------------------------

    def record_usage(
        self,
        *,
        record_id: str,
        meeting_id: str | None,
        kind: str,
        provider: str,
        model: str,
        is_mock: bool,
        audio_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_cny: float = 0.0,
        created_at: str | None = None,
    ) -> UsageRecord:
        now = created_at or utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO usage_records (
                    id, meeting_id, kind, provider, model, is_mock,
                    audio_ms, input_tokens, output_tokens, estimated_cost_cny, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    meeting_id,
                    kind,
                    provider,
                    model,
                    1 if is_mock else 0,
                    max(0, int(audio_ms)),
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    float(estimated_cost_cny),
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM usage_records WHERE id = ?",
                (record_id,),
            ).fetchone()
            assert row is not None
            return _row_to_usage(row)

    def get_meeting_usage_summary(self, meeting_id: str) -> MeetingUsageSummary:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN kind = 'asr' THEN audio_ms ELSE 0 END), 0) AS asr_ms,
                    COALESCE(SUM(CASE WHEN kind = 'llm' THEN input_tokens ELSE 0 END), 0) AS llm_in,
                    COALESCE(SUM(CASE WHEN kind = 'llm' THEN output_tokens ELSE 0 END), 0) AS llm_out,
                    COALESCE(SUM(CASE WHEN kind = 'embedding' THEN input_tokens + output_tokens ELSE 0 END), 0) AS emb_tok,
                    COALESCE(SUM(CASE WHEN is_mock = 0 THEN estimated_cost_cny ELSE 0.0 END), 0.0) AS cost_cny,
                    COALESCE(MAX(CASE WHEN is_mock = 1 THEN 1 ELSE 0 END), 0) AS has_mock
                FROM usage_records
                WHERE meeting_id = ?
                """,
                (meeting_id,),
            ).fetchone()
            assert row is not None
            return MeetingUsageSummary(
                meeting_id=meeting_id,
                asr_duration_s=round(int(row["asr_ms"]) / 1000.0, 2),
                llm_input_tokens=int(row["llm_in"]),
                llm_output_tokens=int(row["llm_out"]),
                embedding_tokens=int(row["emb_tok"]),
                estimated_cost_cny=round(float(row["cost_cny"]), 6),
                has_mock_usage=bool(row["has_mock"]),
            )

    def get_total_usage_summary(self) -> TotalUsageSummary:
        with self._db.connection() as conn:
            mtg_row = conn.execute("SELECT COUNT(*) AS cnt FROM meetings").fetchone()
            meeting_count = int(mtg_row["cnt"]) if mtg_row is not None else 0

            row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN kind = 'asr' THEN audio_ms ELSE 0 END), 0) AS asr_ms,
                    COALESCE(SUM(CASE WHEN kind = 'llm' THEN input_tokens ELSE 0 END), 0) AS llm_in,
                    COALESCE(SUM(CASE WHEN kind = 'llm' THEN output_tokens ELSE 0 END), 0) AS llm_out,
                    COALESCE(SUM(CASE WHEN kind = 'embedding' THEN input_tokens + output_tokens ELSE 0 END), 0) AS emb_tok,
                    COALESCE(SUM(CASE WHEN is_mock = 0 THEN estimated_cost_cny ELSE 0.0 END), 0.0) AS cost_cny,
                    COALESCE(MAX(CASE WHEN is_mock = 1 THEN 1 ELSE 0 END), 0) AS has_mock
                FROM usage_records
                """
            ).fetchone()
            assert row is not None
            return TotalUsageSummary(
                meeting_count=meeting_count,
                asr_duration_s=round(int(row["asr_ms"]) / 1000.0, 2),
                llm_input_tokens=int(row["llm_in"]),
                llm_output_tokens=int(row["llm_out"]),
                embedding_tokens=int(row["emb_tok"]),
                estimated_cost_cny=round(float(row["cost_cny"]), 6),
                has_mock_usage=bool(row["has_mock"]),
            )

    def get_usage_by_provider(
        self,
        *,
        start_iso: str | None = None,
        end_iso: str | None = None,
        include_mock: bool = False,
    ) -> list[ProviderUsageRow]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_mock:
            clauses.append("is_mock = 0")
        if start_iso is not None:
            clauses.append("created_at >= ?")
            params.append(start_iso)
        if end_iso is not None:
            clauses.append("created_at < ?")
            params.append(end_iso)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                kind,
                provider,
                model,
                is_mock,
                COUNT(*) AS record_count,
                COALESCE(SUM(CASE WHEN kind = 'asr' THEN audio_ms ELSE 0 END), 0) AS audio_ms,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(CASE WHEN is_mock = 0 THEN estimated_cost_cny ELSE 0.0 END), 0.0) AS cost_cny
            FROM usage_records
            {where_sql}
            GROUP BY kind, provider, model, is_mock
            ORDER BY is_mock ASC, cost_cny DESC, record_count DESC, kind ASC, provider ASC, model ASC
        """
        with self._db.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [
                ProviderUsageRow(
                    kind=str(row["kind"]),
                    provider=str(row["provider"]),
                    model=str(row["model"]),
                    is_mock=bool(row["is_mock"]),
                    record_count=int(row["record_count"]),
                    audio_ms=int(row["audio_ms"]),
                    input_tokens=int(row["input_tokens"]),
                    output_tokens=int(row["output_tokens"]),
                    estimated_cost_cny=0.0 if bool(row["is_mock"]) else round(float(row["cost_cny"]), 6),
                )
                for row in rows
            ]

    def get_daily_usage_rows(
        self,
        *,
        start_iso: str,
        end_iso: str,
        tz_offset_minutes: int = 0,
        include_mock: bool = False,
    ) -> dict[str, DailyUsageRow]:
        clauses = ["created_at >= ?", "created_at < ?"]
        params: list[Any] = [start_iso, end_iso]
        if not include_mock:
            clauses.append("is_mock = 0")

        offset_mod = f"{int(tz_offset_minutes):+d} minutes"
        where_sql = " AND ".join(clauses)
        sql = f"""
            SELECT
                date(created_at, ?) AS local_date,
                COALESCE(SUM(CASE WHEN kind = 'asr' THEN audio_ms ELSE 0 END), 0) AS asr_ms,
                COALESCE(SUM(CASE WHEN kind = 'llm' THEN input_tokens ELSE 0 END), 0) AS llm_in,
                COALESCE(SUM(CASE WHEN kind = 'llm' THEN output_tokens ELSE 0 END), 0) AS llm_out,
                COALESCE(SUM(CASE WHEN kind = 'embedding' THEN input_tokens + output_tokens ELSE 0 END), 0) AS emb_tok,
                COALESCE(SUM(CASE WHEN is_mock = 0 THEN estimated_cost_cny ELSE 0.0 END), 0.0) AS cost_cny,
                COALESCE(MAX(CASE WHEN is_mock = 1 THEN 1 ELSE 0 END), 0) AS has_mock
            FROM usage_records
            WHERE {where_sql}
            GROUP BY local_date
            ORDER BY local_date ASC
        """
        with self._db.connection() as conn:
            rows = conn.execute(sql, (offset_mod, *params)).fetchall()
            out: dict[str, DailyUsageRow] = {}
            for row in rows:
                local_date = row["local_date"]
                if local_date is None:
                    continue
                date_str = str(local_date)
                out[date_str] = DailyUsageRow(
                    date=date_str,
                    asr_audio_ms=int(row["asr_ms"]),
                    llm_input_tokens=int(row["llm_in"]),
                    llm_output_tokens=int(row["llm_out"]),
                    embedding_tokens=int(row["emb_tok"]),
                    estimated_cost_cny=round(float(row["cost_cny"]), 6),
                    has_mock_usage=bool(row["has_mock"]),
                )
            return out
