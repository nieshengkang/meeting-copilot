"""M21-INT-001（Wave 21）结束确认后再生成纪要 — 后端并发屏障回归测试。

覆盖本卡后端可做部分（现行契约内，无新字段/新状态/新事件）：
- 同会议并发 generate_summary 去重：三次并发只触发一次 LLM 生成，并发方拿到同一结果。
- 强制重生成过程中的并发人工编辑不被覆盖：生成返回后保留人工稿。
- 可控事件阻塞 ASR 末句时，meeting 仍是 active、summary 不落库；放行后 FINAL_DECISION
  已落库且 meeting=ended，再按会议 ID 生成的首次纪要包含 FINAL_DECISION，普通重取一致。
- 已有 summary 的普通重取不会静默改写旧记录；拒绝重生成失败保留旧稿。

边界：全部为 MOCK/stub（假 ASR 会话 + 桩 LLM）+ 真实临时 SQLite（tmp_path）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.core.errors import AppError, ErrorCode
from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.realtime.service import RealtimeService
from app.domain.v1enh.service import V1EnhService
from app.providers.base import ASRTranscriptEvent, ConnectivityResult, LLMProvider
from app.providers.mock import MockAudioCaptureProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import V1EnhRepository

_VALID_SUMMARY_MD = "\n".join(
    [
        "# 会议纪要：M21-INT-001 结束确认后再生成纪要",
        "",
        "## 1. 会议信息",
        "- 主题：M21-INT-001 结束确认后再生成纪要",
        "",
        "## 2. 议题列表",
        "- 结束确认流程",
        "",
        "## 3. 核心结论",
        "- 已覆盖 FINAL_DECISION",
        "",
        "## 4. 需求变更点",
        "- 无",
        "",
        "## 5. 待确认问题",
        "- 无",
        "",
        "## 6. Action Items",
        "- 无",
        "",
        "## 7. 风险与依赖",
        "- 无",
    ]
)


class _RecordingLLM(LLMProvider):
    """非 mock 桩 LLM：记录收到的全部消息，可被 gate 阻塞。"""

    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.calls: list[list[dict[str, str]]] = []
        self.gate = gate

    @property
    def provider_name(self) -> str:
        return "stub"

    @property
    def model_name(self) -> str:
        return "stub-m21-int-001"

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
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ):
        self.calls.append([{"role": m["role"], "content": m["content"]} for m in messages])
        if self.gate is not None:
            await self.gate.wait()
        await asyncio.sleep(0.01)
        yield _VALID_SUMMARY_MD


class _StubAsrRegistry:
    """RealtimeService 的鸭子型 provider registry。"""

    def __init__(self, provider: "_GatedFinalProvider") -> None:
        self.provider = provider

    def resolve_asr(self, settings: Any, secrets: Any) -> Any:
        return self.provider

    def resolve_mock_asr_for_simulation(self) -> Any:
        return self.provider


class _GatedFinalSession:
    """可控事件阻塞末句的 ASR 会话：stop() 要等 gate 放行才回调 FINAL_DECISION。"""

    def __init__(self, channel: str, gate: asyncio.Event) -> None:
        self._channel = channel
        self._status = "connected"
        self.gate = gate
        self.on_transcript: Any = None
        self.stop_calls = 0

    @property
    def channel(self) -> str:
        return self._channel

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def status(self) -> str:
        return self._status

    async def start(self) -> None:
        return None

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        return None

    async def pause(self) -> None:
        self._status = "paused"

    async def resume(self) -> None:
        self._status = "connected"

    async def stop(self) -> None:
        self.stop_calls += 1
        await self.gate.wait()
        await self.on_transcript(
            ASRTranscriptEvent(
                channel=self._channel,
                is_final=True,
                text="FINAL_DECISION",
                start_ms=1100,
                end_ms=2000,
                is_mock=True,
            )
        )


class _GatedFinalProvider:
    def __init__(self, gate: asyncio.Event) -> None:
        self.gate = gate
        self.sessions: list[_GatedFinalSession] = []

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "stub"

    def create_session(self, *, channel: str, on_transcript, on_status=None, on_error=None, **kwargs: Any):
        session = _GatedFinalSession(channel, self.gate)
        session.on_transcript = on_transcript
        self.sessions.append(session)
        return session


def _make_v1enh(tmp_path: Path, llm: LLMProvider) -> tuple[V1EnhService, dict[str, Any]]:
    db = Database(tmp_path / "m21_int_001.db")
    db.initialize()
    settings_repo = SettingsRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    kb_repo = KBRepository(db)
    v1enh_repo = V1EnhRepository(db)
    registry = ProviderRegistry()
    registry.resolve_llm = lambda *a, **k: llm  # type: ignore[method-assign]
    service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=InMemorySecretStore(),
        provider_registry=registry,
    )
    return service, {
        "db": db,
        "meeting_repo": meeting_repo,
        "settings_repo": settings_repo,
        "v1enh_repo": v1enh_repo,
    }


def _add_meeting(repo: MeetingRepository, meeting_id: str = "mtg_int_001") -> None:
    repo.create_meeting(
        meeting_id=meeting_id,
        title="M21-INT-001 结束确认后再生成纪要",
        kb_ids=[],
        source_mode="mock",
        status="ended",
    )


# ---------------------------------------------------------------------------
# 同会议并发去重
# ---------------------------------------------------------------------------


def test_concurrent_generate_summary_same_meeting_coalesces_to_one_llm_call(tmp_path: Path) -> None:
    """同会议三个并发请求只做一次 LLM 生成，三者得到同一结果。"""
    llm = _RecordingLLM()
    service, ctx = _make_v1enh(tmp_path, llm)
    _add_meeting(ctx["meeting_repo"])

    async def _run() -> None:
        results = await asyncio.gather(
            service.generate_summary("mtg_int_001"),
            service.generate_summary("mtg_int_001"),
            service.generate_summary("mtg_int_001"),
        )
        assert len(llm.calls) == 1
        assert all(r.content_md == results[0].content_md for r in results)

    asyncio.run(_run())


def test_concurrent_force_regenerate_same_meeting_does_not_double_generate(tmp_path: Path) -> None:
    """同会议并发 force_regenerate 也并被同一趟在途生成合并（只能有一次 LLM 调用）。"""
    llm = _RecordingLLM()
    service, ctx = _make_v1enh(tmp_path, llm)
    _add_meeting(ctx["meeting_repo"])

    async def _run() -> None:
        first = await service.generate_summary("mtg_int_001")
        llm.calls.clear()
        results = await asyncio.gather(
            service.generate_summary(
                "mtg_int_001",
                force_regenerate=True,
                expected_revision=first.revision,
                confirm_overwrite=True,
            ),
            service.generate_summary(
                "mtg_int_001",
                force_regenerate=True,
                expected_revision=first.revision,
                confirm_overwrite=True,
            ),
        )
        assert len(llm.calls) == 1
        assert results[0].content_md == results[1].content_md

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 人工编辑保护
# ---------------------------------------------------------------------------


def test_force_regenerate_does_not_overwrite_manual_edit_saved_during_generation(tmp_path: Path) -> None:
    """生成在途时人工 PUT 的编辑稿不能被旧生成结果覆盖。"""
    gate = asyncio.Event()
    gate.set()  # 首次生成不阻塞
    llm = _RecordingLLM(gate=gate)
    service, ctx = _make_v1enh(tmp_path, llm)
    _add_meeting(ctx["meeting_repo"])

    async def _run() -> None:
        original = await service.generate_summary("mtg_int_001")
        manual = original.content_md + "\n- 人工编辑：M21INT001-MANUAL。\n"
        edited = service.update_summary(
            "mtg_int_001", content_md=manual, expected_revision=original.revision
        )

        gate.clear()
        calls_before = len(llm.calls)
        task = asyncio.create_task(
            service.generate_summary(
                "mtg_int_001",
                force_regenerate=True,
                expected_revision=edited.revision,
                confirm_overwrite=True,
            )
        )
        while len(llm.calls) == calls_before:  # let the generation reach the LLM gate
            await asyncio.sleep(0.001)
        # 用户在生成在途时又保存了一版
        manual2 = manual + "- 人工编辑更新：M21INT001-MANUAL-2。\n"
        service.update_summary(
            "mtg_int_001", content_md=manual2, expected_revision=edited.revision
        )
        gate.set()
        with pytest.raises(AppError) as exc_info:
            await task
        assert exc_info.value.code == ErrorCode.SUMMARY_CONFLICT
        assert exc_info.value.status_code == 409

        assert service.get_summary("mtg_int_001").content_md == manual2

    asyncio.run(_run())


def test_existing_summary_is_not_silently_rewritten_by_ordinary_generate(tmp_path: Path) -> None:
    """旧库已有 summary：普通 generate（非 force）直接返回旧稿，不静默重写。"""
    llm = _RecordingLLM()
    service, ctx = _make_v1enh(tmp_path, llm)
    _add_meeting(ctx["meeting_repo"])

    async def _run() -> None:
        first = await service.generate_summary("mtg_int_001")
        manual = "人工确认稿：旧库记录不静默重写。\n"
        service.update_summary(
            "mtg_int_001", content_md=manual, expected_revision=first.revision
        )
        again = await service.generate_summary("mtg_int_001")
        assert again.content_md == manual
        assert len(llm.calls) == 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 可控事件阻塞末句：放行 → 落库 → ended → 首次纪要含 FINAL_DECISION
# ---------------------------------------------------------------------------


def test_blocked_final_then_release_first_summary_contains_final_decision(tmp_path: Path) -> None:
    """阻塞末句时没有 summary；放行后先落 FINAL_DECISION、meeting ended，首次纪要含决定。"""
    gate = asyncio.Event()
    llm = _RecordingLLM()
    service, ctx = _make_v1enh(tmp_path, llm)
    provider = _GatedFinalProvider(gate)
    realtime = RealtimeService(
        meeting_repo=ctx["meeting_repo"],
        settings_repo=ctx["settings_repo"],
        secret_store=InMemorySecretStore(),
        provider_registry=_StubAsrRegistry(provider),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
    )

    async def _run() -> None:
        await realtime.handle_control(
            action="start", meeting_title="S1 末句进纪要", source_mode="mock", mic_enabled=False
        )
        meeting_id = realtime._meeting_id
        assert meeting_id is not None
        # 第一句：会中自己说“周三交付”（直接走真实 _on_transcript → SQLite）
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
        await asyncio.sleep(0.01)
        # 末句被 gate 阻塞：stop 未返回、会议未 ended、无 summary
        assert not stop_task.done()
        assert ctx["meeting_repo"].get_meeting(meeting_id).status != "ended"
        assert ctx["v1enh_repo"].get_summary(meeting_id) is None

        gate.set()
        await asyncio.wait_for(stop_task, timeout=2.0)
        assert ctx["meeting_repo"].get_meeting(meeting_id).status == "ended"
        texts = [u.text for u in ctx["meeting_repo"].list_utterances(meeting_id)]
        assert texts == ["周三交付", "FINAL_DECISION"]

        # 结束确认后按会议 ID 的首次生成：输入含两句，首次纪要含 FINAL_DECISION
        first = await service.generate_summary(meeting_id)
        assert "FINAL_DECISION" in first.content_md
        prompt_text = "\n".join(m["content"] for m in llm.calls[0])
        assert "周三交付" in prompt_text and "FINAL_DECISION" in prompt_text

        # 普通重取（非 force）仍包含
        again = await service.generate_summary(meeting_id)
        assert again.content_md == first.content_md and "FINAL_DECISION" in again.content_md

    asyncio.run(_run())


def test_blocked_final_never_released_leaves_no_summary_success(tmp_path: Path) -> None:
    """末句永不返回：stop 不返回的等待期不得出现任何 summary 成功记录。"""
    gate = asyncio.Event()
    llm = _RecordingLLM()
    service, ctx = _make_v1enh(tmp_path, llm)
    provider = _GatedFinalProvider(gate)
    realtime = RealtimeService(
        meeting_repo=ctx["meeting_repo"],
        settings_repo=ctx["settings_repo"],
        secret_store=InMemorySecretStore(),
        provider_registry=_StubAsrRegistry(provider),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
    )

    async def _run() -> None:
        await realtime.handle_control(
            action="start", meeting_title="永不返回", source_mode="mock", mic_enabled=False
        )
        meeting_id = realtime._meeting_id
        stop_task = asyncio.create_task(realtime.handle_control(action="stop"))
        await asyncio.sleep(0.1)
        assert not stop_task.done()
        assert ctx["v1enh_repo"].get_summary(meeting_id) is None
        assert ctx["meeting_repo"].get_meeting(meeting_id).status != "ended"
        stop_task.cancel()
        try:
            await stop_task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())


def test_stop_all_channels_stops_capture_workers_concurrently(tmp_path: Path) -> None:
    """并发停止 loopback 与 mic 采集线程，避免顺序等待叠加逼近前端 15s 超时。"""
    import time

    class _SlowStopWorker:
        def __init__(self, delay_s: float = 0.25) -> None:
            self._delay_s = delay_s
            self.stopped = False

        def stop(self) -> None:
            time.sleep(self._delay_s)
            self.stopped = True

    llm = _RecordingLLM()
    _service, ctx = _make_v1enh(tmp_path, llm)
    gate = asyncio.Event()
    gate.set()
    provider = _GatedFinalProvider(gate)
    realtime = RealtimeService(
        meeting_repo=ctx["meeting_repo"],
        settings_repo=ctx["settings_repo"],
        secret_store=InMemorySecretStore(),
        provider_registry=_StubAsrRegistry(provider),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
    )

    async def _run() -> None:
        w_lb = _SlowStopWorker(0.25)
        w_mic = _SlowStopWorker(0.25)
        realtime._capture_workers["loopback"] = w_lb  # type: ignore[assignment]
        realtime._capture_workers["mic"] = w_mic  # type: ignore[assignment]
        t0 = time.perf_counter()
        await realtime._stop_all_channels()
        elapsed = time.perf_counter() - t0
        assert w_lb.stopped and w_mic.stopped
        assert elapsed < 0.42, f"Expected concurrent worker stop (<0.42s), got {elapsed:.3f}s"

    asyncio.run(_run())

