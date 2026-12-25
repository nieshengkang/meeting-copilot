"""Wave 18 tests: Schema v7 utterance voiceprints and global re-clustering (CCR-018).

Covers M18-BE-002 (persistence + clustering) and M18-BE-003 (suggest / apply / cleanup).
Real voiceprint models (sherpa-onnx CAM++) are NOT executed here: vectors are synthetic
fixtures, so the embedding quality of the real model is out of scope for these tests.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domain.realtime.diarizer import _embedding_to_blob
from app.domain.realtime.recluster import (
    MATRIX_LINKAGE_MAX_N,
    SpeakerVoiceprint,
    UtteranceVoiceprint,
    average_linkage_cosine,
    build_recluster_result,
    is_new_speaker_key,
)
from app.storage.database import SCHEMA_VERSION, Database
from app.storage.explain_repo import ExplainRepository
from app.storage.meeting_repo import MeetingRepository, _is_auto_generated_speaker_name

MATCH_THRESHOLD = 0.54
DISTANCE_THRESHOLD = 1.0 - MATCH_THRESHOLD


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------


def _basis(index: int, dim: int = 192) -> np.ndarray:
    vector = np.zeros(dim, dtype=np.float32)
    vector[index] = 1.0
    return vector


def _unit(vector: np.ndarray) -> np.ndarray:
    arr = np.asarray(vector, dtype=np.float32)
    return (arr / np.linalg.norm(arr)).astype(np.float32)


def _mix(a: np.ndarray, b: np.ndarray, weight_b: float) -> np.ndarray:
    return _unit((1.0 - weight_b) * a + weight_b * b)


def _blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def _utterance(
    utterance_id: str,
    vector: np.ndarray,
    *,
    speaker_id: str = "spk_other",
    speaker_name: str = "他人",
    text: str | None = None,
) -> UtteranceVoiceprint:
    return UtteranceVoiceprint(
        utterance_id=utterance_id,
        current_speaker_id=speaker_id,
        current_speaker_name=speaker_name,
        text=text if text is not None else f"句子 {utterance_id}",
        embedding=vector,
    )


def _greedy_average_linkage(vectors: np.ndarray, threshold: float) -> np.ndarray:
    """Reference O(N^3) greedy average linkage used to validate the fast algorithm."""
    n = vectors.shape[0]
    matrix = vectors.astype(np.float64)
    distances = 1.0 - matrix @ matrix.T
    members: list[list[int]] = [[index] for index in range(n)]
    active = list(range(n))
    while len(active) > 1:
        best: tuple[int, int, float] | None = None
        for ia in range(len(active)):
            for ib in range(ia + 1, len(active)):
                a, b = active[ia], active[ib]
                value = float(
                    np.mean([distances[i, j] for i in members[a] for j in members[b]])
                )
                if best is None or value < best[2]:
                    best = (a, b, value)
        if best is None or best[2] > threshold:
            break
        a, b, _ = best
        members[a].extend(members[b])
        members[b] = []
        active.remove(b)
    clusters = sorted((sorted(group) for group in members if group), key=lambda group: group[0])
    labels = np.zeros(n, dtype=np.int64)
    for label, group in enumerate(clusters):
        for index in group:
            labels[index] = label
    return labels


# ---------------------------------------------------------------------------
# Clustering algorithm (pure numpy, no scipy)
# ---------------------------------------------------------------------------


def test_two_well_separated_clusters() -> None:
    vectors = np.stack(
        [
            _unit(_basis(0) + 0.05 * _basis(2)),
            _unit(_basis(0) + 0.10 * _basis(3)),
            _unit(_basis(0) - 0.08 * _basis(4)),
            _unit(_basis(1) + 0.05 * _basis(5)),
            _unit(_basis(1) + 0.10 * _basis(6)),
            _unit(_basis(1) - 0.08 * _basis(7)),
        ]
    )
    labels = average_linkage_cosine(vectors, DISTANCE_THRESHOLD)
    assert labels.tolist() == [0, 0, 0, 1, 1, 1]


def test_three_clusters_are_ordered_by_first_member() -> None:
    vectors = np.stack(
        [
            _unit(_basis(1) + 0.05 * _basis(10)),  # cluster containing first member -> label 0
            _unit(_basis(0) + 0.05 * _basis(11)),
            _unit(_basis(1) - 0.05 * _basis(12)),
            _unit(_basis(0) - 0.05 * _basis(13)),
            _unit(_basis(2) + 0.05 * _basis(14)),
            _unit(_basis(2) - 0.05 * _basis(15)),
        ]
    )
    labels = average_linkage_cosine(vectors, DISTANCE_THRESHOLD)
    assert labels.tolist() == [0, 1, 0, 1, 2, 2]


def test_overlapping_bridge_point_respects_average_linkage() -> None:
    # `bridge` sits halfway between two far speakers: single linkage would chain all
    # three at 0.293, average linkage keeps the far speaker separate at 0.646.
    vectors = np.stack([_basis(0), _unit(_basis(0) + _basis(1)), _basis(1)])
    assert average_linkage_cosine(vectors, DISTANCE_THRESHOLD).tolist() == [0, 0, 1]
    assert average_linkage_cosine(vectors, 0.70).tolist() == [0, 0, 0]


def test_threshold_boundary_is_inclusive() -> None:
    # (0.5, 0.5, 0.5, 0.5, 0...) is exactly unit-norm and has cosine 0.5 with e0,
    # i.e. cosine distance exactly 0.5 = 1 - match_threshold(0.5).
    partner = np.zeros(192, dtype=np.float32)
    partner[:4] = 0.5
    vectors = np.stack([_basis(0), partner])
    for method in ("matrix", "sums"):
        assert average_linkage_cosine(vectors, 0.5, method=method).tolist() == [0, 0]
        assert average_linkage_cosine(vectors, 0.4999999, method=method).tolist() == [0, 1]
        assert average_linkage_cosine(vectors, 0.5000001, method=method).tolist() == [0, 0]

    pair = [_utterance("u0", _basis(0)), _utterance("u1", partner)]
    at_threshold = build_recluster_result(pair, [], match_threshold=0.5)
    assert at_threshold.cluster_count == 1
    stricter = build_recluster_result(pair, [], match_threshold=0.6)
    assert stricter.cluster_count == 2
    looser = build_recluster_result(pair, [], match_threshold=0.4)
    assert looser.cluster_count == 1


def test_matches_greedy_reference_and_both_linkage_methods() -> None:
    rng = np.random.default_rng(20261214)
    for n, centers in ((45, 3), (70, 5), (60, 1)):
        basis = rng.normal(size=(centers, 192)).astype(np.float32)
        basis /= np.linalg.norm(basis, axis=1, keepdims=True)
        assignment = rng.integers(0, centers, size=n)
        vectors = basis[assignment] + 0.55 * rng.normal(size=(n, 192)).astype(np.float32) / np.sqrt(192)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors = vectors.astype(np.float32)
        for threshold in (0.15, 0.46, 0.75, 1.9):
            expected = _greedy_average_linkage(vectors, threshold)
            assert average_linkage_cosine(vectors, threshold, method="matrix").tolist() == expected.tolist()
            assert average_linkage_cosine(vectors, threshold, method="sums").tolist() == expected.tolist()


def test_matrix_and_sums_linkage_agree_on_larger_input() -> None:
    rng = np.random.default_rng(7)
    centers = rng.normal(size=(6, 192)).astype(np.float32)
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)
    assignment = rng.integers(0, 6, size=900)
    vectors = centers[assignment] + 0.25 * rng.normal(size=(900, 192)).astype(np.float32) / np.sqrt(192)
    vectors = (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)
    matrix_labels = average_linkage_cosine(vectors, DISTANCE_THRESHOLD, method="matrix")
    sums_labels = average_linkage_cosine(vectors, DISTANCE_THRESHOLD, method="sums")
    auto_labels = average_linkage_cosine(vectors, DISTANCE_THRESHOLD)
    assert matrix_labels.tolist() == sums_labels.tolist() == auto_labels.tolist()
    assert len(set(matrix_labels.tolist())) == 6
    assert MATRIX_LINKAGE_MAX_N >= 3000


def test_empty_and_single_input() -> None:
    assert average_linkage_cosine(np.zeros((0, 192), dtype=np.float32), 0.46).tolist() == []
    assert average_linkage_cosine(_basis(0).reshape(1, 192), 0.46).tolist() == [0]
    with pytest.raises(ValueError):
        average_linkage_cosine(np.zeros((3, 128), dtype=np.float32), 0.46)


def test_embedding_blob_only_accepts_valid_192d_vectors() -> None:
    assert _embedding_to_blob(None) is None
    assert _embedding_to_blob(np.ones(128, dtype=np.float32)) is None
    assert _embedding_to_blob(np.zeros(192, dtype=np.float32)) is None
    bad = np.ones(192, dtype=np.float32)
    bad[3] = np.nan
    assert _embedding_to_blob(bad) is None
    blob = _embedding_to_blob(3.0 * _basis(5))
    assert blob is not None and len(blob) == 768
    restored = np.frombuffer(blob, dtype="<f4")
    assert restored.tolist() == _basis(5).tolist()


# ---------------------------------------------------------------------------
# Suggestion building
# ---------------------------------------------------------------------------


def test_empty_input_returns_empty_suggestions() -> None:
    result = build_recluster_result([], [], match_threshold=MATCH_THRESHOLD)
    assert result.cluster_count == 0
    assert result.utterance_count == 0
    assert result.suggestions == []
    assert result.match_threshold == MATCH_THRESHOLD


def test_invalid_vectors_are_skipped() -> None:
    utterances = [
        _utterance("u1", _basis(0)),
        _utterance("u2", np.ones(64, dtype=np.float32)),
        _utterance("u3", np.zeros(192, dtype=np.float32)),
        _utterance("u4", _basis(1)),
    ]
    result = build_recluster_result(utterances, [], match_threshold=MATCH_THRESHOLD)
    assert result.utterance_count == 2
    assert [item.utterance_id for item in result.suggestions] == ["u1", "u4"]
    assert result.cluster_count == 2


def test_persistent_voiceprint_takes_priority_over_meeting_speaker() -> None:
    cluster = [_utterance(f"u{i}", _unit(_basis(0) + 0.02 * _basis(i + 2))) for i in range(3)]
    persistent = SpeakerVoiceprint(
        speaker_id="spk_persistent",
        name="产品-周云",
        is_persistent=True,
        embedding=_unit(_basis(0) + 0.30 * _basis(20)),
    )
    meeting_speaker = SpeakerVoiceprint(
        speaker_id="spk_temp",
        name="他人 1",
        is_persistent=False,
        embedding=_unit(_basis(0) + 0.10 * _basis(21)),
    )
    # The meeting speaker is strictly closer, yet the persistent identity wins.
    result = build_recluster_result(
        cluster,
        [meeting_speaker, persistent],
        match_threshold=MATCH_THRESHOLD,
    )
    assert result.cluster_count == 1
    assert {item.suggested_speaker_id for item in result.suggestions} == {"spk_persistent"}
    assert {item.suggested_speaker_name for item in result.suggestions} == {"产品-周云"}
    assert all(item.is_new_speaker is False for item in result.suggestions)
    assert all(0.0 <= item.confidence <= 1.0 for item in result.suggestions)

    # Without the persistent speaker the meeting speaker is inherited instead.
    fallback = build_recluster_result(cluster, [meeting_speaker], match_threshold=MATCH_THRESHOLD)
    assert {item.suggested_speaker_id for item in fallback.suggestions} == {"spk_temp"}


def test_unmatched_cluster_is_marked_as_new_speaker_with_deterministic_key() -> None:
    utterances = [
        _utterance("u1", _unit(_basis(0) + 0.05 * _basis(2))),
        _utterance("u2", _unit(_basis(0) - 0.05 * _basis(3))),
        _utterance("u3", _unit(_basis(1) + 0.05 * _basis(4))),
        _utterance("u4", _unit(_basis(1) - 0.05 * _basis(5))),
        _utterance("u5", _unit(_basis(2) + 0.05 * _basis(6))),
    ]
    speaker = SpeakerVoiceprint(
        speaker_id="spk_a",
        name="他人 1",
        is_persistent=False,
        embedding=_basis(0),
    )
    result = build_recluster_result(utterances, [speaker], match_threshold=MATCH_THRESHOLD)
    assert result.cluster_count == 3
    by_id = {item.utterance_id: item for item in result.suggestions}
    assert by_id["u1"].suggested_speaker_id == "spk_a"
    assert by_id["u1"].is_new_speaker is False
    assert by_id["u3"].suggested_speaker_id == "new_1"
    assert by_id["u3"].suggested_speaker_name == "新说话人 1"
    assert by_id["u3"].is_new_speaker is True
    assert by_id["u5"].suggested_speaker_id == "new_2"
    assert is_new_speaker_key("new_1") and is_new_speaker_key("new_12")
    assert not is_new_speaker_key("new_0") and not is_new_speaker_key("spk_a")
    assert build_recluster_result(utterances, [speaker], match_threshold=MATCH_THRESHOLD) == result


def test_text_snippet_is_truncated_to_sixty_characters() -> None:
    long_text = "这" * 200
    result = build_recluster_result(
        [_utterance("u1", _basis(0), text=long_text)],
        [],
        match_threshold=MATCH_THRESHOLD,
    )
    snippet = result.suggestions[0].text_snippet
    assert len(snippet) == 60
    assert snippet.endswith("…")


def test_performance_3000_utterances_under_two_seconds() -> None:
    rng = np.random.default_rng(11)
    centers = rng.normal(size=(5, 192)).astype(np.float32)
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)
    assignment = rng.integers(0, 5, size=3000)
    vectors = centers[assignment] + 0.25 * rng.normal(size=(3000, 192)).astype(np.float32) / np.sqrt(192)
    vectors = (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype(np.float32)
    utterances = [_utterance(f"u{i}", vectors[i]) for i in range(3000)]
    speakers = [
        SpeakerVoiceprint(
            speaker_id=f"spk_{index}",
            name=f"他人 {index + 1}",
            is_persistent=False,
            embedding=centers[index],
        )
        for index in range(5)
    ]
    started = time.perf_counter()
    result = build_recluster_result(utterances, speakers, match_threshold=MATCH_THRESHOLD)
    elapsed = time.perf_counter() - started
    assert result.utterance_count == 3000
    assert result.cluster_count == 5
    assert len(result.suggestions) == 3000
    assert elapsed < 2.0, f"recluster took {elapsed:.3f}s for 3000 utterances"


# ---------------------------------------------------------------------------
# Schema v7 migration, cascade and cleanup
# ---------------------------------------------------------------------------


def test_schema_v6_to_v7_migration_is_idempotent_and_preserves_data(tmp_path: Path) -> None:
    db = Database(tmp_path / "legacy_v6.db")
    db.initialize()
    repo = MeetingRepository(db)
    repo.create_meeting(
        meeting_id="mtg_v6",
        title="v6 会议",
        source_mode="live",
        status="ended",
    )
    repo.create_utterance(
        utterance_id="utt_v6",
        meeting_id="mtg_v6",
        speaker_id="spk_other",
        channel="loopback",
        text="旧句子",
        start_ms=0,
        end_ms=1200,
    )
    # Build a true v6 database fixture: no v7 utterance_voiceprints, no v8 tables/triggers/columns/rows.
    with db.connection() as conn:
        for trg in (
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
        ):
            conn.execute(f"DROP TRIGGER IF EXISTS {trg}")
        conn.execute("DROP INDEX IF EXISTS idx_utterance_voiceprints_meeting")
        conn.execute("DROP TABLE IF EXISTS utterance_voiceprints")
        conn.execute("DROP TABLE IF EXISTS action_item_requests")
        conn.execute("DROP TABLE IF EXISTS action_item_suppressions")
        conn.execute("DROP TABLE IF EXISTS action_items")
        conn.execute("DELETE FROM schema_migrations WHERE version IN (7, 8)")
        # Note: SQLite ALTER TABLE DROP COLUMN requires removing triggers/indexes first.
        conn.execute("ALTER TABLE meetings DROP COLUMN action_revision")
        conn.execute("ALTER TABLE summaries DROP COLUMN template_id")
        conn.execute("ALTER TABLE summaries DROP COLUMN revision")

    # Verify v6 fixture has zero v7/v8 artifacts before upgrading.
    with db.connection() as conn:
        pre_tables = {
            str(row["name"])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        pre_vers = {int(row["version"]) for row in conn.execute("SELECT version FROM schema_migrations")}
        assert "utterance_voiceprints" not in pre_tables
        assert "action_items" not in pre_tables
        assert 7 not in pre_vers and 8 not in pre_vers

    db.initialize()
    db.initialize()

    assert SCHEMA_VERSION == 8
    with db.connection() as conn:
        tables = {
            str(row["name"])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        indexes = {
            str(row["name"])
            for row in conn.execute("PRAGMA index_list(utterance_voiceprints)")
        }
        columns = {
            str(row["name"]) for row in conn.execute("PRAGMA table_info(utterance_voiceprints)")
        }
        versions = {
            int(row["version"])
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        row = conn.execute("SELECT text FROM utterances WHERE id = 'utt_v6'").fetchone()
    assert "utterance_voiceprints" in tables
    assert "idx_utterance_voiceprints_meeting" in indexes
    assert columns == {
        "utterance_id",
        "meeting_id",
        "speaker_id",
        "embedding_blob",
        "duration_ms",
        "created_at_ms",
    }
    assert {1, 2, 3, 4, 5, 6, 7}.issubset(versions)
    assert row["text"] == "旧句子"


def test_voiceprint_row_cascades_on_utterance_and_meeting_delete(tmp_path: Path) -> None:
    db = Database(tmp_path / "cascade.db")
    db.initialize()
    repo = MeetingRepository(db)
    repo.create_meeting(meeting_id="mtg_c", title="级联", source_mode="live", status="ended")
    for index in range(3):
        repo.create_utterance(
            utterance_id=f"utt_{index}",
            meeting_id="mtg_c",
            speaker_id="spk_other",
            channel="loopback",
            text=f"句子 {index}",
            start_ms=index * 1000,
            end_ms=index * 1000 + 900,
        )
        repo.create_utterance_voiceprint(
            utterance_id=f"utt_{index}",
            meeting_id="mtg_c",
            speaker_id="spk_other",
            embedding_blob=_blob(_basis(index)),
            duration_ms=900,
        )
    assert repo.count_utterance_voiceprints("mtg_c") == 3

    with pytest.raises(sqlite3.IntegrityError):
        repo.create_utterance_voiceprint(
            utterance_id="utt_missing",
            meeting_id="mtg_c",
            speaker_id="spk_other",
            embedding_blob=_blob(_basis(0)),
        )
    with pytest.raises(ValueError):
        repo.create_utterance_voiceprint(
            utterance_id="utt_0",
            meeting_id="mtg_c",
            speaker_id="spk_other",
            embedding_blob=b"\x00" * 100,
        )

    with db.connection() as conn:
        conn.execute("DELETE FROM utterances WHERE id = 'utt_0'")
    assert repo.count_utterance_voiceprints("mtg_c") == 2

    with db.connection() as conn:
        conn.execute("DELETE FROM meetings WHERE id = 'mtg_c'")
    assert repo.count_utterance_voiceprints() == 0


def test_single_reassign_keeps_voiceprint_speaker_in_sync(tmp_path: Path) -> None:
    db = Database(tmp_path / "sync.db")
    db.initialize()
    repo = MeetingRepository(db)
    repo.create_meeting(meeting_id="mtg_s", title="同步", source_mode="live", status="ended")
    repo.create_speaker(
        speaker_id="spk_target",
        name="他人 1",
        role="other",
        color="#E5484D",
        meeting_id="mtg_s",
    )
    repo.create_utterance(
        utterance_id="utt_s",
        meeting_id="mtg_s",
        speaker_id="spk_other",
        channel="loopback",
        text="句子",
        start_ms=0,
        end_ms=1000,
    )
    repo.create_utterance_voiceprint(
        utterance_id="utt_s",
        meeting_id="mtg_s",
        speaker_id="spk_other",
        embedding_blob=_blob(_basis(0)),
        duration_ms=1000,
    )
    updated = repo.reassign_utterance("utt_s", speaker_id="spk_target", speaker_confidence=1.0)
    assert updated is not None and updated.speaker_id == "spk_target"
    records = repo.list_utterance_voiceprints("mtg_s")
    assert len(records) == 1
    assert records[0].speaker_id == "spk_target"
    assert records[0].stored_speaker_id == "spk_target"


# ---------------------------------------------------------------------------
# REST contract: suggest / apply / cleanup
# ---------------------------------------------------------------------------


def _seed_meeting(
    app: FastAPI,
    *,
    meeting_id: str = "mtg_rc",
    status: str = "ended",
) -> tuple[MeetingRepository, ExplainRepository]:
    repo: MeetingRepository = app.state.meeting_repo
    explain_repo: ExplainRepository = app.state.explain_repo
    repo.create_meeting(
        meeting_id=meeting_id,
        title="重聚类测试会议",
        source_mode="live",
        status=status,
    )
    return repo, explain_repo


def _add_utterance(
    repo: MeetingRepository,
    *,
    utterance_id: str,
    meeting_id: str,
    speaker_id: str,
    vector: np.ndarray | None,
    start_ms: int,
    text: str = "这句需要重新归属。",
) -> None:
    repo.create_utterance(
        utterance_id=utterance_id,
        meeting_id=meeting_id,
        speaker_id=speaker_id,
        channel="loopback",
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + 1200,
        speaker_confidence=0.6,
    )
    if vector is not None:
        repo.create_utterance_voiceprint(
            utterance_id=utterance_id,
            meeting_id=meeting_id,
            speaker_id=speaker_id,
            embedding_blob=_blob(vector),
            duration_ms=1200,
        )


def _capture_events(app: FastAPI) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []

    async def sink(event_type: str, payload: dict[str, Any]) -> None:
        events.append((event_type, payload))

    app.state.realtime_service.set_event_sink(sink)
    return events


def _speaker_ids_in_use(repo: MeetingRepository, meeting_id: str) -> set[str]:
    return {utterance.speaker_id for utterance in repo.list_utterances(meeting_id)}


def test_suggest_is_read_only_and_idempotent(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, _ = _seed_meeting(app)
        repo.create_speaker(
            speaker_id="spk_a",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_rc",
            embedding_blob=_blob(_basis(0)),
            sample_duration_ms=1200,
        )
        repo.create_speaker(
            speaker_id="spk_b",
            name="他人 2",
            role="other",
            color="#8E4EC6",
            meeting_id="mtg_rc",
            embedding_blob=_blob(_basis(1)),
            sample_duration_ms=1200,
        )
        # Everything is currently (wrongly) attributed to spk_a.
        for index in range(3):
            _add_utterance(
                repo,
                utterance_id=f"utt_a{index}",
                meeting_id="mtg_rc",
                speaker_id="spk_a",
                vector=_unit(_basis(0) + 0.05 * _basis(index + 2)),
                start_ms=index * 1500,
            )
            _add_utterance(
                repo,
                utterance_id=f"utt_b{index}",
                meeting_id="mtg_rc",
                speaker_id="spk_a",
                vector=_unit(_basis(1) + 0.05 * _basis(index + 5)),
                start_ms=5000 + index * 1500,
            )
        # One mic-like sentence without any vector must never be suggested.
        repo.create_utterance(
            utterance_id="utt_novec",
            meeting_id="mtg_rc",
            speaker_id="spk_other",
            channel="loopback",
            text="没有声纹的句子。",
            start_ms=9000,
            end_ms=10000,
        )

        before = {
            "utterances": [(u.utterance_id, u.speaker_id) for u in repo.list_utterances("mtg_rc")],
            "speakers": [(s.id, s.sample_duration_ms, s.has_voiceprint) for s in repo.list_speakers()],
            "embeddings": {s.id: repo.get_speaker_embedding(s.id) for s in repo.list_speakers()},
            "voiceprints": repo.count_utterance_voiceprints("mtg_rc"),
        }

        first = client.post("/api/v1/meetings/mtg_rc/speakers/recluster", headers=auth_headers)
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["meeting_id"] == "mtg_rc"
        assert body["cluster_count"] == 2
        assert body["utterance_count"] == 6
        assert body["match_threshold"] == pytest.approx(0.54)
        assert len(body["suggestions"]) == 6
        by_id = {item["utterance_id"]: item for item in body["suggestions"]}
        assert "utt_novec" not in by_id
        for index in range(3):
            assert by_id[f"utt_a{index}"]["suggested_speaker_id"] == "spk_a"
            assert by_id[f"utt_a{index}"]["current_speaker_id"] == "spk_a"
            assert by_id[f"utt_a{index}"]["current_speaker_name"] == "他人 1"
            assert by_id[f"utt_a{index}"]["is_new_speaker"] is False
            assert by_id[f"utt_b{index}"]["suggested_speaker_id"] == "spk_b"
            assert by_id[f"utt_b{index}"]["suggested_speaker_name"] == "他人 2"
            assert 0.0 <= by_id[f"utt_b{index}"]["confidence"] <= 1.0
            assert by_id[f"utt_b{index}"]["text_snippet"]

        second = client.post("/api/v1/meetings/mtg_rc/speakers/recluster", headers=auth_headers)
        assert second.status_code == 200
        assert second.json() == body

        after = {
            "utterances": [(u.utterance_id, u.speaker_id) for u in repo.list_utterances("mtg_rc")],
            "speakers": [(s.id, s.sample_duration_ms, s.has_voiceprint) for s in repo.list_speakers()],
            "embeddings": {s.id: repo.get_speaker_embedding(s.id) for s in repo.list_speakers()},
            "voiceprints": repo.count_utterance_voiceprints("mtg_rc"),
        }
        assert after == before


def test_apply_updates_utterances_segments_and_centroids(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, explain_repo = _seed_meeting(app)
        events = _capture_events(app)
        # spk_a currently owns every sentence and carries a stale centroid that only
        # resembles the first group (cosine ~0.70 with e0, ~0.14 with e1).
        repo.create_speaker(
            speaker_id="spk_a",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_rc",
            embedding_blob=_blob(_unit(_basis(0) + 0.2 * _basis(1) + _basis(10))),
            sample_duration_ms=999,
        )
        repo.create_speaker(
            speaker_id="spk_b",
            name="他人 2",
            role="other",
            color="#8E4EC6",
            meeting_id="mtg_rc",
        )
        group_a = [_unit(_basis(0) + 0.05 * _basis(index + 2)) for index in range(3)]
        group_b = [_unit(_basis(1) + 0.05 * _basis(index + 5)) for index in range(3)]
        for index, vector in enumerate(group_a):
            _add_utterance(
                repo,
                utterance_id=f"utt_a{index}",
                meeting_id="mtg_rc",
                speaker_id="spk_a",
                vector=vector,
                start_ms=index * 1500,
            )
        for index, vector in enumerate(group_b):
            _add_utterance(
                repo,
                utterance_id=f"utt_b{index}",
                meeting_id="mtg_rc",
                speaker_id="spk_a",
                vector=vector,
                start_ms=5000 + index * 1500,
            )
        explain_repo.create_segment(
            segment_id="seg_a",
            meeting_id="mtg_rc",
            speaker_id="spk_a",
            speaker_name="他人 1",
            speaker_color="#E5484D",
            start_ms=0,
            end_ms=3200,
            raw_text="第一段",
            utterance_ids=["utt_a0", "utt_a1", "utt_a2"],
        )
        explain_repo.create_segment(
            segment_id="seg_b",
            meeting_id="mtg_rc",
            speaker_id="spk_a",
            speaker_name="他人 1",
            speaker_color="#E5484D",
            start_ms=5000,
            end_ms=9200,
            raw_text="第二段",
            utterance_ids=["utt_b0", "utt_b1", "utt_b2"],
        )

        suggestion = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster", headers=auth_headers
        ).json()
        by_id = {item["utterance_id"]: item for item in suggestion["suggestions"]}
        assert suggestion["cluster_count"] == 2
        assert by_id["utt_b0"]["is_new_speaker"] is True
        new_key = by_id["utt_b0"]["suggested_speaker_id"]
        assert is_new_speaker_key(new_key)
        assert all(by_id[f"utt_b{i}"]["suggested_speaker_id"] == new_key for i in range(3))

        applied = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster/apply",
            headers=auth_headers,
            json={
                "assignments": [
                    {"utterance_id": f"utt_b{index}", "speaker_id": new_key} for index in range(3)
                ]
            },
        )
        assert applied.status_code == 200, applied.text
        body = applied.json()
        assert body["applied"] is True
        assert body["updated_count"] == 3
        assert len(body["created_speakers"]) == 1
        created = body["created_speakers"][0]
        assert created["role"] == "other"
        assert created["meeting_id"] == "mtg_rc"
        assert created["is_persistent"] is False
        assert created["has_voiceprint"] is True
        assert created["name"].startswith("他人 ")
        new_speaker_id = created["id"]
        assert body["removed_speaker_ids"] == []
        assert {item["id"] for item in body["speakers"]} >= {new_speaker_id, "spk_a"}

        # Utterances
        utterances = {u.utterance_id: u for u in repo.list_utterances("mtg_rc")}
        for index in range(3):
            assert utterances[f"utt_b{index}"].speaker_id == new_speaker_id
            assert utterances[f"utt_b{index}"].speaker_confidence == 1.0
            assert utterances[f"utt_a{index}"].speaker_id == "spk_a"
        # Stored per-utterance vectors follow the new owner
        records = {r.utterance_id: r for r in repo.list_utterance_voiceprints("mtg_rc")}
        assert records["utt_b1"].speaker_id == new_speaker_id
        assert records["utt_b1"].stored_speaker_id == new_speaker_id
        assert records["utt_a1"].stored_speaker_id == "spk_a"

        # Derived segments
        segments = {s.segment_id: s for s in explain_repo.list_segments("mtg_rc")}
        assert segments["seg_a"].speaker_id == "spk_a"
        assert segments["seg_b"].speaker_id == new_speaker_id
        assert segments["seg_b"].speaker_name == created["name"]
        assert segments["seg_b"].speaker_color == created["color"]
        assert segments["seg_b"].raw_text == "第二段"

        # Centroids equal the normalized mean of member vectors
        expected_new = _unit(np.mean(np.stack(group_b), axis=0))
        stored_new = np.frombuffer(repo.get_speaker_embedding(new_speaker_id), dtype="<f4")
        assert np.allclose(stored_new, expected_new, atol=1e-5)
        expected_a = _unit(np.mean(np.stack(group_a), axis=0))
        stored_a = np.frombuffer(repo.get_speaker_embedding("spk_a"), dtype="<f4")
        assert np.allclose(stored_a, expected_a, atol=1e-5)
        assert repo.get_speaker(new_speaker_id).sample_duration_ms == 3600
        assert repo.get_speaker("spk_a").sample_duration_ms == 3600

        # No dangling speaker references
        existing = {speaker.id for speaker in repo.list_speakers()}
        assert _speaker_ids_in_use(repo, "mtg_rc") <= existing
        assert {segment.speaker_id for segment in segments.values()} <= existing

        # Broadcasts
        utterance_events = [p for t, p in events if t == "utterance.speaker_updated"]
        assert {p["utterance_id"] for p in utterance_events} == {"utt_b0", "utt_b1", "utt_b2"}
        assert all(p["speaker_id"] == new_speaker_id for p in utterance_events)
        speaker_events = [p for t, p in events if t == "speaker.updated"]
        assert {p["speaker_id"] for p in speaker_events} >= {new_speaker_id, "spk_a"}
        assert all("removed" not in p for p in speaker_events)

        # Applying the very same suggestion again is a no-op
        again = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster/apply",
            headers=auth_headers,
            json={
                "assignments": [
                    {"utterance_id": f"utt_b{index}", "speaker_id": new_speaker_id}
                    for index in range(3)
                ]
            },
        )
        assert again.status_code == 200
        assert again.json()["updated_count"] == 0


def test_apply_removes_empty_speakers_but_keeps_persistent_referenced_and_renamed(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, explain_repo = _seed_meeting(app)
        events = _capture_events(app)
        repo.create_speaker(
            speaker_id="spk_temp",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_rc",
            embedding_blob=_blob(_basis(0)),
            sample_duration_ms=1200,
        )
        repo.create_speaker(
            speaker_id="spk_keep",
            name="他人 2",
            role="other",
            color="#8E4EC6",
            meeting_id="mtg_rc",
        )
        repo.create_speaker(
            speaker_id="spk_persistent",
            name="产品-周云",
            role="other",
            color="#0EA5E9",
            meeting_id=None,
            is_persistent=True,
            embedding_blob=_blob(_basis(2)),
            sample_duration_ms=5000,
        )
        repo.create_speaker(
            speaker_id="spk_referenced",
            name="他人 3",
            role="other",
            color="#F59E0B",
            meeting_id="mtg_rc",
        )
        # Renamed by the user (no voiceprint, so still meeting-scoped): fail-safe keeps it.
        repo.create_speaker(
            speaker_id="spk_renamed",
            name="开发-李工",
            role="other",
            color="#10B981",
            meeting_id="mtg_rc",
        )
        _add_utterance(
            repo,
            utterance_id="utt_temp",
            meeting_id="mtg_rc",
            speaker_id="spk_temp",
            vector=_basis(0),
            start_ms=0,
        )
        _add_utterance(
            repo,
            utterance_id="utt_keep",
            meeting_id="mtg_rc",
            speaker_id="spk_keep",
            vector=_basis(1),
            start_ms=1500,
        )
        _add_utterance(
            repo,
            utterance_id="utt_persistent",
            meeting_id="mtg_rc",
            speaker_id="spk_persistent",
            vector=_basis(2),
            start_ms=3000,
        )
        _add_utterance(
            repo,
            utterance_id="utt_renamed",
            meeting_id="mtg_rc",
            speaker_id="spk_renamed",
            vector=_basis(3),
            start_ms=6000,
        )
        # A segment still references spk_referenced through a non-reassigned sentence.
        repo.create_utterance(
            utterance_id="utt_ref",
            meeting_id="mtg_rc",
            speaker_id="spk_referenced",
            channel="loopback",
            text="引用句",
            start_ms=4500,
            end_ms=5200,
        )
        explain_repo.create_segment(
            segment_id="seg_ref",
            meeting_id="mtg_rc",
            speaker_id="spk_referenced",
            speaker_name="他人 3",
            speaker_color="#F59E0B",
            start_ms=4500,
            end_ms=5200,
            raw_text="引用段",
            utterance_ids=["utt_ref"],
        )

        applied = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster/apply",
            headers=auth_headers,
            json={
                "assignments": [
                    {"utterance_id": "utt_temp", "speaker_id": "spk_keep"},
                    {"utterance_id": "utt_persistent", "speaker_id": "spk_keep"},
                    {"utterance_id": "utt_renamed", "speaker_id": "spk_keep"},
                ]
            },
        )
        assert applied.status_code == 200, applied.text
        body = applied.json()
        assert body["updated_count"] == 3
        # Only the never-renamed temporary speaker is removed.
        assert body["removed_speaker_ids"] == ["spk_temp"]
        assert body["created_speakers"] == []

        speaker_ids = {speaker.id for speaker in repo.list_speakers()}
        assert "spk_temp" not in speaker_ids
        assert {
            "spk_keep",
            "spk_persistent",
            "spk_referenced",
            "spk_renamed",
            "spk_self",
            "spk_other",
        } <= speaker_ids
        renamed = repo.get_speaker("spk_renamed")
        assert renamed is not None and renamed.name == "开发-李工"
        utterances = {u.utterance_id: u for u in repo.list_utterances("mtg_rc")}
        assert utterances["utt_temp"].speaker_id == "spk_keep"
        assert utterances["utt_persistent"].speaker_id == "spk_keep"
        assert utterances["utt_renamed"].speaker_id == "spk_keep"
        assert _speaker_ids_in_use(repo, "mtg_rc") <= speaker_ids
        assert {s.speaker_id for s in explain_repo.list_segments("mtg_rc")} <= speaker_ids

        removed_events = [
            p for t, p in events if t == "speaker.updated" and p.get("removed") is True
        ]
        assert [p["speaker_id"] for p in removed_events] == ["spk_temp"]


def test_default_speaker_name_predicate() -> None:
    """Only code-default names count as never-renamed (fail-safe removal rule)."""
    for auto_name in ("我", "他人", "他人 1", "他人 12", " 他人 7 "):
        assert _is_auto_generated_speaker_name(auto_name) is True
    for user_name in ("开发-李工", "产品-周云", "他人1", "他人 1号", "说话人 1", "新说话人 1", ""):
        assert _is_auto_generated_speaker_name(user_name) is False


@pytest.mark.parametrize(
    ("name", "expect_removed"),
    [
        ("他人 1", True),
        ("他人 12", True),
        ("他人", True),
        ("开发-李工", False),
        ("产品-周云", False),
        ("他人1", False),
        ("他人 1号", False),
        ("说话人 1", False),
    ],
)
def test_apply_empty_speaker_removal_follows_default_naming(
    tmp_path: Path,
    name: str,
    expect_removed: bool,
) -> None:
    db = Database(tmp_path / "naming.db")
    db.initialize()
    repo = MeetingRepository(db)
    repo.create_meeting(
        meeting_id="mtg_n",
        title="命名规则",
        source_mode="live",
        status="ended",
    )
    repo.create_speaker(
        speaker_id="spk_empty",
        name=name,
        role="other",
        color="#E5484D",
        meeting_id="mtg_n",
    )
    repo.create_speaker(
        speaker_id="spk_target",
        name="他人 9",
        role="other",
        color="#8E4EC6",
        meeting_id="mtg_n",
    )
    repo.create_utterance(
        utterance_id="utt_n",
        meeting_id="mtg_n",
        speaker_id="spk_empty",
        channel="loopback",
        text="句子",
        start_ms=0,
        end_ms=1000,
    )

    result = repo.apply_speaker_assignments(
        meeting_id="mtg_n",
        assignments=[("utt_n", "spk_target")],
    )
    assert [speaker.id for speaker in result.removed_speakers] == (
        ["spk_empty"] if expect_removed else []
    )
    assert (repo.get_speaker("spk_empty") is None) is expect_removed
    assert repo.get_utterance("utt_n").speaker_id == "spk_target"


def test_recluster_error_contracts(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, _ = _seed_meeting(app, meeting_id="mtg_ended", status="ended")
        _seed_meeting(app, meeting_id="mtg_active", status="active")
        _seed_meeting(app, meeting_id="mtg_paused", status="paused")
        repo.create_speaker(
            speaker_id="spk_a",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_ended",
        )
        _add_utterance(
            repo,
            utterance_id="utt_1",
            meeting_id="mtg_ended",
            speaker_id="spk_a",
            vector=_basis(0),
            start_ms=0,
        )
        repo.create_utterance(
            utterance_id="utt_other_meeting",
            meeting_id="mtg_active",
            speaker_id="spk_other",
            channel="loopback",
            text="别的会议",
            start_ms=0,
            end_ms=1000,
        )

        # 401 without token
        assert client.post("/api/v1/meetings/mtg_ended/speakers/recluster").status_code == 401
        assert (
            client.post(
                "/api/v1/meetings/mtg_ended/speakers/recluster/apply",
                json={"assignments": [{"utterance_id": "utt_1", "speaker_id": "spk_a"}]},
            ).status_code
            == 401
        )

        # 404 unknown meeting
        missing = client.post("/api/v1/meetings/mtg_missing/speakers/recluster", headers=auth_headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "MEETING_NOT_FOUND"
        missing_apply = client.post(
            "/api/v1/meetings/mtg_missing/speakers/recluster/apply",
            headers=auth_headers,
            json={"assignments": [{"utterance_id": "utt_1", "speaker_id": "spk_a"}]},
        )
        assert missing_apply.status_code == 404
        assert missing_apply.json()["error"]["code"] == "MEETING_NOT_FOUND"

        # 409 while the meeting is still listening (both endpoints)
        active_suggest = client.post(
            "/api/v1/meetings/mtg_active/speakers/recluster", headers=auth_headers
        )
        assert active_suggest.status_code == 409
        assert active_suggest.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"
        active_apply = client.post(
            "/api/v1/meetings/mtg_active/speakers/recluster/apply",
            headers=auth_headers,
            json={"assignments": [{"utterance_id": "utt_other_meeting", "speaker_id": "spk_a"}]},
        )
        assert active_apply.status_code == 409
        assert active_apply.json()["error"]["code"] == "MEETING_ALREADY_ACTIVE"

        # Paused and ended meetings are allowed
        assert (
            client.post("/api/v1/meetings/mtg_paused/speakers/recluster", headers=auth_headers).status_code
            == 200
        )
        assert (
            client.post("/api/v1/meetings/mtg_ended/speakers/recluster", headers=auth_headers).status_code
            == 200
        )

        # 422 for illegal assignments
        illegal_payloads: list[dict[str, Any]] = [
            {"assignments": []},
            {"assignments": [{"utterance_id": "utt_1"}]},
            {"assignments": [{"utterance_id": "utt_1", "speaker_id": None}]},
            {"assignments": [{"utterance_id": "", "speaker_id": "spk_a"}]},
            {"assignments": [{"utterance_id": "utt_1", "speaker_id": "spk_a"}, {"utterance_id": "utt_1", "speaker_id": "spk_a"}]},
            {"assignments": [{"utterance_id": "utt_unknown", "speaker_id": "spk_a"}]},
            {"assignments": [{"utterance_id": "utt_other_meeting", "speaker_id": "spk_a"}]},
            {"assignments": [{"utterance_id": "utt_1", "speaker_id": "spk_unknown"}]},
            {"assignments": [{"utterance_id": "utt_1", "speaker_id": "new_0"}]},
            {"assignments": "not-a-list"},
            {},
        ]
        for payload in illegal_payloads:
            response = client.post(
                "/api/v1/meetings/mtg_ended/speakers/recluster/apply",
                headers=auth_headers,
                json=payload,
            )
            assert response.status_code == 422, (payload, response.text)
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"

        # Nothing was mutated by the rejected requests
        utterances = repo.list_utterances("mtg_ended")
        assert [u.speaker_id for u in utterances] == ["spk_a"]
        assert [u.speaker_confidence for u in utterances] == [0.6]


def test_voiceprint_clear_endpoints_cover_utterance_voiceprints(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, _ = _seed_meeting(app)
        for speaker_id, name, vector in (
            ("spk_a", "他人 1", _basis(0)),
            ("spk_b", "他人 2", _basis(1)),
        ):
            repo.create_speaker(
                speaker_id=speaker_id,
                name=name,
                role="other",
                color="#E5484D",
                meeting_id="mtg_rc",
                embedding_blob=_blob(vector),
                sample_duration_ms=1200,
            )
            for index in range(3):
                _add_utterance(
                    repo,
                    utterance_id=f"utt_{speaker_id}_{index}",
                    meeting_id="mtg_rc",
                    speaker_id=speaker_id,
                    vector=_unit(vector + 0.05 * _basis(index + 3)),
                    start_ms=(0 if speaker_id == "spk_a" else 5000) + index * 1500,
                )
        assert repo.count_utterance_voiceprints("mtg_rc") == 6

        cleared_one = client.delete("/api/v1/speakers/spk_a/voiceprint", headers=auth_headers)
        assert cleared_one.status_code == 200, cleared_one.text
        assert cleared_one.json() == {
            "cleared": True,
            "speaker_id": "spk_a",
            "cleared_count": 1,
            "utterance_voiceprint_count": 3,
        }
        assert repo.get_speaker_embedding("spk_a") is None
        assert repo.count_utterance_voiceprints("mtg_rc") == 3
        remaining = repo.list_utterance_voiceprints("mtg_rc")
        assert {record.speaker_id for record in remaining} == {"spk_b"}

        # After the single-speaker clear only the remaining vectors are suggested
        partial = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster", headers=auth_headers
        ).json()
        assert partial["utterance_count"] == 3
        assert {item["current_speaker_id"] for item in partial["suggestions"]} == {"spk_b"}

        cleared_all = client.delete("/api/v1/speakers/voiceprints", headers=auth_headers)
        assert cleared_all.status_code == 200, cleared_all.text
        assert cleared_all.json()["cleared_count"] == 1
        assert cleared_all.json()["utterance_voiceprint_count"] == 3
        assert repo.count_utterance_voiceprints() == 0
        assert repo.get_speaker_embedding("spk_b") is None

        empty = client.post(
            "/api/v1/meetings/mtg_rc/speakers/recluster", headers=auth_headers
        ).json()
        assert empty == {
            "meeting_id": "mtg_rc",
            "cluster_count": 0,
            "utterance_count": 0,
            "match_threshold": empty["match_threshold"],
            "suggestions": [],
        }

        missing = client.delete("/api/v1/speakers/spk_missing/voiceprint", headers=auth_headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "SPEAKER_NOT_FOUND"


def test_meeting_delete_cascades_utterance_voiceprints(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        repo, _ = _seed_meeting(app)
        for index in range(4):
            _add_utterance(
                repo,
                utterance_id=f"utt_{index}",
                meeting_id="mtg_rc",
                speaker_id="spk_other",
                vector=_basis(index),
                start_ms=index * 1500,
            )
        assert repo.count_utterance_voiceprints("mtg_rc") == 4

        deleted = client.delete("/api/v1/meetings/mtg_rc", headers=auth_headers)
        assert deleted.status_code == 200, deleted.text
        assert repo.count_utterance_voiceprints() == 0
        assert repo.get_meeting("mtg_rc") is None
