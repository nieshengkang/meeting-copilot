"""SQLite repository for Meetings, Speakers, and Utterances (Contract 03 Section 3)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.storage.database import (
    DEFAULT_SPEAKER_OTHER_COLOR,
    DEFAULT_SPEAKER_OTHER_ID,
    DEFAULT_SPEAKER_OTHER_NAME,
    DEFAULT_SPEAKER_SELF_COLOR,
    DEFAULT_SPEAKER_SELF_ID,
    DEFAULT_SPEAKER_SELF_NAME,
    Database,
    utc_now_iso,
)


@dataclass(frozen=True)
class MeetingRecord:
    id: str
    title: str
    kb_ids: list[str]
    status: str
    source_mode: str
    started_at: str
    ended_at: str | None
    duration_s: int
    created_at: str


@dataclass(frozen=True)
class SpeakerRecord:
    id: str
    name: str
    role: str
    color: str
    created_at: str
    updated_at: str
    meeting_id: str | None = None
    is_persistent: bool = False
    has_voiceprint: bool = False
    sample_duration_ms: int = 0


@dataclass(frozen=True)
class UtteranceView:
    utterance_id: str
    meeting_id: str
    speaker_id: str
    speaker_name: str
    speaker_color: str
    channel: str
    text: str
    start_ms: int
    end_ms: int
    created_at: str
    speaker_confidence: float = 1.0


SPEAKER_COLOR_PALETTE: tuple[str, ...] = (
    "#E5484D",
    "#8E4EC6",
    "#0EA5E9",
    "#F59E0B",
    "#10B981",
    "#EC4899",
    "#6366F1",
    "#14B8A6",
    "#D97706",
    "#7C3AED",
)


def _parse_kb_ids(raw: str) -> list[str]:
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [str(item) for item in loaded]
    except json.JSONDecodeError:
        pass
    return []


def _row_to_meeting(row: Any) -> MeetingRecord:
    return MeetingRecord(
        id=str(row["id"]),
        title=str(row["title"]),
        kb_ids=_parse_kb_ids(str(row["kb_ids_json"])),
        status=str(row["status"]),
        source_mode=str(row["source_mode"]),
        started_at=str(row["started_at"]),
        ended_at=str(row["ended_at"]) if row["ended_at"] is not None else None,
        duration_s=int(row["duration_s"]),
        created_at=str(row["created_at"]),
    )


def _row_to_speaker(row: Any) -> SpeakerRecord:
    keys = set(row.keys())
    return SpeakerRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        role=str(row["role"]),
        color=str(row["color"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        meeting_id=str(row["meeting_id"]) if "meeting_id" in keys and row["meeting_id"] else None,
        is_persistent=bool(row["is_persistent"]) if "is_persistent" in keys else False,
        has_voiceprint=bool(row["has_voiceprint"]) if "has_voiceprint" in keys else False,
        sample_duration_ms=(
            int(row["sample_duration_ms"])
            if "sample_duration_ms" in keys and row["sample_duration_ms"] is not None
            else 0
        ),
    )


def _row_to_utterance(row: Any) -> UtteranceView:
    return UtteranceView(
        utterance_id=str(row["id"]),
        meeting_id=str(row["meeting_id"]),
        speaker_id=str(row["speaker_id"]),
        speaker_name=str(row["speaker_name"]),
        speaker_color=str(row["speaker_color"]),
        channel=str(row["channel"]),
        text=str(row["text"]),
        start_ms=int(row["start_ms"]),
        end_ms=int(row["end_ms"]),
        created_at=str(row["created_at"]),
        speaker_confidence=(
            float(row["speaker_confidence"])
            if "speaker_confidence" in row.keys() and row["speaker_confidence"] is not None
            else 1.0
        ),
    )


class MeetingRepository:
    """Data-access layer for M3 meetings, speakers, and utterances."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create_meeting(
        self,
        *,
        meeting_id: str,
        title: str,
        kb_ids: Sequence[str] = (),
        source_mode: str = "mock",
        status: str = "active",
    ) -> MeetingRecord:
        now = utc_now_iso()
        kb_ids_json = json.dumps(list(kb_ids), ensure_ascii=False, separators=(",", ":"))
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO meetings (
                    id, title, kb_ids_json, status, source_mode,
                    started_at, ended_at, duration_s, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, NULL, 0, ?)
                """,
                (meeting_id, title, kb_ids_json, status, source_mode, now, now),
            )
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            assert row is not None
            return _row_to_meeting(row)

    def get_meeting(self, meeting_id: str) -> MeetingRecord | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            return _row_to_meeting(row) if row is not None else None

    def get_current_or_latest_meeting(self) -> MeetingRecord | None:
        """Return currently active/paused meeting if any, otherwise the most recent meeting."""
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM meetings
                ORDER BY
                    CASE WHEN status IN ('active', 'paused') THEN 0 ELSE 1 END,
                    rowid DESC
                LIMIT 1
                """
            ).fetchone()
            return _row_to_meeting(row) if row is not None else None

    def finalize_orphaned_meetings(self, *, ended_at: str | None = None) -> int:
        """Mark meetings left active/paused by a previous process as ended.

        When an orphaned meeting still has `duration_s <= 0`, backfill its duration
        from the latest persisted utterance `end_ms` so history display remains accurate.
        """
        timestamp = ended_at or utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE meetings
                SET
                    status = 'ended',
                    ended_at = COALESCE(ended_at, ?),
                    duration_s = CASE
                        WHEN duration_s > 0 THEN duration_s
                        ELSE COALESCE(
                            (
                                SELECT CASE
                                    WHEN MAX(end_ms) IS NULL OR MAX(end_ms) <= 0 THEN 0
                                    WHEN MAX(end_ms) < 1000 THEN 1
                                    ELSE CAST(ROUND(MAX(end_ms) / 1000.0) AS INTEGER)
                                END
                                FROM utterances
                                WHERE utterances.meeting_id = meetings.id
                            ),
                            0
                        )
                    END
                WHERE status IN ('active', 'paused')
                """,
                (timestamp,),
            )
            return int(cur.rowcount)

    def update_meeting_status(
        self,
        meeting_id: str,
        *,
        status: str,
        ended_at: str | None = None,
        duration_s: int | None = None,
    ) -> MeetingRecord | None:
        updates = ["status = ?"]
        params: list[Any] = [status]
        if ended_at is not None:
            updates.append("ended_at = ?")
            params.append(ended_at)
        if duration_s is not None:
            updates.append("duration_s = ?")
            params.append(max(0, int(duration_s)))
        params.append(meeting_id)

        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE meetings SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            return _row_to_meeting(row) if row is not None else None

    def update_meeting_kb_ids(
        self,
        meeting_id: str,
        kb_ids: Sequence[str],
    ) -> MeetingRecord | None:
        kb_ids_json = json.dumps(list(kb_ids), ensure_ascii=False, separators=(",", ":"))
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE meetings SET kb_ids_json = ? WHERE id = ?",
                (kb_ids_json, meeting_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            return _row_to_meeting(row) if row is not None else None

    # ------------------------------------------------------------------
    # Speakers
    # ------------------------------------------------------------------

    @staticmethod
    def _speaker_select_sql(where: str = "") -> str:
        return f"""
            SELECT
                id, name, role, color, meeting_id, is_persistent,
                CASE WHEN embedding_blob IS NOT NULL THEN 1 ELSE 0 END AS has_voiceprint,
                sample_duration_ms, created_at, updated_at
            FROM speakers
            {where}
        """

    def list_speakers(
        self,
        *,
        scope: str | None = None,
        meeting_id: str | None = None,
    ) -> list[SpeakerRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        normalized_scope = (scope or "").strip().lower() or None
        if normalized_scope == "persistent":
            clauses.append("is_persistent = 1")
        elif normalized_scope == "meeting":
            if meeting_id:
                clauses.append(
                    "(meeting_id = ? OR id IN ("
                    "SELECT DISTINCT speaker_id FROM utterances WHERE meeting_id = ?"
                    "))"
                )
                params.extend([meeting_id, meeting_id])
        elif meeting_id:
            clauses.append(
                "(meeting_id = ? OR is_persistent = 1 OR id IN ("
                "SELECT DISTINCT speaker_id FROM utterances WHERE meeting_id = ?"
                "))"
            )
            params.extend([meeting_id, meeting_id])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._db.connection() as conn:
            rows = conn.execute(
                self._speaker_select_sql(where) + " ORDER BY created_at ASC, id ASC",
                params,
            ).fetchall()
            return [_row_to_speaker(row) for row in rows]

    def get_speaker(self, speaker_id: str) -> SpeakerRecord | None:
        with self._db.connection() as conn:
            row = conn.execute(
                self._speaker_select_sql("WHERE id = ?"),
                (speaker_id,),
            ).fetchone()
            return _row_to_speaker(row) if row is not None else None

    def get_speaker_for_channel(self, channel: str) -> SpeakerRecord:
        speaker_id = DEFAULT_SPEAKER_SELF_ID if channel == "mic" else DEFAULT_SPEAKER_OTHER_ID
        speaker = self.get_speaker(speaker_id)
        if speaker is not None:
            return speaker
        now = utc_now_iso()
        if channel == "mic":
            return SpeakerRecord(
                id=DEFAULT_SPEAKER_SELF_ID,
                name=DEFAULT_SPEAKER_SELF_NAME,
                role="self",
                color=DEFAULT_SPEAKER_SELF_COLOR,
                created_at=now,
                updated_at=now,
            )
        return SpeakerRecord(
            id=DEFAULT_SPEAKER_OTHER_ID,
            name=DEFAULT_SPEAKER_OTHER_NAME,
            role="other",
            color=DEFAULT_SPEAKER_OTHER_COLOR,
            created_at=now,
            updated_at=now,
        )

    def create_speaker(
        self,
        *,
        speaker_id: str,
        name: str,
        role: str = "other",
        color: str,
        meeting_id: str | None = None,
        is_persistent: bool = False,
        embedding_blob: bytes | None = None,
        sample_duration_ms: int = 0,
    ) -> SpeakerRecord:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO speakers (
                    id, name, role, color, meeting_id, is_persistent,
                    embedding_blob, sample_duration_ms, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    speaker_id,
                    name,
                    role,
                    color,
                    meeting_id,
                    1 if is_persistent else 0,
                    embedding_blob,
                    max(0, int(sample_duration_ms)),
                    now,
                    now,
                ),
            )
        created = self.get_speaker(speaker_id)
        assert created is not None
        return created

    def next_other_speaker_index(self, meeting_id: str) -> int:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT name FROM speakers
                WHERE role = 'other' AND (meeting_id = ? OR is_persistent = 1)
                """,
                (meeting_id,),
            ).fetchall()
        used: set[int] = set()
        for row in rows:
            name = str(row["name"])
            if name.startswith("他人 "):
                try:
                    used.add(int(name[3:].strip()))
                except ValueError:
                    continue
        index = 1
        while index in used:
            index += 1
        return index

    def get_speaker_embedding(self, speaker_id: str) -> bytes | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT embedding_blob FROM speakers WHERE id = ?",
                (speaker_id,),
            ).fetchone()
        if row is None or row["embedding_blob"] is None:
            return None
        return bytes(row["embedding_blob"])

    def list_voiceprint_candidates(
        self,
        *,
        meeting_id: str,
    ) -> list[tuple[SpeakerRecord, np.ndarray]]:
        """Return persistent + current-meeting speakers that own a 192-d voiceprint."""
        with self._db.connection() as conn:
            rows = conn.execute(
                self._speaker_select_sql(
                    "WHERE embedding_blob IS NOT NULL "
                    "AND role = 'other' "
                    "AND (is_persistent = 1 OR meeting_id = ?) "
                    "AND id NOT IN (?, ?)"
                )
                + " ORDER BY is_persistent DESC, created_at ASC, id ASC",
                (meeting_id, DEFAULT_SPEAKER_OTHER_ID, DEFAULT_SPEAKER_SELF_ID),
            ).fetchall()
            candidates: list[tuple[SpeakerRecord, np.ndarray]] = []
            for row in rows:
                blob_row = conn.execute(
                    "SELECT embedding_blob FROM speakers WHERE id = ?",
                    (str(row["id"]),),
                ).fetchone()
                if blob_row is None or blob_row["embedding_blob"] is None:
                    continue
                vector = np.frombuffer(bytes(blob_row["embedding_blob"]), dtype="<f4")
                if vector.size != 192:
                    continue
                norm = float(np.linalg.norm(vector))
                if norm <= 1e-8:
                    continue
                candidates.append((_row_to_speaker(row), (vector / norm).astype(np.float32)))
            return candidates

    def update_speaker_voiceprint(
        self,
        speaker_id: str,
        *,
        embedding: np.ndarray,
        add_duration_ms: int,
        sample_duration_ms: int | None = None,
        is_persistent: bool | None = None,
    ) -> SpeakerRecord | None:
        arr = np.asarray(embedding, dtype="<f4").reshape(-1)
        if arr.size != 192:
            return None
        now = utc_now_iso()
        updates = ["embedding_blob = ?", "updated_at = ?", "sample_duration_ms = ?"]
        duration = (
            max(0, int(sample_duration_ms))
            if sample_duration_ms is not None
            else max(0, int(add_duration_ms))
        )
        params: list[Any] = [arr.tobytes(), now, duration]
        if is_persistent is not None:
            updates.append("is_persistent = ?")
            params.append(1 if is_persistent else 0)
        params.append(speaker_id)
        with self._db.connection() as conn:
            cur = conn.execute(
                f"UPDATE speakers SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
        return self.get_speaker(speaker_id)

    def clear_speaker_voiceprint(self, speaker_id: str) -> bool:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE speakers
                SET embedding_blob = NULL, sample_duration_ms = 0,
                    is_persistent = 0, updated_at = ?
                WHERE id = ?
                """,
                (now, speaker_id),
            )
            return cur.rowcount > 0

    def clear_all_voiceprints(self) -> int:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE speakers
                SET embedding_blob = NULL, sample_duration_ms = 0,
                    is_persistent = 0, updated_at = ?
                WHERE embedding_blob IS NOT NULL
                """,
                (now,),
            )
            return int(cur.rowcount)

    def rename_speaker(self, speaker_id: str, name: str) -> SpeakerRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE speakers
                SET
                    name = ?,
                    updated_at = ?,
                    is_persistent = CASE
                        WHEN embedding_blob IS NOT NULL THEN 1 ELSE is_persistent
                    END,
                    meeting_id = CASE
                        WHEN embedding_blob IS NOT NULL THEN NULL ELSE meeting_id
                    END
                WHERE id = ?
                """,
                (name, now, speaker_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_speaker(speaker_id)

    # ------------------------------------------------------------------
    # Utterances
    # ------------------------------------------------------------------

    def create_utterance(
        self,
        *,
        utterance_id: str,
        meeting_id: str,
        speaker_id: str,
        channel: str,
        text: str,
        start_ms: int,
        end_ms: int,
        speaker_confidence: float = 1.0,
    ) -> UtteranceView:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO utterances (
                    id, meeting_id, speaker_id, channel, text, start_ms, end_ms,
                    speaker_confidence, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utterance_id,
                    meeting_id,
                    speaker_id,
                    channel,
                    text,
                    int(start_ms),
                    int(end_ms),
                    max(0.0, min(1.0, float(speaker_confidence))),
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT
                    u.id,
                    u.meeting_id,
                    u.speaker_id,
                    s.name AS speaker_name,
                    s.color AS speaker_color,
                    u.channel,
                    u.text,
                    u.start_ms,
                    u.end_ms,
                    u.speaker_confidence,
                    u.created_at
                FROM utterances u
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE u.id = ?
                """,
                (utterance_id,),
            ).fetchone()
            assert row is not None
            return _row_to_utterance(row)

    def get_utterance(self, utterance_id: str) -> UtteranceView | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    u.id,
                    u.meeting_id,
                    u.speaker_id,
                    s.name AS speaker_name,
                    s.color AS speaker_color,
                    u.channel,
                    u.text,
                    u.start_ms,
                    u.end_ms,
                    u.speaker_confidence,
                    u.created_at
                FROM utterances u
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE u.id = ?
                """,
                (utterance_id,),
            ).fetchone()
            return _row_to_utterance(row) if row is not None else None

    def list_utterances(self, meeting_id: str) -> list[UtteranceView]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    u.id,
                    u.meeting_id,
                    u.speaker_id,
                    s.name AS speaker_name,
                    s.color AS speaker_color,
                    u.channel,
                    u.text,
                    u.start_ms,
                    u.end_ms,
                    u.speaker_confidence,
                    u.created_at
                FROM utterances u
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE u.meeting_id = ?
                ORDER BY u.start_ms ASC, u.created_at ASC, u.rowid ASC
                """,
                (meeting_id,),
            ).fetchall()
            return [_row_to_utterance(row) for row in rows]

    def reassign_utterance(
        self,
        utterance_id: str,
        *,
        speaker_id: str,
        speaker_confidence: float = 1.0,
    ) -> UtteranceView | None:
        with self._db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE utterances
                SET speaker_id = ?, speaker_confidence = ?
                WHERE id = ?
                """,
                (
                    speaker_id,
                    max(0.0, min(1.0, float(speaker_confidence))),
                    utterance_id,
                ),
            )
            if cur.rowcount == 0:
                return None
        return self.get_utterance(utterance_id)
