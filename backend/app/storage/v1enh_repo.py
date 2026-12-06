"""SQLite repository for M5 Summaries, History Search, Glossary Terms & Usage (Contract 05 §2)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.storage.database import Database, utc_now_iso


class TermConflictError(Exception):
    """Raised when a duplicate term (case-insensitive) exists in the same knowledge base."""

    def __init__(self, kb_id: str, term: str) -> None:
        super().__init__(f"Term {term!r} already exists in knowledge base {kb_id!r}")
        self.kb_id = kb_id
        self.term = term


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
    return SummaryRecord(
        meeting_id=str(row["meeting_id"]),
        content_md=str(row["content_md"]),
        model=str(row["model"]),
        provider=str(row["provider"]),
        is_mock=bool(row["is_mock"]),
        used_map_reduce=bool(row["used_map_reduce"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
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
    ) -> SummaryRecord:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO summaries (
                    meeting_id, content_md, model, provider, is_mock,
                    used_map_reduce, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(meeting_id) DO UPDATE SET
                    content_md = excluded.content_md,
                    model = excluded.model,
                    provider = excluded.provider,
                    is_mock = excluded.is_mock,
                    used_map_reduce = excluded.used_map_reduce,
                    updated_at = excluded.updated_at
                """,
                (
                    meeting_id,
                    content_md,
                    model,
                    provider,
                    1 if is_mock else 0,
                    1 if used_map_reduce else 0,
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

    def update_summary_content(self, meeting_id: str, content_md: str) -> SummaryRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE summaries SET content_md = ?, updated_at = ? WHERE meeting_id = ?",
                (content_md, now, meeting_id),
            )
            if cur.rowcount == 0:
                return None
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
        with self._db.connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM meetings WHERE id = ?",
                (meeting_id,),
            ).fetchone()
            if exists is None:
                return False
            conn.execute("DELETE FROM usage_records WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM summaries WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM meeting_qas WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM explanations WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM segments WHERE meeting_id = ?", (meeting_id,))
            conn.execute("DELETE FROM utterances WHERE meeting_id = ?", (meeting_id,))
            cur = conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
            return cur.rowcount > 0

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
