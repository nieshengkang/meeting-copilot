"""M16-BE-003 Spike — VAD gating feasibility prototype (experiment only).

This script is **not** product runtime code and **not** part of any gate. It answers, using
synthetic data and the product's own formulas only:

1. **Time mapping** — can per-frame ``timeline_ms`` build a piecewise "engine time -> meeting
   time" mapping that survives gated (dropped) frames, and what is the worst-case error?
2. **Parameter sizing** — pre-roll / hangover / keep-alive windows.
3. **Cost A/B** — ASR billed audio duration: full-frame sending vs gated sending.
4. **Fail-safe guards** — wall-clock drift detector and utterance-spans-gap detector.

Hard boundaries (see ``planning/issues/wave-16/M16-BE-003.md``):

* ``backend/app/**`` and ``frontend/**`` are untouched; nothing here is imported by the product.
* No audio is written to disk, no network calls, no secrets, no real provider sessions.
* No new third-party dependencies (stdlib + ``numpy`` only; the product's ``compute_pcm_rms``
  is imported read-only when available, with an identical local fallback).

Run (repository root)::

    python scripts/acceptance/vad_gating_spike.py
    python scripts/acceptance/vad_gating_spike.py --json <path>
    python scripts/acceptance/test_vad_gating_spike.py
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import random
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

FRAME_MS = 40
FRAME_BYTES = 1280  # 16 kHz / 16-bit / mono, 40 ms
BYTES_PER_MS = 32
DUMMY_FRAME = b"\x00" * FRAME_BYTES

# Reference ASR prices (CNY per billed audio hour), copied from CCR-008 (2026-12-11).
# Phase 2 must call ``app.domain.v1enh.usage.estimate_cost_cny`` instead of this local table
# (that module is owned by another Wave 16 worker and is deliberately not imported here).
ASR_CNY_PER_HOUR: dict[tuple[str, str], float] = {
    ("volcengine", "seedasr_twopass"): 1.00,
    ("dashscope", "paraformer-realtime-v2"): 0.864,
    ("dashscope", "qwen3-asr-flash-realtime"): 1.188,
    ("tencent", "16k_zh"): 3.20,
}

# Registry clamp for ``audio.asr_max_sentence_silence_ms`` (backend/app/providers/registry.py).
SENTENCE_SILENCE_MIN_MS = 250
SENTENCE_SILENCE_MAX_MS = 1200
DEFAULT_SENTENCE_SILENCE_MS = 500

# Product thresholds (backend/app/domain/realtime/silence.py, diarizer.py).
SILENCE_MONITOR_RMS = 0.005
DIARIZER_SPEECH_RMS = 0.006


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GateConfig:
    """Gate windows. ``hangover_ms`` must be >= the provider's sentence-end window."""

    preroll_ms: int = 300
    hangover_ms: int = 700
    keepalive_ms: int = 10_000
    frame_ms: int = FRAME_MS

    @property
    def preroll_frames(self) -> int:
        return max(0, math.ceil(self.preroll_ms / self.frame_ms))

    @property
    def hangover_frames(self) -> int:
        return max(1, math.ceil(self.hangover_ms / self.frame_ms))

    @property
    def keepalive_frames(self) -> int:
        return max(1, math.ceil(self.keepalive_ms / self.frame_ms))


def recommend_hangover_ms(
    max_sentence_silence_ms: int,
    *,
    margin_ms: int = 200,
    floor_ms: int = 600,
    cap_ms: int = 1500,
) -> int:
    """Hangover must exceed the provider's sentence-end window plus one frame and a margin.

    Why it matters: once the gate stops sending, the engine only ever "sees" the hangover
    (plus the next run's pre-roll) as silence. If that is shorter than the engine's endpoint
    window, the engine keeps the utterance open across the gated gap and merges two bursts.
    """

    effective = max(SENTENCE_SILENCE_MIN_MS, min(SENTENCE_SILENCE_MAX_MS, int(max_sentence_silence_ms)))
    return min(cap_ms, max(floor_ms, effective + margin_ms))


class SpeechGate:
    """Streaming gate deciding, for every 40 ms frame, whether it is sent to the ASR session.

    The gate wraps **only** ``ASRSession.send_frame``. Volume metering, the 60 s silence
    monitor, the 45 s diarization timeline and meeting duration keep receiving every frame.
    """

    def __init__(self, config: GateConfig | None = None) -> None:
        self._cfg = config or GateConfig()
        self._preroll: deque[tuple[int, bytes]] = deque(maxlen=self._cfg.preroll_frames)
        self._open = False
        self._silent_run = 0
        self._since_send = 0
        self.processed_frames = 0
        self.sent_frames = 0
        self.keepalive_frames = 0
        self.open_events = 0

    @property
    def config(self) -> GateConfig:
        return self._cfg

    @property
    def gated_frames(self) -> int:
        return self.processed_frames - self.sent_frames

    @property
    def sent_ms(self) -> int:
        return self.sent_frames * self._cfg.frame_ms

    @property
    def gated_ms(self) -> int:
        return self.gated_frames * self._cfg.frame_ms

    def process(self, timeline_ms: int, pcm_frame: bytes, *, is_speech: bool) -> list[tuple[int, bytes]]:
        """Return the frames to send now, in timeline order (may include pre-roll frames)."""

        self.processed_frames += 1
        out: list[tuple[int, bytes]] = []

        if is_speech:
            if not self._open:
                self._open = True
                self.open_events += 1
                while self._preroll:
                    out.append(self._preroll.popleft())
            self._silent_run = 0
            out.append((timeline_ms, pcm_frame))
        elif self._open:
            self._silent_run += 1
            if self._silent_run <= self._cfg.hangover_frames:
                out.append((timeline_ms, pcm_frame))
            else:
                self._open = False
                self._since_send = 0
                self._preroll.append((timeline_ms, pcm_frame))
        else:
            if self._since_send + 1 >= self._cfg.keepalive_frames:
                out.append((timeline_ms, pcm_frame))
                self.keepalive_frames += 1
                self._since_send = 0
            else:
                self._since_send += 1
                self._preroll.append((timeline_ms, pcm_frame))

        self.sent_frames += len(out)
        return out


# ---------------------------------------------------------------------------
# Engine time <-> meeting time mapping
# ---------------------------------------------------------------------------


@dataclass
class _Segment:
    """One contiguous run of sent frames."""

    engine_start: int
    meeting_start: int
    engine_len: int
    meeting_len: int


class EngineTimelineMapper:
    """Piecewise mapping between engine time and meeting timeline.

    * engine time = audio milliseconds actually sent since the session (re)connected;
    * meeting time = ``timeline_ms`` of the frame (unchanged by gating).

    One segment per contiguous run of sent frames; a gated gap starts a new segment. The
    whole history is kept, so late results (e.g. Volcengine second-pass finals) still map.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._segments: list[_Segment] = []
        self._engine_starts: list[int] = []
        self._meeting_starts: list[int] = []
        self._engine_ms = 0
        self._base_ms: int | None = None

    @property
    def engine_ms(self) -> int:
        return self._engine_ms

    @property
    def base_ms(self) -> int:
        return self._base_ms or 0

    @property
    def segments(self) -> Sequence[_Segment]:
        return tuple(self._segments)

    def record(self, frame_bytes: int, timeline_ms: int) -> None:
        duration = max(1, int(frame_bytes) // BYTES_PER_MS)
        timeline_ms = int(timeline_ms)
        if self._base_ms is None:
            self._base_ms = timeline_ms
        if self._segments:
            last = self._segments[-1]
            if timeline_ms == last.meeting_start + last.meeting_len:
                last.engine_len += duration
                last.meeting_len = timeline_ms + duration - last.meeting_start
            else:
                self._append(self._engine_ms, timeline_ms, duration)
        else:
            self._append(0, timeline_ms, duration)
        self._engine_ms += duration

    def _append(self, engine_start: int, meeting_start: int, duration: int) -> None:
        self._segments.append(_Segment(engine_start, meeting_start, duration, duration))
        self._engine_starts.append(engine_start)
        self._meeting_starts.append(meeting_start)

    def to_meeting(self, engine_ms: int) -> tuple[int, bool]:
        """Map engine-relative ms to meeting ms. Returns ``(value, clamped)``."""

        if not self._segments:
            return 0, True
        idx = bisect.bisect_right(self._engine_starts, int(engine_ms)) - 1
        if idx < 0:
            return self._segments[0].meeting_start, True
        seg = self._segments[idx]
        offset = int(engine_ms) - seg.engine_start
        if offset > seg.engine_len:
            return seg.meeting_start + seg.meeting_len, True
        return seg.meeting_start + offset, False

    def to_engine(self, meeting_ms: int) -> tuple[int, bool]:
        """Inverse mapping (diagnostics / forward simulation). Returns ``(value, clamped)``."""

        if not self._segments:
            return 0, True
        idx = bisect.bisect_right(self._meeting_starts, int(meeting_ms)) - 1
        if idx < 0:
            return self._segments[0].engine_start, True
        seg = self._segments[idx]
        offset = int(meeting_ms) - seg.meeting_start
        if offset >= seg.meeting_len:
            return seg.engine_start + seg.engine_len, True
        return seg.engine_start + offset, False

    def naive_to_meeting(self, engine_ms: int) -> int:
        """Current production behaviour: ``base_ms + engine_ms`` (drifts with every gated ms)."""

        return self.base_ms + int(engine_ms)

    def map_interval(
        self,
        engine_start: int,
        engine_end: int,
        *,
        snap_tolerance_ms: int = 600,
    ) -> tuple[int, int, dict[str, object]]:
        """Map one engine-time interval (utterance / word) to meeting time.

        The **end** anchors the segment (it is closest to "now" and least affected by engine
        look-ahead). A start that falls up to ``snap_tolerance_ms`` before that segment is
        snapped to the segment start instead of being attributed to the previous run, which
        bounds the error by the look-ahead instead of by the gated gap. A start further back
        is a real cross-gap interval and is reported through ``spans_gap_ms``.
        """

        flags: dict[str, object] = {"snapped_start": False, "tail_clamped": False, "spans_gap_ms": 0}
        if not self._segments:
            return 0, 0, flags

        lo = min(int(engine_start), int(engine_end))
        hi = max(int(engine_start), int(engine_end))

        idx_end = bisect.bisect_right(self._engine_starts, hi) - 1
        if idx_end < 0:
            idx_end = 0
        seg_end = self._segments[idx_end]
        off_end = hi - seg_end.engine_start
        if off_end > seg_end.engine_len:
            off_end = seg_end.engine_len
            flags["tail_clamped"] = True
        meeting_end = seg_end.meeting_start + off_end

        idx_start = bisect.bisect_right(self._engine_starts, lo) - 1
        if idx_start < 0:
            idx_start = 0
        if idx_start < idx_end:
            backward = seg_end.engine_start - lo
            if backward <= snap_tolerance_ms:
                meeting_start = seg_end.meeting_start
                flags["snapped_start"] = True
            else:
                seg_start = self._segments[idx_start]
                off_start = max(0, min(seg_start.engine_len, lo - seg_start.engine_start))
                meeting_start = seg_start.meeting_start + off_start
                flags["spans_gap_ms"] = self.spans_gap(lo, hi)
        else:
            off_start = max(0, min(seg_end.engine_len, lo - seg_end.engine_start))
            meeting_start = seg_end.meeting_start + off_start
        return meeting_start, meeting_end, flags

    def spans_gap(self, engine_start: int, engine_end: int) -> int:
        """Largest gated gap (meeting ms) crossed by an engine-time interval; 0 if none."""

        if len(self._segments) < 2:
            return 0
        lo = min(int(engine_start), int(engine_end))
        hi = max(int(engine_start), int(engine_end))
        first = max(0, bisect.bisect_right(self._engine_starts, lo) - 1)
        last = max(0, bisect.bisect_right(self._engine_starts, hi) - 1)
        if last <= first:
            return 0
        max_gap = 0
        for i in range(first, last):
            seg = self._segments[i]
            nxt = self._segments[i + 1]
            max_gap = max(max_gap, nxt.meeting_start - (seg.meeting_start + seg.meeting_len))
        return max_gap


# ---------------------------------------------------------------------------
# Synthetic meetings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MeetingProfile:
    name: str
    label: str
    burst_mean_ms: int
    burst_sigma: float
    gap_mean_ms: int
    gap_sigma: float


PROFILES: tuple[MeetingProfile, ...] = (
    MeetingProfile("review_discussion", "多人评审讨论", 3500, 0.6, 2000, 0.7),
    MeetingProfile("single_presenter", "单人讲解 + 偶尔提问", 25000, 0.5, 6000, 0.6),
    MeetingProfile("low_activity", "低活跃 / 旁听", 2500, 0.6, 9000, 0.7),
    MeetingProfile("rapid_backchannel", "高频附和 / 抢话", 1200, 0.5, 700, 0.5),
)


def _lognormal_ms(rng: random.Random, mean_ms: int, sigma: float, *, lo: int, hi: int) -> int:
    value = rng.lognormvariate(math.log(mean_ms), sigma)
    return int(max(lo, min(hi, value)))


def generate_pattern(
    duration_ms: int,
    profile: MeetingProfile,
    seed: int,
) -> tuple[list[bool], list[tuple[int, int]]]:
    """Return ``(per-frame speech flags, bursts as (start_ms, end_ms))``."""

    rng = random.Random(seed)
    total_frames = duration_ms // FRAME_MS
    flags = [False] * total_frames
    bursts: list[tuple[int, int]] = []
    idx = 0
    speaking = rng.random() < 0.5
    while idx < total_frames:
        if speaking:
            n = max(1, round(_lognormal_ms(rng, profile.burst_mean_ms, profile.burst_sigma, lo=200, hi=90_000) / FRAME_MS))
            end = min(total_frames, idx + n)
            for i in range(idx, end):
                flags[i] = True
            bursts.append((idx * FRAME_MS, end * FRAME_MS))
            idx = end
        else:
            n = max(1, round(_lognormal_ms(rng, profile.gap_mean_ms, profile.gap_sigma, lo=120, hi=180_000) / FRAME_MS))
            idx = min(total_frames, idx + n)
        speaking = not speaking
    return flags, bursts


def generate_words(bursts: Sequence[tuple[int, int]], seed: int) -> list[tuple[int, int]]:
    """Generate word intervals (meeting ms) inside speech bursts."""

    rng = random.Random(seed + 1)
    words: list[tuple[int, int]] = []
    for start, end in bursts:
        t = start + rng.randint(0, 80)
        while t + 120 <= end:
            w_end = min(end, t + rng.randint(150, 450))
            if w_end - t >= 120:
                words.append((t, w_end))
            t = w_end + rng.randint(0, 60)
    return words


# ---------------------------------------------------------------------------
# Simulations
# ---------------------------------------------------------------------------


@dataclass
class GateRun:
    flags: list[bool]
    sent_flags: list[bool]
    bursts: list[tuple[int, int]]
    gate: SpeechGate
    mapper: EngineTimelineMapper


def run_gate(flags: Sequence[bool], config: GateConfig) -> GateRun:
    gate = SpeechGate(config)
    mapper = EngineTimelineMapper()
    sent_flags = [False] * len(flags)
    for idx, is_speech in enumerate(flags):
        timeline_ms = idx * FRAME_MS
        for frame_tl, frame in gate.process(timeline_ms, DUMMY_FRAME, is_speech=is_speech):
            mapper.record(len(frame), frame_tl)
            sent_flags[frame_tl // FRAME_MS] = True
    return GateRun(list(flags), sent_flags, [], gate, mapper)


def _error_stats(errors: Sequence[int]) -> dict[str, float]:
    if not errors:
        return {"count": 0, "max_abs": 0, "mean_abs": 0.0, "p99_abs": 0}
    absolutes = sorted(abs(e) for e in errors)
    p99_idx = min(len(absolutes) - 1, int(math.ceil(0.99 * len(absolutes))) - 1)
    return {
        "count": len(errors),
        "max_abs": absolutes[-1],
        "mean_abs": round(sum(absolutes) / len(absolutes), 2),
        "p99_abs": absolutes[p99_idx],
    }


def evaluate_mapping(
    flags: Sequence[bool],
    bursts: Sequence[tuple[int, int]],
    config: GateConfig,
    *,
    jitter_ms: int = 0,
    lookahead_ms: int = 0,
    engine_clock: str = "audio",
    snap_tolerance_ms: int = 600,
    seed: int = 7,
) -> dict[str, object]:
    """Quantify timestamp error for mapper vs the current ``base + engine_ms`` behaviour.

    ``engine_clock="audio"``  — engine time advances only with audio actually sent (assumed).
    ``engine_clock="wall"``   — engine time advances with wall clock (gating invisible to it).
    """

    run = run_gate(flags, config)
    mapper = run.mapper
    rng = random.Random(seed)
    words = generate_words(bursts, seed)
    point_errors: list[int] = []
    interval_errors: list[int] = []
    naive_errors: list[int] = []
    clamped = 0
    gate_misses = 0
    snapped = 0
    spans = 0
    for start, end in words:
        if engine_clock == "audio":
            engine_start, miss_start = mapper.to_engine(start)
            engine_end, miss_end = mapper.to_engine(max(start, end - 1))
            if miss_start or miss_end:
                gate_misses += 1
        else:
            engine_start = start - mapper.base_ms
            engine_end = end - mapper.base_ms
        reported_start = engine_start - lookahead_ms
        reported_end = engine_end - lookahead_ms
        if jitter_ms > 0:
            reported_start += rng.randint(-jitter_ms, jitter_ms)
            reported_end += rng.randint(-jitter_ms, jitter_ms)

        mapped_point, was_clamped = mapper.to_meeting(reported_start)
        if was_clamped:
            clamped += 1
        point_errors.append(mapped_point - start)

        mapped_start, _mapped_end, interval_flags = mapper.map_interval(
            reported_start,
            reported_end,
            snap_tolerance_ms=snap_tolerance_ms,
        )
        interval_errors.append(mapped_start - start)
        if interval_flags["snapped_start"]:
            snapped += 1
        if interval_flags["spans_gap_ms"]:
            spans += 1

        naive_errors.append(mapper.naive_to_meeting(reported_start) - start)
    return {
        "words": len(words),
        "point": _error_stats(point_errors),
        "interval": _error_stats(interval_errors),
        "naive": _error_stats(naive_errors),
        "clamped": clamped,
        "snapped": snapped,
        "spans": spans,
        "gate_misses": gate_misses,
        "segments": len(mapper.segments),
        "sent_ms": run.gate.sent_ms,
        "gated_ms": run.gate.gated_ms,
    }


def evaluate_drift_detector(
    flags: Sequence[bool],
    bursts: Sequence[tuple[int, int]],
    config: GateConfig,
    *,
    engine_window_ms: int,
    receive_latency_ms: int = 200,
    threshold_ms: int = 1000,
) -> dict[str, object]:
    """Can we tell an audio-time engine from a wall-clock engine at runtime?

    For every finalized utterance compute ``drift = reported_end - engine_audio_ms_at_receipt``.
    Audio-time engines never drift positive; wall-clock engines drift by the gated duration.
    """

    run = run_gate(flags, config)
    mapper = run.mapper
    audio_drifts: list[int] = []
    wall_drifts: list[int] = []
    first_wall_alarm_ms: int | None = None
    for start, end in bursts:
        engine_end_audio, _ = mapper.to_engine(end)
        at_receipt = engine_end_audio + engine_window_ms + receive_latency_ms
        audio_drifts.append(engine_end_audio - at_receipt)
        wall_drift = (end - mapper.base_ms) - at_receipt
        wall_drifts.append(wall_drift)
        if first_wall_alarm_ms is None and wall_drift > threshold_ms:
            first_wall_alarm_ms = end
    return {
        "utterances": len(bursts),
        "audio_clock_drift_max": max(audio_drifts) if audio_drifts else 0,
        "audio_clock_drift_min": min(audio_drifts) if audio_drifts else 0,
        "wall_clock_drift_max": max(wall_drifts) if wall_drifts else 0,
        "wall_clock_alarm_at_meeting_ms": first_wall_alarm_ms,
    }


def evaluate_span_check(
    flags: Sequence[bool],
    bursts: Sequence[tuple[int, int]],
    config: GateConfig,
    *,
    engine_window_ms: int,
) -> dict[str, object]:
    """Detect utterances that the engine kept open across a gated gap (missed endpoint).

    The engine only sees ``min(real_gap, hangover + preroll)`` of silence between two bursts.
    If that is shorter than its endpoint window it merges them; the mapper then sees one
    utterance crossing a gated gap.
    """

    run = run_gate(flags, config)
    mapper = run.mapper
    sent = run.sent_flags
    groups: list[list[tuple[int, int]]] = []
    for burst in bursts:
        if groups:
            prev_end = groups[-1][-1][1]
            gap_frames = (burst[0] - prev_end) // FRAME_MS
            sent_silence = sum(1 for i in range(prev_end // FRAME_MS, burst[0] // FRAME_MS) if sent[i])
            effective_silence = sent_silence * FRAME_MS
            if effective_silence < engine_window_ms and gap_frames >= 0:
                groups[-1].append(burst)
                continue
        groups.append([burst])

    crossing = 0
    max_gap = 0
    for group in groups:
        e_start, _ = mapper.to_engine(group[0][0])
        e_end, _ = mapper.to_engine(max(group[0][0], group[-1][1] - 1))
        _ms, _me, interval_flags = mapper.map_interval(e_start, e_end, snap_tolerance_ms=0)
        gap = int(interval_flags["spans_gap_ms"])
        if gap > 0:
            crossing += 1
            max_gap = max(max_gap, gap)
    return {
        "utterances": len(groups),
        "merged_bursts": len(bursts) - len(groups),
        "crossing_gated_gap": crossing,
        "max_crossed_gap_ms": max_gap,
    }


def cost_ab(flags: Sequence[bool], config: GateConfig) -> dict[str, object]:
    run = run_gate(flags, config)
    timeline_ms = len(flags) * FRAME_MS
    sent_ms = run.gate.sent_ms
    saved_ms = timeline_ms - sent_ms
    row: dict[str, object] = {
        "timeline_ms": timeline_ms,
        "sent_ms": sent_ms,
        "saved_ms": saved_ms,
        "saved_pct": round(100.0 * saved_ms / timeline_ms, 2) if timeline_ms else 0.0,
        "open_events": run.gate.open_events,
        "keepalive_frames": run.gate.keepalive_frames,
        "segments": len(run.mapper.segments),
    }
    costs: dict[str, dict[str, float]] = {}
    for (provider, model), rate in ASR_CNY_PER_HOUR.items():
        full = (timeline_ms / 3_600_000.0) * rate
        gated = (sent_ms / 3_600_000.0) * rate
        costs[f"{provider}/{model}"] = {
            "full_cny": round(full, 4),
            "gated_cny": round(gated, 4),
            "saved_cny": round(full - gated, 4),
        }
    row["cost"] = costs
    return row


# ---------------------------------------------------------------------------
# RMS VAD realism on synthesized PCM (in memory only)
# ---------------------------------------------------------------------------


def _load_product_rms():  # pragma: no cover - environment dependent
    try:
        backend_dir = Path(__file__).resolve().parents[2] / "backend"
        if backend_dir.is_dir() and str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        from app.providers.audio_resampler import compute_pcm_rms  # type: ignore

        return compute_pcm_rms
    except Exception:
        return None


def _local_pcm_rms(pcm_bytes: bytes) -> float:
    import numpy as np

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


def synthesize_clip(
    flags: Sequence[bool],
    seed: int,
    *,
    speech_rms: float = 0.08,
    floor_rms: float = 0.0008,
    attack_ms: int = 80,
    release_ms: int = 120,
):
    """Synthesize 16 kHz int16 mono PCM for ``flags`` entirely in memory."""

    import numpy as np

    rng = np.random.default_rng(seed)
    samples_per_frame = FRAME_BYTES // 2
    total = len(flags) * samples_per_frame
    floor = rng.standard_normal(total).astype(np.float32) * floor_rms
    speech = rng.standard_normal(total).astype(np.float32) * speech_rms
    gain = np.zeros(total, dtype=np.float32)
    attack = max(1, attack_ms // FRAME_MS)
    release = max(1, release_ms // FRAME_MS)
    idx = 0
    n = len(flags)
    while idx < n:
        if not flags[idx]:
            idx += 1
            continue
        end = idx
        while end < n and flags[end]:
            end += 1
        for i in range(idx, end):
            g = min(1.0, (i - idx + 1) / attack, (end - i) / release)
            gain[i * samples_per_frame : (i + 1) * samples_per_frame] = max(0.0, g)
        idx = end
    mixed = np.clip(floor + speech * gain, -1.0, 1.0)
    return (mixed * 32767.0).astype("<i2")


def rms_vad_validation(
    flags: Sequence[bool],
    *,
    threshold: float,
    seed: int,
    speech_rms: float = 0.08,
) -> dict[str, object]:
    product_rms = _load_product_rms()
    rms_fn = product_rms or _local_pcm_rms
    pcm = synthesize_clip(flags, seed, speech_rms=speech_rms)
    samples_per_frame = FRAME_BYTES // 2
    detected: list[bool] = []
    for i in range(len(flags)):
        chunk = pcm[i * samples_per_frame : (i + 1) * samples_per_frame].tobytes()
        detected.append(rms_fn(chunk) >= threshold)

    true_speech = sum(1 for f in flags if f)
    hit = sum(1 for f, d in zip(flags, detected) if f and d)
    false_open = sum(1 for f, d in zip(flags, detected) if (not f) and d)
    onset_delays: list[int] = []
    tail_delays: list[int] = []
    idx = 0
    n = len(flags)
    while idx < n:
        if not flags[idx]:
            idx += 1
            continue
        end = idx
        while end < n and flags[end]:
            end += 1
        onset = 0
        while idx + onset < end and not detected[idx + onset]:
            onset += 1
        tail = 0
        while end - 1 - tail >= idx and not detected[end - 1 - tail]:
            tail += 1
        onset_delays.append(onset)
        tail_delays.append(tail)
        idx = end
    return {
        "rms_source": "product" if product_rms else "local",
        "threshold": threshold,
        "speech_rms": speech_rms,
        "frames": len(flags),
        "speech_frames": true_speech,
        "recall_pct": round(100.0 * hit / true_speech, 2) if true_speech else 0.0,
        "false_open_frames": false_open,
        "onset_delay_max_ms": (max(onset_delays) * FRAME_MS) if onset_delays else 0,
        "onset_delay_mean_ms": round(sum(onset_delays) / len(onset_delays) * FRAME_MS, 1) if onset_delays else 0.0,
        "tail_delay_max_ms": (max(tail_delays) * FRAME_MS) if tail_delays else 0,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def run_all(*, duration_min: int, seed: int, rms_minutes: int = 3) -> dict[str, object]:
    duration_ms = duration_min * 60_000
    default_cfg = GateConfig(preroll_ms=300, hangover_ms=recommend_hangover_ms(DEFAULT_SENTENCE_SILENCE_MS))
    metrics: dict[str, object] = {
        "seed": seed,
        "duration_min": duration_min,
        "default_config": {
            "preroll_ms": default_cfg.preroll_ms,
            "hangover_ms": default_cfg.hangover_ms,
            "keepalive_ms": default_cfg.keepalive_ms,
        },
        "hangover_recommendation": {
            str(value): recommend_hangover_ms(value)
            for value in (250, DEFAULT_SENTENCE_SILENCE_MS, 800, 1200)
        },
        "profiles": {},
        "parameter_sweep": {},
        "rms_vad": {},
    }

    for profile in PROFILES:
        flags, bursts = generate_pattern(duration_ms, profile, seed)
        speech_pct = round(100.0 * sum(flags) / len(flags), 2)
        entry: dict[str, object] = {
            "label": profile.label,
            "speech_pct": speech_pct,
            "bursts": len(bursts),
            "cost": cost_ab(flags, default_cfg),
            "mapping_audio_clock": evaluate_mapping(flags, bursts, default_cfg),
            "mapping_jitter_30ms": evaluate_mapping(flags, bursts, default_cfg, jitter_ms=30),
            "mapping_lookahead_200ms": evaluate_mapping(flags, bursts, default_cfg, lookahead_ms=200),
            "mapping_lookahead_500ms": evaluate_mapping(flags, bursts, default_cfg, lookahead_ms=500),
            "mapping_wall_clock": evaluate_mapping(flags, bursts, default_cfg, engine_clock="wall"),
            "drift": evaluate_drift_detector(flags, bursts, default_cfg, engine_window_ms=DEFAULT_SENTENCE_SILENCE_MS),
            "span_ok": evaluate_span_check(flags, bursts, default_cfg, engine_window_ms=DEFAULT_SENTENCE_SILENCE_MS),
            "span_server_window_2000": evaluate_span_check(flags, bursts, default_cfg, engine_window_ms=2000),
        }
        metrics["profiles"][profile.name] = entry

    flags, bursts = generate_pattern(duration_ms, PROFILES[0], seed)
    sweep: dict[str, object] = {}
    for preroll, hangover in ((0, 500), (160, 500), (300, 500), (300, 700), (300, 1200), (300, 1400), (600, 700)):
        cfg = GateConfig(preroll_ms=preroll, hangover_ms=hangover)
        key = f"pre{preroll}_hang{hangover}"
        sweep[key] = {
            "cost": cost_ab(flags, cfg),
            "mapping": evaluate_mapping(flags, bursts, cfg),
            "mapping_lookahead_200ms": evaluate_mapping(flags, bursts, cfg, lookahead_ms=200),
        }
    metrics["parameter_sweep"] = sweep

    rms_flags, _ = generate_pattern(rms_minutes * 60_000, PROFILES[0], seed + 99)
    for threshold in (0.003, SILENCE_MONITOR_RMS, DIARIZER_SPEECH_RMS):
        metrics["rms_vad"][f"threshold_{threshold}"] = rms_vad_validation(
            rms_flags, threshold=threshold, seed=seed + 5
        )
    for speech_rms in (0.002, 0.004, 0.008, 0.02):
        metrics["rms_vad"][f"speech_rms_{speech_rms}"] = rms_vad_validation(
            rms_flags, threshold=0.003, seed=seed + 5, speech_rms=speech_rms
        )
    return metrics


def _fmt_table(rows: Sequence[Sequence[object]]) -> str:
    header = rows[0]
    lines = ["| " + " | ".join(str(c) for c in header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    for row in rows[1:]:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def render_markdown(metrics: dict[str, object]) -> str:
    out: list[str] = []
    cfg = metrics["default_config"]
    out.append(
        f"默认门控参数：pre-roll {cfg['preroll_ms']} ms / hangover {cfg['hangover_ms']} ms / "
        f"keep-alive {cfg['keepalive_ms']} ms；合成会议 {metrics['duration_min']} 分钟，seed={metrics['seed']}"
    )
    out.append("")
    out.append("### 1. 费用 A/B（ASR 计费时长）")
    rows: list[list[object]] = [["画像", "语音占比", "全量送帧", "门控送帧", "节省", "开门次数", "keep-alive 帧"]]
    for name, entry in metrics["profiles"].items():
        cost = entry["cost"]
        rows.append(
            [
                f"{entry['label']} (`{name}`)",
                f"{entry['speech_pct']}%",
                f"{cost['timeline_ms'] / 1000:.0f} s",
                f"{cost['sent_ms'] / 1000:.0f} s",
                f"{cost['saved_pct']}%",
                cost["open_events"],
                cost["keepalive_frames"],
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append("### 2. 时间映射误差（音频时钟假设，毫秒）")
    rows = [
        [
            "画像",
            "词数",
            "区间映射 max|err|",
            "区间映射 p99",
            "区间映射 mean",
            "snapped",
            "点映射 max|err|",
            "naive max|err|",
            "naive mean",
        ]
    ]
    for name, entry in metrics["profiles"].items():
        m = entry["mapping_audio_clock"]
        rows.append(
            [
                entry["label"],
                m["words"],
                m["interval"]["max_abs"],
                m["interval"]["p99_abs"],
                m["interval"]["mean_abs"],
                m["snapped"],
                m["point"]["max_abs"],
                m["naive"]["max_abs"],
                m["naive"]["mean_abs"],
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append("### 3. 抖动 / 前视 / 墙钟引擎下的误差（review_discussion）")
    entry = metrics["profiles"]["review_discussion"]
    rows = [["场景", "区间映射 max|err|", "区间映射 p99", "snapped", "跨缺口", "点映射 max|err|", "naive max|err|"]]
    for key, label in (
        ("mapping_audio_clock", "音频时钟，无抖动"),
        ("mapping_jitter_30ms", "引擎时间戳抖动 ±30 ms"),
        ("mapping_lookahead_200ms", "引擎前视 200 ms"),
        ("mapping_lookahead_500ms", "引擎前视 500 ms"),
        ("mapping_wall_clock", "墙钟引擎（假设错误）"),
    ):
        m = entry[key]
        rows.append(
            [
                label,
                m["interval"]["max_abs"],
                m["interval"]["p99_abs"],
                m["snapped"],
                m["spans"],
                m["point"]["max_abs"],
                m["naive"]["max_abs"],
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append("### 4. 参数扫描（review_discussion）")
    rows = [["pre-roll / hangover", "节省", "区间映射 max|err|", "前视 200ms max|err|", "前视 200ms snapped"]]
    for key, item in metrics["parameter_sweep"].items():
        rows.append(
            [
                key,
                f"{item['cost']['saved_pct']}%",
                item["mapping"]["interval"]["max_abs"],
                item["mapping_lookahead_200ms"]["interval"]["max_abs"],
                item["mapping_lookahead_200ms"]["snapped"],
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append("### 5. 漂移检测与跨门控缺口检测")
    rows = [["画像", "音频时钟漂移范围", "墙钟漂移最大", "墙钟告警时刻", "正常窗口跨缺口", "服务器窗口 2000ms 时跨缺口", "最大跨越缺口"]]
    for name, entry in metrics["profiles"].items():
        drift = entry["drift"]
        rows.append(
            [
                entry["label"],
                f"{drift['audio_clock_drift_min']} ~ {drift['audio_clock_drift_max']} ms",
                f"{drift['wall_clock_drift_max']} ms",
                f"{drift['wall_clock_alarm_at_meeting_ms']} ms" if drift["wall_clock_alarm_at_meeting_ms"] is not None else "未触发",
                entry["span_ok"]["crossing_gated_gap"],
                entry["span_server_window_2000"]["crossing_gated_gap"],
                f"{entry['span_server_window_2000']['max_crossed_gap_ms']} ms",
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append("### 6. RMS VAD 真实性校验（合成 PCM，内存内）")
    rows = [["场景", "阈值", "语音 RMS", "召回", "误开帧", "起音延迟 max/mean", "尾音延迟 max"]]
    for key, item in metrics["rms_vad"].items():
        rows.append(
            [
                key,
                item["threshold"],
                item["speech_rms"],
                f"{item['recall_pct']}%",
                item["false_open_frames"],
                f"{item['onset_delay_max_ms']} / {item['onset_delay_mean_ms']} ms",
                f"{item['tail_delay_max_ms']} ms",
            ]
        )
    out.append(_fmt_table(rows))
    out.append("")
    out.append(f"RMS 来源：`{next(iter(metrics['rms_vad'].values()))['rms_source']}`")
    return "\n".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M16-BE-003 VAD gating spike (synthetic data only)")
    parser.add_argument("--duration-min", type=int, default=60, help="synthetic meeting length in minutes")
    parser.add_argument("--seed", type=int, default=20261212)
    parser.add_argument("--json", type=Path, default=None, help="optional path for raw metrics JSON")
    parser.add_argument("--markdown", type=Path, default=None, help="optional path for the Markdown summary")
    args = parser.parse_args(argv)

    metrics = run_all(duration_min=args.duration_min, seed=args.seed)
    markdown = render_markdown(metrics)
    print(markdown)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nmetrics written to {args.json}")
    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown + "\n", encoding="utf-8")
        print(f"markdown written to {args.markdown}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
