"""SQLite repository for Meetings, Speakers, and Utterances (Contract 03 Section 3)."""

from __future__ import annotations

import json
import re
import secrets
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.storage import decision_memory_repo as memory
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
    action_revision: int = 0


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


@dataclass(frozen=True)
class UtteranceVoiceprintRecord:
    """One persisted per-utterance 192-d voiceprint vector (Schema v7, CCR-018)."""

    utterance_id: str
    meeting_id: str
    speaker_id: str
    stored_speaker_id: str | None
    embedding_blob: bytes
    duration_ms: int
    created_at_ms: int
    text: str
    start_ms: int
    end_ms: int
    speaker_name: str
    speaker_color: str


@dataclass(frozen=True)
class SpeakerAssignmentResult:
    """Outcome of one atomic bulk speaker reassignment (recluster apply)."""

    updated_utterances: list[UtteranceView]
    created_speakers: list[SpeakerRecord]
    updated_speakers: list[SpeakerRecord]
    removed_speakers: list[SpeakerRecord]


UTTERANCE_VOICEPRINT_BYTES = 192 * 4  # 192-d float32 little-endian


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


def _parse_str_list(raw: str) -> list[str]:
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            return [str(item) for item in loaded]
    except json.JSONDecodeError:
        pass
    return []


def _make_speaker_id() -> str:
    return f"spk_{uuid.uuid4().hex[:12]}"


_AUTO_SPEAKER_NAME_RE = re.compile(r"^他人 \d+$")


def _is_auto_generated_speaker_name(name: str) -> bool:
    """Return True for default, never-renamed speaker names.

    Auto-generated names are the seeded defaults (``我`` / ``他人``) and the
    temporary remote speakers created by online clustering and by recluster
    apply (``他人 N``, see `next_other_speaker_index`). Any other name was
    typed by the user (rename or `new_speaker_name`) and must never be removed
    silently by recluster apply, even when the speaker ends up empty.
    """
    cleaned = name.strip()
    if cleaned in (DEFAULT_SPEAKER_SELF_NAME, DEFAULT_SPEAKER_OTHER_NAME):
        return True
    return bool(_AUTO_SPEAKER_NAME_RE.match(cleaned))


def _row_to_meeting(row: Any) -> MeetingRecord:
    keys = set(row.keys())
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
        action_revision=(
            int(row["action_revision"])
            if "action_revision" in keys and row["action_revision"] is not None
            else 0
        ),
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

    @property
    def can_sign_sources(self) -> bool:
        return self._db.sign_sources

    def rename_meeting(self, meeting_id: str, title: str) -> None:
        with self._db.write_transaction() as conn:
            changed = conn.execute("UPDATE meetings SET title=? WHERE id=? AND title!=?",
                                   (title, meeting_id, title)).rowcount
            if changed and self._db.decision_memory:
                memory.display_changed(conn)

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
        with self._db.write_transaction() as conn:
            if self._db.decision_memory:
                ids = [r[0] for r in conn.execute("""SELECT u.id FROM utterances u JOIN meetings m
                       ON m.id=u.meeting_id WHERE m.status IN ('active','paused')""")]
                memory.invalidate(conn, ids)
                conn.execute("UPDATE meetings SET dm_completed=0 WHERE status IN ('active','paused')")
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
        trusted_stop: bool = False,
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

        with self._db.write_transaction() as conn:
            if self._db.decision_memory:
                previous = conn.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()
                if not previous:
                    return None
                if status != previous["status"] or (ended_at and ended_at != previous["ended_at"]):
                    completion = (self.can_sign_sources and trusted_stop
                                  and previous["status"] in {"active", "paused"}
                                  and previous["ended_at"] is None and memory.eligible_meeting({
                                      **dict(previous), "status": status, "ended_at": ended_at,
                                      "dm_completed": 1,
                                  }))
                    updates.append("dm_completed = ?")
                    params.insert(-1, int(completion))
                    memory.invalidate(conn, [r[0] for r in conn.execute(
                        "SELECT id FROM utterances WHERE meeting_id=?", (meeting_id,)
                    )])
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
            return self._next_other_speaker_index_in_conn(conn, meeting_id)

    @staticmethod
    def _next_other_speaker_index_in_conn(conn: Any, meeting_id: str) -> int:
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

    def clear_speaker_voiceprint(self, speaker_id: str) -> tuple[bool, int]:
        """Clear one speaker's centroid plus every utterance vector it owns (CCR-018).

        Returns `(speaker_found, utterance_vectors_removed)`; both writes share
        one transaction.
        """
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
            if cur.rowcount == 0:
                return False, 0
            removed = self._delete_utterance_voiceprints_for_speaker_in_conn(conn, speaker_id)
            return True, removed

    def clear_all_voiceprints(self) -> tuple[int, int]:
        """Clear every speaker centroid and every utterance vector (CCR-018).

        Returns `(speakers_cleared, utterance_vectors_removed)`.
        """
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
            removed = conn.execute("DELETE FROM utterance_voiceprints").rowcount
            return int(cur.rowcount), int(removed)

    def rename_speaker(self, speaker_id: str, name: str) -> SpeakerRecord | None:
        now = utc_now_iso()
        with self._db.write_transaction() as conn:
            if self._db.decision_memory and conn.execute(
                """SELECT 1 FROM utterances u JOIN speakers s ON s.id=u.speaker_id
                   WHERE u.speaker_id=? AND s.name!=? LIMIT 1""", (speaker_id, name)
            ).fetchone():
                memory.display_changed(conn)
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
        trusted_final: bool = False,
    ) -> UtteranceView:
        now = utc_now_iso()
        with self._db.write_transaction() as conn:
            sign = False
            if self._db.decision_memory:
                meeting = conn.execute("SELECT source_mode,status FROM meetings WHERE id=?",
                                       (meeting_id,)).fetchone()
                if not meeting or meeting["status"] not in {"active", "paused"}:
                    raise ValueError("Invalid transcript session")
                sign = self.can_sign_sources and trusted_final and meeting["source_mode"] == "live"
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
            if sign:
                conn.execute("""UPDATE utterances SET dm_instance=?,dm_revision=1
                                WHERE id=? AND meeting_id=? AND dm_instance IS NULL""",
                             (secrets.token_hex(16), utterance_id, meeting_id))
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
        with self._db.write_transaction() as conn:
            if self._db.decision_memory and conn.execute(
                "SELECT 1 FROM utterances WHERE id=? AND speaker_id!=?", (utterance_id, speaker_id)
            ).fetchone():
                memory.invalidate(conn, [utterance_id])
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
            conn.execute(
                "UPDATE utterance_voiceprints SET speaker_id = ? WHERE utterance_id = ?",
                (speaker_id, utterance_id),
            )
        return self.get_utterance(utterance_id)

    # ------------------------------------------------------------------
    # Utterance voiceprints (Schema v7 / CCR-018)
    # ------------------------------------------------------------------

    def create_utterance_voiceprint(
        self,
        *,
        utterance_id: str,
        meeting_id: str,
        speaker_id: str,
        embedding_blob: bytes,
        duration_ms: int = 0,
    ) -> None:
        """Persist one 192-d voiceprint vector (768 bytes) for a finalized utterance.

        Raw audio is never stored. Re-writing the same utterance keeps a single row.
        """
        blob = bytes(embedding_blob)
        if len(blob) != UTTERANCE_VOICEPRINT_BYTES:
            raise ValueError(
                f"utterance voiceprint must be {UTTERANCE_VOICEPRINT_BYTES} bytes "
                "(192-d float32 little-endian)"
            )
        now_ms = int(time.time() * 1000)
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO utterance_voiceprints (
                    utterance_id, meeting_id, speaker_id, embedding_blob,
                    duration_ms, created_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(utterance_id) DO UPDATE SET
                    meeting_id = excluded.meeting_id,
                    speaker_id = excluded.speaker_id,
                    embedding_blob = excluded.embedding_blob,
                    duration_ms = excluded.duration_ms,
                    created_at_ms = excluded.created_at_ms
                """,
                (
                    utterance_id,
                    meeting_id,
                    speaker_id,
                    blob,
                    max(0, int(duration_ms)),
                    now_ms,
                ),
            )

    def list_utterance_voiceprints(self, meeting_id: str) -> list[UtteranceVoiceprintRecord]:
        """Return every stored utterance vector of one meeting in transcript order."""
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT
                    v.utterance_id,
                    v.meeting_id,
                    v.speaker_id AS stored_speaker_id,
                    v.embedding_blob,
                    v.duration_ms,
                    v.created_at_ms,
                    u.speaker_id,
                    u.text,
                    u.start_ms,
                    u.end_ms,
                    s.name AS speaker_name,
                    s.color AS speaker_color
                FROM utterance_voiceprints v
                INNER JOIN utterances u ON u.id = v.utterance_id
                INNER JOIN speakers s ON s.id = u.speaker_id
                WHERE u.meeting_id = ?
                ORDER BY u.start_ms ASC, u.created_at ASC, u.rowid ASC
                """,
                (meeting_id,),
            ).fetchall()
            return [
                UtteranceVoiceprintRecord(
                    utterance_id=str(row["utterance_id"]),
                    meeting_id=str(row["meeting_id"]),
                    speaker_id=str(row["speaker_id"]),
                    stored_speaker_id=(
                        str(row["stored_speaker_id"])
                        if row["stored_speaker_id"] is not None
                        else None
                    ),
                    embedding_blob=bytes(row["embedding_blob"]),
                    duration_ms=int(row["duration_ms"]),
                    created_at_ms=int(row["created_at_ms"]),
                    text=str(row["text"]),
                    start_ms=int(row["start_ms"]),
                    end_ms=int(row["end_ms"]),
                    speaker_name=str(row["speaker_name"]),
                    speaker_color=str(row["speaker_color"]),
                )
                for row in rows
            ]

    def count_utterance_voiceprints(self, meeting_id: str | None = None) -> int:
        with self._db.connection() as conn:
            if meeting_id is None:
                row = conn.execute("SELECT COUNT(*) AS n FROM utterance_voiceprints").fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM utterance_voiceprints WHERE meeting_id = ?",
                    (meeting_id,),
                ).fetchone()
            return int(row["n"]) if row is not None else 0

    def clear_utterance_voiceprints_for_speaker(self, speaker_id: str) -> int:
        """Delete every utterance vector currently or formerly owned by one speaker."""
        with self._db.connection() as conn:
            return self._delete_utterance_voiceprints_for_speaker_in_conn(conn, speaker_id)

    @staticmethod
    def _delete_utterance_voiceprints_for_speaker_in_conn(conn: Any, speaker_id: str) -> int:
        cur = conn.execute(
            """
            DELETE FROM utterance_voiceprints
            WHERE speaker_id = ?
               OR utterance_id IN (SELECT id FROM utterances WHERE speaker_id = ?)
            """,
            (speaker_id, speaker_id),
        )
        return int(cur.rowcount)

    def clear_all_utterance_voiceprints(self) -> int:
        with self._db.connection() as conn:
            cur = conn.execute("DELETE FROM utterance_voiceprints")
            return int(cur.rowcount)

    # ------------------------------------------------------------------
    # Bulk speaker reassignment (recluster apply, CCR-018)
    # ------------------------------------------------------------------

    def apply_speaker_assignments(
        self,
        *,
        meeting_id: str,
        assignments: Sequence[tuple[str, str]],
    ) -> SpeakerAssignmentResult:
        """Atomically apply `(utterance_id, speaker_key)` assignments for one meeting.

        - `speaker_key` is either an existing speaker id or a `new_<n>` key; every
          occurrence of the same key resolves to one newly created speaker.
        - Derived segments follow the speaker of their first utterance.
        - Affected speaker centroids are recomputed as the L2-normalized mean of
          their member utterance vectors.
        - Empty-speaker removal is fail-safe: only meeting-scoped, non-persistent,
          never-renamed speakers (default names ``我`` / ``他人`` / ``他人 N``) that
          lost their last utterance in this apply and own no utterance or segment
          reference are removed. User-renamed speakers, persistent voiceprint
          speakers, and `spk_self` / `spk_other` are always kept.
        """
        now = utc_now_iso()
        changed: list[str] = []
        created_ids: list[str] = []
        updated_ids: list[str] = []
        removed_records: list[SpeakerRecord] = []
        with self._db.write_transaction() as conn:
            # [REV-M-05] Step 1: snapshot action_items(id, owner_speaker_id) before reassigning utterances.
            has_ai_table = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'action_items'"
                ).fetchone()
                is not None
            )
            action_owner_snapshot: list[tuple[str, str]] = []
            if has_ai_table:
                action_owner_snapshot = [
                    (str(r["id"]), str(r["owner_speaker_id"]))
                    for r in conn.execute(
                        """
                        SELECT id, owner_speaker_id
                        FROM action_items
                        WHERE meeting_id = ? AND owner_speaker_id IS NOT NULL
                        """,
                        (meeting_id,),
                    ).fetchall()
                ]

            # 1) Resolve targets, creating speakers for unseen `new_<n>` keys.
            resolved: dict[str, str] = {}
            for _utterance_id, speaker_key in assignments:
                if speaker_key in resolved:
                    continue
                existing = conn.execute(
                    "SELECT id FROM speakers WHERE id = ?", (speaker_key,)
                ).fetchone()
                if existing is not None:
                    resolved[speaker_key] = str(existing["id"])
                    continue
                index = self._next_other_speaker_index_in_conn(conn, meeting_id)
                new_id = _make_speaker_id()
                conn.execute(
                    """
                    INSERT INTO speakers (
                        id, name, role, color, meeting_id, is_persistent,
                        embedding_blob, sample_duration_ms, created_at, updated_at
                    )
                    VALUES (?, ?, 'other', ?, ?, 0, NULL, 0, ?, ?)
                    """,
                    (
                        new_id,
                        f"他人 {index}",
                        SPEAKER_COLOR_PALETTE[(index - 1) % len(SPEAKER_COLOR_PALETTE)],
                        meeting_id,
                        now,
                        now,
                    ),
                )
                resolved[speaker_key] = new_id
                created_ids.append(new_id)

            # 2) Reassign utterances (no-ops keep their original confidence).
            source_ids: set[str] = set()
            target_ids: set[str] = set()
            for utterance_id, speaker_key in assignments:
                target_id = resolved[speaker_key]
                row = conn.execute(
                    "SELECT speaker_id FROM utterances WHERE id = ? AND meeting_id = ?",
                    (utterance_id, meeting_id),
                ).fetchone()
                if row is None:
                    raise ValueError(
                        f"Utterance {utterance_id!r} does not belong to meeting {meeting_id!r}"
                    )
                current_id = str(row["speaker_id"])
                if current_id == target_id:
                    continue
                conn.execute(
                    """
                    UPDATE utterances
                    SET speaker_id = ?, speaker_confidence = 1.0
                    WHERE id = ? AND meeting_id = ?
                    """,
                    (target_id, utterance_id, meeting_id),
                )
                conn.execute(
                    "UPDATE utterance_voiceprints SET speaker_id = ? WHERE utterance_id = ?",
                    (target_id, utterance_id),
                )
                changed.append(utterance_id)
                source_ids.add(current_id)
                target_ids.add(target_id)

            if self._db.decision_memory:
                memory.invalidate(conn, changed)

            # 3) Derived segments: primary speaker follows the segment's first utterance.
            if changed:
                changed_ids = set(changed)
                speaker_rows = {
                    str(row["id"]): row
                    for row in conn.execute(self._speaker_select_sql()).fetchall()
                }
                utterance_speakers = {
                    str(row["id"]): str(row["speaker_id"])
                    for row in conn.execute(
                        "SELECT id, speaker_id FROM utterances WHERE meeting_id = ?",
                        (meeting_id,),
                    ).fetchall()
                }
                segment_rows = conn.execute(
                    "SELECT id, speaker_id, utterance_ids_json FROM segments WHERE meeting_id = ?",
                    (meeting_id,),
                ).fetchall()
                for segment in segment_rows:
                    utterance_ids = _parse_str_list(str(segment["utterance_ids_json"]))
                    if not utterance_ids or not any(uid in changed_ids for uid in utterance_ids):
                        continue
                    first_id = next(
                        (uid for uid in utterance_ids if uid in utterance_speakers), None
                    )
                    if first_id is None:
                        continue
                    new_speaker_id = utterance_speakers[first_id]
                    if new_speaker_id == str(segment["speaker_id"]):
                        continue
                    speaker_row = speaker_rows.get(new_speaker_id)
                    if speaker_row is None:
                        continue
                    conn.execute(
                        """
                        UPDATE segments
                        SET speaker_id = ?, speaker_name = ?, speaker_color = ?
                        WHERE id = ?
                        """,
                        (
                            new_speaker_id,
                            str(speaker_row["name"]),
                            str(speaker_row["color"]),
                            str(segment["id"]),
                        ),
                    )

            # 4) Recompute centroids of every affected speaker from member vectors.
            affected_ids = [*created_ids, *sorted(source_ids | target_ids)]
            for speaker_id in affected_ids:
                rows = conn.execute(
                    """
                    SELECT v.embedding_blob, v.duration_ms
                    FROM utterance_voiceprints v
                    INNER JOIN utterances u ON u.id = v.utterance_id
                    WHERE u.speaker_id = ?
                    """,
                    (speaker_id,),
                ).fetchall()
                total = np.zeros(192, dtype=np.float64)
                count = 0
                duration_ms = 0
                for row in rows:
                    vector = np.frombuffer(bytes(row["embedding_blob"]), dtype="<f4")
                    if vector.size != 192 or not np.all(np.isfinite(vector)):
                        continue
                    total += vector.astype(np.float64)
                    count += 1
                    duration_ms += max(0, int(row["duration_ms"]))
                if count == 0:
                    continue
                norm = float(np.linalg.norm(total))
                if norm <= 1e-8:
                    continue
                centroid = (total / norm).astype("<f4")
                conn.execute(
                    """
                    UPDATE speakers
                    SET embedding_blob = ?, sample_duration_ms = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (centroid.tobytes(), duration_ms, now, speaker_id),
                )
                updated_ids.append(speaker_id)

            # [REV-M-05] Step 3: BEFORE cleaning empty temporary speakers, restore still-valid
            # owner_speaker_id bindings against the final participating speakers set (e.g. s1 <-> s2 swaps).
            if has_ai_table and action_owner_snapshot:
                final_participants = {
                    str(r["speaker_id"])
                    for r in conn.execute(
                        "SELECT DISTINCT speaker_id FROM utterances WHERE meeting_id = ?",
                        (meeting_id,),
                    ).fetchall()
                }
                for item_id, orig_speaker_id in action_owner_snapshot:
                    if orig_speaker_id not in final_participants:
                        continue
                    conn.execute(
                        """
                        UPDATE action_items
                        SET owner_speaker_id = ?, evidence_status = 'unverified', updated_at = ?
                        WHERE id = ? AND meeting_id = ? AND owner_speaker_id IS NULL
                        """,
                        (orig_speaker_id, now, item_id, meeting_id),
                    )

            # 5) Remove empty temporary speakers (fail-safe: never user-renamed ones).
            for speaker_id in sorted(source_ids):
                if speaker_id in (DEFAULT_SPEAKER_OTHER_ID, DEFAULT_SPEAKER_SELF_ID):
                    continue
                row = conn.execute(
                    self._speaker_select_sql("WHERE id = ?"), (speaker_id,)
                ).fetchone()
                if row is None:
                    continue
                if (
                    str(row["role"]) != "other"
                    or row["meeting_id"] is None
                    or str(row["meeting_id"]) != meeting_id
                    or bool(row["is_persistent"])
                ):
                    continue
                if not _is_auto_generated_speaker_name(str(row["name"])):
                    # Renamed by the user: keep even when empty (lead ruling 2026-12-14).
                    continue
                has_utterances = conn.execute(
                    "SELECT 1 FROM utterances WHERE speaker_id = ? LIMIT 1",
                    (speaker_id,),
                ).fetchone()
                if has_utterances is not None:
                    continue
                has_segments = conn.execute(
                    "SELECT 1 FROM segments WHERE speaker_id = ? LIMIT 1",
                    (speaker_id,),
                ).fetchone()
                if has_segments is not None:
                    continue
                removed_records.append(_row_to_speaker(row))
                conn.execute("DELETE FROM speakers WHERE id = ?", (speaker_id,))

        updated_utterances = [
            view for view in (self.get_utterance(uid) for uid in changed) if view is not None
        ]
        created_speakers = [
            record for record in (self.get_speaker(sid) for sid in created_ids) if record is not None
        ]
        created_set = set(created_ids)
        updated_speakers = [
            record
            for record in (self.get_speaker(sid) for sid in updated_ids if sid not in created_set)
            if record is not None
        ]
        return SpeakerAssignmentResult(
            updated_utterances=updated_utterances,
            created_speakers=created_speakers,
            updated_speakers=updated_speakers,
            removed_speakers=removed_records,
        )
