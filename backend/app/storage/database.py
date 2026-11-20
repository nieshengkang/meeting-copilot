"""SQLite database connection and schema migration wrapper.

All direct SQLite operations in the backend are encapsulated in this module.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

SCHEMA_VERSION = 1


class Database:
    """Thread-safe SQLite wrapper using explicit parameterized SQL."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = RLock()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def initialize(self) -> None:
        """Create data directory, open DB, configure pragmas, and apply M1 schema."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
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
                INSERT OR IGNORE INTO schema_migrations (version, applied_at_ms)
                VALUES (?, ?)
                """,
                (SCHEMA_VERSION, int(time.time() * 1000)),
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self._db_path), timeout=10.0)
            conn.row_factory = sqlite3.Row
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
