"""Wave 21 M21-BE-005 — dual-channel audio shared meeting timeline tests.

Covers the meeting-effective-time anchor (monotonic clock), per-channel sent-frame
accounting, and the downstream consumers that depend on absolute meeting ms
(echo dedup, diarizer timeline slice, history order, SRT/VTT rendering).
"""

from __future__ import annotations

import asyncio
import json
import types
from typing import Any

import pytest

from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.realtime import service as realtime_service
from app.domain.realtime.service import RealtimeService
from app.domain.v1enh.export import render_transcript_srt, render_transcript_vtt
from app.providers.base import ASRTranscriptEvent
from app.providers.dashscope_asr import (
    DashScopeQwenRealtimeASRSession,
    DashScopeRealtimeASRSession,
)
from app.providers.mock import MockAudioCaptureProvider
from app.providers.tencent_asr import TencentRealtimeASRSession
from app.providers.volcengine_asr import VolcengineRealtimeASRSession
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository

FRAME = b"\x00" * 1280  # 40 ms @ 16 kHz / 16-bit / mono


class _FakeClock:
    """Controllable monotonic clock (seconds)."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, ms: float) -> None:
        self.now += float(ms) / 1000.0


class _TimelineRecordingSession:
    """Duck-typed ASRSession that records every timeline_ms the service passes."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.is_mock = True
        self.status = "idle"
        self.sent_timelines: list[int | None] = []
        self.stop_calls = 0
        self.pause_calls = 0
        self.resume_calls = 0
        self.on_status = None
        self.on_error = None
        self.on_transcript = None

    async def start(self) -> None:
        self.status = "connected"

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        self.sent_timelines.append(timeline_ms)

    async def pause(self) -> None:
        self.pause_calls += 1

    async def resume(self) -> None:
        self.resume_calls += 1

    async def stop(self) -> None:
        self.stop_calls += 1


class _TimelineProvider:
    """Minimal ASRProvider-compatible object returning timeline-recording sessions."""

    def __init__(self) -> None:
        self.sessions: dict[str, _TimelineRecordingSession] = {}

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "stub"

    async def test_connectivity(self, timeout_ms: int = 5000):  # pragma: no cover
        raise NotImplementedError

    def create_session(
        self,
        *,
        channel: str,
        on_transcript: Any,
        on_status: Any = None,
        on_error: Any = None,
        emit_frame_transcripts: bool = False,
        hotwords: Any = None,
    ) -> _TimelineRecordingSession:
        session = _TimelineRecordingSession(channel)
        session.on_transcript = on_transcript
        session.on_status = on_status
        session.on_error = on_error
        self.sessions[channel] = session
        return session


class _StubRegistry:
    def __init__(self, provider: _TimelineProvider) -> None:
        self.provider = provider

    def resolve_asr(self, settings: Any, secrets: Any) -> _TimelineProvider:
        return self.provider

    def resolve_mock_asr_for_simulation(self) -> _TimelineProvider:
        return self.provider


def _new_service(
    tmp_path: Any,
    provider: _TimelineProvider | None = None,
    recorder: list[dict[str, Any]] | None = None,
) -> tuple[RealtimeService, MeetingRepository]:
    db = Database(tmp_path / "m21_be_005.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    settings_repo = SettingsRepository(db)
    return (
        RealtimeService(
            meeting_repo=meeting_repo,
            settings_repo=settings_repo,
            secret_store=InMemorySecretStore(),
            provider_registry=_StubRegistry(provider or _TimelineProvider()),
            audio_provider=MockAudioCaptureProvider(),
            feature_flags=FeatureFlags(),
            runtime_profile="development",
            usage_recorder=(lambda **kw: recorder.append(dict(kw))) if recorder is not None else None,
        ),
        meeting_repo,
    )


def _patch_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    clock = _FakeClock()
    monkeypatch.setattr(realtime_service, "time", types.SimpleNamespace(monotonic=clock))
    return clock


# ---------------------------------------------------------------------------
# AC-1 — 第 600 秒开麦，首帧在 600000 ms ±40 ms；关开 / 暂停恢复 / 重连单调
# ---------------------------------------------------------------------------


def test_first_mic_frame_at_600s_is_anchored_to_meeting_effective_time(
    tmp_path, monkeypatch
) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 600s", source_mode="mock", mic_enabled=False
        )
        clock.advance(600_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        await svc.ingest_pcm_frame("mic", FRAME)

        first = provider.sessions["mic"].sent_timelines[0]
        assert first is not None
        assert 599_960 <= first <= 600_040
        assert first == 600_000
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_repeated_mic_off_on_reanchors_each_first_frame(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)
    values: list[int] = []

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 关开", source_mode="mock", mic_enabled=False
        )
        clock.advance(600_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        await svc.ingest_pcm_frame("mic", FRAME)
        values.append(provider.sessions["mic"].sent_timelines[-1])  # type: ignore[arg-type]

        clock.advance(5_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=False)
        clock.advance(3_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        await svc.ingest_pcm_frame("mic", FRAME)
        values.append(provider.sessions["mic"].sent_timelines[-1])  # type: ignore[arg-type]

        clock.advance(20_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=False)
        clock.advance(10_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        await svc.ingest_pcm_frame("mic", FRAME)
        values.append(provider.sessions["mic"].sent_timelines[-1])  # type: ignore[arg-type]

        await svc.handle_control(action="stop")

    asyncio.run(_run())
    assert values == [600_000, 608_000, 638_000]
    assert values == sorted(values) and len(set(values)) == len(values)


def test_pause_resume_uses_existing_elapsed_rule_and_stays_monotonic(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 暂停", source_mode="mock", mic_enabled=True
        )
        await svc.ingest_pcm_frame("mic", FRAME)
        before = provider.sessions["mic"].sent_timelines[-1]

        clock.advance(1_000)
        assert svc._compute_elapsed_ms() == 1_000
        await svc.handle_control(action="pause")
        clock.advance(120_000)
        # Existing timing rule: paused interval is not accumulated into elapsed_ms.
        assert svc._compute_elapsed_ms() == 1_000
        await svc.handle_control(action="resume")
        await svc.ingest_pcm_frame("mic", FRAME)

        after = provider.sessions["mic"].sent_timelines[-1]
        assert after is not None and before is not None
        assert after == 1_000
        assert after >= before
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_reconnect_first_frame_reanchors_to_meeting_time(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 重连", source_mode="mock", mic_enabled=True
        )
        await svc.ingest_pcm_frame("mic", FRAME)  # timeline 0
        clock.advance(5_000)
        await provider.sessions["mic"].on_status("mic", "reconnecting")
        await svc.ingest_pcm_frame("mic", FRAME)  # 5_000 (still listening)
        clock.advance(3_000)
        await provider.sessions["mic"].on_status("mic", "connected")
        await svc.ingest_pcm_frame("mic", FRAME)

        got = [v for v in provider.sessions["mic"].sent_timelines if v is not None]
        assert got == [0, 5_000, 8_000]
        assert got == sorted(got)
        await svc.handle_control(action="stop")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-2 — 计费与送帧时长一致，不含关麦间隔，重发不重复计费
# ---------------------------------------------------------------------------


def test_usage_billing_matches_sent_frame_duration_not_timeline_position(
    tmp_path, monkeypatch
) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    recorded: list[dict[str, Any]] = []
    svc, _repo = _new_service(tmp_path, provider, recorded)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 计费", source_mode="mock", mic_enabled=False
        )
        for _ in range(7):  # loopback: 7 x 40 = 280 ms
            await svc.ingest_pcm_frame("loopback", FRAME)
        clock.advance(600_000)
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        for _ in range(2):  # mic: 2 x 40 = 80 ms
            await svc.ingest_pcm_frame("mic", FRAME)
        await svc.handle_control(action="toggle_mic", mic_enabled=False)
        clock.advance(300_000)  # 关麦间隔：不得计入
        await svc.handle_control(action="toggle_mic", mic_enabled=True)
        for _ in range(3):  # mic: 3 x 40 = 120 ms
            await svc.ingest_pcm_frame("mic", FRAME)

        assert svc._channel_sent_ms["loopback"] == 280
        assert svc._channel_sent_ms["mic"] == 200
        assert svc._channel_timeline_ms["mic"] >= 600_000  # 定位用的时间轴，不是计费
        await svc.handle_control(action="stop")

    asyncio.run(_run())

    assert len(recorded) == 2
    assert sorted(int(r["audio_ms"]) for r in recorded) == [200, 280]
    assert sum(int(r["audio_ms"]) for r in recorded) == 12 * 40


def test_resend_does_not_double_count_sent_frame_duration(tmp_path, monkeypatch) -> None:
    """A buffered frame replayed by a provider is the same ingested frame: count once."""

    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 重发", source_mode="mock", mic_enabled=True
        )
        clock.advance(1_000)
        await svc.ingest_pcm_frame("mic", FRAME)
        assert svc._channel_sent_ms["mic"] == 40
        # Provider-side reconnect replays the same buffered frame through its own ring buffer;
        # it does not come back through ingest_pcm_frame, so the sent-duration counter stays 40.
        session = provider.sessions["mic"]
        await session.send_frame(FRAME, timeline_ms=0)
        await session.send_frame(FRAME, timeline_ms=0)
        assert svc._channel_sent_ms["mic"] == 40
        await svc.handle_control(action="stop")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-3 — 回声去重、声纹切片、历史顺序、SRT/VTT 输出；三家服务商相对时钟覆盖
# ---------------------------------------------------------------------------


def test_echo_dedup_history_order_and_srt_vtt_use_anchored_timeline(tmp_path, monkeypatch) -> None:
    _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 输出", source_mode="mock", mic_enabled=True
        )
        assert svc._meeting_id is not None
        await svc._on_transcript(
            ASRTranscriptEvent(
                channel="mic", is_final=True, text="周三交付", start_ms=600_000, end_ms=600_500, is_mock=True
            )
        )
        # Same text on loopback within the echo window -> dropped (timestamps are absolute).
        await svc._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="周三交付",
                start_ms=600_000,
                end_ms=600_500,
                is_mock=True,
            )
        )
        await svc._on_transcript(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="第二轮确认",
                start_ms=700_000,
                end_ms=700_800,
                is_mock=True,
            )
        )

        utterances = repo.list_utterances(svc._meeting_id)
        assert [u.text for u in utterances] == ["周三交付", "第二轮确认"]
        assert [u.start_ms for u in utterances] == [600_000, 700_000]
        assert [u.start_ms for u in utterances] == sorted(u.start_ms for u in utterances)

        srt = render_transcript_srt(utterances)
        vtt = render_transcript_vtt(utterances)
        assert "00:10:00,000 --> 00:10:00,500" in srt
        assert "00:11:40,000 --> 00:11:40,800" in srt
        assert "00:10:00.000 --> 00:10:00.500" in vtt
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_diarizer_timeline_slice_uses_anchored_timeline(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 切片", source_mode="mock", mic_enabled=False
        )
        clock.advance(600_000)
        frames = [bytes([i + 1]) * 1280 for i in range(3)]
        for frame in frames:
            await svc.ingest_pcm_frame("loopback", frame)

        assert svc._diarizer.timeline.available_range() == (600_000, 600_120)
        assert svc._diarizer.timeline.slice_pcm(600_000, 600_120) == b"".join(frames)
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_three_provider_relative_timestamps_map_onto_anchored_meeting_time() -> None:
    """All three vendor clocks are relative to their session; add the meeting anchor."""

    async def _run() -> None:
        events: list[ASRTranscriptEvent] = []

        async def _cb(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        class _Sink:
            def __init__(self) -> None:
                self.sent: list[Any] = []

            async def send(self, data: Any) -> None:
                self.sent.append(data)

            async def recv(self) -> None:
                return None

            async def close(self) -> None:
                return None

        # --- DashScope Paraformer ---
        para = DashScopeRealtimeASRSession(channel="loopback", api_key="sk-test", on_transcript=_cb)
        para._ws = _Sink()
        para._status = "connected"
        para._task_started.set()
        await para.send_frame(FRAME, timeline_ms=600_000)
        await para._handle_server_message(
            json.dumps(
                {
                    "header": {"task_id": "t", "event": "result-generated"},
                    "payload": {
                        "output": {
                            "sentence": {
                                "text": "百炼段落",
                                "sentence_end": True,
                                "begin_time": 100,
                                "end_time": 500,
                            }
                        }
                    },
                }
            )
        )
        assert events[-1].start_ms == 600_100 and events[-1].end_ms == 600_500

        # --- DashScope Qwen3 Realtime ---
        qwen = DashScopeQwenRealtimeASRSession(channel="loopback", api_key="sk-test", on_transcript=_cb)
        qwen._ws = _Sink()
        qwen._status = "connected"
        qwen._session_ready.set()
        await qwen.send_frame(FRAME, timeline_ms=600_000)
        await qwen._handle_server_message(
            json.dumps(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "千问段落",
                    "begin_time": 100,
                    "end_time": 500,
                }
            )
        )
        assert events[-1].start_ms == 600_100 and events[-1].end_ms == 600_500

        # --- Volcengine ---
        volc = VolcengineRealtimeASRSession(
            channel="loopback", app_id="app-test", access_key="key-test", on_transcript=_cb
        )
        volc._ws = _Sink()
        volc._status = "connected"
        await volc.send_frame(FRAME, timeline_ms=600_000)
        await volc._handle_json_payload(
            {"result": {"utterances": [{"text": "火山段落", "definite": True, "start_time": 100, "end_time": 500}]}}
        )
        assert events[-1].start_ms == 600_100 and events[-1].end_ms == 600_500

        # --- Tencent ---
        tencent = TencentRealtimeASRSession(
            channel="loopback",
            app_id="1300123456",
            secret_id="sid_test",
            secret_key="skey_test",
            on_transcript=_cb,
        )
        tencent._ws = _Sink()
        tencent._status = "connected"
        await tencent.send_frame(FRAME, timeline_ms=600_000)
        await tencent._handle_server_message(
            json.dumps(
                {
                    "code": 0,
                    "result": {
                        "slice_type": 2,
                        "voice_text_str": "腾讯段落",
                        "start_time": 100,
                        "end_time": 500,
                    },
                }
            )
        )
        assert events[-1].start_ms == 600_100 and events[-1].end_ms == 600_500

    asyncio.run(_run())


def test_three_provider_sessions_reanchor_relative_clock_after_timeline_gap() -> None:
    """A resumed burst has a disjoint meeting timeline; engine-relative times must re-anchor."""

    async def _run() -> None:
        events: list[ASRTranscriptEvent] = []

        async def _cb(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        class _Sink:
            def __init__(self) -> None:
                self.sent: list[Any] = []

            async def send(self, data: Any) -> None:
                self.sent.append(data)

            async def close(self) -> None:
                return None

        # --- DashScope Paraformer: two contiguous frames, then a gap to 610000 ---
        para = DashScopeRealtimeASRSession(channel="loopback", api_key="sk-test", on_transcript=_cb)
        para._ws = _Sink()
        para._status = "connected"
        para._task_started.set()
        await para.send_frame(FRAME, timeline_ms=600_000)
        await para.send_frame(FRAME, timeline_ms=600_040)
        await para.send_frame(FRAME, timeline_ms=610_000)
        await para._handle_server_message(
            json.dumps(
                {
                    "header": {"task_id": "t", "event": "result-generated"},
                    "payload": {
                        "output": {
                            "sentence": {
                                "text": "百炼重锚",
                                "sentence_end": True,
                                "begin_time": 80,
                                "end_time": 400,
                            }
                        }
                    },
                }
            )
        )
        assert events[-1].start_ms == 610_000 and events[-1].end_ms == 610_320

        # --- DashScope Qwen3 Realtime ---
        qwen = DashScopeQwenRealtimeASRSession(channel="loopback", api_key="sk-test", on_transcript=_cb)
        qwen._ws = _Sink()
        qwen._status = "connected"
        qwen._session_ready.set()
        await qwen.send_frame(FRAME, timeline_ms=600_000)
        await qwen.send_frame(FRAME, timeline_ms=600_040)
        await qwen.send_frame(FRAME, timeline_ms=610_000)
        await qwen._handle_server_message(
            json.dumps(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "transcript": "千问重锚",
                    "begin_time": 80,
                    "end_time": 400,
                }
            )
        )
        assert events[-1].start_ms == 610_000 and events[-1].end_ms == 610_320

        # --- Volcengine ---
        volc = VolcengineRealtimeASRSession(
            channel="loopback", app_id="app-test", access_key="key-test", on_transcript=_cb
        )
        volc._ws = _Sink()
        volc._status = "connected"
        await volc.send_frame(FRAME, timeline_ms=600_000)
        await volc.send_frame(FRAME, timeline_ms=600_040)
        await volc.send_frame(FRAME, timeline_ms=610_000)
        await volc._handle_json_payload(
            {"result": {"utterances": [{"text": "火山重锚", "definite": True, "start_time": 80, "end_time": 400}]}}
        )
        assert events[-1].start_ms == 610_000 and events[-1].end_ms == 610_320

    asyncio.run(_run())


def test_buffered_replay_keeps_original_capture_timeline() -> None:
    """A frame buffered during a disconnect replays with its original capture timeline."""

    async def _run() -> None:
        events: list[ASRTranscriptEvent] = []

        async def _cb(evt: ASRTranscriptEvent) -> None:
            events.append(evt)

        class _Sink:
            def __init__(self) -> None:
                self.sent: list[Any] = []

            async def send(self, data: Any) -> None:
                self.sent.append(data)

            async def close(self) -> None:
                return None

        session = DashScopeRealtimeASRSession(channel="loopback", api_key="sk-test", on_transcript=_cb)
        session._ws = _Sink()
        session._status = "connected"
        session._task_started.set()
        await session.send_frame(FRAME, timeline_ms=600_000)
        session._ws = None  # dropped: the next frame is buffered with its original timeline
        await session.send_frame(FRAME, timeline_ms=600_040)
        assert len(session.ring_buffer) == 1
        session._ws = _Sink()
        assert await session._flush_ring_buffer() is True
        await session._handle_server_message(
            json.dumps(
                {
                    "header": {"task_id": "t", "event": "result-generated"},
                    "payload": {
                        "output": {
                            "sentence": {
                                "text": "缓冲重放",
                                "sentence_end": True,
                                "begin_time": 0,
                                "end_time": 120,
                            }
                        }
                    },
                }
            )
        )
        assert events[-1].start_ms == 600_000 and events[-1].end_ms == 600_120

    asyncio.run(_run())


def test_replay_source_keeps_its_prepared_timeline_not_wall_clock(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _TimelineProvider()
    svc, _repo = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-005 replay guard", source_mode="mock", mic_enabled=False
        )
        svc._source_mode = "replay"
        svc._started_monotonic = clock.now - 100.0  # wall clock says 100s elapsed
        assert svc._next_channel_timeline_ms("loopback") == 0  # replay keeps its own timeline
        await svc.handle_control(action="stop")

    asyncio.run(_run())
