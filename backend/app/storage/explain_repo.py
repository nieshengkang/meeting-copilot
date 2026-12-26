"""SQLite repository for Semantic Segments, RAG Explanations, and Follow-up Q&As (Contract 04 §2)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.storage.database import Database, utc_now_iso


@dataclass(frozen=True)
class CitationRecord:
    citation_index: int
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    snippet: str
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "citation_index": self.citation_index,
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "kb_id": self.kb_id,
            "doc_name": self.doc_name,
            "version": self.version,
            "heading_path": self.heading_path,
            "snippet": self.snippet,
            "score": self.score,
        }


@dataclass(frozen=True)
class ExplanationRecord:
    segment_id: str
    meeting_id: str
    verbosity: str
    talk_md: str
    logic_md: str
    relation_md: str
    questions_md: str
    content_md: str
    citations: list[CitationRecord]
    model: str
    provider: str
    is_mock: bool
    used_fallback: bool
    latency_ms: int
    feedback: int
    error_message: str | None
    updated_at: str


@dataclass(frozen=True)
class SegmentRecord:
    segment_id: str
    meeting_id: str
    seq_num: int
    speaker_id: str
    speaker_name: str
    speaker_color: str
    start_ms: int
    end_ms: int
    raw_text: str
    utterance_ids: list[str]
    is_merged: bool
    status: str
    created_at: str
    explanation: ExplanationRecord | None = None


@dataclass(frozen=True)
class MeetingQARecord:
    ask_id: str
    meeting_id: str
    segment_id: str | None
    selected_text: str | None
    question: str
    answer_md: str
    citations: list[CitationRecord]
    model: str
    provider: str
    is_mock: bool
    status: str
    error_message: str | None
    created_at: str


def _parse_str_list(raw: str) -> list[str]:
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [str(item) for item in loaded]
    except json.JSONDecodeError:
        pass
    return []


def _parse_citations(raw: str) -> list[CitationRecord]:
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            items: list[CitationRecord] = []
            for idx, entry in enumerate(loaded, start=1):
                if not isinstance(entry, dict):
                    continue
                items.append(
                    CitationRecord(
                        citation_index=int(entry.get("citation_index", idx)),
                        chunk_id=str(entry.get("chunk_id", "")),
                        doc_id=str(entry.get("doc_id", "")),
                        kb_id=str(entry.get("kb_id", "")),
                        doc_name=str(entry.get("doc_name", "")),
                        version=str(entry.get("version", "")),
                        heading_path=str(entry.get("heading_path", "")),
                        snippet=str(entry.get("snippet", "")),
                        score=float(entry.get("score", 0.0)),
                    )
                )
            return items
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return []


def _serialize_citations(citations: Sequence[CitationRecord]) -> str:
    return json.dumps(
        [c.to_dict() for c in citations],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _row_to_explanation(row: Any) -> ExplanationRecord:
    err_val = row["error_message"]
    return ExplanationRecord(
        segment_id=str(row["segment_id"]),
        meeting_id=str(row["meeting_id"]),
        verbosity=str(row["verbosity"]),
        talk_md=str(row["talk_md"]),
        logic_md=str(row["logic_md"]),
        relation_md=str(row["relation_md"]),
        questions_md=str(row["questions_md"]),
        content_md=str(row["content_md"]),
        citations=_parse_citations(str(row["citations_json"])),
        model=str(row["model"]),
        provider=str(row["provider"]),
        is_mock=bool(row["is_mock"]),
        used_fallback=bool(row["used_fallback"]),
        latency_ms=int(row["latency_ms"]),
        feedback=int(row["feedback"]),
        error_message=str(err_val) if err_val is not None else None,
        updated_at=str(row["updated_at"]),
    )


def _row_to_segment(row: Any, explanation: ExplanationRecord | None = None) -> SegmentRecord:
    return SegmentRecord(
        segment_id=str(row["id"]),
        meeting_id=str(row["meeting_id"]),
        seq_num=int(row["seq_num"]),
        speaker_id=str(row["speaker_id"]),
        speaker_name=str(row["speaker_name"]),
        speaker_color=str(row["speaker_color"]),
        start_ms=int(row["start_ms"]),
        end_ms=int(row["end_ms"]),
        raw_text=str(row["raw_text"]),
        utterance_ids=_parse_str_list(str(row["utterance_ids_json"])),
        is_merged=bool(row["is_merged"]),
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        explanation=explanation,
    )


def _row_to_qa(row: Any) -> MeetingQARecord:
    seg_id = row["segment_id"]
    sel_txt = row["selected_text"]
    err_val = row["error_message"]
    return MeetingQARecord(
        ask_id=str(row["id"]),
        meeting_id=str(row["meeting_id"]),
        segment_id=str(seg_id) if seg_id is not None else None,
        selected_text=str(sel_txt) if sel_txt is not None else None,
        question=str(row["question"]),
        answer_md=str(row["answer_md"]),
        citations=_parse_citations(str(row["citations_json"])),
        model=str(row["model"]),
        provider=str(row["provider"]),
        is_mock=bool(row["is_mock"]),
        status=str(row["status"]),
        error_message=str(err_val) if err_val is not None else None,
        created_at=str(row["created_at"]),
    )


_SEGMENT_SELECT_SQL = """
SELECT
    seg.id,
    seg.meeting_id,
    seg.seq_num,
    seg.speaker_id,
    COALESCE(spk.name, seg.speaker_name) AS speaker_name,
    COALESCE(spk.color, seg.speaker_color) AS speaker_color,
    seg.start_ms,
    seg.end_ms,
    seg.raw_text,
    seg.utterance_ids_json,
    seg.is_merged,
    seg.status,
    seg.created_at
FROM segments seg
LEFT JOIN speakers spk ON spk.id = seg.speaker_id
"""


class ExplainRepository:
    """Data-access layer for M4 segments, explanations, and meeting_qas."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Segments
    # ------------------------------------------------------------------

    def current_source_texts(
        self, row: SegmentRecord | MeetingQARecord, citations: Sequence[CitationRecord]
    ) -> list[str]:
        """Check the original binding and current scope in a single read snapshot.

        Compare the raw serialized list, never the legacy parser's inferred
        array positions. No new DB fields, snapshots, or extra provider calls.
        """
        if not citations:
            return []
        with self._db.connection() as conn:
            conn.execute("BEGIN")
            if isinstance(row, SegmentRecord):
                record = conn.execute(
                    """SELECT m.kb_ids_json, e.citations_json
                       FROM meetings m JOIN segments s ON m.id=s.meeting_id
                       JOIN explanations e ON e.segment_id=s.id AND e.meeting_id=m.id
                       WHERE m.id=? AND s.id=? AND s.status='done'
                         AND s.raw_text=? AND e.relation_md=?""",
                    (row.meeting_id, row.segment_id, row.raw_text,
                     row.explanation.relation_md if row.explanation else ""),
                ).fetchone()
            else:
                record = conn.execute(
                    """SELECT m.kb_ids_json, q.citations_json
                       FROM meetings m JOIN meeting_qas q ON m.id=q.meeting_id
                       WHERE m.id=? AND q.id=? AND q.status='done' AND q.question=?
                         AND q.answer_md=? AND q.segment_id IS ? AND q.selected_text IS ?""",
                    (row.meeting_id, row.ask_id, row.question, row.answer_md,
                     row.segment_id, row.selected_text),
                ).fetchone()
            if record is None or record["citations_json"] != _serialize_citations(citations):
                return []
            try:
                scope = json.loads(record["kb_ids_json"])
            except (TypeError, ValueError):
                return []
            if not isinstance(scope, list):
                return []
            contents: list[str] = []
            for cite in citations:
                if scope and cite.kb_id not in scope:
                    return []
                hit = conn.execute(
                    """SELECT c.content FROM kb_chunks c
                       JOIN kb_documents d ON d.id=c.doc_id AND d.kb_id=c.kb_id
                       JOIN knowledge_bases k ON k.id=d.kb_id
                       WHERE c.id=? AND c.doc_id=? AND c.kb_id=? AND c.heading_path=?
                         AND d.filename=? AND d.version=? AND d.enabled=1
                         AND d.status='ready' AND k.enabled=1""",
                    (cite.chunk_id, cite.doc_id, cite.kb_id, cite.heading_path,
                     cite.doc_name, cite.version),
                ).fetchone()
                if not hit:
                    return []
                contents.append(str(hit["content"]))
            return contents

    def create_segment(
        self,
        *,
        segment_id: str,
        meeting_id: str,
        speaker_id: str,
        speaker_name: str,
        speaker_color: str,
        start_ms: int,
        end_ms: int,
        raw_text: str,
        utterance_ids: Sequence[str],
        is_merged: bool = False,
        status: str = "pending",
        seq_num: int | None = None,
    ) -> SegmentRecord:
        now = utc_now_iso()
        utt_json = json.dumps(list(utterance_ids), ensure_ascii=False, separators=(",", ":"))
        with self._db.connection() as conn:
            if seq_num is None:
                seq_row = conn.execute(
                    "SELECT COALESCE(MAX(seq_num), 0) + 1 AS next_seq FROM segments WHERE meeting_id = ?",
                    (meeting_id,),
                ).fetchone()
                resolved_seq = int(seq_row["next_seq"]) if seq_row is not None else 1
            else:
                resolved_seq = int(seq_num)

            conn.execute(
                """
                INSERT INTO segments (
                    id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color,
                    start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    segment_id,
                    meeting_id,
                    resolved_seq,
                    speaker_id,
                    speaker_name,
                    speaker_color,
                    int(start_ms),
                    int(end_ms),
                    raw_text,
                    utt_json,
                    1 if is_merged else 0,
                    status,
                    now,
                ),
            )
            row = conn.execute(
                _SEGMENT_SELECT_SQL + " WHERE seg.id = ?",
                (segment_id,),
            ).fetchone()
            assert row is not None
            return _row_to_segment(row, explanation=None)

    def update_segment_status(self, segment_id: str, status: str) -> SegmentRecord | None:
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE segments SET status = ? WHERE id = ?",
                (status, segment_id),
            )
            if cur.rowcount == 0:
                return None
            return self._fetch_segment_in_conn(conn, segment_id)

    def merge_pending_segments(
        self,
        *,
        meeting_id: str,
        segment_ids_to_merge: Sequence[str],
        merged_segment_id: str,
        seq_num: int,
        speaker_id: str,
        speaker_name: str,
        speaker_color: str,
        start_ms: int,
        end_ms: int,
        raw_text: str,
        utterance_ids: Sequence[str],
    ) -> SegmentRecord:
        """Atomically replace multiple queued pending segments with a single `is_merged=True` segment."""
        now = utc_now_iso()
        utt_json = json.dumps(list(utterance_ids), ensure_ascii=False, separators=(",", ":"))
        with self._db.connection() as conn:
            if segment_ids_to_merge:
                placeholders = ", ".join("?" for _ in segment_ids_to_merge)
                conn.execute(
                    f"DELETE FROM segments WHERE id IN ({placeholders})",
                    tuple(segment_ids_to_merge),
                )
            conn.execute(
                """
                INSERT INTO segments (
                    id, meeting_id, seq_num, speaker_id, speaker_name, speaker_color,
                    start_ms, end_ms, raw_text, utterance_ids_json, is_merged, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'pending', ?)
                """,
                (
                    merged_segment_id,
                    meeting_id,
                    int(seq_num),
                    speaker_id,
                    speaker_name,
                    speaker_color,
                    int(start_ms),
                    int(end_ms),
                    raw_text,
                    utt_json,
                    now,
                ),
            )
            row = conn.execute(
                _SEGMENT_SELECT_SQL + " WHERE seg.id = ?",
                (merged_segment_id,),
            ).fetchone()
            assert row is not None
            return _row_to_segment(row, explanation=None)

    def _fetch_segment_in_conn(self, conn: Any, segment_id: str) -> SegmentRecord | None:
        seg_row = conn.execute(
            _SEGMENT_SELECT_SQL + " WHERE seg.id = ?",
            (segment_id,),
        ).fetchone()
        if seg_row is None:
            return None
        exp_row = conn.execute(
            "SELECT * FROM explanations WHERE segment_id = ?",
            (segment_id,),
        ).fetchone()
        exp = _row_to_explanation(exp_row) if exp_row is not None else None
        return _row_to_segment(seg_row, explanation=exp)

    def get_segment(self, segment_id: str) -> SegmentRecord | None:
        with self._db.connection() as conn:
            return self._fetch_segment_in_conn(conn, segment_id)

    def list_segments(self, meeting_id: str) -> list[SegmentRecord]:
        with self._db.connection() as conn:
            seg_rows = conn.execute(
                _SEGMENT_SELECT_SQL
                + " WHERE seg.meeting_id = ? ORDER BY seg.seq_num ASC, seg.created_at ASC, seg.rowid ASC",
                (meeting_id,),
            ).fetchall()
            if not seg_rows:
                return []
            exp_rows = conn.execute(
                "SELECT * FROM explanations WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchall()
            exp_by_seg: dict[str, ExplanationRecord] = {
                str(r["segment_id"]): _row_to_explanation(r) for r in exp_rows
            }
            return [
                _row_to_segment(row, explanation=exp_by_seg.get(str(row["id"])))
                for row in seg_rows
            ]

    def list_prior_segments(
        self,
        meeting_id: str,
        *,
        before_seq_num: int | None = None,
        exclude_segment_id: str | None = None,
        limit: int = 11,
    ) -> list[SegmentRecord]:
        """Return at most ``limit`` prior segments in ascending order without loading explanations (M21-BE-010).

        ``build_rolling_context`` only uses the latest 3 segments plus up to 8 earlier ones (11 total),
        reading only ``speaker_name`` and ``raw_text``. Querying DESC LIMIT N then reversing keeps
        prompts byte-identical to filtering ``list_segments()`` while avoiding full-meeting scans.
        """
        safe_limit = max(0, int(limit))
        if safe_limit == 0:
            return []
        clauses = ["seg.meeting_id = ?"]
        params: list[Any] = [meeting_id]
        if before_seq_num is not None:
            clauses.append("seg.seq_num < ?")
            params.append(int(before_seq_num))
        if exclude_segment_id is not None:
            clauses.append("seg.id != ?")
            params.append(exclude_segment_id)
        params.append(safe_limit)
        sql = (
            _SEGMENT_SELECT_SQL
            + " WHERE "
            + " AND ".join(clauses)
            + " ORDER BY seg.seq_num DESC, seg.created_at DESC, seg.rowid DESC LIMIT ?"
        )
        with self._db.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [_row_to_segment(row, explanation=None) for row in reversed(rows)]

    def list_segmented_utterance_ids(self, meeting_id: str) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT utterance_ids_json FROM segments WHERE meeting_id = ?",
                (meeting_id,),
            ).fetchall()
            result: set[str] = set()
            for row in rows:
                result.update(_parse_str_list(str(row["utterance_ids_json"])))
            return result

    # ------------------------------------------------------------------
    # Explanations & Feedback
    # ------------------------------------------------------------------

    def upsert_explanation(
        self,
        *,
        segment_id: str,
        meeting_id: str,
        verbosity: str,
        talk_md: str,
        logic_md: str,
        relation_md: str,
        questions_md: str,
        content_md: str,
        citations: Sequence[CitationRecord],
        model: str,
        provider: str,
        is_mock: bool,
        used_fallback: bool,
        latency_ms: int,
        error_message: str | None = None,
        segment_status: str | None = None,
    ) -> ExplanationRecord:
        now = utc_now_iso()
        citations_json = _serialize_citations(citations)
        with self._db.connection() as conn:
            existing = conn.execute(
                "SELECT feedback FROM explanations WHERE segment_id = ?",
                (segment_id,),
            ).fetchone()
            preserved_feedback = int(existing["feedback"]) if existing is not None else 0

            conn.execute(
                """
                INSERT INTO explanations (
                    segment_id, meeting_id, verbosity,
                    talk_md, logic_md, relation_md, questions_md, content_md,
                    citations_json, model, provider, is_mock, used_fallback,
                    latency_ms, feedback, error_message, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(segment_id) DO UPDATE SET
                    verbosity = excluded.verbosity,
                    talk_md = excluded.talk_md,
                    logic_md = excluded.logic_md,
                    relation_md = excluded.relation_md,
                    questions_md = excluded.questions_md,
                    content_md = excluded.content_md,
                    citations_json = excluded.citations_json,
                    model = excluded.model,
                    provider = excluded.provider,
                    is_mock = excluded.is_mock,
                    used_fallback = excluded.used_fallback,
                    latency_ms = excluded.latency_ms,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at
                """,
                (
                    segment_id,
                    meeting_id,
                    verbosity,
                    talk_md,
                    logic_md,
                    relation_md,
                    questions_md,
                    content_md,
                    citations_json,
                    model,
                    provider,
                    1 if is_mock else 0,
                    1 if used_fallback else 0,
                    max(0, int(latency_ms)),
                    preserved_feedback,
                    error_message,
                    now,
                ),
            )
            if segment_status is not None:
                conn.execute(
                    "UPDATE segments SET status = ? WHERE id = ?",
                    (segment_status, segment_id),
                )
            row = conn.execute(
                "SELECT * FROM explanations WHERE segment_id = ?",
                (segment_id,),
            ).fetchone()
            assert row is not None
            return _row_to_explanation(row)

    def update_feedback(self, segment_id: str, feedback: int) -> int | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            seg_row = conn.execute(
                "SELECT id, meeting_id FROM segments WHERE id = ?",
                (segment_id,),
            ).fetchone()
            if seg_row is None:
                return None

            meeting_id = str(seg_row["meeting_id"])
            cur = conn.execute(
                "UPDATE explanations SET feedback = ?, updated_at = ? WHERE segment_id = ?",
                (int(feedback), now, segment_id),
            )
            if cur.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO explanations (
                        segment_id, meeting_id, verbosity,
                        talk_md, logic_md, relation_md, questions_md, content_md,
                        citations_json, model, provider, is_mock, used_fallback,
                        latency_ms, feedback, error_message, updated_at
                    )
                    VALUES (?, ?, 'standard', '', '', '', '', '', '[]', 'mock-gpt', 'mock', 1, 0, 0, ?, NULL, ?)
                    """,
                    (segment_id, meeting_id, int(feedback), now),
                )
            return int(feedback)

    # ------------------------------------------------------------------
    # Follow-up Q&As (`meeting_qas`)
    # ------------------------------------------------------------------

    def create_qa(
        self,
        *,
        ask_id: str,
        meeting_id: str,
        segment_id: str | None,
        selected_text: str | None,
        question: str,
        model: str,
        provider: str,
        is_mock: bool,
        status: str = "streaming",
    ) -> MeetingQARecord:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO meeting_qas (
                    id, meeting_id, segment_id, selected_text, question,
                    answer_md, citations_json, model, provider, is_mock,
                    status, error_message, created_at
                )
                VALUES (?, ?, ?, ?, ?, '', '[]', ?, ?, ?, ?, NULL, ?)
                """,
                (
                    ask_id,
                    meeting_id,
                    segment_id,
                    selected_text,
                    question,
                    model,
                    provider,
                    1 if is_mock else 0,
                    status,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM meeting_qas WHERE id = ?", (ask_id,)).fetchone()
            assert row is not None
            return _row_to_qa(row)

    def complete_qa(
        self,
        *,
        ask_id: str,
        answer_md: str,
        citations: Sequence[CitationRecord],
        model: str,
        provider: str,
        is_mock: bool,
    ) -> MeetingQARecord | None:
        citations_json = _serialize_citations(citations)
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE meeting_qas
                SET answer_md = ?, citations_json = ?, model = ?, provider = ?,
                    is_mock = ?, status = 'done', error_message = NULL
                WHERE id = ? AND status = 'streaming'
                """,
                (
                    answer_md,
                    citations_json,
                    model,
                    provider,
                    1 if is_mock else 0,
                    ask_id,
                ),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM meeting_qas WHERE id = ?", (ask_id,)).fetchone()
            return _row_to_qa(row) if row is not None else None

    def fail_qa(
        self,
        *,
        ask_id: str,
        error_message: str,
    ) -> MeetingQARecord | None:
        with self._db.connection() as conn:
            cur = conn.execute(
                """UPDATE meeting_qas SET status='failed', answer_md='', citations_json='[]',
                   error_message=? WHERE id=? AND status='streaming'""",
                (error_message, ask_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM meeting_qas WHERE id = ?", (ask_id,)).fetchone()
            return _row_to_qa(row) if row is not None else None

    def get_qa(self, ask_id: str) -> MeetingQARecord | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM meeting_qas WHERE id = ?", (ask_id,)).fetchone()
            return _row_to_qa(row) if row is not None else None

    def list_qas(self, meeting_id: str) -> list[MeetingQARecord]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM meeting_qas
                WHERE meeting_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (meeting_id,),
            ).fetchall()
            return [_row_to_qa(row) for row in rows]
