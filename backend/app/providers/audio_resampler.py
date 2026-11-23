"""PCM audio resampling, 40ms framing, RMS metering, and WAV/synthetic decoding.

Uses `soxr` and `numpy` to normalize arbitrary sample rates and channel layouts
into Meeting Copilot's canonical ASR format:
    16kHz / 16-bit signed little-endian / mono PCM, 40ms frames (640 samples = 1280 bytes).
"""

from __future__ import annotations

import io
import math
import wave
from dataclasses import dataclass

import numpy as np
import soxr

from app.core.errors import AppError, ErrorCode

TARGET_SAMPLE_RATE = 16000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH = 2  # int16 signed little-endian
FRAME_DURATION_MS = 40
FRAME_SAMPLES = TARGET_SAMPLE_RATE * FRAME_DURATION_MS // 1000  # 640 samples
FRAME_BYTES = FRAME_SAMPLES * TARGET_SAMPLE_WIDTH  # 1280 bytes


def compute_pcm_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS loudness in [0.0, 1.0] for 16-bit signed LE mono PCM."""
    usable = (len(pcm_bytes) // 2) * 2
    if usable <= 0:
        return 0.0
    samples = np.frombuffer(pcm_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0
    if samples.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(samples * samples)))
    if not math.isfinite(rms):
        return 0.0
    return round(min(1.0, max(0.0, rms)), 4)


def _decode_pcm_to_mono_float32(
    raw_bytes: bytes,
    *,
    channels: int,
    sample_width: int,
    is_float: bool = False,
) -> np.ndarray:
    """Decode raw interleaved PCM bytes into a 1D mono float32 array in [-1.0, 1.0]."""
    if channels < 1:
        raise ValueError(f"channels must be >= 1, got {channels}")
    frame_size = channels * sample_width
    usable_len = (len(raw_bytes) // frame_size) * frame_size
    if usable_len <= 0:
        return np.empty(0, dtype=np.float32)
    trimmed = raw_bytes[:usable_len]

    if is_float and sample_width == 4:
        arr = np.frombuffer(trimmed, dtype="<f4").astype(np.float32)
    elif sample_width == 1:
        arr = (np.frombuffer(trimmed, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sample_width == 2:
        arr = np.frombuffer(trimmed, dtype="<i2").astype(np.float32) / 32768.0
    elif sample_width == 3:
        raw_u8 = np.frombuffer(trimmed, dtype=np.uint8).reshape(-1, 3)
        packed = np.zeros((raw_u8.shape[0], 4), dtype=np.uint8)
        packed[:, :3] = raw_u8
        # Sign-extend bit 23 into the top byte
        packed[:, 3] = np.where((raw_u8[:, 2] & 0x80) != 0, 0xFF, 0x00)
        arr = packed.view("<i4").reshape(-1).astype(np.float32) / 8388608.0
    elif sample_width == 4:
        arr = np.frombuffer(trimmed, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported PCM sample_width={sample_width}")

    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1, dtype=np.float32)
    return np.ascontiguousarray(arr, dtype=np.float32)


def _float32_to_pcm16_bytes(samples: np.ndarray) -> bytes:
    """Quantize mono float32 samples in [-1.0, 1.0] to 16-bit signed LE PCM bytes."""
    if samples.size == 0:
        return b""
    clipped = np.clip(samples, -1.0, 1.0)
    int16_arr = np.rint(clipped * 32767.0).astype("<i2")
    return int16_arr.tobytes()


class PCMResamplerFramer:
    """Streaming resampler and fixed-40ms frame slicer powered by `soxr` + `numpy`."""

    def __init__(
        self,
        *,
        input_sample_rate: int,
        input_channels: int = 1,
        sample_width: int = 2,
        is_float: bool = False,
        target_sample_rate: int = TARGET_SAMPLE_RATE,
        frame_ms: int = FRAME_DURATION_MS,
        quality: str = "HQ",
    ) -> None:
        if input_sample_rate <= 0:
            raise ValueError(f"input_sample_rate must be > 0, got {input_sample_rate}")
        if input_channels < 1:
            raise ValueError(f"input_channels must be >= 1, got {input_channels}")
        if target_sample_rate <= 0:
            raise ValueError(f"target_sample_rate must be > 0, got {target_sample_rate}")

        self.input_sample_rate = input_sample_rate
        self.input_channels = input_channels
        self.sample_width = sample_width
        self.is_float = is_float
        self.target_sample_rate = target_sample_rate
        self.frame_ms = frame_ms
        self.frame_samples = target_sample_rate * frame_ms // 1000
        self.frame_bytes = self.frame_samples * TARGET_SAMPLE_WIDTH

        self._raw_remainder = bytearray()
        self._pcm_buffer = bytearray()
        self._stream: soxr.ResampleStream | None = (
            soxr.ResampleStream(
                input_sample_rate,
                target_sample_rate,
                1,
                dtype="float32",
                quality=quality,
            )
            if input_sample_rate != target_sample_rate
            else None
        )

    def push(self, raw_bytes: bytes) -> list[bytes]:
        """Feed arbitrary raw PCM bytes and return zero or more exact 40ms PCM frames."""
        if not raw_bytes:
            return []

        self._raw_remainder.extend(raw_bytes)
        in_frame_size = self.input_channels * self.sample_width
        usable = (len(self._raw_remainder) // in_frame_size) * in_frame_size
        if usable <= 0:
            return []

        chunk = bytes(self._raw_remainder[:usable])
        del self._raw_remainder[:usable]

        mono = _decode_pcm_to_mono_float32(
            chunk,
            channels=self.input_channels,
            sample_width=self.sample_width,
            is_float=self.is_float,
        )
        if mono.size == 0:
            return []

        if self._stream is not None:
            resampled = self._stream.resample_chunk(mono, last=False)
        else:
            resampled = mono

        self._pcm_buffer.extend(_float32_to_pcm16_bytes(resampled))
        return self._drain_full_frames()

    def flush(self, *, pad_final: bool = False) -> list[bytes]:
        """Drain any buffered resampler tail and optional zero-padded final 40ms frame."""
        if self._stream is not None:
            tail = self._stream.resample_chunk(np.empty(0, dtype=np.float32), last=True)
            if tail.size > 0:
                self._pcm_buffer.extend(_float32_to_pcm16_bytes(tail))

        frames = self._drain_full_frames()
        if pad_final and len(self._pcm_buffer) > 0:
            pad_len = self.frame_bytes - len(self._pcm_buffer)
            frames.append(bytes(self._pcm_buffer) + (b"\x00" * pad_len))
            self._pcm_buffer.clear()
        return frames

    def _drain_full_frames(self) -> list[bytes]:
        frames: list[bytes] = []
        while len(self._pcm_buffer) >= self.frame_bytes:
            frames.append(bytes(self._pcm_buffer[: self.frame_bytes]))
            del self._pcm_buffer[: self.frame_bytes]
        return frames


@dataclass(frozen=True)
class DecodedWavFrames:
    frames: list[bytes]
    duration_ms: int
    source_sample_rate: int
    source_channels: int
    source_sample_width: int


def resample_wav_bytes_to_frames(wav_bytes: bytes) -> DecodedWavFrames:
    """Decode PCM WAV bytes, resample via `soxr` + `numpy`, and slice into 40ms 16kHz mono frames."""
    if not wav_bytes or len(wav_bytes) < 44:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="Invalid or empty WAV audio file",
        )

    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            comp_type = wf.getcomptype()
            n_frames = wf.getnframes()
            raw_pcm = wf.readframes(n_frames)
    except (wave.Error, EOFError, OSError) as exc:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message=f"Unsupported or corrupted WAV file: {exc}",
        ) from exc

    if comp_type != "NONE":
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message=f"Compressed WAV format {comp_type!r} is not supported; use uncompressed PCM WAV",
        )
    if channels < 1 or sample_rate <= 0 or sample_width not in (1, 2, 3, 4):
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="Unsupported WAV audio parameters",
            details={
                "channels": channels,
                "sample_rate": sample_rate,
                "sample_width": sample_width,
            },
        )
    if not raw_pcm:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="WAV file contains zero audio samples",
        )

    mono = _decode_pcm_to_mono_float32(
        raw_pcm,
        channels=channels,
        sample_width=sample_width,
        is_float=False,
    )
    if mono.size == 0:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_AUDIO_FORMAT,
            status_code=400,
            message="WAV file contains zero usable PCM frames",
        )

    if sample_rate != TARGET_SAMPLE_RATE:
        resampled = soxr.resample(mono, sample_rate, TARGET_SAMPLE_RATE, quality="HQ")
    else:
        resampled = mono

    pcm16 = _float32_to_pcm16_bytes(resampled)
    frames: list[bytes] = []
    for offset in range(0, len(pcm16), FRAME_BYTES):
        chunk = pcm16[offset : offset + FRAME_BYTES]
        if len(chunk) < FRAME_BYTES:
            chunk = chunk + (b"\x00" * (FRAME_BYTES - len(chunk)))
        frames.append(chunk)

    duration_ms = len(frames) * FRAME_DURATION_MS
    return DecodedWavFrames(
        frames=frames,
        duration_ms=duration_ms,
        source_sample_rate=sample_rate,
        source_channels=channels,
        source_sample_width=sample_width,
    )


def synthesize_test_wave_frames(
    duration_ms: int,
    *,
    freq_hz: float = 440.0,
    amplitude: float = 0.25,
    source_sample_rate: int = 48000,
    source_channels: int = 2,
) -> list[bytes]:
    """Generate non-zero sine-wave PCM frames routed through the real `soxr` + `numpy` pipeline."""
    effective_ms = max(FRAME_DURATION_MS, int(duration_ms))
    target_frame_count = max(1, math.ceil(effective_ms / FRAME_DURATION_MS))
    total_ms = target_frame_count * FRAME_DURATION_MS
    n_samples = int(round(source_sample_rate * total_ms / 1000.0))

    t = np.arange(n_samples, dtype=np.float32) / float(source_sample_rate)
    wave_mono = (amplitude * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
    if source_channels > 1:
        interleaved = np.repeat(wave_mono[:, None], source_channels, axis=1).reshape(-1)
    else:
        interleaved = wave_mono

    raw_int16 = np.rint(np.clip(interleaved, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    framer = PCMResamplerFramer(
        input_sample_rate=source_sample_rate,
        input_channels=source_channels,
        sample_width=2,
    )
    frames = framer.push(raw_int16)
    frames.extend(framer.flush(pad_final=True))
    return frames[:target_frame_count] if len(frames) > target_frame_count else frames
