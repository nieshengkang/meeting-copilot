"""Wave 21-R2 independent counterexample regressions (R1, R4, R5, R6, R8, R9, R10).

Canonical numbering strictly follows Wave21_Independent_Review.md (R1-R10).
All tests run in isolated temp directories using controlled events/stubs.
No real audio device, user database, or cloud API key is touched.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

# Reuse existing synthetic helpers without duplicating fixture boilerplate.
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

import test_wave21_asr_stop_final as asr_helpers
import test_wave21_be007_citation_validity as cite_helpers
import test_wave21_be009_audio_backlog_queue as q_helpers
import test_wave21_int001_stop_summary as int_helpers

from app.core.config import RuntimeConfig
from app.core.errors import AppError, ErrorCode
from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.evidence import (
    CITATION_UNVERIFIED_NOTE,
    validate_citation_references,
)
from app.domain.explain.explainer import ExplainKBSearchResult
from app.domain.kb.service import KBService
from app.domain.realtime.service import RealtimeService
from app.domain.v1enh.summary import SUMMARY_SECTION_HEADINGS, _validate_summary_sections
from app.providers.base import (
    ASRTranscriptEvent,
    ConnectivityResult,
    EmbeddingBatchResult,
    EmbeddingProvider,
    LLMProvider,
)
from app.providers.dashscope_asr import (
    DashScopeQwenRealtimeASRSession,
    DashScopeRealtimeASRSession,
)
from app.providers.mock import MOCK_EMBEDDING_DIM, MockAudioCaptureProvider
from app.providers.registry import ProviderRegistry
from app.providers.tencent_asr import TencentRealtimeASRSession
from app.providers.volcengine_asr import VolcengineRealtimeASRSession
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.vector_store import LanceVectorStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_valid_summary(marker: str = "常规内容") -> str:
    return "\n\n".join(
        f"{heading}\n- {marker}（{idx}）"
        for idx, heading in enumerate(SUMMARY_SECTION_HEADINGS, start=1)
    ) + "\n"


class _ScriptedLLM(LLMProvider):
    def __init__(self, chunks: list[str], *, model: str = "stub-llm") -> None:
        self._chunks = list(chunks)
        self._model = model
        self.calls: list[list[dict[str, str]]] = []

    @property
    def provider_name(self) -> str:
        return "stub-llm"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
            ok=True,
            latency_ms=1,
            message="ok",
            is_mock=False,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 30000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        for chunk in self._chunks:
            yield chunk


class _GatedEmbeddingProvider(EmbeddingProvider):
    """Deterministic embedding provider that can block embed_texts on an event."""

    def __init__(self, dim: int = MOCK_EMBEDDING_DIM) -> None:
        self._dim = dim
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return "mock-embed"

    @property
    def is_mock(self) -> bool:
        return True

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return ConnectivityResult(
            target="embedding",
            provider="mock",
            ok=True,
            latency_ms=1,
            message="ok",
            is_mock=True,
        )

    async def embed_texts(
        self, texts: list[str], *, timeout_ms: int = 10000
    ) -> EmbeddingBatchResult:
        if not self.release.is_set():
            self.entered.set()
            await self.release.wait()
        vectors = []
        for idx, _ in enumerate(texts):
            vec = [0.0] * self._dim
            vec[idx % self._dim] = 1.0
            vectors.append(vec)
        return EmbeddingBatchResult(
            vectors=vectors,
            dim=self._dim,
            provider="mock",
            model="mock-embed",
            is_mock=True,
        )


def _new_kb_service(
    tmp_path: Path,
    embedder: EmbeddingProvider | None = None,
) -> tuple[KBService, KBRepository, LanceVectorStore, Path]:
    db = Database(tmp_path / "r56_kb.db")
    db.initialize()
    kb_repo = KBRepository(db)
    settings_repo = SettingsRepository(db)
    vector_store = LanceVectorStore(tmp_path / "lancedb")
    kb_files_dir = tmp_path / "kb_files"
    kb_files_dir.mkdir(parents=True, exist_ok=True)
    registry = ProviderRegistry()
    if embedder is not None:
        registry.resolve_embedding = lambda *args, **kwargs: embedder  # type: ignore[method-assign]
    svc = KBService(
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=InMemorySecretStore(),
        provider_registry=registry,
        vector_store=vector_store,
        kb_files_dir=kb_files_dir,
    )
    return svc, kb_repo, vector_store, kb_files_dir


class _SendBlockedWS(asr_helpers._QueueWS):
    """WS stub whose send() blocks for `block_s` (ignores fast completion)."""

    def __init__(self, *, block_s: float = 1.0, ready_msg: str | None = None) -> None:
        super().__init__()
        self.block_s = block_s
        if ready_msg is not None:
            self.push(ready_msg)

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        await asyncio.sleep(self.block_s)


class _EarlyDisconnectWS(asr_helpers._QueueWS):
    """WS stub that closes recv immediately without sending any terminal event."""

    def __init__(self, *, ready_msg: str | None = None) -> None:
        super().__init__()
        if ready_msg is not None:
            self.push(ready_msg)

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        # Close incoming stream immediately (EOF) without terminal frame.
        self._incoming.put_nowait(None)


# ---------------------------------------------------------------------------
# R1 [P0]: Stop drains already-accepted audio frames in FIFO order
# ---------------------------------------------------------------------------


def test_r1_recheck_stop_drains_all_10_accepted_frames_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recheck R1 counterexample: 50ms/frame x 10 frames, stop right after frame 0 starts."""
    q_helpers._patch_clock(monkeypatch)

    async def _run() -> None:
        provider = q_helpers._BlockingProvider()
        svc = q_helpers._new_service(tmp_path, provider)
        await svc.handle_control(
            action="start", meeting_title="review-r1", source_mode="mock", mic_enabled=True
        )
        session = provider.sessions["loopback"]
        orig_send = session.send_frame

        async def _slow_send(*args: Any, **kwargs: Any) -> None:
            session.blocked.set()
            await asyncio.sleep(0.05)
            await orig_send(*args, **kwargs)

        session.send_frame = _slow_send  # type: ignore[method-assign]
        expected_frames = [q_helpers._frame(i) for i in range(10)]
        for i, frm in enumerate(expected_frames):
            svc._on_worker_frame_threadsafe("loopback", frm, 0.0)

        await asyncio.wait_for(session.blocked.wait(), timeout=2.0)
        await svc.handle_control(action="stop")

        stats = q_helpers._stats(svc, "loopback")
        assert stats["collected"] == 10
        assert stats["sent"] == 10
        assert stats["dropped"] == 0
        assert stats["queued"] == 0
        assert stats["in_flight"] == 0
        assert [f for f, _ in session.received] == expected_frames

    asyncio.run(_run())


def test_r1_pause_and_mic_off_drain_accepted_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pause and mic-off use the same cleanup path and must drain accepted frames."""
    q_helpers._patch_clock(monkeypatch)

    async def _run() -> None:
        provider = q_helpers._BlockingProvider()
        svc = q_helpers._new_service(tmp_path, provider)
        await svc.handle_control(
            action="start", meeting_title="r1-pause-mic", source_mode="mock", mic_enabled=True
        )
        for ch in ("loopback", "mic"):
            session = provider.sessions[ch]
            orig = session.send_frame

            async def _slow(
                *args: Any, _s: Any = session, _o: Any = orig, **kwargs: Any
            ) -> None:
                _s.blocked.set()
                await asyncio.sleep(0.02)
                await _o(*args, **kwargs)

            session.send_frame = _slow  # type: ignore[method-assign]

        mic_frames = [q_helpers._frame(100 + i) for i in range(4)]
        for frm in mic_frames:
            svc._on_worker_frame_threadsafe("mic", frm, 0.0)
        await asyncio.wait_for(provider.sessions["mic"].blocked.wait(), timeout=2.0)
        await svc.handle_control(action="toggle_mic", mic_enabled=False)
        assert q_helpers._stats(svc, "mic")["sent"] == 4
        assert q_helpers._stats(svc, "mic")["dropped"] == 0
        assert [f for f, _ in provider.sessions["mic"].received] == mic_frames

        lb_frames = [q_helpers._frame(200 + i) for i in range(4)]
        for frm in lb_frames:
            svc._on_worker_frame_threadsafe("loopback", frm, 0.0)
        await asyncio.wait_for(provider.sessions["loopback"].blocked.wait(), timeout=2.0)
        await svc.handle_control(action="pause")
        assert q_helpers._stats(svc, "loopback")["sent"] == 4
        assert q_helpers._stats(svc, "loopback")["dropped"] == 0
        assert [f for f, _ in provider.sessions["loopback"].received] == lb_frames
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_r1_stop_drain_timeout_records_drops_and_marks_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When drain exceeds safety ceiling, dropped count & billing & error signal are accurate."""
    q_helpers._patch_clock(monkeypatch)
    events: list[tuple[str, dict[str, Any]]] = []
    usage_entries: list[dict[str, Any]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        events.append((event_type, payload))

    async def _run() -> None:
        db = Database(tmp_path / "r1_timeout.db")
        db.initialize()
        provider = q_helpers._BlockingProvider()
        svc = RealtimeService(
            meeting_repo=MeetingRepository(db),
            settings_repo=SettingsRepository(db),
            secret_store=InMemorySecretStore(),
            provider_registry=q_helpers._StubRegistry(provider),
            audio_provider=MockAudioCaptureProvider(),
            feature_flags=FeatureFlags(),
            runtime_profile="development",
            event_sink=_sink,
            usage_recorder=lambda **kw: usage_entries.append(kw),
        )
        svc._audio_ingress_drain_timeout_s = 0.07  # type: ignore[attr-defined]
        await svc.handle_control(
            action="start", meeting_title="r1-timeout", source_mode="mock", mic_enabled=False
        )
        session = provider.sessions["loopback"]
        orig_send = session.send_frame

        async def _slow_send(*args: Any, **kwargs: Any) -> None:
            session.blocked.set()
            await asyncio.sleep(0.05)
            await orig_send(*args, **kwargs)

        session.send_frame = _slow_send  # type: ignore[method-assign]
        for i in range(10):
            svc._on_worker_frame_threadsafe("loopback", q_helpers._frame(i), 0.0)
        await asyncio.wait_for(session.blocked.wait(), timeout=2.0)
        await svc.handle_control(action="stop")

        stats = q_helpers._stats(svc, "loopback")
        assert stats["collected"] == 10
        assert stats["dropped"] > 0
        assert stats["sent"] + stats["dropped"] == 10
        assert stats["queued"] == 0
        assert stats["in_flight"] == 0
        assert len(session.received) == stats["sent"]
        assert any(kind == "error" for kind, _ in events)
        assert svc._last_stop_report["complete"] is False  # type: ignore[attr-defined]
        # Billing reflects frames actually sent (or 0 if none completed)
        lb_usage = [u for u in usage_entries if u.get("kind") == "asr"]
        if lb_usage:
            assert lb_usage[0]["audio_ms"] == stats["sent"] * 40

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R4 [P0]: Incomplete summary must NOT be generated or cached while active
# ---------------------------------------------------------------------------


def test_r4_generate_summary_rejected_while_meeting_active_during_stop(tmp_path: Path) -> None:
    """Block FINAL_DECISION during stop: in-meeting generate_summary fails and caches nothing."""
    gate = asyncio.Event()
    llm = int_helpers._RecordingLLM()
    service, ctx = int_helpers._make_v1enh(tmp_path, llm)
    provider = int_helpers._GatedFinalProvider(gate)
    realtime = RealtimeService(
        meeting_repo=ctx["meeting_repo"],
        settings_repo=ctx["settings_repo"],
        secret_store=InMemorySecretStore(),
        provider_registry=int_helpers._StubAsrRegistry(provider),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
    )

    async def _run() -> None:
        await realtime.handle_control(
            action="start", meeting_title="R4 会中禁缓存", source_mode="mock", mic_enabled=False
        )
        meeting_id = realtime._meeting_id
        assert meeting_id is not None
        await realtime._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="周三交付",
                start_ms=0,
                end_ms=500,
                is_mock=True,
            )
        )

        stop_task = asyncio.create_task(realtime.handle_control(action="stop"))
        await asyncio.sleep(0.02)
        assert not stop_task.done()
        assert ctx["meeting_repo"].get_meeting(meeting_id).status == "active"

        # Independent call while meeting is still active MUST fail and NOT cache.
        with pytest.raises(AppError) as exc_info:
            await service.generate_summary(meeting_id)
        assert exc_info.value.code == ErrorCode.MEETING_ALREADY_ACTIVE
        assert exc_info.value.status_code == 409
        assert ctx["v1enh_repo"].get_summary(meeting_id) is None
        assert len(llm.calls) == 0

        # Release final decision and complete stop.
        gate.set()
        await asyncio.wait_for(stop_task, timeout=2.0)
        assert ctx["meeting_repo"].get_meeting(meeting_id).status == "ended"

        first = await service.generate_summary(meeting_id)
        refetch = await service.generate_summary(meeting_id)
        forced = await service.generate_summary(
            meeting_id,
            force_regenerate=True,
            expected_revision=first.revision,
            confirm_overwrite=True,
        )
        assert "FINAL_DECISION" in first.content_md
        assert "FINAL_DECISION" in refetch.content_md
        assert "FINAL_DECISION" in forced.content_md

    asyncio.run(_run())


def test_r4_is_meeting_active_fn_blocks_even_if_db_already_ended(tmp_path: Path) -> None:
    """Brief race where DB says ended while realtime still active must reject summary."""
    db = Database(tmp_path / "r4_race.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    meeting_repo.create_meeting(
        meeting_id="mtg_r4_race", title="竞态会议", kb_ids=[], source_mode="mock", status="ended"
    )
    registry = ProviderRegistry()
    llm = _ScriptedLLM([_build_valid_summary("终稿")])
    registry.resolve_llm = lambda *args, **kwargs: llm  # type: ignore[method-assign]
    v1enh_repo = int_helpers.V1EnhRepository(db)
    svc = int_helpers.V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=ExplainRepository(db),
        kb_repo=KBRepository(db),
        settings_repo=SettingsRepository(db),
        secret_store=InMemorySecretStore(),
        provider_registry=registry,
        is_meeting_active_fn=lambda mid: mid == "mtg_r4_race",
    )

    async def _run() -> None:
        with pytest.raises(AppError) as exc_info:
            await svc.generate_summary("mtg_r4_race")
        assert exc_info.value.code == ErrorCode.MEETING_ALREADY_ACTIVE
        assert v1enh_repo.get_summary("mtg_r4_race") is None
        assert len(llm.calls) == 0

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R5 [P0]: Equal-length overwrite interruption keeps staging & reports error
# ---------------------------------------------------------------------------


def test_r5_equal_length_overwrite_base_exception_keeps_staging_and_fails_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AAAA overwritten by CCCC with BaseException before os.replace must NOT return ok=True."""
    svc, kb_repo, _, kb_files_dir = _new_kb_service(tmp_path)

    async def _run() -> None:
        uploaded = await svc.upload_document(
            kb_id="default",
            raw_filename="same_len.md",
            file_bytes=b"AAAA",
            conflict_policy="overwrite",
        )
        doc_id = uploaded.document.id
        disk_path = Path(uploaded.document.file_path)

        orig_replace = os.replace

        def _crash_replace(src: Any, dst: Any) -> None:
            if Path(dst) == disk_path:
                raise BaseException("simulated hard kill before os.replace")
            orig_replace(src, dst)

        monkeypatch.setattr(os, "replace", _crash_replace)
        with pytest.raises(BaseException, match="simulated hard kill"):
            await svc.upload_document(
                kb_id="default",
                raw_filename="same_len.md",
                file_bytes=b"CCCC",
                conflict_policy="overwrite",
            )
        monkeypatch.setattr(os, "replace", orig_replace)

        # At crash time: SQLite has CCCC, disk still has AAAA, 1 staging file exists.
        staging_before = list(kb_files_dir.rglob("*.tmp"))
        assert len(staging_before) == 1
        assert disk_path.read_bytes() == b"AAAA"
        assert "CCCC" in kb_repo.get_document(doc_id).content_md

        # Restart hook must preserve candidate staging file and report inconsistency!
        report1 = svc.recover_after_restart()
        staging_after_1 = list(kb_files_dir.rglob("*.tmp"))
        assert len(staging_after_1) == 1
        assert report1.ok is False
        kinds = {issue.kind for issue in report1.issues}
        assert "staging_file_present" in kinds
        assert "file_content_mismatch" in kinds

        # Idempotent second restart hook keeps staging & error state.
        report2 = svc.recover_after_restart()
        assert len(list(kb_files_dir.rglob("*.tmp"))) == 1
        assert report2.ok is False

    asyncio.run(_run())


def test_r5_matching_staging_file_is_cleaned_safely(tmp_path: Path) -> None:
    """When staging file bytes already match the disk file, cleanup removes it safely."""
    svc, _, _, kb_files_dir = _new_kb_service(tmp_path)

    async def _run() -> None:
        uploaded = await svc.upload_document(
            kb_id="default",
            raw_filename="clean.md",
            file_bytes=b"SAME",
            conflict_policy="overwrite",
        )
        disk_path = Path(uploaded.document.file_path)
        dup_tmp = disk_path.with_name(f".{disk_path.name}.deadbeef.tmp")
        dup_tmp.write_bytes(b"SAME")

        report = svc.recover_after_restart()
        assert not dup_tmp.exists()
        assert report.ok is True

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R6 [P0]: delete_document interleaved with reindex/reparse/overwrite
# ---------------------------------------------------------------------------


def test_r6_reindex_blocked_then_delete_document_leaves_zero_orphans(tmp_path: Path) -> None:
    """Exact R6 counterexample: reindex reads doc A, blocks in embed_texts, delete A, release."""
    embedder = _GatedEmbeddingProvider()
    svc, kb_repo, vector_store, _ = _new_kb_service(tmp_path, embedder)

    async def _run() -> None:
        doc_a = (
            await svc.upload_document(
                kb_id="default",
                raw_filename="a.md",
                file_bytes="文档A 内容用于验证删除重建交错。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        ).document

        embedder.release.clear()
        embedder.entered.clear()
        reindex_task = asyncio.create_task(svc.reindex_kb("default"))
        await asyncio.wait_for(embedder.entered.wait(), timeout=2.0)

        # Delete doc A while reindex is blocked awaiting embed_texts.
        svc.delete_document(doc_a.id)
        embedder.release.set()
        await asyncio.wait_for(reindex_task, timeout=2.0)

        assert len(kb_repo.list_documents("default")) == 0
        assert len(vector_store.list_all_vectors("default")) == 0
        report = svc.audit_consistency()
        assert report.ok is True, report.issues

    asyncio.run(_run())


def test_r6_delete_interleaved_with_reindex_preserves_adjacent_doc(tmp_path: Path) -> None:
    """Adjacent doc B must stay intact and searchable when A is deleted mid-reindex."""
    embedder = _GatedEmbeddingProvider()
    svc, kb_repo, vector_store, _ = _new_kb_service(tmp_path, embedder)

    async def _run() -> None:
        doc_a = (
            await svc.upload_document(
                kb_id="default",
                raw_filename="a.md",
                file_bytes="文档甲：将被删除。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        ).document
        doc_b = (
            await svc.upload_document(
                kb_id="default",
                raw_filename="b.md",
                file_bytes="文档乙：必须保留可检索。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        ).document

        embedder.release.clear()
        embedder.entered.clear()
        reindex_task = asyncio.create_task(svc.reindex_kb("default"))
        await asyncio.wait_for(embedder.entered.wait(), timeout=2.0)

        svc.delete_document(doc_a.id)
        embedder.release.set()
        await asyncio.wait_for(reindex_task, timeout=2.0)

        remaining_ids = {d.id for d in kb_repo.list_documents("default")}
        assert remaining_ids == {doc_b.id}
        vector_doc_ids = {v.doc_id for v in vector_store.list_all_vectors("default")}
        assert vector_doc_ids == {doc_b.id}
        assert svc.audit_consistency().ok is True

    asyncio.run(_run())


def test_r6_reparse_and_overwrite_cannot_resurrect_deleted_doc(tmp_path: Path) -> None:
    """Deleting a doc while reparse/overwrite awaits embed_texts must not resurrect it."""
    embedder = _GatedEmbeddingProvider()
    svc, kb_repo, vector_store, _ = _new_kb_service(tmp_path, embedder)

    async def _run() -> None:
        # 1. reparse race
        doc_r = (
            await svc.upload_document(
                kb_id="default",
                raw_filename="r.md",
                file_bytes="重解析竞争文档内容。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        ).document
        embedder.release.clear()
        embedder.entered.clear()
        reparse_task = asyncio.create_task(svc.reparse_document(doc_r.id))
        await asyncio.wait_for(embedder.entered.wait(), timeout=2.0)
        svc.delete_document(doc_r.id)
        embedder.release.set()
        with pytest.raises(AppError) as exc_info:
            await asyncio.wait_for(reparse_task, timeout=2.0)
        assert exc_info.value.code == ErrorCode.DOC_NOT_FOUND
        assert kb_repo.list_documents("default") == []
        assert vector_store.list_all_vectors("default") == []

        # 2. overwrite race
        doc_o = (
            await svc.upload_document(
                kb_id="default",
                raw_filename="o.md",
                file_bytes="覆盖竞争文档第一版。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        ).document
        embedder.release.clear()
        embedder.entered.clear()
        overwrite_task = asyncio.create_task(
            svc.upload_document(
                kb_id="default",
                raw_filename="o.md",
                file_bytes="覆盖竞争文档第二版。".encode("utf-8"),
                conflict_policy="overwrite",
            )
        )
        await asyncio.wait_for(embedder.entered.wait(), timeout=2.0)
        svc.delete_document(doc_o.id)
        embedder.release.set()
        with pytest.raises(AppError) as exc_info2:
            await asyncio.wait_for(overwrite_task, timeout=2.0)
        assert exc_info2.value.code == ErrorCode.DOC_NOT_FOUND
        assert kb_repo.list_documents("default") == []
        assert vector_store.list_all_vectors("default") == []
        assert svc.audit_consistency().ok is True

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R8 [P1]: ASR stop deadline covers send lock, send, terminal, and disconnect
# ---------------------------------------------------------------------------


async def _noop_transcript(event: Any) -> None:
    return None


@pytest.mark.parametrize("protocol", asr_helpers.PROTOCOLS)
def test_r8_asr_stop_timeout_covers_blocked_send(protocol: str) -> None:
    """When ws.send blocks 1s with 20ms stop budget, stop() exits well under 250ms."""
    async def _run() -> None:
        session: Any
        if protocol == "volcengine":
            ws = _SendBlockedWS(block_s=1.0)
            session = VolcengineRealtimeASRSession(
                channel="loopback",
                app_id="app",
                access_key="key",
                on_transcript=_noop_transcript,
                stop_drain_timeout_s=0.02,
            )
        elif protocol == "dashscope_paraformer":
            ws = _SendBlockedWS(block_s=1.0)
            session = DashScopeRealtimeASRSession(
                channel="loopback",
                api_key="sk-test",
                on_transcript=_noop_transcript,
                stop_drain_timeout_s=0.02,
            )
            session._task_id = "task-1"
        elif protocol == "dashscope_qwen":
            ws = _SendBlockedWS(block_s=1.0)
            session = DashScopeQwenRealtimeASRSession(
                channel="loopback",
                api_key="sk-test",
                on_transcript=_noop_transcript,
                stop_drain_timeout_s=0.02,
            )
        else:
            ws = _SendBlockedWS(block_s=1.0)
            session = TencentRealtimeASRSession(
                channel="loopback",
                app_id="app",
                secret_id="sid",
                secret_key="skey",
                on_transcript=_noop_transcript,
                stop_drain_timeout_s=0.02,
            )
        session._ws = ws
        session._status = "connected"

        await asyncio.wait_for(session.stop(), timeout=0.25)
        assert session.last_stop_complete is False
        assert session.last_stop_reason == "send_timeout"
        assert ws.closed is True

    asyncio.run(_run())


def test_r8_asr_stop_detects_early_disconnect_as_incomplete() -> None:
    """EOF before terminal event must NOT be reported as stop_complete=True."""
    async def _run() -> None:
        ws = _EarlyDisconnectWS()

        async def _connector(url: str, *args: Any, **kwargs: Any) -> Any:
            return ws

        session = VolcengineRealtimeASRSession(
            channel="loopback",
            app_id="app",
            access_key="key",
            on_transcript=_noop_transcript,
            ws_connector=_connector,
            stop_drain_timeout_s=0.2,
        )
        await session.start()
        await asyncio.wait_for(session.stop(), timeout=0.25)
        assert session.last_stop_complete is False
        assert session.last_stop_reason == "disconnected"

    asyncio.run(_run())


def test_r8_realtime_stop_reports_one_sided_asr_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If mic ASR stop times out while loopback succeeds, RealtimeService marks stop incomplete."""
    q_helpers._patch_clock(monkeypatch)
    events: list[tuple[str, dict[str, Any]]] = []

    async def _sink(event_type: str, payload: dict[str, Any]) -> None:
        events.append((event_type, payload))

    async def _run() -> None:
        db = Database(tmp_path / "r8_one_side.db")
        db.initialize()
        provider = q_helpers._BlockingProvider()
        svc = RealtimeService(
            meeting_repo=MeetingRepository(db),
            settings_repo=SettingsRepository(db),
            secret_store=InMemorySecretStore(),
            provider_registry=q_helpers._StubRegistry(provider),
            audio_provider=MockAudioCaptureProvider(),
            feature_flags=FeatureFlags(),
            runtime_profile="development",
            event_sink=_sink,
        )
        await svc.handle_control(
            action="start", meeting_title="r8-one-side", source_mode="mock", mic_enabled=True
        )
        mic = provider.sessions["mic"]
        mic.last_stop_complete = False  # type: ignore[attr-defined]
        mic.last_stop_reason = "send_timeout"  # type: ignore[attr-defined]
        await svc.handle_control(action="stop")
        assert svc._last_stop_report["complete"] is False  # type: ignore[attr-defined]
        assert any(kind == "error" for kind, _ in events)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R9 [P1]: Punctuation / newline cannot bypass citation validation; 0-hit ask
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sample",
    [
        "退款期限为30天[#1]。",
        "退款期限为30天。[#1]",
        "退款期限为30天。\n[#1]",
        "退款期限为30天。\n\n[#1]",
    ],
)
def test_r9_recheck_conflicting_citation_caught_after_punctuation_or_newline(
    sample: str,
) -> None:
    """Recheck R9 counterexamples: period or newline before [#1] must still check prior claim."""
    res = validate_citation_references(
        sample, [cite_helpers._cite(index=1, snippet="退款期限为7天")], source_texts=["退款期限为7天"]
    )
    assert res.flagged is True
    assert res.unsupported_indices == (1,)
    assert "[#1]" not in res.text
    assert CITATION_UNVERIFIED_NOTE in res.text
    if "\n\n" in sample:
        assert "\n\n" in res.text
    elif "\n" in sample:
        assert "\n" in res.text


def test_r9_valid_standalone_citation_and_mixed_refs_and_multiline() -> None:
    """Wave 23 keeps standalone [#1] but rejects an entire contradictory mixed unit."""
    c1 = cite_helpers._cite(index=1, snippet="退款期限为7天")
    c2 = cite_helpers._cite(index=2, snippet="退款期限为30天")

    ok = validate_citation_references("退款期限为7天。\n[#1]", [c1], source_texts=[c1.snippet])
    assert ok.flagged is False
    assert ok.text == "退款期限为7天。\n[#1]"

    mixed = validate_citation_references(
        "退款期限为30天。\n[#1][#2]", [c1, c2], source_texts=[c1.snippet, c2.snippet],
    )
    assert mixed.unsupported_indices == (1,)
    assert "[#1]" not in mixed.text
    assert "[#2]" not in mixed.text and "30天" not in mixed.text
    assert "\n" in mixed.text
    assert CITATION_UNVERIFIED_NOTE in mixed.text


def test_r9_zero_evidence_ask_strips_fabricated_citation_ref() -> None:
    """With zero evidence the fabricated reply must never be requested or displayed."""
    async def _run() -> None:
        llm = _ScriptedLLM(["建议30天内退款。", " [#9", "9]"])
        result = await stream_generate_ask_answer(
            question="退款几天？",
            selected_text=None,
            segment_text="讨论退款期限",
            meeting_title="退款评审",
            prior_segments=[],
            kb_result=ExplainKBSearchResult(hits=[], kb_empty=False),
            llm_provider=llm,
        )
        assert "[#99]" not in result.answer_md
        assert result.answer_md == "知识库中未找到相关内容"
        assert llm.calls == []

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# R10 [P1]: Empty-shell summaries rejected; existing summary preserved
# ---------------------------------------------------------------------------


def test_r10_recheck_bare_seven_headings_rejected() -> None:
    """Recheck R10 counterexample: only 7 headings with no bodies must fail."""
    with pytest.raises(AppError) as exc_info:
        _validate_summary_sections("\n".join(SUMMARY_SECTION_HEADINGS), stage="final")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert exc_info.value.status_code == 502


@pytest.mark.parametrize(
    "case_name,bad_md",
    [
        (
            "one_section_empty",
            "\n\n".join(
                f"{h}\n" if i == 3 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
        (
            "punctuation_only_section",
            "\n\n".join(
                f"{h}\n- \n- [ ] \n..." if i == 5 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
        (
            "duplicate_heading",
            _build_valid_summary("正常") + f"\n\n{SUMMARY_SECTION_HEADINGS[1]}\n- 重复章节\n",
        ),
        (
            "heading_mentioned_in_prose_only",
            "\n\n".join(
                f"正文提到 {h} 但不是独立章节。" if i == 2 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
        (
            "heading_inside_code_fence_only",
            "\n\n".join(
                f"```\n{h}\n- 代码块里的假章节\n```" if i == 4 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
    ],
)
def test_r10_invalid_section_shapes_rejected(case_name: str, bad_md: str) -> None:
    with pytest.raises(AppError, match="summary") as exc_info:
        _validate_summary_sections(bad_md, stage="reduce")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE, case_name


def test_r10_explicit_no_item_text_accepted() -> None:
    """Explicit '无此事项' phrasing is valid content and must not be rejected."""
    md = "\n\n".join(
        [
            f"{SUMMARY_SECTION_HEADINGS[0]}\n- 会议：需求评审",
            f"{SUMMARY_SECTION_HEADINGS[1]}\n- 退款规则确认",
            f"{SUMMARY_SECTION_HEADINGS[2]}\n- 维持 7 天退款",
            f"{SUMMARY_SECTION_HEADINGS[3]}\n- 本次会议无新增需求变更点。",
            f"{SUMMARY_SECTION_HEADINGS[4]}\n- 暂无",
            f"{SUMMARY_SECTION_HEADINGS[5]}\n- 无",
            f"{SUMMARY_SECTION_HEADINGS[6]}\n- 无明显风险与依赖。",
        ]
    )
    out = _validate_summary_sections(md, stage="reduce")
    assert SUMMARY_SECTION_HEADINGS[3] in out


def test_r10_empty_shell_regenerate_preserves_saved_summary(tmp_path: Path) -> None:
    """force_regenerate returning bare headings must NOT overwrite an existing valid summary."""
    good_md = _build_valid_summary("已保存终稿")
    llm = _ScriptedLLM([good_md])
    service, ctx = int_helpers._make_v1enh(tmp_path, llm)
    int_helpers._add_meeting(ctx["meeting_repo"], "mtg_r10")

    async def _run() -> None:
        saved = await service.generate_summary("mtg_r10")
        assert "已保存终稿" in saved.content_md

        # Swap LLM to bare-headings shell output.
        bad_llm = _ScriptedLLM(["\n".join(SUMMARY_SECTION_HEADINGS)])
        service._provider_registry.resolve_llm = lambda *args, **kwargs: bad_llm  # type: ignore[method-assign]
        with pytest.raises(AppError):
            await service.generate_summary(
                "mtg_r10",
                force_regenerate=True,
                expected_revision=saved.revision,
                confirm_overwrite=True,
            )
        assert service.get_summary("mtg_r10").content_md == saved.content_md

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Independent review round 2 additions (F2, F3, F4, F7)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sample",
    [
        "退款期限为30天。见[#1]",
        "退款期限为30天。详见[#1]",
        "退款期限为30天。来源：[#1]",
        "退款期限为30天。依据：[#1]",
        "退款期限为30天。参考：[#1]",
        "退款期限为30天。出自：[#1]",
        "退款期限为30天。来源：见[#1]",
        "退款期限为30天。\n详见：参见：[#1]",
        "退款期限为30天。参考来源：[#1]",
    ],
)
def test_r9_f2_lead_in_standalone_citations_checked_against_prior_claim(
    sample: str,
) -> None:
    """F2: lead-in words ('见/详见/来源：') before [#1] must still check prior claim."""
    res = validate_citation_references(
        sample, [cite_helpers._cite(index=1, snippet="退款期限为7天")], source_texts=["退款期限为7天"]
    )
    assert res.flagged is True
    assert res.unsupported_indices == (1,)
    assert "[#1]" not in res.text
    assert CITATION_UNVERIFIED_NOTE in res.text


def test_r9_f2c_lead_in_regex_stays_linear_time() -> None:
    """F2-c: repeated lead-in tokens ending with non-matching char must not catastrophically backtrack."""
    import time

    sample = "退款期限为30天。" + ("见 " * 60) + "X[#1]"
    t0 = time.perf_counter()
    res = validate_citation_references(
        sample, [cite_helpers._cite(index=1, snippet="退款期限为7天")], source_texts=["退款期限为7天"]
    )
    elapsed_s = time.perf_counter() - t0
    assert elapsed_s < 0.1, f"ReDoS regression: {elapsed_s:.3f}s"
    assert res.had_reference is True


@pytest.mark.parametrize(
    "case_name,bad_md",
    [
        (
            "tilde_fence_heading",
            "\n\n".join(
                f"~~~\n{h}\n- 波浪号围栏假章节\n~~~" if i == 2 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
        (
            "multiline_comment_heading",
            "\n\n".join(
                f"<!--\n{h}\n- 注释里的假章节\n-->" if i == 2 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
        (
            "unclosed_comment_body",
            "\n\n".join(
                f"{h}\n<!-- todo" if i == 5 else f"{h}\n- 内容 {i}"
                for i, h in enumerate(SUMMARY_SECTION_HEADINGS)
            ),
        ),
    ],
)
def test_r10_f3_tilde_fence_and_html_comment_bypasses_rejected(
    case_name: str, bad_md: str
) -> None:
    """F3: ~~~ fences, multiline HTML comments, and unclosed <!-- comments cannot bypass validation."""
    with pytest.raises(AppError) as exc_info:
        _validate_summary_sections(bad_md, stage="reduce")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE, case_name


def test_r1_f4_pause_and_mic_off_timeout_emit_incomplete_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F4: pause and toggle_mic(False) drain timeouts must warn and emit WS error event."""
    q_helpers._patch_clock(monkeypatch)

    async def _run() -> None:
        for action_kind in ("mic_off", "pause"):
            events: list[tuple[str, dict[str, Any]]] = []

            async def _sink(et: str, payload: dict[str, Any], _ev: Any = events) -> None:
                _ev.append((et, payload))

            db = Database(tmp_path / f"r1_f4_{action_kind}.db")
            db.initialize()
            provider = q_helpers._BlockingProvider()
            svc = RealtimeService(
                meeting_repo=MeetingRepository(db),
                settings_repo=SettingsRepository(db),
                secret_store=InMemorySecretStore(),
                provider_registry=q_helpers._StubRegistry(provider),
                audio_provider=MockAudioCaptureProvider(),
                feature_flags=FeatureFlags(),
                runtime_profile="development",
                event_sink=_sink,
            )
            svc._audio_ingress_drain_timeout_s = 0.05  # type: ignore[attr-defined]
            await svc.handle_control(
                action="start",
                meeting_title=f"f4-{action_kind}",
                source_mode="mock",
                mic_enabled=True,
            )
            target_ch = "mic" if action_kind == "mic_off" else "loopback"
            session = provider.sessions[target_ch]
            orig = session.send_frame

            async def _slow(*args: Any, _s: Any = session, _o: Any = orig, **kwargs: Any) -> None:
                _s.blocked.set()
                await asyncio.sleep(0.5)
                await _o(*args, **kwargs)

            session.send_frame = _slow  # type: ignore[method-assign]
            for i in range(4):
                svc._on_worker_frame_threadsafe(target_ch, q_helpers._frame(i), 0.0)
            await asyncio.wait_for(session.blocked.wait(), timeout=2.0)

            if action_kind == "mic_off":
                await svc.handle_control(action="toggle_mic", mic_enabled=False)
            else:
                await svc.handle_control(action="pause")

            stats = q_helpers._stats(svc, target_ch)
            assert stats["dropped_on_close"] > 0
            assert any(kind == "error" for kind, _ in events), action_kind

    asyncio.run(_run())


def test_r8_f7_qwen3_empty_completed_marks_terminal_during_stop() -> None:
    """F7: Qwen3 silent commit returning empty transcript must complete cleanly, not timeout."""
    async def _run() -> None:
        class _SilentQwenWS(asr_helpers._QueueWS):
            def __init__(self) -> None:
                super().__init__()
                self.push(json.dumps({"type": "session.created"}))

            async def send(self, data: Any) -> None:
                self.sent.append(data)
                msg = json.loads(data) if isinstance(data, str) else {}
                if msg.get("type") == "input_audio_buffer.commit":
                    self.push(
                        json.dumps(
                            {
                                "type": "conversation.item.input_audio_transcription.completed",
                                "transcript": "",
                            }
                        )
                    )

        ws = _SilentQwenWS()

        async def _connector(url: str, *args: Any, **kwargs: Any) -> Any:
            return ws

        session = DashScopeQwenRealtimeASRSession(
            channel="loopback",
            api_key="sk-test",
            on_transcript=_noop_transcript,
            ws_connector=_connector,
            stop_drain_timeout_s=0.1,
        )
        await session.start()
        await asyncio.wait_for(session.stop(), timeout=0.25)
        assert session.last_stop_complete is True
        assert session.last_stop_reason == "terminal"

    asyncio.run(_run())


@pytest.mark.parametrize("fence_tag", ["markdown", "md", "MARKDOWN"])
def test_r10_outer_markdown_fence_wrapper_is_unwrapped_and_validated(fence_tag: str) -> None:
    """Real qwen-plus may wrap an entire valid 7-section summary in ```markdown ... ```."""
    inner = _build_valid_summary("外层围栏")
    wrapped = f"```{fence_tag}\n{inner}\n```"
    out = _validate_summary_sections(wrapped, stage="reduce")
    assert not out.startswith("```")
    assert not out.rstrip().endswith("```")
    for heading in SUMMARY_SECTION_HEADINGS:
        assert heading in out


@pytest.mark.parametrize(
    "case_name,bad_md",
    [
        (
            "markdown_fence_bare_headings",
            "```markdown\n" + "\n".join(SUMMARY_SECTION_HEADINGS) + "\n```",
        ),
        (
            "bare_backtick_fence_all_headings",
            "```\n" + _build_valid_summary("无标签围栏") + "\n```",
        ),
        (
            "bare_tilde_fence_all_headings",
            "~~~\n" + _build_valid_summary("波浪号无标签围栏") + "\n~~~",
        ),
        (
            "markdown_fence_closed_early",
            "```markdown\n"
            + "\n".join(SUMMARY_SECTION_HEADINGS[:2])
            + "\n```\n正文\n```",
        ),
    ],
)
def test_r10_outer_fence_unwrapping_stays_strict(case_name: str, bad_md: str) -> None:
    """Only explicit outer ```markdown/```md wrappers with valid bodies are unwrapped."""
    with pytest.raises(AppError) as exc_info:
        _validate_summary_sections(bad_md, stage="reduce")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE, case_name
    assert exc_info.value.status_code == 502, case_name


def test_r10_benign_h2_heading_variants_canonicalized() -> None:
    """Minor H2 punctuation/annotation variants normalize to exact SUMMARY_SECTION_HEADINGS."""
    md = "\n\n".join(
        [
            "## 1.会议信息\n- 会议：订单超时评审",
            "## 2、议题列表\n- 确认 30 分钟超时",
            "## 3. 核心结论：\n- 维持现行规则",
            "## **4. 需求变更点**\n- 暂无",
            "## 5. 待确认问题:\n- 暂无",
            "## 6. Action Items（行动项）\n- [ ] 完成全量回归验证",
            "## 7. 风险与依赖\n- 暂无明显风险",
        ]
    )
    out = _validate_summary_sections(md, stage="reduce")
    for heading in SUMMARY_SECTION_HEADINGS:
        assert heading in out.splitlines()

    # H3 headings must still be rejected
    h3_md = md.replace("## 1.会议信息", "### 1. 会议信息")
    with pytest.raises(AppError) as exc_info:
        _validate_summary_sections(h3_md, stage="reduce")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNREACHABLE
    assert exc_info.value.status_code == 502

