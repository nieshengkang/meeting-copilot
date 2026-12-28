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

SCHEMA_VERSION = 8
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


_V8_EXPLICIT_INDEXES: tuple[str, ...] = (
    "idx_action_items_meeting_status",
    "idx_action_items_status_updated",
    "idx_action_items_owner",
    "idx_action_items_source",
    "idx_action_items_identity",
    "idx_action_item_requests_run",
    "idx_action_item_requests_active_extract",
)

_V8_TRIGGERS: tuple[str, ...] = (
    "ai_guard_insert",
    "ai_guard_update",
    "ai_source_remove",
    "ai_source_identity",
    "ai_source_edit",
    "ai_speaker_change",
    "ai_revision_insert",
    "ai_revision_update",
    "ai_revision_delete",
    "ai_meeting_state",
)

_V8_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS action_items (
      id TEXT PRIMARY KEY NOT NULL,
      meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
      title TEXT NOT NULL CHECK (title = trim(title) AND length(title) BETWEEN 1 AND 240),
      owner_speaker_id TEXT REFERENCES speakers(id) ON DELETE SET NULL,
      owner_name TEXT NOT NULL DEFAULT '' CHECK (length(owner_name) <= 120),
      due_text TEXT NOT NULL DEFAULT '' CHECK (length(due_text) <= 120),
      priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('high','medium','low')),
      status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','cancelled')),
      source_utterance_id TEXT REFERENCES utterances(id) ON DELETE SET NULL,
      source_start_ms INTEGER CHECK (source_start_ms >= 0),
      evidence_quote TEXT NOT NULL DEFAULT '',
      evidence_status TEXT NOT NULL DEFAULT 'unverified' CHECK (evidence_status IN ('verified','unverified')),
      origin TEXT NOT NULL CHECK (origin IN ('ai','manual')),
      edited_by_user INTEGER NOT NULL CHECK (edited_by_user IN (0,1)),
      model TEXT NOT NULL DEFAULT '',
      provider TEXT NOT NULL,
      is_mock INTEGER NOT NULL CHECK (is_mock IN (0,1)),
      identity_key TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      CHECK ((origin = 'manual' AND edited_by_user = 1 AND is_mock = 0
              AND provider = 'manual' AND model = '')
          OR (origin = 'ai' AND length(model) > 0 AND identity_key IS NOT NULL
              AND ((is_mock = 1 AND lower(provider) = 'mock')
                OR (is_mock = 0 AND lower(provider) NOT IN ('','mock','manual')))))
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_action_items_meeting_status
      ON action_items(meeting_id, status, created_at, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_action_items_status_updated
      ON action_items(status, updated_at DESC, id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_action_items_owner ON action_items(owner_speaker_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_action_items_source ON action_items(source_utterance_id)
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_action_items_identity
      ON action_items(meeting_id, identity_key) WHERE identity_key IS NOT NULL
    """,
    """
    CREATE TABLE IF NOT EXISTS action_item_requests (
      meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
      request_id TEXT NOT NULL,
      operation TEXT NOT NULL CHECK (operation IN ('create','extract')),
      run_id TEXT NOT NULL,
      request_digest TEXT NOT NULL,
      state TEXT NOT NULL CHECK (state IN ('pending','joined','committed','failed','unknown')),
      owner_instance_id TEXT NOT NULL,
      created_at_ms INTEGER NOT NULL,
      lease_expires_at_ms INTEGER NOT NULL,
      PRIMARY KEY (meeting_id, request_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_action_item_requests_run
      ON action_item_requests(meeting_id, run_id)
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_action_item_requests_active_extract
      ON action_item_requests(meeting_id) WHERE operation = 'extract' AND state = 'pending'
    """,
    """
    CREATE TABLE IF NOT EXISTS action_item_suppressions (
      meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
      identity_key TEXT NOT NULL,
      PRIMARY KEY (meeting_id, identity_key)
    )
    """,
    # 10 finite-exception triggers (CCR-024 G1-02; strictly scoped to action_items consistency).
    """
    CREATE TRIGGER IF NOT EXISTS ai_guard_insert BEFORE INSERT ON action_items
    WHEN (NEW.source_utterance_id IS NULL AND
           (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
       OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
           AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
           AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
       OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
           AND u.speaker_id = NEW.owner_speaker_id))
    BEGIN
      SELECT RAISE(ABORT, 'invalid_action_reference');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_guard_update BEFORE UPDATE ON action_items
    WHEN NEW.meeting_id <> OLD.meeting_id OR NEW.id <> OLD.id
       OR (NEW.source_utterance_id IS NULL AND
           (NEW.source_start_ms IS NOT NULL OR NEW.evidence_quote <> '' OR NEW.evidence_status <> 'unverified'))
       OR (NEW.source_utterance_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM utterances u WHERE u.id = NEW.source_utterance_id
           AND u.meeting_id = NEW.meeting_id AND u.start_ms = NEW.source_start_ms
           AND length(trim(NEW.evidence_quote)) > 0 AND instr(u.text, NEW.evidence_quote) > 0))
       OR (NEW.owner_speaker_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM utterances u WHERE u.meeting_id = NEW.meeting_id
           AND u.speaker_id = NEW.owner_speaker_id))
    BEGIN
      SELECT RAISE(ABORT, 'invalid_action_reference');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_source_remove BEFORE DELETE ON utterances
    BEGIN
      UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
        evidence_quote = '', evidence_status = 'unverified',
        updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE source_utterance_id = OLD.id;
      UPDATE action_items SET owner_speaker_id = NULL, evidence_status = 'unverified',
        updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE meeting_id = OLD.meeting_id AND owner_speaker_id = OLD.speaker_id
        AND NOT EXISTS (SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
                        AND u.speaker_id = OLD.speaker_id AND u.id <> OLD.id);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_source_identity BEFORE UPDATE OF id, meeting_id ON utterances
    WHEN (NEW.id <> OLD.id OR NEW.meeting_id <> OLD.meeting_id)
      AND (EXISTS (SELECT 1 FROM action_items WHERE source_utterance_id = OLD.id)
        OR EXISTS (SELECT 1 FROM action_items WHERE meeting_id = OLD.meeting_id
                   AND owner_speaker_id = OLD.speaker_id))
    BEGIN
      SELECT RAISE(ABORT, 'referenced_utterance_identity');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_source_edit BEFORE UPDATE OF text, start_ms ON utterances
    WHEN NEW.text <> OLD.text OR NEW.start_ms <> OLD.start_ms
    BEGIN
      UPDATE action_items SET source_utterance_id = NULL, source_start_ms = NULL,
        evidence_quote = '', evidence_status = 'unverified',
        updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE source_utterance_id = OLD.id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_speaker_change AFTER UPDATE OF speaker_id ON utterances
    WHEN NEW.speaker_id <> OLD.speaker_id
    BEGIN
      UPDATE action_items SET evidence_status = 'unverified',
        owner_speaker_id = CASE WHEN owner_speaker_id = OLD.speaker_id AND NOT EXISTS (
          SELECT 1 FROM utterances u WHERE u.meeting_id = OLD.meeting_id
          AND u.speaker_id = OLD.speaker_id) THEN NULL ELSE owner_speaker_id END,
        updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE meeting_id = OLD.meeting_id
          AND (source_utterance_id = OLD.id OR owner_speaker_id = OLD.speaker_id);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_revision_insert AFTER INSERT ON action_items
    BEGIN
      UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_revision_update AFTER UPDATE ON action_items
    BEGIN
      UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.meeting_id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_revision_delete AFTER DELETE ON action_items
    BEGIN
      UPDATE meetings SET action_revision = action_revision + 1 WHERE id = OLD.meeting_id;
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS ai_meeting_state AFTER UPDATE OF status ON meetings
    WHEN OLD.status <> NEW.status
    BEGIN
      UPDATE meetings SET action_revision = action_revision + 1 WHERE id = NEW.id;
    END
    """,
)


def _apply_schema_v8(conn: sqlite3.Connection) -> None:
    """Idempotently upgrade a v7 (or older) database to Schema v8 (CCR-024)."""
    _add_column_if_missing(
        conn,
        table="summaries",
        column="template_id",
        ddl="TEXT NOT NULL DEFAULT 'prd_review'",
    )
    _add_column_if_missing(
        conn,
        table="summaries",
        column="revision",
        ddl="INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1)",
    )
    _add_column_if_missing(
        conn,
        table="meetings",
        column="action_revision",
        ddl="INTEGER NOT NULL DEFAULT 0 CHECK (action_revision >= 0)",
    )
    for stmt in _V8_STATEMENTS:
        conn.execute(stmt)


def _norm_sql(sql: str) -> str:
    """Normalize SQL whitespace and case for structural DDL comparison."""
    return " ".join((sql or "").lower().split())


def _verify_schema_v8(conn: sqlite3.Connection) -> None:
    """Verify Schema v8 tables, column specs, CHECKs, indexes, triggers, FKs, and row integrity."""
    # Ensure existing tables are genuine tables (not spoofed views).
    for table in ("meetings", "summaries", "action_items", "action_item_requests", "action_item_suppressions"):
        row = conn.execute(
            "SELECT type, sql FROM sqlite_master WHERE name = ?",
            (table,),
        ).fetchone()
        if row is None or str(row["type"]) != "table":
            raise RuntimeError(f"Schema v8 verification failed: {table} is not a real table")

    # Verify column types, notnull, default values, and primary keys.
    expected_col_specs: dict[str, dict[str, tuple[str, int, int]]] = {
        "summaries": {
            "template_id": ("TEXT", 1, 0),
            "revision": ("INTEGER", 1, 0),
        },
        "meetings": {
            "action_revision": ("INTEGER", 1, 0),
        },
        "action_items": {
            "id": ("TEXT", 1, 1),
            "meeting_id": ("TEXT", 1, 0),
            "title": ("TEXT", 1, 0),
            "owner_speaker_id": ("TEXT", 0, 0),
            "owner_name": ("TEXT", 1, 0),
            "due_text": ("TEXT", 1, 0),
            "priority": ("TEXT", 1, 0),
            "status": ("TEXT", 1, 0),
            "source_utterance_id": ("TEXT", 0, 0),
            "source_start_ms": ("INTEGER", 0, 0),
            "evidence_quote": ("TEXT", 1, 0),
            "evidence_status": ("TEXT", 1, 0),
            "origin": ("TEXT", 1, 0),
            "edited_by_user": ("INTEGER", 1, 0),
            "model": ("TEXT", 1, 0),
            "provider": ("TEXT", 1, 0),
            "is_mock": ("INTEGER", 1, 0),
            "identity_key": ("TEXT", 0, 0),
            "created_at": ("TEXT", 1, 0),
            "updated_at": ("TEXT", 1, 0),
        },
        "action_item_requests": {
            "meeting_id": ("TEXT", 1, 1),
            "request_id": ("TEXT", 1, 2),
            "operation": ("TEXT", 1, 0),
            "run_id": ("TEXT", 1, 0),
            "request_digest": ("TEXT", 1, 0),
            "state": ("TEXT", 1, 0),
            "owner_instance_id": ("TEXT", 1, 0),
            "created_at_ms": ("INTEGER", 1, 0),
            "lease_expires_at_ms": ("INTEGER", 1, 0),
        },
        "action_item_suppressions": {
            "meeting_id": ("TEXT", 1, 1),
            "identity_key": ("TEXT", 1, 2),
        },
    }
    for table, specs in expected_col_specs.items():
        actual_info = {
            str(r["name"]): (str(r["type"]).upper(), int(r["notnull"]), int(r["pk"]))
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for col_name, exp in specs.items():
            if col_name not in actual_info:
                raise RuntimeError(f"Schema v8 verification failed: {table} missing column {col_name}")
            if actual_info[col_name] != exp:
                raise RuntimeError(
                    f"Schema v8 verification failed: {table}.{col_name} spec {actual_info[col_name]} != {exp}"
                )

    # Verify required CHECK constraints in table DDL (incl. 'joined' in action_item_requests.state).
    req_table_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'action_item_requests'"
    ).fetchone()
    req_sql = _norm_sql(str(req_table_sql_row["sql"]) if req_table_sql_row else "")
    for snippet in (
        "state in ('pending','joined','committed','failed','unknown')",
        "operation in ('create','extract')",
    ):
        if snippet not in req_sql.replace(", ", ","):
            raise RuntimeError(f"Schema v8 verification failed: action_item_requests missing check {snippet!r}")

    ai_table_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'action_items'"
    ).fetchone()
    ai_sql = _norm_sql(str(ai_table_sql_row["sql"]) if ai_table_sql_row else "")
    for snippet in (
        "title = trim(title)",
        "length(title) between 1 and 240",
        "length(owner_name) <= 120",
        "length(due_text) <= 120",
        "lower(provider) = 'mock'",
        "provider = 'manual'",
    ):
        if snippet not in ai_sql:
            raise RuntimeError(f"Schema v8 verification failed: action_items missing check {snippet!r}")

    # Verify all 7 explicit indexes: name, uniqueness, columns, and partial WHERE clauses.
    expected_idx_specs: dict[str, tuple[str, int, tuple[str, ...], str | None]] = {
        "idx_action_items_meeting_status": (
            "action_items", 0, ("meeting_id", "status", "created_at", "id"), None
        ),
        "idx_action_items_status_updated": (
            "action_items", 0, ("status", "updated_at", "id"), None
        ),
        "idx_action_items_owner": ("action_items", 0, ("owner_speaker_id",), None),
        "idx_action_items_source": ("action_items", 0, ("source_utterance_id",), None),
        "idx_action_items_identity": (
            "action_items", 1, ("meeting_id", "identity_key"), "where identity_key is not null"
        ),
        "idx_action_item_requests_run": (
            "action_item_requests", 0, ("meeting_id", "run_id"), None
        ),
        "idx_action_item_requests_active_extract": (
            "action_item_requests", 1, ("meeting_id",), "where operation = 'extract' and state = 'pending'"
        ),
    }
    for idx_name, (tbl, exp_unique, exp_cols, exp_where) in expected_idx_specs.items():
        idx_sql_row = conn.execute(
            "SELECT tbl_name, sql FROM sqlite_master WHERE type = 'index' AND name = ?",
            (idx_name,),
        ).fetchone()
        if idx_sql_row is None or str(idx_sql_row["tbl_name"]) != tbl:
            raise RuntimeError(f"Schema v8 verification failed: missing index {idx_name} on {tbl}")
        idx_list = {
            str(r["name"]): int(r["unique"])
            for r in conn.execute(f"PRAGMA index_list({tbl})").fetchall()
        }
        if idx_list.get(idx_name) != exp_unique:
            raise RuntimeError(
                f"Schema v8 verification failed: index {idx_name} unique={idx_list.get(idx_name)} != {exp_unique}"
            )
        idx_cols = tuple(
            str(r["name"])
            for r in sorted(
                conn.execute(f"PRAGMA index_info({idx_name})").fetchall(),
                key=lambda x: int(x["seqno"]),
            )
        )
        if idx_cols != exp_cols:
            raise RuntimeError(f"Schema v8 verification failed: index {idx_name} cols {idx_cols} != {exp_cols}")
        if exp_where is not None and exp_where not in _norm_sql(str(idx_sql_row["sql"])):
            raise RuntimeError(f"Schema v8 verification failed: index {idx_name} missing clause {exp_where!r}")

    # Verify all 10 triggers exist with matching normalized SQL bodies.
    expected_trigger_sql: dict[str, str] = {}
    for stmt in _V8_STATEMENTS:
        ns = _norm_sql(stmt)
        if ns.startswith("create trigger if not exists "):
            rest = ns[len("create trigger if not exists "):]
            tname = rest.split(" ", 1)[0]
            expected_trigger_sql[tname] = ns.replace("create trigger if not exists ", "create trigger ", 1)
    for tname in _V8_TRIGGERS:
        trow = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (tname,),
        ).fetchone()
        if trow is None:
            raise RuntimeError(f"Schema v8 verification failed: missing trigger {tname}")
        actual_tsql = _norm_sql(str(trow["sql"]))
        if actual_tsql != expected_trigger_sql[tname]:
            raise RuntimeError(f"Schema v8 verification failed: trigger {tname} definition mismatch")

    # Verify foreign keys on ALL 3 new tables.
    expected_fks_by_table = {
        "action_items": {
            ("meeting_id", "meetings", "CASCADE"),
            ("owner_speaker_id", "speakers", "SET NULL"),
            ("source_utterance_id", "utterances", "SET NULL"),
        },
        "action_item_requests": {
            ("meeting_id", "meetings", "CASCADE"),
        },
        "action_item_suppressions": {
            ("meeting_id", "meetings", "CASCADE"),
        },
    }
    for tbl, exp_fks in expected_fks_by_table.items():
        actual_fks = {
            (str(r["from"]), str(r["table"]), str(r["on_delete"]).upper())
            for r in conn.execute(f"PRAGMA foreign_key_list({tbl})").fetchall()
        }
        if not exp_fks.issubset(actual_fks):
            raise RuntimeError(f"Schema v8 verification failed: unexpected {tbl} FKs {sorted(actual_fks)}")

    # Reject pre-existing cross-meeting or invalid references.
    bad_ref = conn.execute(
        """
        SELECT 1 FROM action_items a
        WHERE (a.source_utterance_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM utterances u
                 WHERE u.id = a.source_utterance_id
                   AND u.meeting_id = a.meeting_id
                   AND u.start_ms = a.source_start_ms
                   AND length(trim(a.evidence_quote)) > 0
                   AND instr(u.text, a.evidence_quote) > 0))
           OR (a.owner_speaker_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM utterances u
                 WHERE u.meeting_id = a.meeting_id
                   AND u.speaker_id = a.owner_speaker_id))
        LIMIT 1
        """
    ).fetchone()
    if bad_ref is not None:
        raise RuntimeError("Schema v8 verification failed: cross-meeting or invalid action_items reference detected")

    # Verify foreign key integrity across the database.
    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        raise RuntimeError(f"Schema v8 verification failed: foreign_key_check returned {len(fk_errors)} row(s)")


class Database:
    """Thread-safe SQLite wrapper using explicit parameterized SQL."""

    def __init__(
        self, db_path: Path, *, decision_memory: bool = False, sign_sources: bool = False,
    ) -> None:
        from .release_memory import is_official

        self._official = is_official(db_path)
        self.decision_memory = decision_memory
        self.sign_sources = decision_memory and sign_sources
        self._db_path = db_path
        self._lock = RLock()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def initialize(self) -> None:
        """Create data directory, open DB, verify WAL/FK, and migrate atomically (isolation_level=None)."""
        if self.decision_memory:
            from .decision_memory_schema import verify_startup

            with self._lock:
                verify_startup(self._db_path, release=self._official)
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        now_ms = int(time.time() * 1000)
        now_iso = utc_now_iso()
        with self._lock:
            conn = sqlite3.connect(str(self._db_path), timeout=10.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            in_tx = False
            try:
                wal_row = conn.execute("PRAGMA journal_mode=WAL;").fetchone()
                wal_mode = str(wal_row[0]).lower() if wal_row is not None else ""
                if str(self._db_path) != ":memory:" and wal_mode != "wal":
                    raise RuntimeError(f"Failed to enable WAL journal mode (got {wal_mode!r})")
                conn.execute("PRAGMA foreign_keys=ON;")
                fk_row = conn.execute("PRAGMA foreign_keys;").fetchone()
                if fk_row is None or int(fk_row[0]) != 1:
                    raise RuntimeError("Failed to enable SQLite foreign_keys enforcement")

                conn.execute("BEGIN IMMEDIATE")
                in_tx = True

                # Refuse unknown higher schema versions before touching any table.
                mig_tbl = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone()
                if mig_tbl is not None:
                    max_row = conn.execute("SELECT MAX(version) AS max_ver FROM schema_migrations").fetchone()
                    if max_row is not None and max_row["max_ver"] is not None:
                        if int(max_row["max_ver"]) > SCHEMA_VERSION:
                            raise RuntimeError(
                                f"Unsupported higher database schema version {int(max_row['max_ver'])} "
                                f"(expected <= {SCHEMA_VERSION})"
                            )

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
                _apply_schema_v8(conn)
                _verify_schema_v8(conn)
                for ver in range(1, SCHEMA_VERSION + 1):
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO schema_migrations (version, applied_at_ms)
                        VALUES (?, ?)
                        """,
                        (ver, now_ms),
                    )
                conn.execute("COMMIT")
                in_tx = False
            except Exception:
                if in_tx:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            finally:
                conn.close()

    def _connect(self, *, explicit: bool = False) -> sqlite3.Connection:
        # Never silently create an empty replacement if the verified file disappears.
        existing_only = self.decision_memory or self._official
        path = self._db_path.as_uri() + "?mode=rw" if existing_only else str(self._db_path)
        conn = sqlite3.connect(
            path, timeout=10.0, uri=existing_only, isolation_level=None if explicit else ""
        )
        if self._official:
            # An idle repository may outlive offline maintenance. Its first read
            # pins the WAL while open and blocks EXCLUSIVE schema transitions.
            from .decision_memory_schema import VERSION

            try:
                version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
                if version != (VERSION if self.decision_memory else SCHEMA_VERSION):
                    raise RuntimeError("Desktop database version changed, restart required")
            except Exception:
                conn.close()
                raise
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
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

    @contextmanager
    def write_transaction(self) -> Iterator[sqlite3.Connection]:
        """Open an explicit `isolation_level=None` + `BEGIN IMMEDIATE` write transaction."""
        with self._lock:
            conn = self._connect(explicit=True)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON;")
            in_tx = False
            try:
                conn.execute("BEGIN IMMEDIATE")
                in_tx = True
                if self.decision_memory:
                    from .decision_memory_repo import prune_receipts

                    prune_receipts(conn)
                yield conn
                conn.execute("COMMIT")
                in_tx = False
            except Exception:
                if in_tx:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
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
