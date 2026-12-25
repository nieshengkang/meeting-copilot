"""Wave 22 M22-BE-002 storage, migration, trigger, recluster, lease, and summary-CAS tests (S1, S13)."""

from __future__ import annotations

import sqlite3
import time
import uuid
from pathlib import Path

import pytest

from app.storage import database as db_mod
from app.storage.database import SCHEMA_VERSION, Database, utc_now_iso
from app.storage.meeting_repo import MeetingRepository
from app.storage.v1enh_repo import (
    ActionItemConflictError,
    ActionItemValidationError,
    SummaryConflictError,
    UsageWriteSpec,
    V1EnhRepository,
)


def _seed_ended_meeting(db: Database, meeting_id: str = "mtg_1", title: str = "评审会") -> tuple[MeetingRepository, V1EnhRepository]:
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    mrepo.create_meeting(meeting_id=meeting_id, title=title, source_mode="live", status="ended")
    mrepo.create_utterance(
        utterance_id=f"utt_{meeting_id}_1",
        meeting_id=meeting_id,
        speaker_id="spk_other",
        channel="loopback",
        text="张三周五前提交评审清单",
        start_ms=1000,
        end_ms=3000,
    )
    return mrepo, vrepo


def test_s1_fresh_init_idempotent_wal_7_indexes_10_triggers_and_fk_check(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_v8.db"
    db = Database(db_path)
    db.initialize()
    db.initialize()  # idempotent repeat

    assert SCHEMA_VERSION == 8
    with db.connection() as conn:
        jmode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        assert jmode == "wal"
        versions = {int(r["version"]) for r in conn.execute("SELECT version FROM schema_migrations")}
        assert versions == {1, 2, 3, 4, 5, 6, 7, 8}

        indexes = {
            str(r["name"])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'idx_action_item%'"
            )
        }
        assert len(indexes) == 7
        assert "idx_action_item_requests_active_extract" in indexes

        triggers = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
        }
        assert len(triggers) == 10
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_s1_fault_injection_rolls_back_atomically_and_rejects_higher_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Fault injected before version registration rolls back v8 completely.
    db_path = tmp_path / "rollback.db"
    db = Database(db_path)
    orig_verify = db_mod._verify_schema_v8

    def _boom(_conn: sqlite3.Connection) -> None:
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr(db_mod, "_verify_schema_v8", _boom)
    with pytest.raises(RuntimeError, match="injected migration failure"):
        db.initialize()

    conn = sqlite3.connect(str(db_path))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "action_items" not in tables

    # Restore verifier -> subsequent initialize succeeds cleanly.
    monkeypatch.setattr(db_mod, "_verify_schema_v8", orig_verify)
    db.initialize()
    with db.connection() as c:
        assert {int(r["version"]) for r in c.execute("SELECT version FROM schema_migrations")} == set(range(1, 9))

    # 2. Unknown higher schema version (> 8) is rejected.
    with db.connection() as c:
        c.execute("INSERT INTO schema_migrations (version, applied_at_ms) VALUES (99, 9999)")
    with pytest.raises(RuntimeError, match="Unsupported higher database schema version 99"):
        db.initialize()


def test_s1_constraints_triggers_recursive_cascade_and_lower_provider(tmp_path: Path) -> None:
    db = Database(tmp_path / "constraints.db")
    db.initialize()
    _mrepo, _vrepo = _seed_ended_meeting(db, "m1")
    _seed_ended_meeting(db, "m2")
    now = utc_now_iso()

    with db.connection() as conn:
        # Cross-meeting utterance reference blocked.
        with pytest.raises(sqlite3.IntegrityError, match="invalid_action_reference"):
            conn.execute(
                """
                INSERT INTO action_items (
                    id, meeting_id, title, owner_name, due_text, priority, status,
                    source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                    origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (
                    'act_11111111111111111111111111111111', 'm1', 'Task', '', '', 'medium', 'open',
                    'utt_m2_1', 1000, '张三周五前提交评审清单', 'verified',
                    'manual', 1, '', 'manual', 0, NULL, ?, ?
                )
                """,
                (now, now),
            )

        # Whitespace-only evidence_quote blocked.
        with pytest.raises(sqlite3.IntegrityError, match="invalid_action_reference"):
            conn.execute(
                """
                INSERT INTO action_items (
                    id, meeting_id, title, owner_name, due_text, priority, status,
                    source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                    origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (
                    'act_22222222222222222222222222222222', 'm1', 'Task', '', '', 'medium', 'open',
                    'utt_m1_1', 1000, '   ', 'verified',
                    'manual', 1, '', 'manual', 0, NULL, ?, ?
                )
                """,
                (now, now),
            )

        # Untrimmed title blocked by CHECK.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO action_items (
                    id, meeting_id, title, owner_name, due_text, priority, status,
                    origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
                ) VALUES (
                    'act_33333333333333333333333333333333', 'm1', ' Bad ', '', '', 'medium', 'open',
                    'manual', 1, '', 'manual', 0, NULL, ?, ?
                )
                """,
                (now, now),
            )

        # Mixed-case provider='MOCK' with is_mock=1 passes lower(provider) CHECK (REV-L-01).
        conn.execute(
            """
            INSERT INTO action_items (
                id, meeting_id, title, owner_name, due_text, priority, status,
                origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
                'act_44444444444444444444444444444444', 'm1', 'AI Task', '', '', 'medium', 'open',
                'ai', 0, 'mock-llm', 'MOCK', 1, 'k_mock_1', '2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z'
            )
            """
        )

        # Valid referenced manual item -> utterance text edit invalidates & refreshes updated_at.
        conn.execute(
            """
            INSERT INTO action_items (
                id, meeting_id, title, owner_speaker_id, owner_name, due_text, priority, status,
                source_utterance_id, source_start_ms, evidence_quote, evidence_status,
                origin, edited_by_user, model, provider, is_mock, identity_key, created_at, updated_at
            ) VALUES (
                'act_55555555555555555555555555555555', 'm1', 'Ref Task', 'spk_other', '他人', '', 'medium', 'open',
                'utt_m1_1', 1000, '张三周五前提交评审清单', 'verified',
                'manual', 1, '', 'manual', 0, NULL, '2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z'
            )
            """
        )
        conn.execute("UPDATE utterances SET text = '完全修改后的内容' WHERE id = 'utt_m1_1'")
        row = conn.execute(
            "SELECT source_utterance_id, source_start_ms, evidence_quote, evidence_status, updated_at FROM action_items WHERE id = 'act_55555555555555555555555555555555'"
        ).fetchone()
        assert row["source_utterance_id"] is None
        assert row["source_start_ms"] is None
        assert row["evidence_quote"] == ""
        assert row["evidence_status"] == "unverified"
        assert row["updated_at"] != "2020-01-01T00:00:00Z"

        # recursive_triggers=ON direct DELETE FROM meetings cascades cleanly with 0 FK errors.
        conn.execute("PRAGMA recursive_triggers=ON;")
        conn.execute("DELETE FROM meetings WHERE id = 'm1'")
        assert conn.execute("SELECT COUNT(*) FROM action_items WHERE meeting_id = 'm1'").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_rev_m05_recluster_swap_preserves_valid_owner_bindings(tmp_path: Path) -> None:
    """Swapping two temporary speakers s1 <-> s2 must restore still-valid owner_speaker_id bindings."""
    db = Database(tmp_path / "swap.db")
    db.initialize()
    mrepo = MeetingRepository(db)
    mrepo.create_meeting(meeting_id="m_swap", title="Swap", source_mode="live", status="ended")
    s1 = mrepo.create_speaker(speaker_id="s1", name="他人 1", role="other", color="#111111", meeting_id="m_swap", is_persistent=False)
    s2 = mrepo.create_speaker(speaker_id="s2", name="他人 2", role="other", color="#222222", meeting_id="m_swap", is_persistent=False)
    mrepo.create_utterance(
        utterance_id="u1", meeting_id="m_swap", speaker_id=s1.id, channel="loopback", text="第一句", start_ms=0, end_ms=1000
    )
    mrepo.create_utterance(
        utterance_id="u2", meeting_id="m_swap", speaker_id=s2.id, channel="loopback", text="第二句", start_ms=1000, end_ms=2000
    )
    vrepo = V1EnhRepository(db)
    rev = vrepo.get_meeting_action_revision("m_swap")
    assert rev is not None
    item = vrepo.create_action_item_atomic(
        item_id="act_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        meeting_id="m_swap",
        request_id="00000000-0000-0000-0000-000000000001",
        request_digest="d1",
        expected_revision=rev,
        owner_instance_id="inst_1",
        title="负责事项",
        owner_name=s1.name,
        owner_speaker_id=s1.id,
        due_text="",
        priority="medium",
        source_utterance_id=None,
    )

    # Swap s1 <-> s2 atomically. Both remain meeting participants.
    mrepo.apply_speaker_assignments(meeting_id="m_swap", assignments=[("u1", s2.id), ("u2", s1.id)])
    after = vrepo.get_action_item(item.id)
    assert after is not None
    assert after.owner_speaker_id == s1.id
    assert after.owner_name == s1.name
    assert after.evidence_status == "unverified"


def test_new_b01_leader_pending_joiner_joined_and_lease_recovery(tmp_path: Path) -> None:
    db = Database(tmp_path / "lease.db")
    db.initialize()
    _mrepo, vrepo = _seed_ended_meeting(db, "m_lease")
    rev = vrepo.get_meeting_action_revision("m_lease")
    assert rev is not None
    now_ms = int(time.time() * 1000)

    # Leader admits as 'pending'.
    adm1 = vrepo.register_extract_leader_or_joiner(
        meeting_id="m_lease",
        request_id="10000000-0000-0000-0000-000000000001",
        request_digest="dig_a",
        expected_revision=rev,
        run_id="run_1",
        owner_instance_id="inst_1",
        lease_ttl_ms=30_000,
        now_ms=now_ms,
    )
    assert adm1.role == "leader"

    # Same-process joiner admits as 'joined' bound to same run_id!
    adm2 = vrepo.register_extract_leader_or_joiner(
        meeting_id="m_lease",
        request_id="10000000-0000-0000-0000-000000000002",
        request_digest="dig_a",
        expected_revision=rev,
        run_id="run_2",
        owner_instance_id="inst_1",
        lease_ttl_ms=30_000,
        now_ms=now_ms,
    )
    assert adm2.role == "joiner"
    assert adm2.run_id == "run_1"

    # Cross-process request with DIFFERENT owner_instance_id MUST fail with inflight_conflict.
    with pytest.raises(ActionItemConflictError) as cross_exc:
        vrepo.register_extract_leader_or_joiner(
            meeting_id="m_lease",
            request_id="10000000-0000-0000-0000-000000000003",
            request_digest="dig_a",
            expected_revision=rev,
            run_id="run_3",
            owner_instance_id="inst_2",
            lease_ttl_ms=30_000,
            now_ms=now_ms,
        )
    assert cross_exc.value.reason == "inflight_conflict"

    # Once lease expires, next request transitions BOTH leader & joiner rows to 'unknown' atomically.
    adm4 = vrepo.register_extract_leader_or_joiner(
        meeting_id="m_lease",
        request_id="10000000-0000-0000-0000-000000000004",
        request_digest="dig_a",
        expected_revision=rev,
        run_id="run_4",
        owner_instance_id="inst_2",
        lease_ttl_ms=30_000,
        now_ms=now_ms + 31_000,
    )
    assert adm4.role == "leader"
    with db.connection() as conn:
        states = {
            str(r["request_id"]): str(r["state"])
            for r in conn.execute(
                "SELECT request_id, state FROM action_item_requests WHERE meeting_id = 'm_lease'"
            )
        }
    assert states["10000000-0000-0000-0000-000000000001"] == "unknown"
    assert states["10000000-0000-0000-0000-000000000002"] == "unknown"
    assert states["10000000-0000-0000-0000-000000000004"] == "pending"


def test_new_m02_summary_cas_and_same_tx_usage_handoff(tmp_path: Path) -> None:
    db = Database(tmp_path / "summary_cas.db")
    db.initialize()
    _mrepo, vrepo = _seed_ended_meeting(db, "m_sum")

    # First create with expected_revision=None sets revision=1 and writes usage in same tx.
    rec1 = vrepo.upsert_summary_cas(
        meeting_id="m_sum",
        content_md="## 1. 结论\n初版",
        template_id="weekly_sync",
        model="qwen-plus",
        provider="dashscope",
        is_mock=False,
        used_map_reduce=False,
        expected_revision=None,
        usage_spec=UsageWriteSpec(
            record_id="usg_sum_1",
            meeting_id="m_sum",
            kind="llm",
            provider="dashscope",
            model="qwen-plus",
            is_mock=False,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_cny=0.00018,
        ),
    )
    assert rec1.template_id == "weekly_sync"
    assert rec1.revision == 1
    assert vrepo.get_meeting_usage_summary("m_sum").llm_input_tokens == 100

    # Stale expected_revision=0 / 99 raises SummaryConflictError("stale_revision").
    with pytest.raises(SummaryConflictError) as exc:
        vrepo.upsert_summary_cas(
            meeting_id="m_sum",
            content_md="冲突覆盖",
            template_id="prd_review",
            model="qwen-plus",
            provider="dashscope",
            is_mock=False,
            used_map_reduce=False,
            expected_revision=0,
        )
    assert exc.value.reason == "stale_revision"
    assert exc.value.current_revision == 1

    # CAS content update increments revision and preserves template_id.
    rec2 = vrepo.update_summary_content_cas("m_sum", "手动修订版", expected_revision=1)
    assert rec2 is not None
    assert rec2.revision == 2
    assert rec2.template_id == "weekly_sync"
    with pytest.raises(SummaryConflictError):
        vrepo.update_summary_content_cas("m_sum", "旧版本提交", expected_revision=1)


def test_rev_l02_manual_utterance_binding_and_s13_wal_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "wal_src.db"
    db = Database(db_path)
    db.initialize()
    mrepo, vrepo = _seed_ended_meeting(db, "m_b")
    long_text = "甲" * 450
    mrepo.create_utterance(
        utterance_id="utt_long",
        meeting_id="m_b",
        speaker_id="spk_other",
        channel="loopback",
        text=long_text,
        start_ms=5000,
        end_ms=9000,
    )
    mrepo.create_utterance(
        utterance_id="utt_blank",
        meeting_id="m_b",
        speaker_id="spk_other",
        channel="loopback",
        text="   \t  ",
        start_ms=10000,
        end_ms=11000,
    )
    rev = vrepo.get_meeting_action_revision("m_b")
    assert rev is not None

    # Blank utterance rejected.
    with pytest.raises(ActionItemValidationError):
        vrepo.create_action_item_atomic(
            item_id="act_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            meeting_id="m_b",
            request_id="20000000-0000-0000-0000-000000000001",
            request_digest="db1",
            expected_revision=rev,
            owner_instance_id="inst_1",
            title="空白原句绑定",
            owner_name="",
            owner_speaker_id=None,
            due_text="",
            priority="medium",
            source_utterance_id="utt_blank",
        )

    # Valid long utterance binding takes contiguous prefix <= 400 chars without "..." and initial verified.
    item = vrepo.create_action_item_atomic(
        item_id="act_cccccccccccccccccccccccccccccccc",
        meeting_id="m_b",
        request_id="20000000-0000-0000-0000-000000000002",
        request_digest="db2",
        expected_revision=rev,
        owner_instance_id="inst_1",
        title="长句绑定",
        owner_name="",
        owner_speaker_id=None,
        due_text="",
        priority="high",
        source_utterance_id="utt_long",
    )
    assert item.evidence_status == "verified"
    assert len(item.evidence_quote) == 400
    assert not item.evidence_quote.endswith("...")
    assert item.evidence_quote == long_text[:400]

    # S13: Online SQLite backup captures committed WAL data consistently.
    backup_path = tmp_path / "wal_backup.db"
    src_conn = sqlite3.connect(str(db_path))
    dst_conn = sqlite3.connect(str(backup_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        src_conn.close()
        dst_conn.close()

    chk = sqlite3.connect(str(backup_path))
    try:
        assert chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert chk.execute("PRAGMA foreign_key_check").fetchall() == []
        assert chk.execute("SELECT COUNT(*) FROM action_items").fetchone()[0] == 1
    finally:
        chk.close()


def test_rework_m1_verify_rejects_tampered_index_and_populated_v7_upgrade(tmp_path: Path) -> None:
    """Covers M-1 (strict _verify_schema_v8 checks uniqueness/cols/WHERE/FKs/triggers)
    plus populated v7 -> v8 default backfill (template_id, revision, action_revision)."""
    # 1. Build a populated v7 DB by opening v8 then downgrading v8 artifacts.
    db_path = tmp_path / "v7_pop.db"
    db = Database(db_path)
    db.initialize()
    mrepo = MeetingRepository(db)
    vrepo = V1EnhRepository(db)
    mrepo.create_meeting(meeting_id="m_v7", title="老会议", source_mode="live", status="ended")
    vrepo.upsert_summary(
        meeting_id="m_v7", content_md="# 老纪要", model="qwen-plus", provider="dashscope",
        is_mock=False, used_map_reduce=False,
    )
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for trg in db_mod._V8_TRIGGERS:
            conn.execute(f"DROP TRIGGER IF EXISTS {trg}")
        conn.execute("DROP TABLE action_item_suppressions")
        conn.execute("DROP TABLE action_item_requests")
        conn.execute("DROP TABLE action_items")
        conn.execute("ALTER TABLE summaries DROP COLUMN template_id")
        conn.execute("ALTER TABLE summaries DROP COLUMN revision")
        conn.execute("ALTER TABLE meetings DROP COLUMN action_revision")
        conn.execute("DELETE FROM schema_migrations WHERE version = 8")
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 7
    finally:
        conn.close()

    # Re-initialize upgrades v7 -> v8 with exact defaults.
    Database(db_path).initialize()
    with Database(db_path).connection() as c:
        srow = c.execute("SELECT template_id, revision FROM summaries WHERE meeting_id = 'm_v7'").fetchone()
        mrow = c.execute("SELECT action_revision FROM meetings WHERE id = 'm_v7'").fetchone()
        assert srow is not None and str(srow["template_id"]) == "prd_review" and int(srow["revision"]) == 1
        assert mrow is not None and int(mrow["action_revision"]) == 0

    # 2. Tamper partial unique index into a non-unique index with the same name => MUST fail _verify_schema_v8.
    tampered = tmp_path / "tampered.db"
    Database(tampered).initialize()
    tconn = sqlite3.connect(str(tampered), isolation_level=None)
    try:
        tconn.row_factory = sqlite3.Row
        tconn.execute("DROP INDEX idx_action_item_requests_active_extract")
        tconn.execute("CREATE INDEX idx_action_item_requests_active_extract ON action_item_requests(meeting_id)")
        with pytest.raises(RuntimeError, match="idx_action_item_requests_active_extract"):
            db_mod._verify_schema_v8(tconn)
    finally:
        tconn.close()

    # 3. L-4: ZWSP/BOM-only utterance rejected on manual source_utterance_id.
    db3 = Database(tmp_path / "zwsp.db")
    db3.initialize()
    m3 = MeetingRepository(db3)
    v3 = V1EnhRepository(db3)
    m3.create_meeting(meeting_id="m_zw", title="ZWSP", source_mode="live", status="ended")
    m3.create_utterance(
        utterance_id="utt_zw", meeting_id="m_zw", speaker_id="spk_other",
        channel="loopback", text="\u200b\ufeff ", start_ms=0, end_ms=100,
    )
    with pytest.raises(ActionItemValidationError):
        v3.create_action_item_atomic(
            item_id="act_" + "9" * 32, meeting_id="m_zw",
            request_id=str(uuid.uuid4()), request_digest="d_zw", expected_revision=0,
            owner_instance_id="inst_1", title="零宽绑定", owner_name="", owner_speaker_id=None,
            due_text="", priority="medium", source_utterance_id="utt_zw",
        )

    # 4. L-7: initial lease_ttl_ms clamped to MAX_ACTION_EXTRACT_LEASE_MS (300s).
    adm = v3.register_extract_leader_or_joiner(
        meeting_id="m_zw", request_id=str(uuid.uuid4()), request_digest="d_cl",
        expected_revision=0, run_id="run_clamp", owner_instance_id="inst_1",
        lease_ttl_ms=9_999_999, now_ms=1_000_000,
    )
    assert adm.lease_expires_at_ms == 1_000_000 + 300_000

    # 5. L-3: PATCH with owner_speaker_id and empty owner_name resolves to auth_name (matches POST).
    m3.create_speaker(speaker_id="spk_p", name="李四", role="other", color="#333333", meeting_id="m_zw", is_persistent=False)
    m3.create_utterance(
        utterance_id="utt_p", meeting_id="m_zw", speaker_id="spk_p",
        channel="loopback", text="我来做", start_ms=200, end_ms=500,
    )
    created = v3.create_action_item_atomic(
        item_id="act_" + "8" * 32, meeting_id="m_zw",
        request_id=str(uuid.uuid4()), request_digest="d_p", expected_revision=0,
        owner_instance_id="inst_1", title="待指派", owner_name="", owner_speaker_id=None,
        due_text="", priority="medium", source_utterance_id=None,
    )
    patched = v3.update_action_item_atomic(
        item_id=created.id, expected_revision=created.action_revision,
        updates={"owner_speaker_id": "spk_p", "owner_name": ""},
    )
    assert patched is not None and patched.owner_speaker_id == "spk_p" and patched.owner_name == "李四"
