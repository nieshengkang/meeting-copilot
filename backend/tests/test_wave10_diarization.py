"""Wave 10 unit/integration tests: schema v6, timeline slicing, online clustering, speaker APIs."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
import sqlite3
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.secrets import InMemorySecretStore
from app.domain.realtime.diarizer import (
    AudioTimelineRingBuffer,
    SpeakerDiarizer,
)
from app.domain.realtime.service import RealtimeService
from app.providers.base import ASRTranscriptEvent, ASRWordTiming, SpeakerDiarizationProvider
from app.providers.mock import MockAudioCaptureProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database, SCHEMA_VERSION
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository


VEC_A = np.array([1.0] + [0.0] * 191, dtype=np.float32)
VEC_B = np.array([0.0, 1.0] + [0.0] * 190, dtype=np.float32)


class FakeDiarizationProvider(SpeakerDiarizationProvider):
    def __init__(
        self,
        *,
        turn_plan: list[list[tuple[int, int, int]]] | None = None,
    ) -> None:
        self.turn_plan = list(turn_plan or [])
        self.segment_calls = 0
        self.embedding_calls = 0

    @property
    def backend_name(self):
        return "sherpa_onnx"

    @property
    def is_available(self) -> bool:
        return True

    @property
    def models_dir(self) -> Path:
        return Path(".")

    def segment_turns(self, pcm_16k_mono: bytes) -> list[tuple[int, int, int]]:
        self.segment_calls += 1
        if self.turn_plan:
            return self.turn_plan.pop(0)
        return [(0, len(pcm_16k_mono) // 32, 0)]

    def extract_embedding(self, pcm_16k_mono: bytes) -> np.ndarray | None:
        self.embedding_calls += 1
        usable = len(pcm_16k_mono) - (len(pcm_16k_mono) % 2)
        if usable <= 0:
            return None
        samples = np.frombuffer(pcm_16k_mono[:usable], dtype="<i2").astype(np.float32)
        if samples.size == 0:
            return None
        mean = float(samples.mean())
        if mean > 300:
            return VEC_A.copy()
        if mean < -300:
            return VEC_B.copy()
        return np.array([0.0, 0.0, 1.0] + [0.0] * 189, dtype=np.float32)


async def _append_voice(
    service: RealtimeService,
    *,
    sections: list[tuple[int, float]],
) -> None:
    """Feed constant-amplitude PCM into the service timeline.

    `sections` is `(duration_ms, signed_amplitude)`.
    """
    for duration_ms, amplitude in sections:
        for _ in range(duration_ms // 40):
            sample = int(max(-1.0, min(1.0, amplitude)) * 32767)
            frame = np.full(640, sample, dtype="<i2").tobytes()
            await service.ingest_pcm_frame("loopback", frame, rms=abs(amplitude))


def _make_service(
    tmp_path: Path,
    *,
    provider: FakeDiarizationProvider,
    source_mode: str = "live",
) -> tuple[RealtimeService, MeetingRepository, Database]:
    db = Database(tmp_path / "mc.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    settings_repo = SettingsRepository(db)
    service = RealtimeService(
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=InMemorySecretStore(),
        provider_registry=ProviderRegistry(allow_mock=True),
        audio_provider=MockAudioCaptureProvider(),
        runtime_profile="production",
        diarization_provider=provider,
    )
    return service, meeting_repo, db


def _prepare_meeting(
    service: RealtimeService,
    meeting_repo: MeetingRepository,
    *,
    meeting_id: str = "mtg_test",
    source_mode: str = "live",
) -> None:
    meeting_repo.create_meeting(
        meeting_id=meeting_id,
        title="Wave10 会议",
        source_mode=source_mode,
        status="active",
    )
    service._meeting_id = meeting_id  # test-only orchestration shortcut
    service._meeting_title = "Wave10 会议"
    service._source_mode = source_mode  # type: ignore[assignment]
    service._is_mock = False
    service._state = "listening"
    service._diarizer.reset_meeting()
    service._channel_timeline_ms = {"loopback": 0, "mic": 0}
    service._apply_diarization_settings(
        {"audio": {"remote_diarization_enabled": True, "diarization_match_threshold": 0.54}}
    )


def _words_for_aba() -> tuple[ASRWordTiming, ...]:
    return (
        ASRWordTiming("这个", 100, 400),
        ASRWordTiming("要加到", 400, 900, "。"),
        ASRWordTiming("加到哪里", 1000, 1400),
        ASRWordTiming("表里是吧", 1400, 1900, "？"),
        ASRWordTiming("对", 2000, 2400),
        ASRWordTiming("更新立案调查", 2400, 2900, "。"),
    )


def test_schema_v5_to_v6_idempotent_migration_preserves_data(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v5.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at_ms INTEGER NOT NULL)"
    )
    conn.execute("INSERT INTO schema_migrations VALUES (5, 5000)")
    conn.execute(
        """
        CREATE TABLE speakers (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
            color TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE utterances (
            id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL, speaker_id TEXT NOT NULL,
            channel TEXT NOT NULL, text TEXT NOT NULL,
            start_ms INTEGER NOT NULL DEFAULT 0, end_ms INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO speakers VALUES ('spk_other', '他人', 'other', '#2563eb', 't', 't')"
    )
    conn.execute(
        "INSERT INTO utterances VALUES ('u1', 'm1', 'spk_other', 'loopback', '旧数据', 0, 1000, 't')"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.initialize()
    db.initialize()

    assert SCHEMA_VERSION == 8
    with db.connection() as conn:
        speaker_cols = {r["name"] for r in conn.execute("PRAGMA table_info(speakers)")}
        utterance_cols = {r["name"] for r in conn.execute("PRAGMA table_info(utterances)")}
        voiceprint_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(utterance_voiceprints)")
        }
        voiceprint_indexes = {
            r["name"] for r in conn.execute("PRAGMA index_list(utterance_voiceprints)")
        }
        versions = {int(r["version"]) for r in conn.execute("SELECT version FROM schema_migrations")}
        row = conn.execute("SELECT text, speaker_confidence FROM utterances WHERE id='u1'").fetchone()
        assert {"meeting_id", "is_persistent", "embedding_blob", "sample_duration_ms"} <= speaker_cols
        assert "speaker_confidence" in utterance_cols
        assert voiceprint_cols == {
            "utterance_id",
            "meeting_id",
            "speaker_id",
            "embedding_blob",
            "duration_ms",
            "created_at_ms",
        }
        assert "idx_utterance_voiceprints_meeting" in voiceprint_indexes
        assert {5, 6, 7, 8}.issubset(versions)
        assert row["text"] == "旧数据"
        assert float(row["speaker_confidence"]) == 1.0


def test_utterance_voiceprint_persisted_only_for_real_loopback_vectors(tmp_path: Path) -> None:
    """Schema v7: only real loopback sentences with a computed 192-d vector are stored."""

    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)

        # 1) Real loopback sentence with a computed vector -> exactly one 768-byte row
        await _append_voice(service, sections=[(1520, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="我们先把会员积分规则讲清楚。",
                start_ms=0,
                end_ms=1500,
                is_mock=False,
            )
        )
        records = repo.list_utterance_voiceprints("mtg_test")
        assert len(records) == 1
        record = records[0]
        assert len(record.embedding_blob) == 768
        assert record.speaker_id == repo.list_utterances("mtg_test")[0].speaker_id
        assert record.stored_speaker_id == record.speaker_id
        assert record.duration_ms == 1500
        vector = np.frombuffer(record.embedding_blob, dtype="<f4")
        assert vector.size == 192
        assert float(np.linalg.norm(vector)) == pytest.approx(1.0, abs=1e-5)
        with db.connection() as conn:
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(utterance_voiceprints)")}
        assert columns == {
            "utterance_id",
            "meeting_id",
            "speaker_id",
            "embedding_blob",
            "duration_ms",
            "created_at_ms",
        }

        # 2) mic channel -> nothing
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="mic",
                is_final=True,
                text="这句是我自己说的。",
                start_ms=1520,
                end_ms=2500,
                is_mock=False,
            )
        )
        # 3) mock loopback transcript -> nothing
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="这是模拟转写出来的句子。",
                start_ms=2500,
                end_ms=3500,
                is_mock=True,
            )
        )
        # 4) replay meeting with a real-looking vector -> nothing
        service._source_mode = "replay"
        await _append_voice(service, sections=[(1520, -0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="这是回放会议里的句子。",
                start_ms=1520,
                end_ms=3040,
                is_mock=False,
            )
        )
        service._source_mode = "live"
        # 5) sentence without a computed vector (too short to embed) -> nothing
        await _append_voice(service, sections=[(400, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="对。",
                start_ms=3040,
                end_ms=3440,
                is_mock=False,
            )
        )

        assert len(repo.list_utterances("mtg_test")) == 5
        assert repo.count_utterance_voiceprints("mtg_test") == 1
        assert [r.utterance_id for r in repo.list_utterance_voiceprints("mtg_test")] == [
            record.utterance_id
        ]

    asyncio.run(_run())


def test_audio_timeline_ring_buffer_bounded_and_slice_aligned() -> None:
    timeline = AudioTimelineRingBuffer(max_seconds=1.0)
    for index in range(50):
        timeline.append(index * 40, bytes([index]) * 1280)
    assert timeline.total_bytes <= timeline.max_bytes
    start, end = timeline.available_range() or (0, 0)
    assert end - start == 1000
    sliced = timeline.slice_pcm(start + 100, start + 200)
    assert len(sliced) == 100 * 32
    timeline.clear()
    assert timeline.is_empty


def test_aba_sentence_split_and_online_clustering(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider(
            turn_plan=[[(0, 1000, 0), (1000, 2000, 1), (2000, 3000, 0)]]
        )
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        await _append_voice(service, sections=[(1000, 0.2), (1000, -0.2), (1000, 0.2)])

        events: list[tuple[str, dict[str, Any]]] = []

        async def sink(event_type: str, payload: dict[str, Any]) -> None:
            events.append((event_type, payload))

        service.set_event_sink(sink)
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="这个要加到。加到哪里？表里是吧？对更新立案调查。",
                start_ms=0,
                end_ms=3000,
                is_mock=False,
                words=_words_for_aba(),
            )
        )

        utterances = repo.list_utterances("mtg_test")
        assert [u.text for u in utterances] == [
            "这个要加到。",
            "加到哪里表里是吧？",
            "对更新立案调查。",
        ]
        assert utterances[0].speaker_id == utterances[2].speaker_id
        assert utterances[1].speaker_id != utterances[0].speaker_id
        assert [u.speaker_name for u in utterances] == ["他人 1", "他人 2", "他人 1"]
        assert all(u.speaker_confidence >= 0.7 for u in utterances)
        final_events = [p for t, p in events if t == "transcript.final"]
        assert len(final_events) == 3
        assert all("speaker_confidence" in p for p in final_events)
        service._diarizer.clear_audio()
        assert service._diarizer.timeline.is_empty

    asyncio.run(_run())


def test_short_response_never_creates_fake_speaker_or_updates_centroid(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        await _append_voice(service, sections=[(1520, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="我们先把会员积分规则讲清楚。",
                start_ms=0,
                end_ms=1500,
                is_mock=False,
            )
        )
        first = repo.list_utterances("mtg_test")[0]
        assert first.speaker_name == "他人 1"
        before = repo.get_speaker_embedding(first.speaker_id)
        before_count = len(repo.list_speakers())

        await _append_voice(service, sections=[(600, -0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="对。",
                start_ms=1500,
                end_ms=2100,
                is_mock=False,
            )
        )
        utterances = repo.list_utterances("mtg_test")
        assert len(utterances) == 2
        assert utterances[1].speaker_id == first.speaker_id
        assert utterances[1].speaker_confidence == pytest.approx(0.5)
        assert len(repo.list_speakers()) == before_count
        assert repo.get_speaker_embedding(first.speaker_id) == before

    asyncio.run(_run())


def test_short_reply_to_question_prefers_previous_non_question_participant(
    tmp_path: Path,
) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        await _append_voice(service, sections=[(1520, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="我先把积分规则说明一下。",
                start_ms=0,
                end_ms=1520,
                is_mock=False,
            )
        )
        await _append_voice(service, sections=[(1520, -0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="那退款的时候怎么处理？",
                start_ms=1520,
                end_ms=3040,
                is_mock=False,
            )
        )
        utterances = repo.list_utterances("mtg_test")
        assert len(utterances) == 2
        speaker_a = utterances[0].speaker_id
        speaker_b = utterances[1].speaker_id
        assert speaker_a != speaker_b

        await _append_voice(service, sections=[(720, 0.0)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="对。",
                start_ms=3040,
                end_ms=3760,
                is_mock=False,
            )
        )
        short = repo.list_utterances("mtg_test")[-1]
        assert short.speaker_id == speaker_a
        assert short.speaker_confidence == pytest.approx(0.5)
        assert len(repo.list_speakers()) == 4  # spk_self + spk_other + 他人 1 + 他人 2

    asyncio.run(_run())


def test_cross_meeting_persistent_voiceprint_is_preferred(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        persistent = repo.create_speaker(
            speaker_id="spk_persistent",
            name="产品-周云",
            role="other",
            color="#E5484D",
            meeting_id=None,
            is_persistent=True,
            embedding_blob=VEC_A.astype("<f4").tobytes(),
            sample_duration_ms=8000,
        )
        _prepare_meeting(service, repo, meeting_id="mtg_second")
        await _append_voice(service, sections=[(1400, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="这个规则我们上次已经对齐过了。",
                start_ms=0,
                end_ms=1400,
                is_mock=False,
            )
        )
        utterances = repo.list_utterances("mtg_second")
        assert len(utterances) == 1
        assert utterances[0].speaker_id == persistent.id
        assert utterances[0].speaker_name == "产品-周云"

    asyncio.run(_run())


def test_disabled_diarization_falls_back_to_single_other_role(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        settings = service._settings_repo.get_settings()
        settings["audio"]["remote_diarization_enabled"] = False
        service._settings_repo.save_settings(settings)
        service._apply_diarization_settings(settings)
        assert service.status_payload()["diarization_backend"] == "disabled"
        await _append_voice(service, sections=[(1520, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="关闭声纹后仍然要正常转写。",
                start_ms=0,
                end_ms=1500,
                is_mock=False,
            )
        )
        utterances = repo.list_utterances("mtg_test")
        assert len(utterances) == 1
        assert utterances[0].speaker_id == "spk_other"
        assert utterances[0].speaker_confidence == 1.0

    asyncio.run(_run())


def test_rebind_voiceprint_merges_buffered_audio_into_target_speaker(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        target = repo.create_speaker(
            speaker_id="spk_target",
            name="产品-周云",
            role="other",
            color="#E5484D",
            meeting_id="mtg_test",
            embedding_blob=VEC_B.astype("<f4").tobytes(),
            sample_duration_ms=2000,
        )
        await _append_voice(service, sections=[(1520, 0.2)])
        before = repo.get_speaker_embedding(target.id)
        rebound = await service._diarizer.rebind_voiceprint(
            speaker_id=target.id,
            start_ms=0,
            end_ms=1520,
        )
        after = repo.get_speaker_embedding(target.id)
        assert rebound is True
        assert before is not None and after is not None and before != after
        refreshed = repo.get_speaker(target.id)
        assert refreshed is not None
        assert refreshed.sample_duration_ms == 3520

    asyncio.run(_run())


def test_speaker_update_emits_ws_contract_payloads(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo)
        speaker = repo.create_speaker(
            speaker_id="spk_old",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_test",
        )
        target = repo.create_speaker(
            speaker_id="spk_new",
            name="他人 2",
            role="other",
            color="#8E4EC6",
            meeting_id="mtg_test",
        )
        utterance = repo.create_utterance(
            utterance_id="utt_ws",
            meeting_id="mtg_test",
            speaker_id=speaker.id,
            channel="loopback",
            text="这句需要改归属。",
            start_ms=0,
            end_ms=1500,
            speaker_confidence=0.6,
        )
        events: list[tuple[str, dict[str, Any]]] = []

        async def sink(event_type: str, payload: dict[str, Any]) -> None:
            events.append((event_type, payload))

        service.set_event_sink(sink)
        updated = await service.update_utterance_speaker(
            meeting_id="mtg_test",
            utterance_id=utterance.utterance_id,
            target_speaker_id=target.id,
        )
        assert updated.speaker_id == target.id
        assert updated.speaker_confidence == 1.0
        event_types = [t for t, _ in events]
        assert "utterance.speaker_updated" in event_types
        payload = next(p for t, p in events if t == "utterance.speaker_updated")
        assert payload["speaker_name"] == "他人 2"
        assert payload["speaker_confidence"] == 1.0

        await service.rename_speaker(target.id, "产品-周云")
        speaker_event = next(p for t, p in events if t == "speaker.updated")
        assert speaker_event["name"] == "产品-周云"
        assert speaker_event["speaker_name"] == "产品-周云"

    asyncio.run(_run())


def test_speaker_api_reassign_list_and_voiceprint_clear(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    provider = FakeDiarizationProvider()
    app = app_factory(diarization_provider=provider)
    with TestClient(app) as client:
        repo: MeetingRepository = app.state.meeting_repo
        repo.create_meeting(
            meeting_id="mtg_api",
            title="API 测试",
            source_mode="live",
            status="active",
        )
        speaker_a = repo.create_speaker(
            speaker_id="spk_a",
            name="他人 1",
            role="other",
            color="#E5484D",
            meeting_id="mtg_api",
            embedding_blob=VEC_A.astype("<f4").tobytes(),
            sample_duration_ms=1500,
        )
        speaker_b = repo.create_speaker(
            speaker_id="spk_b",
            name="他人 2",
            role="other",
            color="#8E4EC6",
            meeting_id="mtg_api",
        )
        utterance = repo.create_utterance(
            utterance_id="utt_api",
            meeting_id="mtg_api",
            speaker_id=speaker_a.id,
            channel="loopback",
            text="这句其实是他人在说。",
            start_ms=0,
            end_ms=1800,
            speaker_confidence=0.6,
        )

        resp = client.patch(
            f"/api/v1/meetings/mtg_api/utterances/{utterance.utterance_id}/speaker",
            headers=auth_headers,
            json={"target_speaker_id": speaker_b.id, "rebind_voiceprint": False},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["speaker_id"] == speaker_b.id
        assert body["speaker_confidence"] == 1.0

        new_resp = client.patch(
            f"/api/v1/meetings/mtg_api/utterances/{utterance.utterance_id}/speaker",
            headers=auth_headers,
            json={"new_speaker_name": "产品-周云"},
        )
        assert new_resp.status_code == 200, new_resp.text
        assert new_resp.json()["speaker_name"] == "产品-周云"

        rename = client.patch(
            f"/api/v1/speakers/{speaker_a.id}",
            headers=auth_headers,
            json={"name": "产品-周云"},
        )
        assert rename.status_code == 200, rename.text
        assert rename.json()["is_persistent"] is True
        assert rename.json()["has_voiceprint"] is True

        listed = client.get(
            "/api/v1/speakers",
            headers=auth_headers,
            params={"scope": "persistent"},
        )
        assert listed.status_code == 200
        items = listed.json()["items"]
        assert any(item["name"] == "产品-周云" and item["has_voiceprint"] for item in items)

        cleared = client.delete(
            f"/api/v1/speakers/{speaker_a.id}/voiceprint",
            headers=auth_headers,
        )
        assert cleared.status_code == 200
        assert cleared.json()["cleared"] is True
        assert repo.get_speaker_embedding(speaker_a.id) is None

        repo.create_speaker(
            speaker_id="spk_c",
            name="他人 3",
            role="other",
            color="#0EA5E9",
            meeting_id="mtg_api",
            embedding_blob=VEC_B.astype("<f4").tobytes(),
            sample_duration_ms=1200,
        )
        cleared_all = client.delete("/api/v1/speakers/voiceprints", headers=auth_headers)
        assert cleared_all.status_code == 200
        assert cleared_all.json()["cleared_count"] >= 1
        assert repo.get_speaker_embedding("spk_c") is None


def test_meeting_scope_speakers_retains_promoted_and_new_rebound_speakers(tmp_path: Path) -> None:
    async def _run() -> None:
        provider = FakeDiarizationProvider()
        service, repo, _db = _make_service(tmp_path, provider=provider)
        _prepare_meeting(service, repo, meeting_id="mtg_scope")
        await _append_voice(service, sections=[(1600, 0.2)])
        await service._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="我们先确认一下特殊证券类别的准入条件。",
                start_ms=0,
                end_ms=1600,
                is_mock=False,
            )
        )
        utts = repo.list_utterances("mtg_scope")
        assert len(utts) == 1
        first_spk_id = utts[0].speaker_id

        # Rename promotes speaker to persistent (meeting_id -> NULL), yet meeting scope still lists it
        await service.rename_speaker(first_spk_id, "产品-周云")
        meeting_speakers = service.list_speakers(scope="meeting", meeting_id="mtg_scope")
        assert any(s.id == first_spk_id and s.name == "产品-周云" for s in meeting_speakers)

        # Reassigning to a brand-new named speaker with rebind_voiceprint=True also promotes to persistent
        reassigned = await service.update_utterance_speaker(
            meeting_id="mtg_scope",
            utterance_id=utts[0].utterance_id,
            new_speaker_name="开发-李工",
            rebind_voiceprint=True,
        )
        new_spk = repo.get_speaker(reassigned.speaker_id)
        assert new_spk is not None
        assert new_spk.name == "开发-李工"
        assert new_spk.is_persistent is True
        assert new_spk.has_voiceprint is True

    asyncio.run(_run())
