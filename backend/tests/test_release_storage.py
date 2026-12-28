"""v1.15 official profile transitions. Every database is synthetic and disposable."""

import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.storage import decision_memory_repo as dm
from app.storage import decision_memory_schema as schema
from app.storage import release_memory as release
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import V1EnhRepository


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "模拟资料"))
    path = tmp_path / "模拟资料/Meeting Copilot/data/meeting_copilot.db"
    assert release.official_path() == path
    return path


def _meeting(db, key):
    repo = MeetingRepository(db)
    repo.create_meeting(meeting_id=key, title=f"合成会议 {key}", source_mode="live")
    repo.create_utterance(
        meeting_id=key, utterance_id="u" + key, channel="mic", speaker_id="spk_self",
        text="决定退款。", start_ms=10, end_ms=20, trusted_final=True,
    )
    repo.create_utterance_voiceprint(
        meeting_id=key, utterance_id="u" + key, speaker_id="spk_self",
        embedding_blob=bytes(range(256)) * 3,
    )
    with db.connection() as c:
        c.execute("UPDATE meetings SET started_at='2025-01-01T00:00:00Z' WHERE id=?", (key,))
    repo.update_meeting_status(
        key, status="ended", ended_at="2025-01-01T00:01:00Z", trusted_stop=True,
    )


def test_install_does_not_migrate_and_upgrade_preserves_history(profile):
    path = profile
    assert not release.ready(path) and not path.exists()
    with pytest.raises(RuntimeError):
        release.upgrade(path)
    old = Database(path)
    old.initialize()
    _meeting(old, "A")
    old.set_kv("example", '"测试设置"')
    with old.connection() as c:
        c.execute(
            """INSERT INTO kb_documents(id,kb_id,filename,file_ext,file_path,created_at,updated_at,content_md)
               VALUES('d','default','合成.md','md','sample.md','a','a','合成文档')"""
        )
        c.execute(
            """INSERT INTO summaries(meeting_id,content_md,created_at,updated_at)
               VALUES('A','合成纪要','a','a')"""
        )
    old.initialize()
    assert not release.ready(path)
    with pytest.raises(RuntimeError):
        schema.initialize_isolated(path, forbidden_roots=[])
    release.upgrade(path)
    assert release.ready(path)
    with pytest.raises(RuntimeError):
        old.initialize()
    with pytest.raises(RuntimeError):
        release.upgrade(path)
    db = Database(path, decision_memory=True)
    db.initialize()
    db.initialize()
    assert not db.sign_sources
    with db.connection() as c:
        assert tuple(c.execute("SELECT dm_instance,dm_revision FROM utterances").fetchone()) == (None, 0)
        assert c.execute("SELECT dm_completed FROM meetings").fetchone()[0] == 0
        assert c.execute("SELECT content_md FROM summaries").fetchone()[0] == "合成纪要"
        assert c.execute("SELECT embedding_blob FROM utterance_voiceprints").fetchone()[0] == bytes(range(256)) * 3
    _meeting(db, "B")
    assert V1EnhRepository(db).delete_meeting_cascade("A")
    db.set_kv("example", '"最新设置"')
    release.rollback(path)
    assert not release.ready(path)
    old.initialize()
    assert old.get_kv("example") == '"最新设置"'
    with old.connection() as c:
        assert [r[0] for r in c.execute("SELECT id FROM meetings")] == ["B"]
        assert [r[0] for r in c.execute("SELECT id FROM utterances")] == ["uB"]
        assert c.execute("SELECT content_md FROM kb_documents").fetchone()[0] == "合成文档"
        assert c.execute("SELECT embedding_blob FROM utterance_voiceprints").fetchone()[0] == bytes(range(256)) * 3
        schema._verify(c, 8)
    assert list(path.parent.iterdir()) == [path]


def test_historical_pre_v6_column_order(profile):
    # Before v6 the speaker metadata and utterance confidence were added by ALTER.
    profile.parent.mkdir(parents=True)
    with closing(sqlite3.connect(profile)) as c:
        c.executescript("""
                CREATE TABLE speakers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    color TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE utterances (
                    id TEXT PRIMARY KEY,
                    meeting_id TEXT NOT NULL,
                    speaker_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    text TEXT NOT NULL,
                    start_ms INTEGER NOT NULL DEFAULT 0,
                    end_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE,
                    FOREIGN KEY (speaker_id) REFERENCES speakers(id)
                );
        """)
    old = Database(profile)
    old.initialize()
    _meeting(old, "A")
    release.upgrade(profile)
    assert release.ready(profile)
    Database(profile, decision_memory=True).initialize()
    release.rollback(profile)
    old.initialize()
    with old.connection() as c:
        assert tuple(c.execute("SELECT text,speaker_confidence FROM utterances").fetchone()) == ("决定退款。", 1.0)


def test_no_loss_of_decisions_and_cascade_when_off(profile):
    Database(profile).initialize()
    release.upgrade(profile)
    db = Database(profile, decision_memory=True, sign_sources=True)
    db.initialize()
    _meeting(db, "A")
    with db.write_transaction() as c:
        dataset, epoch = dm.metadata(c)
        dm.commit(
            c, operation_id="1" * 32, dataset_id=dataset, epoch=epoch, action="confirm", target=None,
            source={"meeting_id": "A", "utterance_id": "uA", "start_cp": 0, "end_cp": 4},
            labels={"object_label": "退款", "metric": "额度", "scope": "测试"},
        )
    with pytest.raises(RuntimeError, match="Cannot discard"):
        release.rollback(profile)
    off = Database(profile, decision_memory=True)
    off.initialize()
    with off.connection() as c:
        assert c.execute("SELECT count(*) FROM dm_versions").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM dm_receipts").fetchone()[0] == 1
    assert V1EnhRepository(off).delete_meeting_cascade("A")
    release.rollback(profile)
    Database(profile).initialize()
    assert not release.ready(profile)


@pytest.mark.parametrize("direction", ["upgrade", "rollback"])
@pytest.mark.parametrize("failure", ["busy", "space", "copy", "transaction", "history"])
def test_failure_is_atomic(profile, direction, failure, monkeypatch):
    db = Database(profile)
    db.initialize()
    _meeting(db, "A")
    upgrading = direction == "upgrade"
    if not upgrading:
        release.upgrade(profile)
    transition = release.upgrade if upgrading else release.rollback
    with closing(schema._open(profile, "ro")) as reader, monkeypatch.context() as patch:
        if failure == "busy":
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM meetings").fetchall()
        elif failure == "space":
            patch.setattr(release.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
        elif failure == "copy":
            patch.setattr(schema, "_counts", lambda c: [id(c)])
        elif failure == "transaction":
            def interrupt(c, **_):
                c.execute("DELETE FROM utterances")
                raise RuntimeError("Interrupted")
            if upgrading:
                patch.setattr(schema, "_migrate", interrupt)
            else:
                patch.setattr(release, "_downgrade", interrupt)
        elif failure == "history":
            check = release._check_history

            def changed(copy, c):
                c.execute("UPDATE utterances SET text='unexpected'")
                check(copy, c)
            patch.setattr(release, "_check_history", changed)
        with pytest.raises((RuntimeError, sqlite3.OperationalError)):
            transition(profile)
    assert release.ready(profile) is not upgrading
    with closing(schema._open(profile, "ro")) as c:
        schema._verify(c, 8 if upgrading else 9, release=True)
        assert c.execute("SELECT text FROM utterances").fetchone()[0] == "决定退款。"


@pytest.mark.parametrize("damage", [
    "DELETE FROM schema_migrations WHERE version=9",
    "DROP TABLE dm_receipts",
    "INSERT INTO schema_migrations VALUES(10,0)",
    "DROP TRIGGER {trigger}",
])
def test_damaged_v9_must_not_fall_back_to_v8(profile, damage):
    Database(profile).initialize()
    release.upgrade(profile)
    with closing(schema._open(profile, "rw")) as c:
        trigger = c.execute("SELECT name FROM sqlite_schema WHERE type='trigger' LIMIT 1").fetchone()[0]
        c.execute(damage.format(trigger=trigger))
    with pytest.raises(RuntimeError):
        release.ready(profile)
    with pytest.raises(RuntimeError):
        release.rollback(profile)


def test_path_contract_and_non_target_ignored(profile, tmp_path, monkeypatch):
    for other in (tmp_path / "beta/meeting_copilot.db", profile.with_name("wrong.db")):
        assert not release.ready(other)
        with pytest.raises(RuntimeError):
            release.upgrade(other)
        with pytest.raises(RuntimeError):
            release.rollback(other)
        assert not other.exists()
    monkeypatch.delenv("APPDATA")
    with pytest.raises(RuntimeError):
        release.official_path()
    monkeypatch.setenv("APPDATA", "relative")
    with pytest.raises(RuntimeError):
        release.official_path()


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_reject_hard_links(profile, tmp_path, suffix):
    Database(profile).initialize()
    alias = tmp_path / "alias.db"
    source = Path(str(profile) + suffix)
    source.touch(exist_ok=True)
    alias.hardlink_to(source)
    with pytest.raises(RuntimeError):
        release.ready(profile)
    with pytest.raises(RuntimeError):
        release.upgrade(profile)


def test_reject_orphan_wal(profile):
    profile.parent.mkdir(parents=True)
    Path(str(profile) + "-wal").touch()
    with pytest.raises(RuntimeError):
        release.official_path()
    assert not profile.exists()


def test_stale_repositories_cannot_write_across_offline_transitions(profile):
    old = Database(profile)
    old.initialize()
    release.upgrade(profile)
    with pytest.raises(RuntimeError, match="restart required"):
        old.set_kv("test", '"wrong version"')
    current = Database(profile, decision_memory=True)
    current.initialize()
    assert current.get_kv("test") is None
    release.rollback(profile)
    with pytest.raises(RuntimeError, match="restart required"):
        current.set_kv("test", '"wrong version"')
    assert old.get_kv("test") is None


def test_official_profile_does_not_recreate_missing_store(profile):
    db = Database(profile)
    db.initialize()
    profile.rename(profile.with_name("moved.db"))
    with pytest.raises(sqlite3.OperationalError):
        db.set_kv("test", '"unexpected"')
    assert not profile.exists()
