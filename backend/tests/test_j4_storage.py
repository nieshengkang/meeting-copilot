"""CCR-029 A04–A14. Synthetic local SQLite data only."""

import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from app.storage import decision_memory_repo as dm
from app.storage import decision_memory_schema as schema
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import V1EnhRepository

LABELS = {"object_label": "商城退款", "metric": "首单上限", "scope": "新用户"}


def create(repo, key, *, signed=True):
    repo.create_meeting(meeting_id=key, title=key, source_mode="live")
    repo.create_utterance(
        utterance_id="u" + key,
        meeting_id=key,
        speaker_id="spk_self",
        channel="mic",
        text="决定退款。",
        start_ms=0,
        end_ms=1,
        trusted_final=signed,
    )
    day = "ABCX".index(key) + 1
    with repo._db.connection() as c:
        c.execute("UPDATE meetings SET started_at=? WHERE id=?", (f"2025-01-0{day}T00:00:00Z", key))
    repo.update_meeting_status(key, status="ended", ended_at=f"2025-01-0{day}T00:01:00Z", trusted_stop=signed)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "candidate" / "meeting_copilot.db"
    schema.initialize_isolated(path, forbidden_roots=[tmp_path / "ordinary"])
    db = Database(path, decision_memory=True, sign_sources=True)
    db.initialize()
    for key in "ABCX":
        create(MeetingRepository(db), key)
    return db


def source(key):
    return {"meeting_id": key, "utterance_id": "u" + key, "start_cp": 0, "end_cp": 4}


def change(db, key=None, target=None, action="confirm", expected=None):
    with db.write_transaction() as c:
        dataset, epoch = dm.metadata(c)
        return dm.commit(
            c,
            operation_id=secrets.token_hex(16),
            dataset_id=dataset,
            epoch=epoch if expected is None else expected,
            action=action,
            target=None
            if not target
            else {
                "decision_id": target["decision_id"],
                "revision": target["revision"],
                "state": target["outcome"],
                "epoch": str(epoch),
            },
            source=source(key) if key else None,
            labels=LABELS if action == "confirm" else None,
        )


def test_v8_upgrade_no_backfill(tmp_path):
    path = tmp_path / "db"
    old = Database(path)
    old.initialize()
    create(MeetingRepository(old), "A", signed=False)
    with old.connection() as c:
        before = schema._shape(c)
        rows = [tuple(c.execute(f"SELECT * FROM {t}").fetchone()) for t in ("meetings", "utterances")]
    schema.initialize_isolated(path, forbidden_roots=[])
    db = Database(path, decision_memory=True)
    db.initialize()
    db.initialize()
    with dm.snapshot(db) as c:
        assert len(schema._shape(c)) == len(before) + 10
        assert c.execute("SELECT count(*) FROM sqlite_schema WHERE type='trigger'").fetchone()[0] == 10
        assert tuple(c.execute("SELECT * FROM meetings").fetchone()) == (*rows[0], 0)
        assert tuple(c.execute("SELECT * FROM utterances").fetchone()) == (*rows[1], None, 0)
        assert dm.metadata(c)[1] == 0 and not list(dm.heads(c, None))
    with pytest.raises(RuntimeError):
        old.initialize()


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM schema_migrations WHERE version=4",
        "INSERT INTO schema_migrations VALUES(10,0)",
        "DROP TABLE schema_migrations",
        "CREATE VIEW dm_store AS SELECT 1",
        "ALTER TABLE meetings ADD COLUMN dm_completed INTEGER DEFAULT 1",
        "DROP INDEX idx_utterances_meeting_start",
        "DROP TRIGGER {trigger}",
        "DELETE FROM schema_migrations WHERE version=8",
        "INSERT INTO utterances(id,meeting_id,speaker_id,channel,text,created_at) VALUES('u','m','s','mic','x','t')",
    ],
)
def test_bad_v8_never_repaired(tmp_path, sql):
    path = tmp_path / "db"
    db = Database(path)
    db.initialize()
    with db.connection() as c:
        c.execute("PRAGMA foreign_keys=OFF")
        trigger = c.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchone()[0]
        c.execute(sql.format(trigger=trigger))
        shape = schema._shape(c)
    with pytest.raises(RuntimeError):
        schema.initialize_isolated(path, forbidden_roots=[])
    with db.connection() as c:
        assert schema._shape(c) == shape


def test_isolation_space_and_backup(tmp_path, monkeypatch):
    path = tmp_path / "db"
    with pytest.raises(RuntimeError):
        schema.initialize_isolated(path, forbidden_roots=[tmp_path])
    assert not path.exists()
    Database(path).initialize()
    with monkeypatch.context() as patch:
        patch.setattr(schema.shutil, "disk_usage", lambda p: SimpleNamespace(free=1))
        with pytest.raises(RuntimeError):
            schema.initialize_isolated(path, forbidden_roots=[])
    monkeypatch.setattr(schema, "_counts", lambda c: [id(c)])
    with pytest.raises(RuntimeError):
        schema.initialize_isolated(path, forbidden_roots=[])
    Database(path).initialize()


@pytest.mark.parametrize(
    "deny", ["dm_revision", "dm_versions", "ix_dm_order", "dm_store", "schema_migrations", "COMMIT"]
)
def test_rollback_partial_upgrade(tmp_path, deny, monkeypatch):
    path = tmp_path / "db"
    Database(path).initialize()
    original = schema._open
    schema._reference(9)

    def connect(file, mode):
        c = original(file, mode)
        if mode == "rw":

            def authorize(op, a, b, *rest):
                if (
                    op == sqlite3.SQLITE_ALTER_TABLE
                    and deny == "dm_revision"
                    and b == "utterances"
                    or op
                    in (
                        sqlite3.SQLITE_CREATE_TABLE,
                        sqlite3.SQLITE_CREATE_INDEX,
                        sqlite3.SQLITE_INSERT,
                        sqlite3.SQLITE_TRANSACTION,
                    )
                    and a == deny
                    and (deny != "dm_store" or op == sqlite3.SQLITE_INSERT)
                ):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            c.set_authorizer(authorize)
        return c

    monkeypatch.setattr(schema, "_open", connect)
    with pytest.raises(sqlite3.DatabaseError):
        schema.initialize_isolated(path, forbidden_roots=[])
    with Database(path).connection() as c:
        schema._verify(c, 8)


@pytest.mark.parametrize("key,remaining", [("A", 0), ("B", 1), ("C", 2)])
@pytest.mark.parametrize("remove_sentence", [False, True])
def test_cascade_protected_when_disabled(db, key, remaining, remove_sentence):
    a = change(db, "A")
    b = change(db, "B", a, "revise")
    change(db, "C", b, "withdraw")
    x = change(db, "X")
    closed = Database(db.db_path, decision_memory=True)
    closed.initialize()
    if remove_sentence:
        with closed.write_transaction() as c:
            dm.delete_dependencies(c, key, "u" + key)
            c.execute("DELETE FROM utterances WHERE id=?", ("u" + key,))
    else:
        assert V1EnhRepository(closed).delete_meeting_cascade(key)
    with dm.snapshot(closed) as c:
        rows = dm.chain(c, a["decision_id"])
        assert len(rows) == remaining and all(r["state"] == "superseded" for r in rows)
        assert c.execute("SELECT count(*) FROM dm_receipts").fetchone()[0] == remaining + 1
        assert dm.valid_head(c, dm.chain(c, x["decision_id"]))
    closed.initialize()


def test_source_aba_reconfirm_recluster_and_display(db):
    a = change(db, "A")
    b = change(db, "B", a, "revise")
    repo = MeetingRepository(db)
    with dm.snapshot(db) as c:
        rev = dm.evidence(c, "A", "uA")["dm_revision"]
        assert not list(dm.heads(c, ["A"]))
    repo.rename_meeting("A", "renamed")
    repo.rename_speaker("spk_self", "renamed")
    with dm.snapshot(db) as c:
        assert dm.metadata(c)[1] == int(b["epoch"]) + 2
        assert dm.valid_head(c, dm.chain(c, a["decision_id"]))
    for speaker in ("spk_other", "spk_self"):
        repo.reassign_utterance("uA", speaker_id=speaker)
    with dm.snapshot(db) as c:
        assert dm.evidence(c, "A", "uA")["dm_revision"] == rev + 2
        assert dm.chain(c, a["decision_id"])[-1]["state"] == "stale"
    b["outcome"] = "stale"
    with pytest.raises(dm.MemoryConflict):
        change(db, "A", b, "reconfirm")
    new = change(db, "B", b, "reconfirm")
    with dm.snapshot(db) as c:
        rows = dm.chain(c, new["decision_id"])
        assert not dm.valid_evidence(c, rows[0]) and dm.valid_head(c, rows)
    repo.apply_speaker_assignments(meeting_id="A", assignments=[("uA", "spk_other")])
    with dm.snapshot(db) as c:
        assert dm.chain(c, new["decision_id"])[-1]["state"] == "stale"


def test_concurrent_commits_delete_recreate_and_rollback(db):
    a = change(db, "A")
    with dm.snapshot(db) as c:
        old = dm.evidence(c, "A", "uA")["dm_instance"]

    def race(key):
        try:
            return change(Database(db.db_path, decision_memory=True), key, a, "revise", int(a["epoch"]))
        except dm.MemoryConflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        assert sum(bool(r) for r in pool.map(race, ["B", "C"])) == 1
    with pytest.raises(RuntimeError), db.write_transaction() as c:
        dm.delete_dependencies(c, "A")
        raise RuntimeError
    with dm.snapshot(db) as c:
        assert len(dm.chain(c, a["decision_id"])) == 2
        epoch = dm.metadata(c)[1]
    V1EnhRepository(db).delete_meeting_cascade("A")
    create(MeetingRepository(db), "A")
    with dm.snapshot(db) as c:
        assert not dm.chain(c, a["decision_id"])
        assert old != dm.evidence(c, "A", "uA")["dm_instance"]
    with pytest.raises(dm.MemoryConflict):
        change(db, "A", expected=epoch)


@pytest.mark.parametrize("deny", ["head", "version", "receipt", "epoch", "verify"])
def test_rollback_commit(db, deny, monkeypatch):
    a = change(db, "A")
    with pytest.raises((sqlite3.DatabaseError, RuntimeError)), db.write_transaction() as c:
        dataset, epoch = dm.metadata(c)

        def authorize(op, table, *rest):
            stage = {
                (sqlite3.SQLITE_UPDATE, "dm_versions"): "head",
                (sqlite3.SQLITE_INSERT, "dm_versions"): "version",
                (sqlite3.SQLITE_INSERT, "dm_receipts"): "receipt",
                (sqlite3.SQLITE_UPDATE, "dm_store"): "epoch",
            }.get((op, table))
            return sqlite3.SQLITE_DENY if stage == deny else sqlite3.SQLITE_OK

        c.set_authorizer(authorize)
        if deny == "verify":
            original = dm._advance

            def fail(c, e):
                original(c, e)
                raise RuntimeError

            monkeypatch.setattr(dm, "_advance", fail)
        dm.commit(
            c,
            operation_id=secrets.token_hex(16),
            dataset_id=dataset,
            epoch=epoch,
            action="revise",
            target={
                "decision_id": a["decision_id"],
                "revision": 1,
                "state": "current",
                "epoch": str(epoch),
            },
            source=source("B"),
            labels=None,
        )
    with dm.snapshot(db) as c:
        assert dm.metadata(c)[1] == int(a["epoch"])
        assert dm.valid_head(c, dm.chain(c, a["decision_id"]))
        assert len(dm.chain(c, a["decision_id"])) == 1
        assert c.execute("SELECT count(*) FROM dm_receipts").fetchone()[0] == 1


def test_receipt_retention_and_forget(db, monkeypatch):
    now = "2025-02-01T00:00:00Z"
    monkeypatch.setattr(dm, "utc_now_iso", lambda: now)
    a = change(db, "A")
    now = "2025-02-01T23:59:59Z"
    with dm.snapshot(db) as c:
        assert dm.receipt(c, a["operation_id"])
    now = "2025-02-02T00:00:00Z"
    with dm.snapshot(db) as c:
        assert not dm.receipt(c, a["operation_id"])
    now = "2025-02-01T23:59:59Z"
    with dm.snapshot(db) as c:
        assert not dm.receipt(c, a["operation_id"])
    db.initialize()
    now = "2025-02-01T23:59:59Z"
    with dm.snapshot(db) as c:
        assert not dm.receipt(c, a["operation_id"])
    now = "2025-02-02T00:00:00Z"
    change(db, target=a, action="forget")
    with dm.snapshot(db) as c:
        assert not dm.chain(c, a["decision_id"])
        assert c.execute("SELECT count(*) FROM dm_receipts").fetchone()[0] == 0


@pytest.mark.parametrize(
    "mode", ["live", "disabled", "mock", "disconnect", "failed", "shutdown", "replay", "late"]
)
def test_offline_capture_provenance(db, mode):
    """Synthetic capture and ASR doubles. No device or network access."""
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from app.core.feature_flags import FeatureFlags
    from app.core.secrets import InMemorySecretStore
    from app.domain.realtime.service import RealtimeService
    from app.providers.audio_wasapi import WasapiAudioCaptureProvider
    from app.providers.base import ASRTranscriptEvent, AudioDeviceInventory
    from app.storage.settings_repo import SettingsRepository

    async def run():
        callbacks = {}

        def session(**kwargs):
            callbacks.update(kwargs)
            return SimpleNamespace(
                start=AsyncMock(),
                stop=AsyncMock(),
                send_frame=AsyncMock(),
                last_stop_complete=mode != "failed",
            )

        provider = SimpleNamespace(is_mock=False, create_session=session)
        audio = Mock(spec=WasapiAudioCaptureProvider)
        audio.is_mock = False
        audio.list_device_inventory.return_value = AudioDeviceInventory([], [], "wasapi", False)
        audio.probe_live_device.return_value = SimpleNamespace(name="synthetic")

        def worker(**kwargs):
            return SimpleNamespace(
                channel="loopback",
                attempts_made=1,
                failed_permanently=False,
                start=lambda: kwargs["on_frame"]("loopback", bytes(1280), 0.0),
                stop=lambda: None,
            )

        audio.create_capture_worker.side_effect = worker
        db.sign_sources = mode != "disabled"
        repository = MeetingRepository(db)
        service = RealtimeService(
            meeting_repo=repository,
            settings_repo=SettingsRepository(db),
            provider_registry=SimpleNamespace(resolve_asr=lambda *args: provider),
            secret_store=InMemorySecretStore(),
            audio_provider=audio,
            runtime_profile="production",
            feature_flags=FeatureFlags(real_audio_capture=True),
        )
        await service.handle_control(action="start", mic_enabled=False)
        mid = service._meeting_id
        await callbacks["on_transcript"](ASRTranscriptEvent("loopback", False, "partial", 0, 1, False))
        if mode == "disconnect":
            await callbacks["on_status"]("loopback", "reconnecting")
        if mode == "replay":
            service._source_mode = "replay"
        final = ASRTranscriptEvent("loopback", True, "synthetic", 0, 1, mode == "mock")
        if mode == "late":

            async def late(*args, **kwargs):
                service._asr_callback_tokens["loopback"] = object()
                return [SimpleNamespace(text="late")]

            service._diarizer.process_final = late
        await callbacks["on_transcript"](final)
        if mode == "shutdown":
            await service.shutdown()
        else:
            await service.handle_control(action="stop")
        await callbacks["on_transcript"](final)
        with dm.snapshot(db) as c:
            rows = dm.utterances(c, mid)
            assert len(rows) == int(mode != "late")
            if rows:
                assert bool(rows[0]["dm_instance"]) == (mode in ("live", "shutdown", "failed"))
            assert dm.meetings(c, [mid])[0]["dm_completed"] == int(mode == "live")

    asyncio.run(run())


def test_recovery_never_signs(db):
    repo = MeetingRepository(db)
    repo.create_meeting(meeting_id="orphan", title="orphan", source_mode="live")
    repo.finalize_orphaned_meetings()
    with dm.snapshot(db) as c:
        assert dm.meetings(c, ["orphan"])[0]["dm_completed"] == 0


def test_illegal_rows_and_indexes(db):
    a = change(db, "A")
    with dm.snapshot(db) as c:
        original = dm.chain(c, a["decision_id"])[0]
        for sql, index in (
            ("SELECT 1 FROM dm_versions WHERE meeting_id='A' AND utterance_id='uA'", "ix_dm_source"),
            (
                "SELECT 1 FROM dm_versions WHERE state IN ('current','stale','withdrawn','revoked') AND decision_id='A'",
                "ux_dm_head",
            ),
            ("SELECT 1 FROM dm_receipts WHERE expires_at<'2020'", "ix_dm_receipts"),
            ("SELECT 1 FROM dm_receipts WHERE decision_id='A'", "ix_dm_receipt_owner"),
        ):
            assert index in " ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql))
    for fields in [
        {"scope": " "},
        {"meeting_id": "B"},
        {"state": "unknown"},
        {"revision": 3, "previous_revision": 1, "action": "revise"},
        {"revision": 2, "previous_revision": 1, "action": "revise"},
    ]:
        row = {**original, **fields}
        if "revision" not in fields:
            row["decision_id"] = secrets.token_hex(16)
        with pytest.raises(sqlite3.IntegrityError), db.write_transaction() as c:
            c.execute(
                "INSERT INTO dm_versions VALUES(" + ",".join("?" for _ in row) + ")", tuple(row.values())
            )
    with pytest.raises(dm.MemoryConflict):
        change(db, "A")


def test_post_commit_interruption_and_damaged_index(tmp_path, monkeypatch):
    path = tmp_path / "db"
    with monkeypatch.context() as patch:

        def interrupt(_):
            raise InterruptedError

        patch.setattr(schema, "verify_startup", interrupt)
        with pytest.raises(InterruptedError):
            schema.initialize_isolated(path, forbidden_roots=[])
    db = Database(path, decision_memory=True)
    db.initialize()
    with db.connection() as c:
        c.execute("DROP INDEX ix_dm_order")
        c.execute("CREATE INDEX ix_dm_order ON dm_versions(state_seq,decision_id,revision DESC)")
    with pytest.raises(RuntimeError):
        db.initialize()


def test_cleanup_queries_do_not_select_sources(db):
    a = change(db, "A")
    with dm.snapshot(db) as c:

        def deny_sources(op, table, *rest):
            if op == sqlite3.SQLITE_READ and table in ("meetings", "speakers", "utterances"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        c.set_authorizer(deny_sources)
        (row,) = dm.heads(c, None)
        assert dm.chain(c, row["decision_id"])[-1] == row
        dm.validate(
            c,
            action="forget",
            source=None,
            labels=None,
            target={"decision_id": a["decision_id"], "state": "current", "revision": 1, "epoch": a["epoch"]},
        )
    change(db, target=a, action="forget")
    with dm.snapshot(db) as c:
        assert dm.receipt(c, a["operation_id"]) is None
        assert dm.evidence(c, "A", "uA") is not None
