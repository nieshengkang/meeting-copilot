"""SQLite repository for Meetings, Speakers, and Utterances (Contract 03 Section 3)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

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
    return SpeakerRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        role=str(row["role"]),
        color=str(row["color"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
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

    def list_speakers(self) -> list[SpeakerRecord]:
        with self._db.connection() as conn:
            rows = conn.execute("SELECT * FROM speakers ORDER BY created_at ASC, id ASC").fetchall()
            return [_row_to_speaker(row) for row in rows]

    def get_speaker(self, speaker_id: str) -> SpeakerRecord | None:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM speakers WHERE id = ?", (speaker_id,)).fetchone()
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

    def rename_speaker(self, speaker_id: str, name: str) -> SpeakerRecord | None:
        now = utc_now_iso()
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE speakers SET name = ?, updated_at = ? WHERE id = ?",
                (name, now, speaker_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM speakers WHERE id = ?", (speaker_id,)).fetchone()
            return _row_to_speaker(row) if row is not None else None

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
    ) -> UtteranceView:
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO utterances (
                    id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utterance_id,
                    meeting_id,
                    speaker_id,
                    channel,
                    text,
                    int(start_ms),
                    int(end_ms),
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
                    u.created_at
                FROM utterances u
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE u.meeting_id = ?
                ORDER BY u.start_ms ASC, u.created_at ASC, u.rowid ASC
                """,
                (meeting_id,),
            ).fetchall()
            return [_row_to_utterance(row) for row in rows]
