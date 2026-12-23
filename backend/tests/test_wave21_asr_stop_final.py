"""M21-BE-003: ASR 停止时接收末句 — 四种协议桩 + 真实临时库断言。

覆盖范围仅限 D1「未裁决时可做」内的原契约行为：正常终态等待、停止后任务释放、
迟到旧回调隔离与按通道用量保留。不定义对外「末句确认超时预算」或「不完整风险」状态。
"""

from __future__ import annotations

import asyncio
import gzip
import json
import struct
import time
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.realtime.service import RealtimeService
from app.providers.base import ASRTranscriptEvent
from app.providers.dashscope_asr import (
    DashScopeQwenRealtimeASRSession,
    DashScopeRealtimeASRSession,
)
from app.providers.mock import MockAudioCaptureProvider
from app.providers.tencent_asr import TencentRealtimeASRSession
from app.providers.volcengine_asr import (
    VolcengineRealtimeASRSession,
    encode_volcengine_audio_frame,
)
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository

PROTOCOLS = ("volcengine", "dashscope_paraformer", "dashscope_qwen", "tencent")


# ---------------------------------------------------------------------------
# 协议桩：假 WebSocket + 各协议终态帧构造
# ---------------------------------------------------------------------------


def _volc_server_frame(payload: dict[str, Any], *, sequence: int = -2, is_last: bool = True) -> bytes:
    """Build a Volcengine v3 Full Server Response binary frame."""
    raw_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    body = gzip.compress(raw_json)
    flags = 0x1 | (0x2 if is_last else 0x0)
    b2 = (0x1 << 4) | 0x1
    header = bytes((0x11, (0x9 << 4) | flags, b2, 0x00))
    return header + struct.pack(">iI", sequence, len(body)) + body


class _QueueWS:
    def __init__(self) -> None:
        self.sent: list[Any] = []
        self._incoming: asyncio.Queue[Any] = asyncio.Queue()
        self.closed = False

    def push(self, item: Any) -> None:
        self._incoming.put_nowait(item)

    async def recv(self) -> Any:
        return await self._incoming.get()

    async def close(self) -> None:
        self.closed = True
        self._incoming.put_nowait(None)


class _VolcStopWS(_QueueWS):
    """Volcengine 协议桩：收到 is_last 音频帧后按 delay 推一条/多条 final 响应。"""

    def __init__(self, *, delay_ms: int, texts: tuple[str, ...]) -> None:
        super().__init__()
        self.delay_ms = delay_ms
        self.texts = texts
        self._triggered = False

    async def send(self, data: bytes) -> None:
        self.sent.append(bytes(data))
        if not self._triggered and data == encode_volcengine_audio_frame(b"", is_last=True):
            self._triggered = True
            asyncio.get_running_loop().create_task(self._deliver())

    async def _deliver(self) -> None:
        await asyncio.sleep(self.delay_ms / 1000.0)
        for index, text in enumerate(self.texts):
            payload = {
                "result": {
                    "utterances": [
                        {
                            "text": text,
                            "definite": True,
                            "start_time": 0,
                            "end_time": 800,
                        }
                    ]
                }
            }
            is_last = index == len(self.texts) - 1
            self.push(_volc_server_frame(payload, sequence=index + 1, is_last=is_last))


class _DashScopeParaformerStopWS(_QueueWS):
    """DashScope Paraformer 协议桩：task-started -> finish-task -> result-generated -> task-finished。"""

    def __init__(self, *, delay_ms: int, texts: tuple[str, ...]) -> None:
        super().__init__()
        self.delay_ms = delay_ms
        self.texts = texts
        self.task_id = ""
        self._triggered = False

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        if not isinstance(data, str):
            return
        try:
            msg = json.loads(data)
        except json.JSONDecodeError:
            return
        header = msg.get("header", {})
        action = header.get("action")
        if action == "run-task":
            self.task_id = str(header.get("task_id", ""))
            self.push(json.dumps({"header": {"task_id": self.task_id, "event": "task-started"}}))
        elif action == "finish-task" and not self._triggered:
            self._triggered = True
            asyncio.get_running_loop().create_task(self._deliver())

    async def _deliver(self) -> None:
        await asyncio.sleep(self.delay_ms / 1000.0)
        for text in self.texts:
            self.push(
                json.dumps(
                    {
                        "header": {"task_id": self.task_id, "event": "result-generated"},
                        "payload": {
                            "output": {
                                "sentence": {
                                    "text": text,
                                    "sentence_end": True,
                                    "begin_time": 0,
                                    "end_time": 800,
                                }
                            }
                        },
                    }
                )
            )
        self.push(json.dumps({"header": {"task_id": self.task_id, "event": "task-finished"}}))


class _DashScopeQwenStopWS(_QueueWS):
    """DashScope Qwen3-Realtime 协议桩：input_audio_buffer.commit -> transcription.completed。"""

    def __init__(self, *, delay_ms: int, texts: tuple[str, ...]) -> None:
        super().__init__()
        self.delay_ms = delay_ms
        self.texts = texts
        self._triggered = False
        # session.update 的应答（start() 的 _session_ready 等待）
        self.push(json.dumps({"type": "session.created"}))

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        if not isinstance(data, str):
            return
        try:
            msg = json.loads(data)
        except json.JSONDecodeError:
            return
        if msg.get("type") == "input_audio_buffer.commit" and not self._triggered:
            self._triggered = True
            asyncio.get_running_loop().create_task(self._deliver())

    async def _deliver(self) -> None:
        await asyncio.sleep(self.delay_ms / 1000.0)
        for text in self.texts:
            self.push(
                json.dumps(
                    {
                        "type": "conversation.item.input_audio_transcription.completed",
                        "transcript": text,
                        "begin_time": 0,
                        "end_time": 800,
                    }
                )
            )


class _TencentStopWS(_QueueWS):
    """Tencent WS v2 协议桩：收到 {"type":"end"} 后推 slice_type=2 最终结果。"""

    def __init__(self, *, delay_ms: int, texts: tuple[str, ...]) -> None:
        super().__init__()
        self.delay_ms = delay_ms
        self.texts = texts
        self._triggered = False

    async def send(self, data: Any) -> None:
        self.sent.append(data)
        if not isinstance(data, str):
            return
        try:
            msg = json.loads(data)
        except json.JSONDecodeError:
            return
        if msg.get("type") == "end" and not self._triggered:
            self._triggered = True
            asyncio.get_running_loop().create_task(self._deliver())

    async def _deliver(self) -> None:
        await asyncio.sleep(self.delay_ms / 1000.0)
        for index, text in enumerate(self.texts):
            message: dict[str, Any] = {
                "code": 0,
                "message": "success",
                "result": {
                    "slice_type": 2,
                    "voice_text_str": text,
                    "start_time": 0,
                    "end_time": 800,
                },
            }
            if index == len(self.texts) - 1:
                message["final"] = 1
            self.push(json.dumps(message))


async def _connector(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("connector 必须由工厂替换")


def _build_stub(
    protocol: str,
    on_transcript: Callable[[ASRTranscriptEvent], Awaitable[None]],
    *,
    delay_ms: int = 0,
    texts: tuple[str, ...] = ("FINAL_DECISION",),
    stop_drain_timeout_s: float | None = None,
) -> tuple[Any, Any]:
    """Build one real provider session wired to a protocol stub socket."""
    if protocol == "volcengine":
        ws = _VolcStopWS(delay_ms=delay_ms, texts=texts)

        async def _conn(*_a: Any, **_k: Any) -> Any:
            return ws

        kwargs: dict[str, Any] = dict(
            channel="loopback",
            app_id="app-1",
            access_key="tok-1",
            engine="seedasr_twopass",
            on_transcript=on_transcript,
            ws_connector=_conn,
            handshake_grace_s=0.01,
        )
        if stop_drain_timeout_s is not None:
            kwargs["stop_drain_timeout_s"] = stop_drain_timeout_s
        return VolcengineRealtimeASRSession(**kwargs), ws

    if protocol == "dashscope_paraformer":
        ws = _DashScopeParaformerStopWS(delay_ms=delay_ms, texts=texts)

        async def _conn(*_a: Any, **_k: Any) -> Any:
            return ws

        kwargs = dict(
            channel="loopback",
            api_key="sk-test",
            model="paraformer-realtime-v2",
            on_transcript=on_transcript,
            ws_connector=_conn,
            start_timeout_s=1.0,
        )
        if stop_drain_timeout_s is not None:
            kwargs["stop_drain_timeout_s"] = stop_drain_timeout_s
        return DashScopeRealtimeASRSession(**kwargs), ws

    if protocol == "dashscope_qwen":
        ws = _DashScopeQwenStopWS(delay_ms=delay_ms, texts=texts)

        async def _conn(*_a: Any, **_k: Any) -> Any:
            return ws

        kwargs = dict(
            channel="loopback",
            api_key="sk-test",
            on_transcript=on_transcript,
            ws_connector=_conn,
            start_timeout_s=1.0,
        )
        if stop_drain_timeout_s is not None:
            kwargs["stop_drain_timeout_s"] = stop_drain_timeout_s
        return DashScopeQwenRealtimeASRSession(**kwargs), ws

    if protocol == "tencent":
        ws = _TencentStopWS(delay_ms=delay_ms, texts=texts)

        async def _conn(*_a: Any, **_k: Any) -> Any:
            return ws

        kwargs = dict(
            channel="loopback",
            app_id="1300123456",
            secret_id="sid_test",
            secret_key="skey_test",
            on_transcript=on_transcript,
            ws_connector=_conn,
            base_backoff_s=0.01,
            max_backoff_s=0.02,
        )
        if stop_drain_timeout_s is not None:
            kwargs["stop_drain_timeout_s"] = stop_drain_timeout_s
        return TencentRealtimeASRSession(**kwargs), ws

    raise AssertionError(f"unknown protocol {protocol}")


def _collect_events() -> tuple[list[ASRTranscriptEvent], Callable[[ASRTranscriptEvent], Awaitable[None]]]:
    events: list[ASRTranscriptEvent] = []

    async def _cb(evt: ASRTranscriptEvent) -> None:
        events.append(evt)

    return events, _cb


# ---------------------------------------------------------------------------
# AC-1：四种协议会话在 5 / 150 / 500 ms 延迟下都收到 final（每条只写一次）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_four_protocol_stubs_receive_delayed_final_before_stop_returns(protocol: str) -> None:
    async def _run() -> None:
        for delay_ms in (5, 150, 500):
            events, cb = _collect_events()
            session, _ws = _build_stub(protocol, cb, delay_ms=delay_ms)
            await session.start()
            await session.send_frame(b"\x00" * 1280, timeline_ms=0)

            started = time.perf_counter()
            await asyncio.wait_for(session.stop(), timeout=2.0)
            elapsed_ms = (time.perf_counter() - started) * 1000.0

            assert [e.text for e in events] == ["FINAL_DECISION"], (
                protocol,
                delay_ms,
                [e.text for e in events],
            )
            assert events[0].is_final is True
            assert elapsed_ms >= delay_ms * 0.8
            assert elapsed_ms < 1500.0
            assert session._recv_task is None
            assert session._reconnect_task is None

    asyncio.run(_run())


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_four_protocol_stubs_dedupe_repeated_final(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, _ws = _build_stub(
            protocol, cb, delay_ms=5, texts=("FINAL_DECISION", "FINAL_DECISION")
        )
        await session.start()
        await session.send_frame(b"\x00" * 1280, timeline_ms=0)
        await asyncio.wait_for(session.stop(), timeout=2.0)
        assert [e.text for e in events] == ["FINAL_DECISION"]
        assert len(events) == 1

    asyncio.run(_run())


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_four_protocol_stubs_receive_multiple_distinct_finals(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, _ws = _build_stub(
            protocol, cb, delay_ms=5, texts=("第一句", "第二句")
        )
        await session.start()
        await session.send_frame(b"\x00" * 1280, timeline_ms=0)
        await asyncio.wait_for(session.stop(), timeout=2.0)
        assert [e.text for e in events] == ["第一句", "第二句"]

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-1：真实临时库断言——末句写入先于会议 ended 提交
# ---------------------------------------------------------------------------


class _StubASRProvider:
    """Minimal ASRProvider compatible object returning protocol-stub sessions."""

    def __init__(self, protocol: str, *, delay_ms: int = 5, texts: tuple[str, ...] = ("FINAL_DECISION",)) -> None:
        self.protocol = protocol
        self.delay_ms = delay_ms
        self.texts = texts
        self.sessions: list[Any] = []
        self.callbacks: list[tuple[str, Any]] = []

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "stub"

    async def test_connectivity(self, timeout_ms: int = 5000):  # pragma: no cover
        raise NotImplementedError

    def create_session(self, *, channel: str, on_transcript, on_status=None, on_error=None, emit_frame_transcripts=False, hotwords=None):
        session, _ws = _build_stub(self.protocol, on_transcript, delay_ms=self.delay_ms, texts=self.texts)
        session._stub_ws = _ws  # type: ignore[attr-defined]
        self.sessions.append(session)
        self.callbacks.append((channel, on_transcript))
        return session


class _StubRegistry:
    def __init__(self, provider: _StubASRProvider) -> None:
        self.provider = provider

    def resolve_asr(self, settings, secrets):  # noqa: ANN001
        return self.provider

    def resolve_mock_asr_for_simulation(self):
        return self.provider


def _new_service(tmp_path, provider: Any, recorder: list[dict[str, Any]] | None = None) -> tuple[RealtimeService, MeetingRepository]:
    db = Database(tmp_path / "m21_be_003.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    settings_repo = SettingsRepository(db)
    svc = RealtimeService(
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=InMemorySecretStore(),
        provider_registry=_StubRegistry(provider),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
        usage_recorder=(lambda **kw: recorder.append(dict(kw))) if recorder is not None else None,
    )
    return svc, meeting_repo


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_real_temp_db_last_sentence_persisted_before_meeting_ended(tmp_path, protocol: str) -> None:
    async def _run() -> None:
        provider = _StubASRProvider(protocol, delay_ms=150)
        svc, meeting_repo = _new_service(tmp_path, provider)

        order: list[str] = []
        original_update = meeting_repo.update_meeting_status

        def _spy(meeting_id: str, **kwargs: Any):
            if kwargs.get("status") == "ended":
                order.append("meeting.ended")
            return original_update(meeting_id, **kwargs)

        meeting_repo.update_meeting_status = _spy  # type: ignore[method-assign]
        svc.set_event_sink(lambda event_type, payload: _append_event(order, event_type))
        svc.set_utterance_final_callback(lambda utt: _append_final(order, utt))

        await svc.handle_control(
            action="start", meeting_title="M21-BE-003", source_mode="mock", mic_enabled=False
        )
        meeting_id = svc._meeting_id
        assert meeting_id is not None
        await svc.handle_control(action="stop")

        meeting = meeting_repo.get_meeting(meeting_id)
        assert meeting is not None and meeting.status == "ended"
        utterances = meeting_repo.list_utterances(meeting_id)
        assert [u.text for u in utterances] == ["FINAL_DECISION"]
        assert order.index("transcript.final") < order.index("meeting.ended")
        assert order.index("utterance.final") < order.index("meeting.ended")
        assert svc._asr_sessions == {}

    asyncio.run(_run())


async def _append_event(order: list[str], event_type: str) -> None:
    if event_type == "transcript.final":
        order.append("transcript.final")


async def _append_final(order: list[str], _utt: Any) -> None:
    order.append("utterance.final")


# ---------------------------------------------------------------------------
# AC-2：无响应 / 服务端先断开 / 重复 stop / 暂停中停止 / 双路一侧失败
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_stop_with_no_response_returns_bounded_without_leftover_tasks(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, _ws = _build_stub(protocol, cb, delay_ms=1000, stop_drain_timeout_s=0.05)
        await session.start()
        started = time.perf_counter()
        await asyncio.wait_for(session.stop(), timeout=1.0)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        assert elapsed_ms < 500.0
        assert events == []
        assert session._recv_task is None
        assert session._reconnect_task is None

    asyncio.run(_run())


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_stop_after_server_disconnect_returns_without_hang(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, ws = _build_stub(protocol, cb, delay_ms=0, stop_drain_timeout_s=0.05)
        await session.start()
        ws.push(None)  # server closes the socket first
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        await asyncio.wait_for(session.stop(), timeout=1.0)
        assert (time.perf_counter() - started) * 1000.0 < 500.0
        assert session._recv_task is None
        assert session._reconnect_task is None

    asyncio.run(_run())


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_stop_is_idempotent(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, _ws = _build_stub(protocol, cb, delay_ms=5)
        await session.start()
        await asyncio.wait_for(session.stop(), timeout=2.0)
        await asyncio.wait_for(session.stop(), timeout=2.0)  # duplicate stop must not hang/throw
        assert [e.text for e in events] == ["FINAL_DECISION"]

    asyncio.run(_run())


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_stop_while_paused_still_receives_final(protocol: str) -> None:
    async def _run() -> None:
        events, cb = _collect_events()
        session, _ws = _build_stub(protocol, cb, delay_ms=150)
        await session.start()
        await session.pause()
        await asyncio.wait_for(session.stop(), timeout=2.0)
        assert [e.text for e in events] == ["FINAL_DECISION"]

    asyncio.run(_run())


class _BoomStopSession:
    """A session whose stop() raises — used for the two-channel one-side-failure case."""

    def __init__(self, channel: str) -> None:
        self._channel = channel
        self._status = "connected"
        self.stop_calls = 0
        self.sent_frames: list[bytes] = []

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
        self.sent_frames.append(pcm_frame)

    async def pause(self) -> None:
        self._status = "paused"

    async def resume(self) -> None:
        self._status = "connected"

    async def stop(self) -> None:
        self.stop_calls += 1
        raise RuntimeError("boom on one channel")


class _MixedProvider:
    """loopback: working protocol stub session; mic: stop() raises."""

    def __init__(self, protocol: str) -> None:
        self.protocol = protocol
        self.sessions: dict[str, Any] = {}

    @property
    def is_mock(self) -> bool:
        return True

    def create_session(self, *, channel: str, on_transcript, on_status=None, on_error=None, emit_frame_transcripts=False, hotwords=None):
        if channel == "mic":
            s = _BoomStopSession(channel)
            self.sessions[channel] = s
            return s
        session, _ws = _build_stub(self.protocol, on_transcript, delay_ms=150)
        self.sessions[channel] = session
        return session


def test_one_channel_stop_failure_does_not_block_other_channel(tmp_path) -> None:
    async def _run() -> None:
        provider = _MixedProvider("tencent")
        db = Database(tmp_path / "mixed.db")
        db.initialize()
        meeting_repo = MeetingRepository(db)
        svc = RealtimeService(
            meeting_repo=meeting_repo,
            settings_repo=SettingsRepository(db),
            secret_store=InMemorySecretStore(),
            provider_registry=_StubRegistry(provider),  # type: ignore[arg-type]
            audio_provider=MockAudioCaptureProvider(),
            feature_flags=FeatureFlags(),
            runtime_profile="development",
        )
        await svc.handle_control(action="start", meeting_title="mixed", source_mode="mock", mic_enabled=True)
        meeting_id = svc._meeting_id
        await svc.handle_control(action="stop")
        assert meeting_repo.get_meeting(meeting_id).status == "ended"
        assert [u.text for u in meeting_repo.list_utterances(meeting_id)] == ["FINAL_DECISION"]
        assert provider.sessions["mic"].stop_calls == 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-3：迟到旧回调隔离、单独关麦不影响远端、按通道用量
# ---------------------------------------------------------------------------


class _TrackingSession:
    def __init__(self, channel: str) -> None:
        self._channel = channel
        self._status = "connected"
        self.stop_calls = 0
        self.pause_calls = 0
        self.on_transcript: Any = None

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
        self.pause_calls += 1
        self._status = "paused"

    async def resume(self) -> None:
        self._status = "connected"

    async def stop(self) -> None:
        self.stop_calls += 1
        self._status = "closed"


class _TrackingProvider:
    def __init__(self) -> None:
        self.sessions: dict[str, _TrackingSession] = {}

    @property
    def is_mock(self) -> bool:
        return True

    def create_session(self, *, channel: str, on_transcript, on_status=None, on_error=None, emit_frame_transcripts=False, hotwords=None):
        s = _TrackingSession(channel)
        s.on_transcript = on_transcript
        s.on_status = on_status
        s.on_error = on_error
        self.sessions[channel] = s
        return s


def test_stale_transcript_callback_cannot_write_next_meeting(tmp_path) -> None:
    async def _run() -> None:
        provider = _TrackingProvider()
        svc, meeting_repo = _new_service(tmp_path, provider)
        await svc.handle_control(action="start", meeting_title="旧会", source_mode="mock", mic_enabled=False)
        old_session = provider.sessions["loopback"]
        old_cb = old_session.on_transcript

        await svc.handle_control(action="stop")
        await svc.handle_control(action="start", meeting_title="新会", source_mode="mock", mic_enabled=False)
        new_meeting_id = svc._meeting_id

        # 上一场旧会话的迟到回调（stop 之后才到）不能写进下一场
        await old_cb(
            ASRTranscriptEvent(
                channel="loopback",
                is_final=True,
                text="旧会迟到句",
                start_ms=0,
                end_ms=800,
                is_mock=True,
            )
        )
        assert meeting_repo.list_utterances(new_meeting_id) == []

    asyncio.run(_run())


def test_toggle_mic_off_does_not_stop_loopback(tmp_path) -> None:
    async def _run() -> None:
        provider = _TrackingProvider()
        svc, meeting_repo = _new_service(tmp_path, provider)
        await svc.handle_control(action="start", meeting_title="关麦", source_mode="mock", mic_enabled=True)
        loopback = provider.sessions["loopback"]
        mic = provider.sessions["mic"]
        await svc.handle_control(action="toggle_mic", mic_enabled=False)
        assert mic.stop_calls == 1
        assert loopback.stop_calls == 0
        assert set(svc._asr_sessions) == {"loopback"}

        await loopback.on_transcript(
            ASRTranscriptEvent(
                channel="loopback", is_final=True, text="远端还在说", start_ms=0, end_ms=800, is_mock=True
            )
        )
        assert [u.text for u in meeting_repo.list_utterances(svc._meeting_id)] == ["远端还在说"]

    asyncio.run(_run())


def test_normal_stop_keeps_per_channel_usage(tmp_path) -> None:
    async def _run() -> None:
        provider = _TrackingProvider()
        recorded: list[dict[str, Any]] = []
        svc, _meeting_repo = _new_service(tmp_path, provider, recorder=recorded)
        await svc.handle_control(action="start", meeting_title="用量", source_mode="mock", mic_enabled=True)
        await asyncio.sleep(0.02)
        for _ in range(3):
            await svc.ingest_pcm_frame("loopback", b"\x00" * 1280)
        await svc.ingest_pcm_frame("mic", b"\x00" * 1280)
        await svc.handle_control(action="stop")

        assert len(recorded) == 2
        by_audio = sorted(int(r["audio_ms"]) for r in recorded)
        assert by_audio == [40, 120]

    asyncio.run(_run())
