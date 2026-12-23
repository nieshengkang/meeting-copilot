"""Wave 21 M21-BE-009 — dual-channel audio backlog and bounded queue tests.

Synthetic only: controllable blocking ASR sessions (asyncio.Event), a fake
monotonic clock, temporary SQLite.  No real audio device, no network.
"""

from __future__ import annotations

import asyncio
import types
from typing import Any

import pytest

from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.realtime import service as realtime_service
from app.domain.realtime.service import RealtimeService
from app.providers.base import BoundedPCMFrameBuffer, DEFAULT_RING_BUFFER_MAX_FRAMES
from app.providers.mock import MockAudioCaptureProvider
from app.storage.database import Database
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository

FRAME_BYTES = 1280
MAX_FRAMES = DEFAULT_RING_BUFFER_MAX_FRAMES


def _frame(i: int) -> bytes:
    """A distinguishable 40ms PCM frame (1280 bytes = 16kHz/16bit/mono)."""
    return i.to_bytes(4, "little") * (FRAME_BYTES // 4)


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, ms: float) -> None:
        self.now += float(ms) / 1000.0


class _BlockingSession:
    """Duck-typed ASRSession whose send_frame can be paused on an asyncio.Event."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.is_mock = True
        self._status = "idle"
        self.block = False
        self.release = asyncio.Event()
        self.blocked = asyncio.Event()
        self.received: list[tuple[bytes, int | None]] = []
        self.active = 0
        self.max_active = 0
        self.fail_all = False
        self.ring_buffer = BoundedPCMFrameBuffer(max_frames=MAX_FRAMES)
        self.on_status = None
        self.on_error = None
        self.on_transcript = None

    @property
    def status(self) -> str:
        return self._status

    async def start(self) -> None:
        self._status = "connected"

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.block and not self.release.is_set():
                self.blocked.set()
                await self.release.wait()
            if self.fail_all:
                self.ring_buffer.push(pcm_frame, timeline_ms)
                return
            self.received.append((bytes(pcm_frame), timeline_ms))
        finally:
            self.active -= 1

    async def pause(self) -> None:
        self._status = "paused"

    async def resume(self) -> None:
        self._status = "connected"

    async def stop(self) -> None:
        self._status = "idle"

    def drain_ring_to_received(self) -> list[tuple[bytes, int | None]]:
        items = self.ring_buffer.drain_with_timeline()
        self.received.extend(items)
        return items


class _BlockingProvider:
    """Minimal ASRProvider-compatible object returning _BlockingSession objects."""

    def __init__(self) -> None:
        self.sessions: dict[str, _BlockingSession] = {}
        self.created: list[_BlockingSession] = []

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def provider_name(self) -> str:
        return "blocking-stub"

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
    ) -> _BlockingSession:
        session = _BlockingSession(channel)
        session.on_transcript = on_transcript
        session.on_status = on_status
        session.on_error = on_error
        self.sessions[channel] = session
        self.created.append(session)
        return session


class _StubRegistry:
    def __init__(self, provider: _BlockingProvider) -> None:
        self.provider = provider

    def resolve_asr(self, settings: Any, secrets: Any) -> _BlockingProvider:
        return self.provider

    def resolve_mock_asr_for_simulation(self) -> _BlockingProvider:
        return self.provider


def _new_service(tmp_path: Any, provider: _BlockingProvider | None = None) -> RealtimeService:
    db = Database(tmp_path / "m21_be_009.db")
    db.initialize()
    return RealtimeService(
        meeting_repo=MeetingRepository(db),
        settings_repo=SettingsRepository(db),
        secret_store=InMemorySecretStore(),
        provider_registry=_StubRegistry(provider or _BlockingProvider()),
        audio_provider=MockAudioCaptureProvider(),
        feature_flags=FeatureFlags(),
        runtime_profile="development",
    )


def _patch_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    clock = _FakeClock()
    monkeypatch.setattr(realtime_service, "time", types.SimpleNamespace(monotonic=clock))
    return clock


async def _wait_until(predicate: Any, attempts: int = 6000) -> None:
    for _ in range(attempts):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not reached within scheduling attempts")


def _stats(svc: RealtimeService, channel: str = "loopback") -> dict[str, float | int]:
    return svc.audio_queue_stats()[channel]


def _assert_reconciles(st: dict[str, float | int]) -> None:
    assert st["collected"] == st["sent"] + st["in_flight"] + st["queued"] + st["dropped"]


# ---------------------------------------------------------------------------
# AC-1 — 双路隔离：单路阻塞 1/10/35 秒，另一路继续；每路缓冲 ≤ 750 帧
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("blocked_ms", [1000, 10000, 35000])
def test_dual_channel_isolation_under_blocked_sender(tmp_path, monkeypatch, blocked_ms: int) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)
    n = blocked_ms // 40

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 isolation", source_mode="mock", mic_enabled=True
        )
        provider.sessions["loopback"].block = True
        for i in range(n):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            svc._on_worker_frame_threadsafe("mic", _frame(i), 0.0)
            await asyncio.sleep(0)
            clock.advance(40)

        await _wait_until(lambda: len(provider.sessions["mic"].received) == n)
        st = _stats(svc, "loopback")
        assert st["collected"] == n
        assert st["queued"] + st["in_flight"] <= MAX_FRAMES
        assert st["max_buffered"] <= MAX_FRAMES
        assert st["high_watermark"] <= MAX_FRAMES
        _assert_reconciles(st)

        # 另一通道没有被拖停：全部帧送达且时间轴连续推进
        mic_timelines = [t for _, t in provider.sessions["mic"].received]
        assert len(mic_timelines) == n
        assert mic_timelines == [i * 40 for i in range(n)]

        if blocked_ms < 35000:
            assert st["dropped"] == 0
            assert st["sent"] == 0
        else:
            assert st["dropped"] == n - MAX_FRAMES
            assert st["sent"] == 0

        provider.sessions["loopback"].release.set()
        await _wait_until(
            lambda: _stats(svc, "loopback")["queued"] == 0
            and _stats(svc, "loopback")["in_flight"] == 0
        )
        st2 = _stats(svc, "loopback")
        assert st2["sent"] == min(n, MAX_FRAMES)
        assert st2["dropped"] == max(0, n - MAX_FRAMES)
        assert st2["sent"] + st2["dropped"] == st2["collected"]
        _assert_reconciles(st2)

        got = provider.sessions["loopback"].received
        assert len(got) == min(n, MAX_FRAMES)
        assert len({bytes(f) for f, _ in got}) == len(got)  # 无重复
        tl = [t for _, t in got]
        assert tl == sorted(tl)
        assert tl[: min(n, MAX_FRAMES)] == [i * 40 for i in range(len(tl))]
        # 恢复后时间不压缩：继续送帧仍按原帧时间续接
        svc._on_worker_frame_threadsafe("loopback", _frame(9999), 0.0)
        await asyncio.sleep(0)
        await _wait_until(lambda: len(provider.sessions["loopback"].received) == min(n, MAX_FRAMES) + 1)
        assert provider.sessions["loopback"].received[-1][1] == n * 40

        await svc.handle_control(action="stop")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-1/AC-2 — 队列高水位、内存曲线、计数对账
# ---------------------------------------------------------------------------


def test_queue_high_watermark_memory_bound_and_accounting(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)
    n = 3000

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 high watermark", source_mode="mock", mic_enabled=True
        )
        sess = provider.sessions["loopback"]
        sess.block = True
        peak_occupancy = 0
        for i in range(n):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
            clock.advance(40)
            st = _stats(svc, "loopback")
            peak_occupancy = max(peak_occupancy, st["queued"] + st["in_flight"] + len(sess.ring_buffer))

        st = _stats(svc, "loopback")
        assert st["collected"] == n
        assert st["high_watermark"] <= MAX_FRAMES
        assert st["max_buffered"] <= MAX_FRAMES
        assert peak_occupancy <= MAX_FRAMES
        assert st["dropped"] == n - MAX_FRAMES
        # 内存曲线上界：750 帧 x 1280 B = 960,000 B（约 0.92 MiB）
        assert MAX_FRAMES * FRAME_BYTES == 960_000
        assert st["high_watermark"] * FRAME_BYTES <= MAX_FRAMES * FRAME_BYTES
        _assert_reconciles(st)

        sess.release.set()
        await _wait_until(
            lambda: _stats(svc, "loopback")["queued"] == 0
            and _stats(svc, "loopback")["in_flight"] == 0
        )
        st2 = _stats(svc, "loopback")
        assert st2["sent"] == MAX_FRAMES
        assert st2["dropped"] == n - MAX_FRAMES
        assert st2["sent"] + st2["dropped"] == n

        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_shared_budget_with_provider_reconnect_ring_buffer(tmp_path, monkeypatch) -> None:
    """Queue capacity and provider reconnect buffer share one 750-frame budget."""
    clock = _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 shared budget", source_mode="mock", mic_enabled=True
        )
        sess = provider.sessions["loopback"]
        sess.fail_all = True
        for i in range(600):
            sess.ring_buffer.push(b"seed-frame", i * 40)

        for i in range(500):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
            clock.advance(40)
            st = _stats(svc, "loopback")
            total = st["queued"] + st["in_flight"] + len(sess.ring_buffer)
            assert total <= MAX_FRAMES, f"total buffered exceeded 750: {total}"

        st = _stats(svc, "loopback")
        assert st["max_buffered"] <= MAX_FRAMES
        assert len(sess.ring_buffer) <= MAX_FRAMES
        assert st["collected"] == 500
        assert st["dropped"] == 500 - 150  # 600 seed + 150 accepted = 750 total
        _assert_reconciles(st)

        # 重连后既有 ring buffer 原样可重放（不丢失原时间）
        drained = sess.drain_ring_to_received()
        assert len(drained) == MAX_FRAMES
        assert all(t is not None for _, t in drained)

        await svc.handle_control(action="stop")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-2 — 正常无丢帧、无重复、按原帧时间；顺序消费（在途 ≤ 1）
# ---------------------------------------------------------------------------


def test_normal_path_no_loss_no_duplicate_and_sequential_consumer(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)
    n = 200

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 normal", source_mode="mock", mic_enabled=True
        )
        for i in range(n):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
            clock.advance(40)
        await _wait_until(lambda: len(provider.sessions["loopback"].received) == n)

        st = _stats(svc, "loopback")
        assert st["collected"] == n
        assert st["sent"] == n
        assert st["dropped"] == 0
        assert st["in_flight"] == 0 and st["queued"] == 0
        got = provider.sessions["loopback"].received
        assert [bytes(f) for f, _ in got] == [_frame(i) for i in range(n)]
        assert [t for _, t in got] == [i * 40 for i in range(n)]
        assert provider.sessions["loopback"].max_active == 1  # 顺序消费者：同一时刻至多 1 个在途

        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_blocked_sender_does_not_create_task_per_frame(tmp_path, monkeypatch) -> None:
    """Before the fix, every worker frame called asyncio.create_task; now task count stays flat."""
    _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 no fan-out", source_mode="mock", mic_enabled=True
        )
        provider.sessions["loopback"].block = True
        baseline = len(asyncio.all_tasks())
        for i in range(400):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
        active = [t for t in asyncio.all_tasks() if not t.done()]
        assert len(active) <= baseline + 5, f"task count grew by {len(active) - baseline}"
        consumer_tasks = [t for t in active if "audio-ingress" in (t.get_name() or "")]
        assert len(consumer_tasks) == 2  # loopback + mic 各一个
        await svc.handle_control(action="stop")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-3 — 暂停恢复 / 停止期间积压 / 20 次开关麦：无遗留消费者、回调或落盘
# ---------------------------------------------------------------------------


def test_pause_resume_reclaims_and_recreates_consumers(tmp_path, monkeypatch) -> None:
    clock = _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 pause", source_mode="mock", mic_enabled=True
        )
        sess = provider.sessions["loopback"]
        sess.block = True
        for i in range(300):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
            clock.advance(40)
        assert _stats(svc, "loopback")["queued"] > 0

        await svc.handle_control(action="pause")
        assert svc._audio_ingress == {}
        assert not [t for t in asyncio.all_tasks() if "audio-ingress" in (t.get_name() or "") and not t.done()]
        st = _stats(svc, "loopback")
        assert st["queued"] == 0 and st["in_flight"] == 0
        _assert_reconciles(st)

        # 暂停期间 worker 回调不得重新建消费者
        before = _stats(svc, "loopback")["collected"]
        svc._on_worker_frame_threadsafe("loopback", _frame(1), 0.0)
        await asyncio.sleep(0)
        assert _stats(svc, "loopback")["collected"] == before

        sess.block = False
        await svc.handle_control(action="resume")
        assert "loopback" in svc._audio_ingress
        svc._on_worker_frame_threadsafe("loopback", _frame(777), 0.0)
        await asyncio.sleep(0)
        await _wait_until(
            lambda: bool(provider.sessions["loopback"].received)
            and provider.sessions["loopback"].received[-1][0] == _frame(777)
        )
        await svc.handle_control(action="stop")

    asyncio.run(_run())


def test_stop_during_backlog_reclaims_consumers_and_all_tasks(tmp_path, monkeypatch) -> None:
    _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 stop backlog", source_mode="mock", mic_enabled=True
        )
        sess = provider.sessions["loopback"]
        sess.block = True
        for i in range(800):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
        assert _stats(svc, "loopback")["queued"] > 0

        await asyncio.wait_for(svc.handle_control(action="stop"), timeout=2.0)
        assert svc._audio_ingress == {}
        assert not [t for t in asyncio.all_tasks() if "audio-ingress" in (t.get_name() or "") and not t.done()]
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        assert pending == []
        st = _stats(svc, "loopback")
        assert st["queued"] == 0 and st["in_flight"] == 0
        _assert_reconciles(st)
        assert st["collected"] == 800

        files = [p for p in tmp_path.rglob("*") if p.is_file() and p.suffix in {".wav", ".pcm", ".raw"}]
        assert files == []

    asyncio.run(_run())


def test_twenty_mic_toggles_leave_no_consumer_callback_or_audio_file(tmp_path, monkeypatch) -> None:
    _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 toggle", source_mode="mock", mic_enabled=True
        )
        for i in range(20):
            await svc.handle_control(action="toggle_mic", mic_enabled=False)
            assert "mic" not in svc._audio_ingress
            assert not [t for t in asyncio.all_tasks() if "audio-ingress-mic" in (t.get_name() or "") and not t.done()]
            await svc.handle_control(action="toggle_mic", mic_enabled=True)
            assert "mic" in svc._audio_ingress
            svc._on_worker_frame_threadsafe("mic", _frame(i), 0.0)
            await asyncio.sleep(0)
        assert len(provider.created) >= 2 + 20  # initial loopback + initial mic + 20 mic rebuilds
        await svc.handle_control(action="stop")
        assert svc._audio_ingress == {}
        assert not [t for t in asyncio.all_tasks() if "audio-ingress" in (t.get_name() or "") and not t.done()]
        files = [p for p in tmp_path.rglob("*") if p.is_file() and p.suffix in {".wav", ".pcm", ".raw"}]
        assert files == []

    asyncio.run(_run())


def test_consumer_survives_handler_exception_and_still_reconciles(tmp_path, monkeypatch) -> None:
    """A raise inside the consumer must not leave a zombie task; later frames still flow."""
    _patch_clock(monkeypatch)
    provider = _BlockingProvider()
    svc = _new_service(tmp_path, provider)

    async def _run() -> None:
        await svc.handle_control(
            action="start", meeting_title="M21-BE-009 exception", source_mode="mock", mic_enabled=True
        )
        sess = provider.sessions["loopback"]
        orig = sess.send_frame

        async def boom(pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
            if bytes(pcm_frame) == _frame(0):
                raise ValueError("synthetic send failure")
            await orig(pcm_frame, timeline_ms=timeline_ms)

        sess.send_frame = boom  # type: ignore[method-assign]
        for i in range(3):
            svc._on_worker_frame_threadsafe("loopback", _frame(i), 0.0)
            await asyncio.sleep(0)
        await _wait_until(lambda: len(sess.received) == 2)
        st = _stats(svc, "loopback")
        assert st["collected"] == 3 and st["sent"] == 2 and st["dropped"] == 1
        _assert_reconciles(st)
        await svc.handle_control(action="stop")

    asyncio.run(_run())
