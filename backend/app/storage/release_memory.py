"""Explicit offline v8/v9 transitions for the ordinary desktop profile.

A running desktop never upgrades its store as a side effect of inspection. The
desktop owns its single-instance lock and obtains separate user consent before
calling upgrade or rollback. No named backup survives the maintenance process.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

from . import decision_memory_schema as schema
from .database import SCHEMA_VERSION


def _target() -> Path | None:
    roaming = os.getenv("APPDATA")
    if not roaming or not Path(roaming).is_absolute():
        return None
    return Path(roaming) / "Meeting Copilot" / "data" / "meeting_copilot.db"


def is_official(path: Path) -> bool:
    """Lexical routing only. Do not probe a custom or isolated profile."""
    return path == _target()


def official_path() -> Path:
    path = _target()
    if path is None:
        raise RuntimeError("No desktop profile")
    schema._check_files(path)
    if any(p.exists() and not p.is_dir() for p in path.parents):
        raise RuntimeError("Invalid desktop directory")
    for suffix in ("", "-wal", "-shm", "-journal"):
        item = Path(str(path) + suffix)
        if item.exists() and (not item.is_file() or not path.is_file()):
            raise RuntimeError("Invalid or orphaned desktop database file")
    return path


def _require_official(path: Path) -> None:
    if not is_official(path) or path != official_path() or not path.is_file():
        raise RuntimeError("Existing desktop database required")


def needs_protection(path: Path) -> bool:
    """Route even partial v9 stores to strict initialization. Never grant access here."""
    if not is_official(path):
        return False
    if not official_path().exists():
        return False
    with closing(schema._open(path, "ro")) as c:
        c.execute("BEGIN")
        names = {r[0] for r in c.execute("SELECT lower(name) FROM sqlite_schema")}
        # A missing migration row must not route a damaged v9 through the v8 initializer.
        has_objects = any(name.startswith(("dm_", "ix_dm_", "ux_dm_")) for name in names)
        has_columns = any(
            r[1].lower().startswith("dm_")
            for table in ("meetings", "utterances")
            for r in c.execute(f"PRAGMA table_xinfo({table})")
        )
        newer = "schema_migrations" in names and c.execute(
            "SELECT 1 FROM schema_migrations WHERE version>? LIMIT 1", (SCHEMA_VERSION,)
        ).fetchone()
        if not (has_objects or has_columns or newer):
            return False
        return True


def ready(path: Path) -> bool:
    """Standalone offline check. Service startup validates in Database.initialize instead."""
    if not needs_protection(path):
        return False
    with closing(schema._open(path, "ro")) as c:
        c.execute("BEGIN")
        schema._verify(c, schema.VERSION, release=True)
        return True


def _check_backup(c: sqlite3.Connection, copy: sqlite3.Connection, version: int) -> None:
    copy.row_factory = sqlite3.Row
    copy.execute("PRAGMA foreign_keys=ON")
    copy.execute("PRAGMA trusted_schema=OFF")
    if (
        schema._shape(copy) != schema._shape(c)
        or schema._counts(copy) != schema._counts(c)
        or copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or copy.execute("PRAGMA foreign_key_check").fetchone() is not None
        or [r[0] for r in copy.execute("SELECT version FROM schema_migrations ORDER BY version")]
        != list(range(1, version + 1))
    ):
        raise RuntimeError("Desktop database backup validation failed")


def _check_history(before: sqlite3.Connection, after: sqlite3.Connection) -> None:
    """Compare every original business value, streaming large rows in rowid order."""
    for (table,) in before.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    ):
        if table.startswith("dm_") or table == "schema_migrations":
            continue
        # Both shapes have been verified against trusted DDL before using these names.
        columns = [
            f'"{r[1]}"' for r in before.execute(f'PRAGMA table_info("{table}")')
            if not r[1].startswith("dm_")
        ]
        query = f'SELECT rowid,{",".join(columns)} FROM "{table}" ORDER BY rowid'
        if any(a != b for a, b in zip_longest(before.execute(query), after.execute(query))):
            raise RuntimeError("Desktop history changed during migration")


def _downgrade(c: sqlite3.Connection) -> None:
    if c.execute("SELECT 1 FROM dm_versions LIMIT 1").fetchone() or c.execute(
        "SELECT 1 FROM dm_receipts LIMIT 1"
    ).fetchone():
        raise RuntimeError("Cannot discard existing decision records")
    # Reverse only v9 metadata. Restoring an old file would discard newer meetings
    # and could resurrect meetings that the user has since deleted.
    for sql in (
        "DROP TABLE dm_receipts",
        "DROP TABLE dm_versions",
        "DROP TABLE dm_store",
        "DROP INDEX ux_dm_utterance_owner",
        "DROP INDEX ux_dm_utterance_instance",
        "ALTER TABLE utterances DROP COLUMN dm_revision",
        "ALTER TABLE utterances DROP COLUMN dm_instance",
        "ALTER TABLE meetings DROP COLUMN dm_completed",
        "DELETE FROM schema_migrations WHERE version=9",
    ):
        c.execute(sql)


def _transition(path: Path, source: int, target: int) -> None:
    _require_official(path)
    with closing(schema._open(path, "ro")) as reader:
        reader.execute("BEGIN")
        schema._verify(reader, source, release=True)
    with closing(schema._open(path, "rw")) as c, closing(sqlite3.connect(":memory:")) as copy:
        # In WAL mode EXCLUSIVE must be selected before first access. It keeps
        # the lock across transactions until close, including during backup().
        c.execute("PRAGMA busy_timeout=0")
        if c.execute("PRAGMA locking_mode=EXCLUSIVE").fetchone()[0] != "exclusive":
            raise RuntimeError("Exclusive maintenance required")
        c.execute("PRAGMA synchronous=FULL")
        c.execute("BEGIN")
        schema._verify(c, source, release=True)
        size = sum(p.stat().st_size for p in (path, Path(str(path) + "-wal")) if p.exists())
        if shutil.disk_usage(path.parent).free < 3 * size + 256 * 1024**2:
            raise RuntimeError("Insufficient space for desktop maintenance")
        c.backup(copy)
        _check_backup(c, copy, source)
        c.commit()

        # Connection close aborts any incomplete transaction on error.
        c.execute("BEGIN IMMEDIATE")
        if target == schema.VERSION:
            schema._migrate(c, release=True)
        else:
            _downgrade(c)
        schema._verify(c, target, release=True)
        _check_history(copy, c)
        c.commit()


def upgrade(path: Path) -> None:
    """Upgrade an existing official v8 store once, after explicit consent."""
    _transition(path, SCHEMA_VERSION, schema.VERSION)


def rollback(path: Path) -> None:
    """Return to v8 only if there are no decisions or receipts to lose."""
    _transition(path, schema.VERSION, SCHEMA_VERSION)
