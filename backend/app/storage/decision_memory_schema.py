"""Offline v8 -> v9 migration and verification. Never called by ordinary v8 boot."""

from __future__ import annotations

import os
import secrets
import shutil
import sqlite3
import stat
import tempfile
import time
from collections.abc import Iterable
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from .database import Database, _apply_schema_v6, _verify_schema_v8

VERSION = 9


def _hex(name: str, length: int = 32) -> str:
    return (
        f"typeof({name})='text' AND length({name})={length} "
        f"AND instr({name},char(0))=0 AND {name} NOT GLOB '*[^a-f0-9]*'"
    )


def _time(name: str) -> str:
    return (
        f"length({name})=20 AND substr({name},12,2)<'24' AND "
        f"strftime('%Y-%m-%dT%H:%M:%SZ',{name},'+0 seconds') IS {name}"
    )


def _label(name: str, size: int) -> str:
    return (
        f"{name} TEXT NOT NULL CHECK(typeof({name})='text' AND {name}=trim({name}) "
        f"AND instr({name},char(0))=0 AND length({name}) BETWEEN 1 AND {size})"
    )


_DDL = (
    """ALTER TABLE meetings ADD COLUMN dm_completed INTEGER NOT NULL DEFAULT 0
        CHECK(typeof(dm_completed)='integer' AND dm_completed IN (0,1))""",
    f"""ALTER TABLE utterances ADD COLUMN dm_instance TEXT DEFAULT NULL
        CHECK(dm_instance IS NULL OR ({_hex("dm_instance")}))""",
    """ALTER TABLE utterances ADD COLUMN dm_revision INTEGER NOT NULL DEFAULT 0
        CHECK(typeof(dm_revision)='integer' AND
            ((dm_instance IS NULL AND dm_revision=0) OR
             (dm_instance IS NOT NULL AND dm_revision>=1)))""",
    f"""CREATE TABLE dm_store (
        id INTEGER NOT NULL PRIMARY KEY CHECK(id=1),
        dataset_id TEXT NOT NULL CHECK({_hex("dataset_id")}),
        epoch INTEGER NOT NULL CHECK(typeof(epoch)='integer' AND epoch>=0)
    )""",
    f"""CREATE TABLE dm_versions (
        decision_id TEXT NOT NULL CHECK({_hex("decision_id")}),
        revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision BETWEEN 1 AND 32),
        previous_revision INTEGER,
        action TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('current','stale','superseded','withdrawn','revoked')),
        confirmed_at TEXT NOT NULL CHECK({_time("confirmed_at")}),
        state_at TEXT NOT NULL CHECK({_time("state_at")} AND state_at>=confirmed_at),
        state_seq INTEGER NOT NULL CHECK(typeof(state_seq)='integer' AND state_seq>0),
        {_label("object_label", 60)}, {_label("metric", 60)}, {_label("scope", 120)},
        meeting_id TEXT NOT NULL, utterance_id TEXT NOT NULL,
        source_instance TEXT NOT NULL CHECK({_hex("source_instance")}),
        source_revision INTEGER NOT NULL CHECK(typeof(source_revision)='integer' AND source_revision>=1),
        start_cp INTEGER NOT NULL CHECK(typeof(start_cp)='integer' AND start_cp>=0),
        end_cp INTEGER NOT NULL CHECK(typeof(end_cp)='integer' AND end_cp-start_cp BETWEEN 1 AND 240),
        lineage_digest TEXT NOT NULL CHECK({_hex("lineage_digest", 64)}),
        PRIMARY KEY(decision_id, revision),
        CHECK((revision=1 AND previous_revision IS NULL AND action='confirm') OR
              (revision>1 AND typeof(previous_revision)='integer' AND previous_revision=revision-1
               AND action IN ('revise','reconfirm','withdraw'))),
        CHECK((action='withdraw' AND state IN ('withdrawn','revoked')) OR
              (action!='withdraw' AND state!='withdrawn')),
        FOREIGN KEY(decision_id,previous_revision)
            REFERENCES dm_versions(decision_id,revision) ON DELETE CASCADE,
        FOREIGN KEY(meeting_id,utterance_id) REFERENCES utterances(meeting_id,id) ON DELETE CASCADE
    )""",
    f"""CREATE TABLE dm_receipts (
        operation_id TEXT NOT NULL PRIMARY KEY CHECK({_hex("operation_id")}),
        dataset_id TEXT NOT NULL CHECK({_hex("dataset_id")}),
        decision_id TEXT NOT NULL CHECK({_hex("decision_id")}),
        revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision BETWEEN 1 AND 32),
        action TEXT NOT NULL CHECK(action IN ('confirm','revise','reconfirm','withdraw','revoke')),
        committed_epoch INTEGER NOT NULL CHECK(typeof(committed_epoch)='integer' AND committed_epoch>0),
        committed_at TEXT NOT NULL CHECK({_time("committed_at")}),
        expires_at TEXT NOT NULL CHECK({_time("expires_at")} AND
            expires_at=strftime('%Y-%m-%dT%H:%M:%SZ',committed_at,'+1 day')),
        FOREIGN KEY(decision_id,revision) REFERENCES dm_versions(decision_id,revision) ON DELETE CASCADE
    )""",
    "CREATE UNIQUE INDEX ux_dm_utterance_owner ON utterances(meeting_id,id)",
    "CREATE UNIQUE INDEX ux_dm_utterance_instance ON utterances(dm_instance) WHERE dm_instance IS NOT NULL",
    """CREATE UNIQUE INDEX ux_dm_head ON dm_versions(decision_id)
        WHERE state IN ('current','stale','withdrawn','revoked')""",
    "CREATE INDEX ix_dm_source ON dm_versions(meeting_id,utterance_id,source_instance,start_cp,end_cp)",
    "CREATE INDEX ix_dm_order ON dm_versions(state_seq DESC,decision_id ASC,revision DESC)",
    "CREATE INDEX ix_dm_receipts ON dm_receipts(expires_at)",
    "CREATE INDEX ix_dm_receipt_owner ON dm_receipts(decision_id,revision)",
)


def check_path(path: Path, forbidden_roots: Iterable[Path] = ()) -> None:
    roots = list(forbidden_roots)
    if app_data := os.getenv("APPDATA"):
        roots.extend(Path(app_data) / name for name in ("Meeting Copilot", "meeting-copilot-frontend"))
    _check_files(path)
    for root in roots:
        if path.parent.is_relative_to(root.resolve()) or root.resolve().is_relative_to(path.parent):
            raise RuntimeError("Candidate directory overlaps protected data")


def _check_files(path: Path) -> None:
    if (
        not path.is_absolute()
        or path.resolve() != path
        or str(path).startswith("\\\\")
        or any(p.name.rstrip(". ") != p.name or ":" in p.name for p in (path, *path.parents))
    ):
        raise RuntimeError("Unsafe candidate path")
    for p in (
        *path.parents,
        path,
        Path(str(path) + "-wal"),
        Path(str(path) + "-shm"),
        Path(str(path) + "-journal"),
    ):
        if p.is_symlink() or (
            p.exists()
            and (
                getattr(p.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (not p.is_dir() and (not p.is_file() or p.stat().st_nlink != 1))
            )
        ):
            raise RuntimeError("Unsafe candidate path")


def _open(path: Path, mode: str) -> sqlite3.Connection:
    c = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA trusted_schema=OFF")
    return c


def _shape(c: sqlite3.Connection) -> dict[str, str]:
    rows = c.execute(
        "SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'"
    ).fetchall()
    shape = {name: sql for name, sql in rows}
    if len(shape) != len(rows):
        raise RuntimeError("Ambiguous candidate schema")
    return shape


@lru_cache(maxsize=4)
def _reference(version: int, *, legacy: bool = False) -> dict[str, str]:
    # Compare exact CHECKs, defaults, predicates, FK actions and trigger bodies against
    # fresh baseline DDL emitted by the same SQLite engine, never the input database.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "reference.db"
        Database(path).initialize()
        with closing(_open(path, "rw")) as c:
            if legacy:
                # Before v6, the speaker and confidence columns were appended
                # by ALTER TABLE. Reproduce that exact layout in the empty reference.
                c.execute("DROP INDEX idx_speakers_meeting_persistent")
                c.execute("ALTER TABLE utterances DROP COLUMN speaker_confidence")
                for field in ("meeting_id", "is_persistent", "embedding_blob", "sample_duration_ms"):
                    c.execute(f"ALTER TABLE speakers DROP COLUMN {field}")
                _apply_schema_v6(c)
            if version == VERSION:
                for sql in _DDL:
                    c.execute(sql)
            return _shape(c)


def _matches_schema(c: sqlite3.Connection, version: int, release: bool) -> bool:
    actual = _shape(c)
    expected = _reference(version)
    if actual == expected:
        return True
    if not release:
        return False

    # Historical CREATE statements were indented differently before v8.
    # Preserve every other character, including CHECKs, predicates and literals.
    def canonical(shape: dict[str, str]) -> dict[str, list[str]]:
        return {key: [line.lstrip(" ") for line in sql.split("\n")] for key, sql in shape.items()}

    normalized = canonical(actual)
    return normalized == canonical(expected) or normalized == canonical(_reference(version, legacy=True))


def _verify(
    c: sqlite3.Connection, version: int, *, registering: bool = False, release: bool = False,
) -> None:
    if release:
        # integrity_check revisits row pages in random UUID index order. Keep
        # a bounded, demand-filled cache on this maintenance connection only.
        # Unlike default_cache_size, cache_size never changes the file header.
        c.execute("PRAGMA cache_size=-131072")
    if (
        c.execute("PRAGMA foreign_keys").fetchone()[0] != 1
        or c.execute("PRAGMA journal_mode").fetchone()[0] != "wal"
        or not _matches_schema(c, version, release)
    ):
        raise RuntimeError("Candidate schema mismatch")
    expected = list(range(1, version + 1 - int(registering)))
    if [r[0] for r in c.execute("SELECT version FROM schema_migrations ORDER BY version")] != expected:
        raise RuntimeError("Candidate migration history mismatch")
    _verify_schema_v8(c)
    if (
        c.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or c.execute("PRAGMA foreign_key_check").fetchone() is not None
    ):
        raise RuntimeError("Candidate integrity failure")
    if version == VERSION:
        from .decision_memory_repo import chain, metadata, valid_head

        dataset, epoch = metadata(c)
        if c.execute(
            """SELECT 1 FROM dm_receipts
                        WHERE dataset_id!=? OR committed_epoch>? LIMIT 1""",
            (dataset, epoch),
        ).fetchone():
            raise RuntimeError("Candidate receipt mismatch")
        if c.execute("""SELECT 1 FROM dm_versions v JOIN utterances u
                        ON u.meeting_id=v.meeting_id AND u.id=v.utterance_id
                        WHERE u.dm_instance IS NOT v.source_instance
                           OR u.dm_revision<v.source_revision LIMIT 1""").fetchone():
            raise RuntimeError("Candidate evidence mismatch")
        for (decision_id,) in c.execute("SELECT DISTINCT decision_id FROM dm_versions"):
            versions = chain(c, decision_id)
            if versions[-1]["state"] == "current" and not valid_head(c, versions):
                raise RuntimeError("Invalid active decision lineage")


def verify_startup(db_path: Path, *, release: bool = False) -> None:
    from .decision_memory_repo import prune_receipts

    if release:
        from .release_memory import _require_official

        _require_official(db_path)
    else:
        check_path(db_path)
        with closing(_open(db_path, "ro")) as c:
            c.execute("BEGIN")
            _verify(c, VERSION)
    # On the desktop needs_protection already probed the store read-only.
    # Validate the entire snapshot under the write lock before any changes.
    # Both factory and lifespan initialization perform this check independently.
    with closing(_open(db_path, "rw")) as c:
        c.execute("BEGIN IMMEDIATE")
        _verify(c, VERSION, release=release)
        prune_receipts(c)
        c.commit()


def _counts(c: sqlite3.Connection) -> list[int]:
    return [
        c.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
        for (name,) in c.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")
    ]


def _migrate(c: sqlite3.Connection, *, release: bool = False) -> None:
    for sql in _DDL:
        c.execute(sql)
    c.execute("INSERT INTO dm_store VALUES(1,?,0)", (secrets.token_hex(16),))
    _verify(c, VERSION, registering=True, release=release)
    c.execute("INSERT INTO schema_migrations VALUES(9,?)", (int(time.time() * 1000),))


def initialize_isolated(db_path: Path, *, forbidden_roots: Iterable[Path]) -> None:
    """Explicit offline initializer for synthetic fixtures only. Caller stops all clients."""
    check_path(db_path, forbidden_roots)
    if db_path.exists():
        with closing(_open(db_path, "ro")) as c:
            c.execute("BEGIN")
            if "dm_store" in _shape(c):
                _verify(c, VERSION)
                return
            _verify(c, 8)
    elif db_path.parent.exists() and any(db_path.parent.iterdir()):
        raise RuntimeError("Candidate directory must be empty")
    size = sum(p.stat().st_size for p in (db_path, Path(str(db_path) + "-wal")) if p.exists())
    parent = next(p for p in db_path.parents if p.exists())
    if shutil.disk_usage(parent).free < 3 * size + 256 * 1024**2:
        raise RuntimeError("Insufficient space for candidate migration")
    if not db_path.exists():
        Database(db_path).initialize()
    # Hold a reserved write lock through backup, DDL and COMMIT. A separate reader
    # sees that exact pre-DDL WAL snapshot. The private copy never reaches a file.
    with closing(_open(db_path, "rw")) as c, closing(sqlite3.connect(":memory:")) as copy:
        c.execute("BEGIN IMMEDIATE")
        _verify(c, 8)
        with closing(_open(db_path, "ro")) as reader:
            reader.backup(copy)
        copy.row_factory = sqlite3.Row
        copy.execute("PRAGMA foreign_keys=ON")
        if (
            _shape(copy) != _reference(8)
            or _counts(c) != _counts(copy)
            or copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or copy.execute("PRAGMA foreign_key_check").fetchone() is not None
            or [r[0] for r in copy.execute("SELECT version FROM schema_migrations ORDER BY version")]
            != list(range(1, 9))
        ):
            raise RuntimeError("Candidate backup validation failed")
        _migrate(c)
        c.commit()
    verify_startup(db_path)
