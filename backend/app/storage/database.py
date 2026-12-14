"""SQLite database connection and schema migration wrapper.

All direct SQLite operations in the backend are encapsulated in this module.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

SCHEMA_VERSION = 7
DEFAULT_KB_ID = "default"
DEFAULT_KB_NAME = "默认知识库"
DEFAULT_SPEAKER_SELF_ID = "spk_self"
DEFAULT_SPEAKER_SELF_NAME = "我"
DEFAULT_SPEAKER_SELF_COLOR = "#059669"
DEFAULT_SPEAKER_OTHER_ID = "spk_other"
DEFAULT_SPEAKER_OTHER_NAME = "他人"
DEFAULT_SPEAKER_OTHER_COLOR = "#2563eb"


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601 with trailing Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row["name"]) for row in rows}


def _add_column_if_missing(
    conn: sqlite3.Connection,
    *,
    table: str,
    column: str,
    ddl: str,
) -> None:
    if column in _table_columns(conn, table):
        return
    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _apply_schema_v6(conn: sqlite3.Connection) -> None:
    """Idempotently upgrade a v5 (or older) database to Schema v6."""
    _add_column_if_missing(
        conn, table="speakers", column="meeting_id", ddl="TEXT DEFAULT NULL"
    )
    _add_column_if_missing(
        conn,
        table="speakers",
        column="is_persistent",
        ddl="INTEGER NOT NULL DEFAULT 0",
    )
    _add_column_if_missing(
        conn, table="speakers", column="embedding_blob", ddl="BLOB DEFAULT NULL"
    )
    _add_column_if_missing(
        conn,
        table="speakers",
        column="sample_duration_ms",
        ddl="INTEGER NOT NULL DEFAULT 0",
    )
    _add_column_if_missing(
        conn,
        table="utterances",
        column="speaker_confidence",
        ddl="REAL NOT NULL DEFAULT 1.0",
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_speakers_meeting_persistent
        ON speakers(meeting_id, is_persistent)
        """
    )


def _apply_schema_v7(conn: sqlite3.Connection) -> None:
    """Idempotently upgrade a v6 (or older) database to Schema v7 (CCR-018).

    Adds per-utterance 192-d voiceprint vectors (768 bytes each, no audio) so a
    finished meeting can be globally re-clustered. Cascades on utterance/meeting
    deletion and is covered by the existing voiceprint clearing endpoints.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS utterance_voiceprints (
            utterance_id TEXT PRIMARY KEY REFERENCES utterances(id) ON DELETE CASCADE,
            meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
            speaker_id TEXT,
            embedding_blob BLOB NOT NULL,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            created_at_ms INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_utterance_voiceprints_meeting
        ON utterance_voiceprints(meeting_id)
        """
    )


class Database:
    """Thread-safe SQLite wrapper using explicit parameterized SQL."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = RLock()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def initialize(self) -> None:
        """Create data directory, open DB, configure pragmas, and apply M1/M2 schema."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        now_ms = int(time.time() * 1000)
        now_iso = utc_now_iso()
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at_ms INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at_ms INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_bases (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    embedding_provider TEXT NOT NULL DEFAULT 'mock',
                    embedding_model TEXT NOT NULL DEFAULT 'mock-embed',
                    embedding_dim INTEGER NOT NULL DEFAULT 64,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_documents (
                    id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '',
                    file_ext TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    file_path TEXT NOT NULL,
                    content_md TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'processing',
                    error_message TEXT NOT NULL DEFAULT '',
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (kb_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_documents_kb_filename
                ON kb_documents(kb_id, filename)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_documents_kb_enabled_status
                ON kb_documents(kb_id, enabled, status)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_chunks (
                    id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    heading_path TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    char_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (kb_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE,
                    FOREIGN KEY (doc_id) REFERENCES kb_documents(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc_idx
                ON kb_chunks(doc_id, chunk_index)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_chunks_kb
                ON kb_chunks(kb_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    kb_ids_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    source_mode TEXT NOT NULL DEFAULT 'mock',
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    duration_s INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_meetings_created_at
                ON meetings(created_at DESC)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_meetings_status
                ON meetings(status)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS speakers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    color TEXT NOT NULL,
                    meeting_id TEXT DEFAULT NULL,
                    is_persistent INTEGER NOT NULL DEFAULT 0,
                    embedding_blob BLOB DEFAULT NULL,
                    sample_duration_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS utterances (
                    id TEXT PRIMARY KEY,
                    meeting_id TEXT NOT NULL,
                    speaker_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    text TEXT NOT NULL,
                    start_ms INTEGER NOT NULL DEFAULT 0,
                    end_ms INTEGER NOT NULL DEFAULT 0,
                    speaker_confidence REAL NOT NULL DEFAULT 1.0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE,
                    FOREIGN KEY (speaker_id) REFERENCES speakers(id)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_utterances_meeting_start
                ON utterances(meeting_id, start_ms ASC, created_at ASC)
                """
            )
            _apply_schema_v6(conn)
            _apply_schema_v7(conn)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS segments (
                    id TEXT PRIMARY KEY,
                    meeting_id TEXT NOT NULL,
                    seq_num INTEGER NOT NULL,
                    speaker_id TEXT NOT NULL,
                    speaker_name TEXT NOT NULL,
                    speaker_color TEXT NOT NULL,
                    start_ms INTEGER NOT NULL DEFAULT 0,
                    end_ms INTEGER NOT NULL DEFAULT 0,
                    raw_text TEXT NOT NULL,
                    utterance_ids_json TEXT NOT NULL DEFAULT '[]',
                    is_merged INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_segments_meeting_seq
                ON segments(meeting_id, seq_num ASC, created_at ASC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS explanations (
                    segment_id TEXT PRIMARY KEY,
                    meeting_id TEXT NOT NULL,
                    verbosity TEXT NOT NULL DEFAULT 'standard',
                    talk_md TEXT NOT NULL DEFAULT '',
                    logic_md TEXT NOT NULL DEFAULT '',
                    relation_md TEXT NOT NULL DEFAULT '',
                    questions_md TEXT NOT NULL DEFAULT '',
                    content_md TEXT NOT NULL DEFAULT '',
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    model TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT 'mock',
                    is_mock INTEGER NOT NULL DEFAULT 1,
                    used_fallback INTEGER NOT NULL DEFAULT 0,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    feedback INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (segment_id) REFERENCES segments(id) ON DELETE CASCADE,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_explanations_meeting
                ON explanations(meeting_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meeting_qas (
                    id TEXT PRIMARY KEY,
                    meeting_id TEXT NOT NULL,
                    segment_id TEXT,
                    selected_text TEXT,
                    question TEXT NOT NULL,
                    answer_md TEXT NOT NULL DEFAULT '',
                    citations_json TEXT NOT NULL DEFAULT '[]',
                    model TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT 'mock',
                    is_mock INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'streaming',
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_meeting_qas_meeting_created
                ON meeting_qas(meeting_id, created_at ASC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS summaries (
                    meeting_id TEXT PRIMARY KEY,
                    content_md TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT 'mock',
                    is_mock INTEGER NOT NULL DEFAULT 1,
                    used_map_reduce INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_terms (
                    id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    term TEXT NOT NULL,
                    definition TEXT NOT NULL DEFAULT '',
                    source_chunk_id TEXT,
                    source_doc_id TEXT,
                    source_doc_name TEXT NOT NULL DEFAULT '',
                    source_heading_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (kb_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_terms_kb_lower_term
                ON kb_terms(kb_id, lower(term))
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_kb_terms_kb
                ON kb_terms(kb_id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS usage_records (
                    id TEXT PRIMARY KEY,
                    meeting_id TEXT,
                    kind TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'mock',
                    model TEXT NOT NULL DEFAULT '',
                    is_mock INTEGER NOT NULL DEFAULT 1,
                    audio_ms INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_cny REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_usage_records_meeting
                ON usage_records(meeting_id)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_usage_records_kind
                ON usage_records(kind)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_usage_records_created_at
                ON usage_records(created_at)
                """
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO knowledge_bases (
                    id, name, description, enabled,
                    embedding_provider, embedding_model, embedding_dim,
                    created_at, updated_at
                )
                VALUES (?, ?, '', 1, 'mock', 'mock-embed', 64, ?, ?)
                """,
                (DEFAULT_KB_ID, DEFAULT_KB_NAME, now_iso, now_iso),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO speakers (
                    id, name, role, color, created_at, updated_at
                )
                VALUES (?, ?, 'self', ?, ?, ?)
                """,
                (
                    DEFAULT_SPEAKER_SELF_ID,
                    DEFAULT_SPEAKER_SELF_NAME,
                    DEFAULT_SPEAKER_SELF_COLOR,
                    now_iso,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO speakers (
                    id, name, role, color, created_at, updated_at
                )
                VALUES (?, ?, 'other', ?, ?, ?)
                """,
                (
                    DEFAULT_SPEAKER_OTHER_ID,
                    DEFAULT_SPEAKER_OTHER_NAME,
                    DEFAULT_SPEAKER_OTHER_COLOR,
                    now_iso,
                    now_iso,
                ),
            )
            for ver in range(1, SCHEMA_VERSION + 1):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO schema_migrations (version, applied_at_ms)
                    VALUES (?, ?)
                    """,
                    (ver, now_ms),
                )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self._db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def get_kv(self, key: str) -> str | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?",
                (key,),
            ).fetchone()
            return str(row["value_json"]) if row is not None else None

    def set_kv(self, key: str, value_json: str) -> None:
        now_ms = int(time.time() * 1000)
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at_ms)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at_ms = excluded.updated_at_ms
                """,
                (key, value_json, now_ms),
            )
