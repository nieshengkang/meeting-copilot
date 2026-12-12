"""M3 unit tests: PCM resampling/40ms framing, RMS, ring buffer, device retry, silence, echo dedup, Tencent WS v2 signing."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import math
import urllib.parse
import wave
from typing import Any

import numpy as np
import pytest

from app.core.errors import AppError, ErrorCode
from app.domain.realtime.dedup import EchoDeduplicator, normalize_utterance_text
from app.domain.realtime.silence import SilenceMonitor
from app.providers.audio_resampler import (
    FRAME_BYTES,
    FRAME_DURATION_MS,
    FRAME_SAMPLES,
    PCMResamplerFramer,
    compute_pcm_rms,
    resample_wav_bytes_to_frames,
    synthesize_test_wave_frames,
)
from app.providers.audio_wasapi import (
    DeviceCaptureWorker,
    WasapiAudioCaptureProvider,
    _OpenedAudioStream,
)
from app.providers.base import (
    DEFAULT_RING_BUFFER_MAX_FRAMES,
    ASRTranscriptEvent,
    BoundedPCMFrameBuffer,
)
from app.providers.tencent_asr import (
    TencentRealtimeASRSession,
    build_tencent_asr_ws_url,
)


def _make_pcm_wav_bytes(
    *,
    sample_rate: int = 48000,
    channels: int = 2,
    duration_ms: int = 2000,
    freq_hz: float = 440.0,
    amplitude: float = 0.5,
    sample_width: int = 2,
) -> bytes:
    n_samples = int(round(sample_rate * duration_ms / 1000.0))
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)
    mono = (amplitude * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    interleaved = np.repeat(mono[:, None], channels, axis=1).reshape(-1) if channels > 1 else mono

    if sample_width == 2:
        raw = np.rint(np.clip(interleaved, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    elif sample_width == 1:
        raw = np.rint((np.clip(interleaved, -1.0, 1.0) * 127.0) + 128.0).astype(np.uint8).tobytes()
    else:
        raise ValueError("helper supports sample_width 1 or 2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# AC-3: PCM Resampler, 40ms Frame Slicing & RMS
# ---------------------------------------------------------------------------


def test_resample_48khz_stereo_wav_to_16khz_mono_40ms_frames() -> None:
    wav_bytes = _make_pcm_wav_bytes(
        sample_rate=48000,
        channels=2,
        duration_ms=2000,
        freq_hz=440.0,
        amplitude=0.5,
    )
    decoded = resample_wav_bytes_to_frames(wav_bytes)
    assert decoded.source_sample_rate == 48000
    assert decoded.source_channels == 2
    assert len(decoded.frames) == 50  # 2000ms / 40ms
    assert decoded.duration_ms == 2000
    assert all(len(frame) == FRAME_BYTES for frame in decoded.frames)
    assert FRAME_SAMPLES == 640
    assert FRAME_BYTES == 1280

    # Middle frames should have RMS near 0.5 / sqrt(2) ~= 0.3536
    mid_rms = compute_pcm_rms(decoded.frames[25])
    assert 0.30 <= mid_rms <= 0.40


def test_streaming_resampler_framer_handles_irregular_chunk_boundaries() -> None:
    sample_rate = 44100
    channels = 2
    n_samples = sample_rate  # 1.0 second
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)
    mono = (0.4 * np.sin(2.0 * np.pi * 660.0 * t)).astype(np.float32)
    stereo = np.repeat(mono[:, None], channels, axis=1).reshape(-1)
    raw_bytes = np.rint(stereo * 32767.0).astype("<i2").tobytes()

    framer = PCMResamplerFramer(
        input_sample_rate=sample_rate,
        input_channels=channels,
        sample_width=2,
    )
    frames: list[bytes] = []
    # Push intentionally misaligned 501-byte chunks
    for offset in range(0, len(raw_bytes), 501):
        frames.extend(framer.push(raw_bytes[offset : offset + 501]))
    frames.extend(framer.flush(pad_final=True))

    assert 24 <= len(frames) <= 26
    assert all(len(f) == FRAME_BYTES for f in frames)
    assert compute_pcm_rms(frames[10]) > 0.2


def test_compute_pcm_rms_silence_and_sine_bounds() -> None:
    assert compute_pcm_rms(b"") == 0.0
    assert compute_pcm_rms(b"\x00" * FRAME_BYTES) == 0.0
    synth = synthesize_test_wave_frames(200, freq_hz=440.0, amplitude=0.3)
    assert len(synth) == 5
    assert all(len(f) == FRAME_BYTES for f in synth)
    assert any(compute_pcm_rms(f) > 0.1 for f in synth)


def test_resample_wav_rejects_invalid_bytes() -> None:
    with pytest.raises(AppError) as exc_info:
        resample_wav_bytes_to_frames(b"not a wav file at all" * 5)
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_AUDIO_FORMAT
    assert exc_info.value.status_code == 400


# ---------------------------------------------------------------------------
# AC-3: Device Capture Retry (3 times) & 60s Continuous Silence Monitor
# ---------------------------------------------------------------------------


def test_device_capture_worker_retries_3_times_then_degrades() -> None:
    attempts = 0
    errors: list[tuple[str, str, str]] = []

    def failing_opener(_ch: str, _dev: str) -> _OpenedAudioStream:
        nonlocal attempts
        attempts += 1
        raise OSError("Device unplugged")

    worker = DeviceCaptureWorker(
        channel="loopback",
        device_id="default",
        opener=failing_opener,
        on_frame=lambda _c, _f, _r: None,
        on_error=lambda c, code, msg: errors.append((c, code, msg)),
        max_retries=3,
        retry_delay_s=0.01,
    )
    worker.start()
    worker._thread.join(timeout=2.0)  # type: ignore[union-attr]

    assert attempts == 3
    assert worker.attempts_made == 3
    assert worker.failed_permanently is True
    assert len(errors) == 1
    assert errors[0][0] == "loopback"
    assert errors[0][1] == "AUDIO_DEVICE_UNAVAILABLE"


def test_device_capture_worker_recovers_on_third_attempt() -> None:
    attempts = 0
    received_frames: list[tuple[str, int, float]] = []
    errors: list[tuple[str, str, str]] = []
    pcm_chunk = synthesize_test_wave_frames(80, amplitude=0.3, source_sample_rate=16000, source_channels=1)
    payload_bytes = b"".join(pcm_chunk)
    served = False

    def flaky_opener(_ch: str, _dev: str) -> _OpenedAudioStream:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise OSError("Temporary busy device")

        def _read() -> bytes:
            nonlocal served
            if not served:
                served = True
                return payload_bytes
            return b""

        return _OpenedAudioStream(
            sample_rate=16000,
            channels=1,
            sample_width=2,
            read_chunk=_read,
            close=lambda: None,
        )

    worker = DeviceCaptureWorker(
        channel="mic",
        device_id="default",
        opener=flaky_opener,
        on_frame=lambda ch, frame, rms: received_frames.append((ch, len(frame), rms)),
        on_error=lambda c, code, msg: errors.append((c, code, msg)),
        max_retries=3,
        retry_delay_s=0.01,
    )
    worker.start()
    # Wait briefly for frames to flow then stop cleanly
    import time

    deadline = time.monotonic() + 2.0
    while len(received_frames) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    worker.stop()

    assert attempts == 3
    assert errors == []
    assert worker.failed_permanently is False
    assert len(received_frames) >= 2
    assert all(ch == "mic" and size == FRAME_BYTES and rms > 0.0 for ch, size, rms in received_frames)


def test_silence_monitor_60s_trigger_pause_and_recovery() -> None:
    monitor = SilenceMonitor(rms_threshold=0.005, silence_duration_ms=60_000)

    # 1499 silent frames = 59,960ms -> still False
    for _ in range(1499):
        assert monitor.observe(0.001, frame_duration_ms=FRAME_DURATION_MS, is_listening=True) is False
    assert monitor.accumulated_silent_ms == 59_960

    # Paused state must NOT advance silence timer
    assert monitor.observe(0.0, frame_duration_ms=FRAME_DURATION_MS, is_listening=False) is False
    assert monitor.warning is False

    # 1500th silent frame = 60,000ms -> triggers warning
    assert monitor.observe(0.002, frame_duration_ms=FRAME_DURATION_MS, is_listening=True) is True
    assert monitor.warning is True

    # Sound recovers (>= 0.005) -> warning resets to False immediately
    assert monitor.observe(0.05, frame_duration_ms=FRAME_DURATION_MS, is_listening=True) is False
    assert monitor.warning is False
    assert monitor.accumulated_silent_ms == 0


# ---------------------------------------------------------------------------
# AC-4: 30s Ring Buffer Overflow, Reconnect Replay & Tencent WS v2 Signing
# ---------------------------------------------------------------------------


def test_bounded_ring_buffer_evicts_oldest_above_750_frames() -> None:
    buf = BoundedPCMFrameBuffer()
    assert buf.max_frames == DEFAULT_RING_BUFFER_MAX_FRAMES == 750

    for idx in range(800):
        evicted = buf.push(idx.to_bytes(4, "little"))
        if idx < 750:
            assert evicted is False
        else:
            assert evicted is True

    assert len(buf) == 750
    assert buf.dropped_frames == 50

    drained = buf.drain()
    assert len(drained) == 750
    assert int.from_bytes(drained[0], "little") == 50
    assert int.from_bytes(drained[-1], "little") == 799
    assert len(buf) == 0


def test_tencent_asr_ws_v2_signature_and_url_construction() -> None:
    signed = build_tencent_asr_ws_url(
        app_id="1300123456",
        secret_id="AKID_TEST_UNIT_ID",
        secret_key="TEST_UNIT_SECRET_KEY",
        engine_model_type="16k_zh_large",
        voice_id="voice-unit-001",
        timestamp=1700000000,
        expired=1700086400,
        nonce=123456,
        hotword_id="hw_999",
    )

    assert signed.url.startswith("wss://asr.cloud.tencent.com/asr/v2/1300123456?")
    parsed = urllib.parse.urlparse(signed.url)
    assert parsed.scheme == "wss"
    assert parsed.netloc == "asr.cloud.tencent.com"
    assert parsed.path == "/asr/v2/1300123456"

    # Verify parameter sorting in canonical string
    keys_order = [pair.split("=", 1)[0] for pair in signed.canonical_string.split("?", 1)[1].split("&")]
    assert keys_order == sorted(keys_order)
    assert "signature" not in keys_order

    # Independently recompute HMAC-SHA1 signature
    expected_digest = hmac.new(
        b"TEST_UNIT_SECRET_KEY",
        signed.canonical_string.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    expected_b64 = base64.b64encode(expected_digest).decode("ascii")
    assert signed.signature == expected_b64
    assert f"&signature={urllib.parse.quote(expected_b64, safe='')}" in signed.url

    qs = urllib.parse.parse_qs(parsed.query)
    assert qs["secretid"] == ["AKID_TEST_UNIT_ID"]
    assert qs["engine_model_type"] == ["16k_zh_large"]
    assert qs["voice_format"] == ["1"]
    assert qs["needvad"] == ["1"]
    assert qs["voice_id"] == ["voice-unit-001"]
    assert qs["hotword_id"] == ["hw_999"]


def test_tencent_asr_ws_url_rejects_missing_credentials() -> None:
    with pytest.raises(AppError) as exc_info:
        build_tencent_asr_ws_url(app_id="", secret_id="id", secret_key="key")
    assert exc_info.value.code == ErrorCode.PROVIDER_NOT_CONFIGURED
    assert exc_info.value.status_code == 400


def test_tencent_realtime_asr_session_reconnects_and_replays_buffered_frames() -> None:
    class _FakeWS:
        def __init__(self, *, fail_on_send_index: int | None, incoming: list[str]) -> None:
            self.sent: list[bytes | str] = []
            self._fail_on_send_index = fail_on_send_index
            self._incoming: asyncio.Queue[str | None] = asyncio.Queue()
            for item in incoming:
                self._incoming.put_nowait(item)
            self.closed = False

        async def send(self, data: bytes | str) -> None:
            if self._fail_on_send_index is not None and len(self.sent) == self._fail_on_send_index:
                raise ConnectionError("simulated socket drop")
            self.sent.append(data)

        async def recv(self) -> str | None:
            return await self._incoming.get()

        async def close(self) -> None:
            self.closed = True
            self._incoming.put_nowait(None)

    async def _run() -> None:
        ws1 = _FakeWS(fail_on_send_index=1, incoming=[])
        ws2 = _FakeWS(
            fail_on_send_index=None,
            incoming=[
                json.dumps(
                    {
                        "code": 0,
                        "result": {
                            "slice_type": 1,
                            "voice_text_str": "积分过期",
                            "start_time": 100,
                            "end_time": 600,
                        },
                    }
                ),
                json.dumps(
                    {
                        "code": 0,
                        "result": {
                            "slice_type": 2,
                            "voice_text_str": "积分过期改为滚动12个月",
                            "start_time": 100,
                            "end_time": 1200,
                        },
                    }
                ),
            ],
        )
        sockets = [ws1, ws2]
        connect_urls: list[str] = []

        async def _connector(url: str) -> Any:
            connect_urls.append(url)
            return sockets.pop(0)

        events: list[ASRTranscriptEvent] = []
        statuses: list[str] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        async def _on_st(_ch: str, st: str) -> None:
            statuses.append(st)

        session = TencentRealtimeASRSession(
            channel="loopback",
            app_id="1300123456",
            secret_id="sid_test",
            secret_key="skey_test",
            on_transcript=_on_tr,
            on_status=_on_st,
            ws_connector=_connector,
            base_backoff_s=0.02,
            max_backoff_s=0.05,
        )

        await session.start()
        assert session.status == "connected"

        # Frame 0 succeeds on ws1
        await session.send_frame(b"frame-0")
        # Frame 1 triggers drop -> buffered and reconnect scheduled
        await session.send_frame(b"frame-1")
        # Frame 2 arrives while reconnecting -> buffered in FIFO order
        await session.send_frame(b"frame-2")

        # Wait for reconnect + buffer replay + ws2 transcript events
        for _ in range(50):
            if len(events) >= 2 and len(ws2.sent) >= 2:
                break
            await asyncio.sleep(0.02)

        await session.stop()

        assert len(connect_urls) == 2
        assert ws1.sent == [b"frame-0"]
        assert ws2.sent[:2] == [b"frame-1", b"frame-2"]
        assert any(isinstance(item, str) and '"end"' in item for item in ws2.sent)
        assert "reconnecting" in statuses
        assert len(events) == 2
        assert events[0].is_final is False and events[0].text == "积分过期"
        assert events[1].is_final is True and events[1].text == "积分过期改为滚动12个月"
        assert all(ev.is_mock is False for ev in events)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# M17-BE-003: Tencent ASR timeline anchoring across reconnect / resume / replay
# ---------------------------------------------------------------------------

_PCM_FRAME = b"\x00" * FRAME_BYTES  # 40ms @ 16kHz / 16bit / mono


def _tencent_result_message(text: str, start_ms: int, end_ms: int, *, is_final: bool = True) -> str:
    return json.dumps(
        {
            "code": 0,
            "result": {
                "slice_type": 2 if is_final else 1,
                "voice_text_str": text,
                "start_time": start_ms,
                "end_time": end_ms,
            },
        }
    )


class _ScriptedTencentWS:
    """Fake WS v2 socket that releases scripted results once N frames were sent."""

    def __init__(
        self,
        *,
        fail_on_send_index: int | None = None,
        results_after_sends: list[tuple[int, str]] | None = None,
    ) -> None:
        self.sent: list[bytes | str] = []
        self._fail_on_send_index = fail_on_send_index
        self._results = list(results_after_sends or [])
        self._incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed = False

    async def send(self, data: bytes | str) -> None:
        if self._fail_on_send_index is not None and len(self.sent) == self._fail_on_send_index:
            raise ConnectionError("simulated socket drop")
        self.sent.append(data)
        while self._results and len(self.sent) >= self._results[0][0]:
            _, message = self._results.pop(0)
            self._incoming.put_nowait(message)

    def release(self, message: str) -> None:
        """Deliver a server message without a preceding send (late / out-of-band result)."""
        self._incoming.put_nowait(message)

    async def recv(self) -> str | None:
        return await self._incoming.get()

    async def close(self) -> None:
        self.closed = True
        self._incoming.put_nowait(None)


async def _wait_until(predicate, *, timeout_s: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out waiting for condition")


def _make_tencent_session(
    *,
    on_transcript,
    ws_connector,
    ring_buffer_max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES,
) -> TencentRealtimeASRSession:
    return TencentRealtimeASRSession(
        channel="loopback",
        app_id="1300123456",
        secret_id="sid_test",
        secret_key="skey_test",
        on_transcript=on_transcript,
        ws_connector=ws_connector,
        ring_buffer_max_frames=ring_buffer_max_frames,
        base_backoff_s=0.01,
        max_backoff_s=0.02,
    )


def test_tencent_asr_reconnect_maps_results_onto_meeting_timeline() -> None:
    """New WS session restarts the engine clock at 0; results must stay on the meeting timeline."""

    async def _run() -> None:
        ws1 = _ScriptedTencentWS(
            fail_on_send_index=2,
            results_after_sends=[(2, _tencent_result_message("第一批", 0, 80))],
        )
        ws2 = _ScriptedTencentWS(
            results_after_sends=[(3, _tencent_result_message("第二批", 0, 120))],
        )
        sockets = [ws1, ws2]
        gate = asyncio.Event()

        async def _connector(url: str) -> Any:
            ws = sockets.pop(0)
            if ws is ws2:
                await gate.wait()
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)
        await _wait_until(lambda: len(events) >= 1)

        # Third frame drops the socket -> buffered with its timeline; next frames buffer too
        await session.send_frame(_PCM_FRAME, timeline_ms=1080)
        await session.send_frame(_PCM_FRAME, timeline_ms=1120)
        await session.send_frame(_PCM_FRAME, timeline_ms=1160)
        gate.set()
        await _wait_until(lambda: len(events) >= 2 and len(ws2.sent) >= 3)

        await session.stop()

        assert ws1.sent == [_PCM_FRAME, _PCM_FRAME]
        assert ws2.sent[:3] == [_PCM_FRAME, _PCM_FRAME, _PCM_FRAME]
        # Session 1: engine 0..80ms anchored at the first frame's timeline (1000)
        assert (events[0].start_ms, events[0].end_ms) == (1000, 1080)
        # Session 2 (engine clock restarts): the first replayed frame (1080) re-anchors the burst
        assert (events[1].start_ms, events[1].end_ms) == (1080, 1200)
        # Regression: timestamps used to reset to 0 after a reconnect
        assert events[1].start_ms != 0
        starts = [ev.start_ms for ev in events]
        assert starts == sorted(starts)

    asyncio.run(_run())


def test_tencent_asr_resume_reanchors_timeline_without_drift() -> None:
    """Frames during pause are dropped: the engine clock stops while the timeline advances."""

    async def _run() -> None:
        ws = _ScriptedTencentWS(
            results_after_sends=[
                (2, _tencent_result_message("暂停前", 0, 80)),
                (4, _tencent_result_message("恢复后", 80, 160)),
            ],
        )

        async def _connector(url: str) -> Any:
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)
        await _wait_until(lambda: len(events) >= 1)

        await session.pause()
        for timeline_ms in (1080, 1120, 1160, 1200):
            await session.send_frame(_PCM_FRAME, timeline_ms=timeline_ms)
        assert len(ws.sent) == 2  # paused frames are never sent

        await session.resume()
        await session.send_frame(_PCM_FRAME, timeline_ms=1240)
        await session.send_frame(_PCM_FRAME, timeline_ms=1280)
        await _wait_until(lambda: len(events) >= 2)

        await session.stop()

        assert [item for item in ws.sent if isinstance(item, bytes)] == [_PCM_FRAME] * 4
        assert (events[0].start_ms, events[0].end_ms) == (1000, 1080)
        # Engine clock stayed at 80ms while the timeline jumped to 1240 -> base = 1240 - 80
        assert (events[1].start_ms, events[1].end_ms) == (1240, 1320)
        assert events[1].start_ms >= events[0].end_ms

    asyncio.run(_run())


def test_tencent_asr_late_pre_pause_result_keeps_previous_anchor_after_resume() -> None:
    """A late result for pre-pause audio must keep the old anchor until the next frame re-anchors."""

    async def _run() -> None:
        ws = _ScriptedTencentWS(
            results_after_sends=[(3, _tencent_result_message("恢复后", 80, 160))],
        )

        async def _connector(url: str) -> Any:
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)
        await session.pause()
        await session.resume()

        # Late final for audio sent before the pause (engine 40..80ms), no new frame yet
        ws.release(_tencent_result_message("暂停前迟到", 40, 80))
        await _wait_until(lambda: len(events) >= 1)
        assert (events[0].start_ms, events[0].end_ms) == (1040, 1080)

        await session.send_frame(_PCM_FRAME, timeline_ms=1240)
        await session.send_frame(_PCM_FRAME, timeline_ms=1280)
        await _wait_until(lambda: len(events) >= 2)
        await session.stop()

        assert (events[1].start_ms, events[1].end_ms) == (1240, 1320)

    asyncio.run(_run())


def test_tencent_asr_replay_after_ring_buffer_overflow_anchors_on_first_surviving_frame() -> None:
    """Evicted frames leave a gap before the replay: the burst anchors on the first survivor."""

    async def _run() -> None:
        ws1 = _ScriptedTencentWS(fail_on_send_index=1)
        ws2 = _ScriptedTencentWS(results_after_sends=[(2, _tencent_result_message("补发", 0, 80))])
        sockets = [ws1, ws2]
        gate = asyncio.Event()

        async def _connector(url: str) -> Any:
            ws = sockets.pop(0)
            if ws is ws2:
                await gate.wait()
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(
            on_transcript=_on_tr,
            ws_connector=_connector,
            ring_buffer_max_frames=2,
        )

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)  # sent on ws1
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)  # drops ws1 -> buffered
        await session.send_frame(_PCM_FRAME, timeline_ms=1080)  # buffered
        await session.send_frame(_PCM_FRAME, timeline_ms=1120)  # buffered (evicts 1040)
        await session.send_frame(_PCM_FRAME, timeline_ms=1160)  # buffered (evicts 1080)
        assert session.ring_buffer.dropped_frames == 2

        gate.set()
        await _wait_until(lambda: len(events) >= 1 and len(ws2.sent) >= 2)
        await session.stop()

        assert ws2.sent[:2] == [_PCM_FRAME, _PCM_FRAME]
        # Survivors are 1120 / 1160 -> base 1120, engine 0..80ms -> 1120..1200 (not 1040 / 1080)
        assert (events[0].start_ms, events[0].end_ms) == (1120, 1200)

    asyncio.run(_run())


def test_tencent_asr_without_timeline_ms_keeps_engine_timestamps() -> None:
    """Legacy callers without `timeline_ms` keep the previous (engine-relative) behaviour."""

    async def _run() -> None:
        ws = _ScriptedTencentWS(results_after_sends=[(1, _tencent_result_message("无时间轴", 100, 600))])

        async def _connector(url: str) -> Any:
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME)
        await _wait_until(lambda: len(events) >= 1)
        await session.stop()

        assert (events[0].start_ms, events[0].end_ms) == (100, 600)

    asyncio.run(_run())


def test_tencent_asr_resume_during_reconnect_reanchors_after_replay() -> None:
    """Review H1: resume() while disconnected must re-anchor after the replay, not on the
    first (pre-pause) buffered frame."""

    async def _run() -> None:
        ws1 = _ScriptedTencentWS(
            fail_on_send_index=2,
            results_after_sends=[(2, _tencent_result_message("第一批", 0, 80))],
        )
        ws2 = _ScriptedTencentWS(
            results_after_sends=[(5, _tencent_result_message("恢复后", 120, 200))],
        )
        sockets = [ws1, ws2]
        gate = asyncio.Event()

        async def _connector(url: str) -> Any:
            ws = sockets.pop(0)
            if ws is ws2:
                await gate.wait()
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)
        await _wait_until(lambda: len(events) >= 1)

        # Socket drops; frames buffered while reconnecting (all before the pause)
        await session.send_frame(_PCM_FRAME, timeline_ms=1080)
        await session.send_frame(_PCM_FRAME, timeline_ms=1120)
        await session.send_frame(_PCM_FRAME, timeline_ms=1160)

        # pause -> resume while disconnected (ws is None -> reconnect path)
        await session.pause()
        await session.resume()

        gate.set()
        await _wait_until(lambda: len(ws2.sent) >= 3)
        # Post-resume frames arrive live after the replay (timeline jumped by the pause)
        await session.send_frame(_PCM_FRAME, timeline_ms=5000)
        await session.send_frame(_PCM_FRAME, timeline_ms=5040)
        await _wait_until(lambda: len(events) >= 2)
        await session.stop()

        assert (events[0].start_ms, events[0].end_ms) == (1000, 1080)
        # Regression: without preserving the resume intent these mapped to 1200..1280
        assert (events[1].start_ms, events[1].end_ms) == (5000, 5080)

    asyncio.run(_run())


def test_tencent_asr_resume_during_reconnect_reanchors_inside_replay() -> None:
    """Review H1 (buffered variant): post-resume frames that are still buffered when the
    reconnect completes must re-anchor inside the replay."""

    async def _run() -> None:
        ws1 = _ScriptedTencentWS(
            fail_on_send_index=2,
            results_after_sends=[(2, _tencent_result_message("第一批", 0, 80))],
        )
        ws2 = _ScriptedTencentWS(
            results_after_sends=[(5, _tencent_result_message("恢复后", 120, 200))],
        )
        sockets = [ws1, ws2]
        gate = asyncio.Event()

        async def _connector(url: str) -> Any:
            ws = sockets.pop(0)
            if ws is ws2:
                await gate.wait()
            return ws

        events: list[ASRTranscriptEvent] = []

        async def _on_tr(ev: ASRTranscriptEvent) -> None:
            events.append(ev)

        session = _make_tencent_session(on_transcript=_on_tr, ws_connector=_connector)

        await session.start()
        await session.send_frame(_PCM_FRAME, timeline_ms=1000)
        await session.send_frame(_PCM_FRAME, timeline_ms=1040)
        await _wait_until(lambda: len(events) >= 1)

        await session.send_frame(_PCM_FRAME, timeline_ms=1080)  # drops ws1 -> buffered
        await session.send_frame(_PCM_FRAME, timeline_ms=1120)  # buffered (pre-pause)
        await session.send_frame(_PCM_FRAME, timeline_ms=1160)  # buffered (pre-pause)

        await session.pause()
        await session.resume()
        # Post-resume frames are still buffered when the reconnect completes
        await session.send_frame(_PCM_FRAME, timeline_ms=5000)
        await session.send_frame(_PCM_FRAME, timeline_ms=5040)

        gate.set()
        await _wait_until(lambda: len(events) >= 2 and len(ws2.sent) >= 5)
        await session.stop()

        assert ws2.sent[:5] == [_PCM_FRAME] * 5
        assert (events[0].start_ms, events[0].end_ms) == (1000, 1080)
        # Replay 1080/1120/1160 anchors at 1080; the timeline gap at 5000 re-anchors mid-replay
        assert (events[1].start_ms, events[1].end_ms) == (5000, 5080)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# AC-4: Echo Text Deduplication Boundaries
# ---------------------------------------------------------------------------


def test_echo_deduplicator_similarity_containment_and_time_window() -> None:
    dedup = EchoDeduplicator(window_ms=3000, similarity_threshold=0.80, min_containment_len=4)
    assert normalize_utterance_text("  你好，World！123 ") == "你好world123"

    dedup.record_mic_final("这次积分过期改成滚动12个月。", ts_ms=1000)

    # 1. Identical text with different punctuation within 3000ms -> dropped
    assert dedup.is_echo_duplicate("这次积分过期改成滚动12个月！", ts_ms=2200) is True

    # 2. High similarity (>= 0.80) within 3000ms -> dropped
    assert dedup.is_echo_duplicate("这次积分过期改为滚动12个月", ts_ms=2500) is True

    # 3. Containment with shorter >= 4 chars within 3000ms -> dropped
    assert dedup.is_echo_duplicate("积分过期改成滚动", ts_ms=2800) is True

    # 4. Containment with shorter < 4 chars -> NOT dropped
    assert dedup.is_echo_duplicate("积分过期", ts_ms=2800) is True  # exactly 4 chars -> dropped
    assert dedup.is_echo_duplicate("积分改", ts_ms=2800) is False  # 3 chars < 4 -> kept

    # 5. Unrelated sentence within window -> NOT dropped
    assert dedup.is_echo_duplicate("那退款的时候扣减顺序怎么算", ts_ms=2900) is False

    # 6. Same text AFTER 3000ms window -> NOT dropped
    assert dedup.is_echo_duplicate("这次积分过期改成滚动12个月。", ts_ms=4500) is False


# ---------------------------------------------------------------------------
# AC-2: WASAPI Lazy Import Fallback & Enumeration
# ---------------------------------------------------------------------------


def test_wasapi_provider_falls_back_to_mock_when_unavailable() -> None:
    provider = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: None)
    inv = provider.list_device_inventory()
    assert inv.backend == "mock"
    assert inv.is_mock is True
    assert len(inv.outputs) == 1 and inv.outputs[0].id == "default"
    assert len(inv.inputs) == 1 and inv.inputs[0].id == "default"


def test_wasapi_provider_enumerates_real_wasapi_devices() -> None:
    class _FakePA:
        def get_host_api_info_by_type(self, _api_type: int) -> dict[str, Any]:
            return {"index": 2, "defaultOutputDevice": 1, "defaultInputDevice": 3}

        def get_device_count(self) -> int:
            return 4

        def get_device_info_by_index(self, idx: int) -> dict[str, Any]:
            devices = {
                0: {"index": 0, "hostApi": 0, "name": "MME Mic", "maxInputChannels": 1, "defaultSampleRate": 44100.0},
                1: {"index": 1, "hostApi": 2, "name": "Speakers (Realtek)", "maxInputChannels": 0, "defaultSampleRate": 48000.0},
                2: {"index": 2, "hostApi": 2, "name": "Speakers (Realtek) [Loopback]", "maxInputChannels": 2, "defaultSampleRate": 48000.0, "isLoopbackDevice": True},
                3: {"index": 3, "hostApi": 2, "name": "Microphone Array", "maxInputChannels": 1, "defaultSampleRate": 48000.0, "isLoopbackDevice": False},
            }
            return devices[idx]

        def terminate(self) -> None:
            return None

    class _FakePyAudioModule:
        paWASAPI = 13

        @staticmethod
        def PyAudio() -> _FakePA:
            return _FakePA()

    provider = WasapiAudioCaptureProvider(pyaudio_module_loader=lambda: _FakePyAudioModule)
    inv = provider.list_device_inventory()
    assert inv.backend == "wasapi"
    assert inv.is_mock is False
    assert inv.outputs[0].id == "default"
    assert inv.outputs[0].is_loopback is True
    assert any(d.id == "wasapi-loopback-2" and "Loopback" in d.name for d in inv.outputs)
    assert inv.inputs[0].id == "default"
    assert inv.inputs[0].is_loopback is False
    assert any(d.id == "wasapi-mic-3" and "Microphone Array" in d.name for d in inv.inputs)
