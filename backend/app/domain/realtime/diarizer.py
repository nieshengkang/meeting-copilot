"""In-memory 45s audio timeline and online CAM++ speaker clustering.

Architectural boundary:
- Pure realtime domain module. It may use `app.providers.*` and `app.storage.*`;
  it must never import another `app.domain.*` subpackage or `app.api.*`.
- Raw PCM only lives in the bounded in-memory buffer and is cleared on pause/stop.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from collections import deque
import logging
import math
import uuid
from typing import Sequence

import numpy as np

from app.providers.base import (
    ASRTranscriptEvent,
    ASRWordTiming,
    SpeakerDiarizationProvider,
)
from app.storage.meeting_repo import MeetingRepository, SPEAKER_COLOR_PALETTE, SpeakerRecord

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
FRAME_DURATION_MS = 40
BYTES_PER_MS = SAMPLE_RATE * BYTES_PER_SAMPLE // 1000  # 32 bytes per millisecond

DEFAULT_TIMELINE_SECONDS = 45
DEFAULT_MATCH_THRESHOLD = 0.54
DEFAULT_NEW_SPEAKER_DELTA = 0.08
DEFAULT_MIN_UTTERANCE_MS = 1000
DEFAULT_SEGMENTATION_MIN_MS = 1800
SHORT_MATCH_FLOOR = 0.60
SHORT_MATCH_DELTA = 0.06
SHORT_RESPONSE_MAX_GAP_MS = 800
EMA_ALPHA = 0.25
SILENCE_RMS_THRESHOLD = 0.006


def _make_speaker_id() -> str:
    return f"spk_{uuid.uuid4().hex[:12]}"


def _normalize_vector(vector: np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vector, dtype=np.float32).reshape(-1)
    if arr.size != 192 or not np.all(np.isfinite(arr)):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return None
    return (arr / norm).astype(np.float32)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.clip(np.dot(a, b), -1.0, 1.0))


def _embedding_to_blob(embedding: np.ndarray | None) -> bytes | None:
    """Serialize a 192-d vector as L2-normalized little-endian float32 (768 bytes).

    Returns `None` for missing, wrong-sized, non-finite, or zero-norm vectors so
    callers never persist anything but a valid voiceprint (CCR-018).
    """
    if embedding is None:
        return None
    normalized = _normalize_vector(embedding)
    if normalized is None:
        return None
    return np.asarray(normalized, dtype="<f4").tobytes()


def _word_text(word: ASRWordTiming) -> str:
    text = word.text.strip()
    punct = (word.punctuation or "").strip()
    if not punct:
        return text
    if text.endswith(punct):
        return text
    return f"{text}{punct}"


def _pcm_rms(pcm: bytes) -> float:
    usable = len(pcm) - (len(pcm) % BYTES_PER_SAMPLE)
    if usable <= 0:
        return 0.0
    samples = np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32) / 32768.0
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples))))


def _effective_speech_ms(pcm: bytes) -> int:
    frame_bytes = FRAME_DURATION_MS * BYTES_PER_MS
    active_frames = 0
    total_frames = 0
    for offset in range(0, len(pcm), frame_bytes):
        frame = pcm[offset : offset + frame_bytes]
        if len(frame) < frame_bytes // 2:
            continue
        total_frames += 1
        if _pcm_rms(frame) >= SILENCE_RMS_THRESHOLD:
            active_frames += 1
    if total_frames == 0:
        return 0
    estimate = active_frames * FRAME_DURATION_MS
    if active_frames == 0:
        # Keep a small floor so pure tonal/synthetic test audio still gets classified.
        return min(200, total_frames * FRAME_DURATION_MS)
    return max(FRAME_DURATION_MS, min(len(pcm) // BYTES_PER_MS, estimate))


@dataclass(frozen=True)
class DiarizedChunk:
    text: str
    start_ms: int
    end_ms: int
    speaker_id: str
    speaker_name: str
    speaker_color: str
    speaker_confidence: float
    # Optional 192-d voiceprint vector (768 bytes, no audio) for Schema v7 persistence.
    embedding: bytes | None = None


class AudioTimelineRingBuffer:
    """Bounded in-memory PCM timeline (default 45s ≈ 1.44 MB for 16k/mono/s16le)."""

    def __init__(
        self,
        *,
        max_seconds: float = DEFAULT_TIMELINE_SECONDS,
        sample_rate: int = SAMPLE_RATE,
        bytes_per_sample: int = BYTES_PER_SAMPLE,
    ) -> None:
        max_bytes = max(1, int(max_seconds * sample_rate * bytes_per_sample))
        self._max_bytes = max_bytes
        self._frames: deque[tuple[int, bytes]] = deque()
        self._total_bytes = 0

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    @property
    def is_empty(self) -> bool:
        return not self._frames

    def append(self, timeline_ms: int, pcm_frame: bytes) -> None:
        if not pcm_frame:
            return
        if not self._frames:
            self._frames.append((max(0, int(timeline_ms)), pcm_frame))
            self._total_bytes = len(pcm_frame)
            return
        last_timeline, last_frame = self._frames[-1]
        if timeline_ms == last_timeline:
            merged = last_frame + pcm_frame
            self._frames[-1] = (last_timeline, merged)
            self._total_bytes += len(pcm_frame)
        else:
            self._frames.append((max(0, int(timeline_ms)), pcm_frame))
            self._total_bytes += len(pcm_frame)
        while self._total_bytes > self._max_bytes and self._frames:
            _, evicted = self._frames.popleft()
            self._total_bytes -= len(evicted)

    def clear(self) -> None:
        self._frames.clear()
        self._total_bytes = 0

    def available_range(self) -> tuple[int, int] | None:
        if not self._frames:
            return None
        start = self._frames[0][0]
        end_timeline, end_frame = self._frames[-1]
        end = end_timeline + len(end_frame) // BYTES_PER_MS
        return start, end

    def slice_pcm(self, start_ms: int, end_ms: int) -> bytes:
        """Slice PCM by meeting timeline without ever writing it to disk."""
        start = max(0, int(start_ms))
        end = max(start, int(end_ms))
        if end <= start or not self._frames:
            return b""
        pieces: list[bytes] = []
        for timeline_ms, frame in self._frames:
            frame_duration_ms = len(frame) // BYTES_PER_MS
            frame_end = timeline_ms + frame_duration_ms
            if frame_end <= start or timeline_ms >= end:
                continue
            local_start_ms = max(0, start - timeline_ms)
            local_end_ms = min(frame_duration_ms, end - timeline_ms)
            byte_start = local_start_ms * BYTES_PER_MS
            byte_end = local_end_ms * BYTES_PER_MS
            if byte_end > byte_start:
                pieces.append(frame[byte_start:byte_end])
        return b"".join(pieces)


@dataclass
class _SpeakerState:
    last_speaker_id: str | None = None
    last_turn_was_question: bool = False
    last_turn_end_ms: int = 0
    last_question_speaker_id: str | None = None
    last_question_end_ms: int = 0
    last_non_question_speaker_id: str | None = None
    recent_speaker_ids: list[str] = field(default_factory=list)


class SpeakerDiarizer:
    """Sentence-level turn splitting + dual-threshold online clustering."""

    def __init__(
        self,
        *,
        meeting_repo: MeetingRepository,
        timeline: AudioTimelineRingBuffer | None = None,
        provider: SpeakerDiarizationProvider | None = None,
        enabled: bool = True,
        match_threshold: float = DEFAULT_MATCH_THRESHOLD,
    ) -> None:
        self._meeting_repo = meeting_repo
        self._timeline = timeline or AudioTimelineRingBuffer()
        self._provider = provider
        self._enabled = bool(enabled)
        self._match_threshold = self._clamp_threshold(match_threshold)
        self._states: dict[str, _SpeakerState] = {}

    @staticmethod
    def _clamp_threshold(value: float) -> float:
        return max(0.40, min(0.75, float(value)))

    @property
    def timeline(self) -> AudioTimelineRingBuffer:
        return self._timeline

    @property
    def provider(self) -> SpeakerDiarizationProvider | None:
        return self._provider

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def match_threshold(self) -> float:
        return self._match_threshold

    @property
    def new_speaker_threshold(self) -> float:
        return max(0.38, self._match_threshold - DEFAULT_NEW_SPEAKER_DELTA)

    @property
    def backend_name(self) -> str:
        if not self._enabled:
            return "disabled"
        if self._provider is None or not self._provider.is_available:
            return "unavailable"
        return self._provider.backend_name

    def configure(
        self,
        *,
        enabled: bool,
        match_threshold: float,
        provider: SpeakerDiarizationProvider | None = None,
    ) -> None:
        self._enabled = bool(enabled)
        self._match_threshold = self._clamp_threshold(match_threshold)
        if provider is not None:
            self._provider = provider

    def reset_meeting(self, meeting_id: str | None = None) -> None:
        self._timeline.clear()
        if meeting_id is None:
            self._states.clear()
        else:
            self._states.pop(meeting_id, None)

    def clear_audio(self) -> None:
        self._timeline.clear()

    def _get_state(self, meeting_id: str) -> _SpeakerState:
        state = self._states.get(meeting_id)
        if state is None:
            state = _SpeakerState()
            self._states[meeting_id] = state
        return state

    def _default_other(self) -> SpeakerRecord:
        return self._meeting_repo.get_speaker_for_channel("loopback")

    def _fallback_single(self, event: ASRTranscriptEvent) -> list[DiarizedChunk]:
        speaker = self._default_other()
        return [
            DiarizedChunk(
                text=event.text.strip(),
                start_ms=event.start_ms,
                end_ms=max(event.start_ms, event.end_ms),
                speaker_id=speaker.id,
                speaker_name=speaker.name,
                speaker_color=speaker.color,
                speaker_confidence=1.0,
            )
        ]

    def _split_by_turns(
        self,
        event: ASRTranscriptEvent,
        turns: Sequence[tuple[int, int, int]],
    ) -> list[tuple[str, int, int, int, int]]:
        words = [w for w in event.words if w.text.strip()]
        if not words or not turns:
            return []

        labels: list[int] = []
        last_label = turns[0][2]
        turn_idx = 0
        for word in words:
            midpoint = (word.start_ms + word.end_ms) // 2 - event.start_ms
            while turn_idx + 1 < len(turns) and midpoint >= turns[turn_idx][1]:
                turn_idx += 1
            if turns[turn_idx][0] <= midpoint < turns[turn_idx][1]:
                last_label = turns[turn_idx][2]
            labels.append(last_label)

        word_turn_indices: list[int] = []
        turn_idx = 0
        for word in words:
            midpoint = (word.start_ms + word.end_ms) // 2 - event.start_ms
            while turn_idx + 1 < len(turns) and midpoint >= turns[turn_idx][1]:
                turn_idx += 1
            word_turn_indices.append(turn_idx)

        groups: list[tuple[int, int, list[ASRWordTiming]]] = []
        for label, index, word in zip(labels, word_turn_indices, words):
            if groups and groups[-1][0] == label and groups[-1][1] == index:
                groups[-1][2].append(word)
            else:
                groups.append((label, index, [word]))
        if len(groups) < 2:
            return []

        chunks: list[tuple[str, int, int, int, int]] = []
        for _, index, group_words in groups:
            text = "".join(_word_text(w) for w in group_words).strip()
            if not text:
                continue
            turn_start = event.start_ms + max(0, int(turns[index][0]))
            turn_end = event.start_ms + max(0, int(turns[index][1]))
            chunks.append(
                (
                    text,
                    max(event.start_ms, group_words[0].start_ms),
                    max(group_words[0].start_ms, group_words[-1].end_ms),
                    max(event.start_ms, turn_start),
                    max(turn_start, turn_end),
                )
            )
        if len(chunks) < 2:
            return []
        return chunks

    def _best_candidate(
        self,
        embedding: np.ndarray,
        candidates: Sequence[tuple[SpeakerRecord, np.ndarray]],
    ) -> tuple[SpeakerRecord, float] | None:
        best: tuple[SpeakerRecord, float] | None = None
        for speaker, vector in candidates:
            similarity = _cosine(embedding, vector)
            if best is None or similarity > best[1]:
                best = (speaker, similarity)
            elif (
                best is not None
                and math.isclose(similarity, best[1], abs_tol=1e-6)
                and speaker.is_persistent
                and not best[0].is_persistent
            ):
                best = (speaker, similarity)
        return best

    def _create_temp_speaker(
        self,
        *,
        meeting_id: str,
        embedding: np.ndarray,
        effective_ms: int,
    ) -> SpeakerRecord:
        index = self._meeting_repo.next_other_speaker_index(meeting_id)
        color = SPEAKER_COLOR_PALETTE[(index - 1) % len(SPEAKER_COLOR_PALETTE)]
        return self._meeting_repo.create_speaker(
            speaker_id=_make_speaker_id(),
            name=f"他人 {index}",
            role="other",
            color=color,
            meeting_id=meeting_id,
            is_persistent=False,
            embedding_blob=np.asarray(embedding, dtype="<f4").tobytes(),
            sample_duration_ms=max(0, int(effective_ms)),
        )

    def _update_centroid(
        self,
        speaker: SpeakerRecord,
        embedding: np.ndarray,
        effective_ms: int,
    ) -> None:
        current = self._meeting_repo.get_speaker_embedding(speaker.id)
        if current is None:
            self._meeting_repo.update_speaker_voiceprint(
                speaker.id,
                embedding=embedding,
                add_duration_ms=effective_ms,
                sample_duration_ms=speaker.sample_duration_ms + max(0, effective_ms),
            )
            return
        old = np.frombuffer(current, dtype="<f4").astype(np.float32)
        if old.size != 192:
            return
        old_norm = float(np.linalg.norm(old))
        if old_norm <= 1e-8:
            return
        old = old / old_norm
        blended = _normalize_vector((1.0 - EMA_ALPHA) * old + EMA_ALPHA * embedding)
        if blended is None:
            return
        self._meeting_repo.update_speaker_voiceprint(
            speaker.id,
            embedding=blended,
            add_duration_ms=effective_ms,
            sample_duration_ms=speaker.sample_duration_ms + max(0, effective_ms),
        )

    def _speaker_chunk(
        self,
        *,
        speaker: SpeakerRecord,
        text: str,
        start_ms: int,
        end_ms: int,
        confidence: float,
        embedding: np.ndarray | None = None,
    ) -> DiarizedChunk:
        return DiarizedChunk(
            text=text,
            start_ms=start_ms,
            end_ms=max(start_ms, end_ms),
            speaker_id=speaker.id,
            speaker_name=speaker.name,
            speaker_color=speaker.color,
            speaker_confidence=max(0.0, min(1.0, confidence)),
            embedding=_embedding_to_blob(embedding),
        )

    def _short_response_speaker(
        self,
        *,
        meeting_id: str,
        gap_ms: int,
    ) -> SpeakerRecord:
        state = self._get_state(meeting_id)
        if (
            state.last_question_speaker_id
            and gap_ms <= SHORT_RESPONSE_MAX_GAP_MS
        ):
            for speaker_id in state.recent_speaker_ids:
                if speaker_id == state.last_question_speaker_id:
                    continue
                candidate = self._meeting_repo.get_speaker(speaker_id)
                if candidate is not None:
                    return candidate
        if state.last_speaker_id:
            candidate = self._meeting_repo.get_speaker(state.last_speaker_id)
            if candidate is not None:
                return candidate
        return self._default_other()

    async def _classify_chunk(
        self,
        *,
        meeting_id: str,
        text: str,
        start_ms: int,
        end_ms: int,
        audio_start_ms: int | None = None,
        audio_end_ms: int | None = None,
    ) -> DiarizedChunk:
        state = self._get_state(meeting_id)
        gap_ms = max(0, start_ms - state.last_turn_end_ms)
        pcm = self._timeline.slice_pcm(
            start_ms if audio_start_ms is None else audio_start_ms,
            end_ms if audio_end_ms is None else audio_end_ms,
        )
        effective_ms = _effective_speech_ms(pcm)
        provider = self._provider

        if effective_ms < DEFAULT_MIN_UTTERANCE_MS:
            embedding: np.ndarray | None = None
            if (
                provider is not None
                and provider.is_available
                and effective_ms >= 500
                and pcm
            ):
                try:
                    embedding = await asyncio.to_thread(provider.extract_embedding, pcm)
                except Exception as exc:
                    logger.warning("Short utterance embedding failed: %s", type(exc).__name__)

            if embedding is not None:
                candidates = self._meeting_repo.list_voiceprint_candidates(meeting_id=meeting_id)
                best = self._best_candidate(embedding, candidates)
                threshold = max(SHORT_MATCH_FLOOR, self._match_threshold + SHORT_MATCH_DELTA)
                if best is not None and best[1] >= threshold:
                    return self._speaker_chunk(
                        speaker=best[0],
                        text=text,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        confidence=0.65,
                        embedding=embedding,
                    )

            speaker = self._short_response_speaker(meeting_id=meeting_id, gap_ms=gap_ms)
            return self._speaker_chunk(
                speaker=speaker,
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=0.5,
                embedding=embedding,
            )

        if provider is None or not provider.is_available or not pcm:
            speaker = self._short_response_speaker(meeting_id=meeting_id, gap_ms=gap_ms)
            return self._speaker_chunk(
                speaker=speaker,
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=0.45,
            )

        try:
            embedding = await asyncio.to_thread(provider.extract_embedding, pcm)
        except Exception as exc:
            logger.warning("Speaker embedding failed: %s", type(exc).__name__)
            embedding = None
        if embedding is None:
            speaker = self._short_response_speaker(meeting_id=meeting_id, gap_ms=gap_ms)
            return self._speaker_chunk(
                speaker=speaker,
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=0.4,
            )

        candidates = self._meeting_repo.list_voiceprint_candidates(meeting_id=meeting_id)
        best = self._best_candidate(embedding, candidates)
        is_question = text.rstrip().endswith(("？", "?"))

        if best is not None and best[1] >= self._match_threshold:
            self._update_centroid(best[0], embedding, effective_ms)
            return self._speaker_chunk(
                speaker=best[0],
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=max(0.7, min(0.99, best[1])),
                embedding=embedding,
            )

        if best is not None and best[1] >= self.new_speaker_threshold:
            chosen = best[0]
            if (
                state.last_turn_was_question
                and gap_ms <= SHORT_RESPONSE_MAX_GAP_MS
                and not is_question
                and chosen.id == state.last_question_speaker_id
            ):
                alternative = next(
                    (
                        (speaker, similarity)
                        for speaker, similarity in (
                            (s, _cosine(embedding, v)) for s, v in candidates
                        )
                        if speaker.id != chosen.id
                        and similarity >= self.new_speaker_threshold
                    ),
                    None,
                )
                if alternative is not None:
                    chosen = alternative[0]
            return self._speaker_chunk(
                speaker=chosen,
                text=text,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=0.6,
                embedding=embedding,
            )

        created = self._create_temp_speaker(
            meeting_id=meeting_id,
            embedding=embedding,
            effective_ms=effective_ms,
        )
        return self._speaker_chunk(
            speaker=created,
            text=text,
            start_ms=start_ms,
            end_ms=end_ms,
            confidence=0.85,
            embedding=embedding,
        )

    def _update_state_after_chunk(
        self,
        meeting_id: str,
        chunk: DiarizedChunk,
    ) -> None:
        state = self._get_state(meeting_id)
        is_question = chunk.text.rstrip().endswith(("？", "?"))
        state.last_speaker_id = chunk.speaker_id
        state.recent_speaker_ids = [
            chunk.speaker_id,
            *[sid for sid in state.recent_speaker_ids if sid != chunk.speaker_id],
        ][:5]
        state.last_turn_was_question = is_question
        state.last_turn_end_ms = max(state.last_turn_end_ms, chunk.end_ms)
        if is_question:
            state.last_question_speaker_id = chunk.speaker_id
            state.last_question_end_ms = chunk.end_ms
        else:
            state.last_non_question_speaker_id = chunk.speaker_id

    async def process_final(
        self,
        event: ASRTranscriptEvent,
        *,
        meeting_id: str,
    ) -> list[DiarizedChunk]:
        """Split one finalized loopback sentence into ordered, clustered speaker chunks."""
        if event.channel != "loopback" or not event.text.strip():
            return self._fallback_single(event)
        if not self._enabled or self._provider is None or not self._provider.is_available:
            return self._fallback_single(event)

        sentence_pcm = self._timeline.slice_pcm(event.start_ms, event.end_ms)
        sub_chunks: list[tuple[str, int, int, int | None, int | None]] = []
        duration_ms = max(0, event.end_ms - event.start_ms)
        if (
            duration_ms >= DEFAULT_SEGMENTATION_MIN_MS
            and len(event.words) >= 2
            and sentence_pcm
        ):
            try:
                turns = await asyncio.to_thread(self._provider.segment_turns, sentence_pcm)
                sub_chunks = self._split_by_turns(event, turns)
            except Exception as exc:
                logger.warning("Turn segmentation failed; keeping sentence intact: %s", type(exc).__name__)

        if not sub_chunks:
            sub_chunks = [
                (
                    event.text.strip(),
                    event.start_ms,
                    max(event.start_ms, event.end_ms),
                    event.start_ms,
                    max(event.start_ms, event.end_ms),
                )
            ]

        results: list[DiarizedChunk] = []
        for text, start_ms, end_ms, audio_start_ms, audio_end_ms in sub_chunks:
            chunk = await self._classify_chunk(
                meeting_id=meeting_id,
                text=text,
                start_ms=start_ms,
                end_ms=max(start_ms, end_ms),
                audio_start_ms=audio_start_ms,
                audio_end_ms=audio_end_ms,
            )
            results.append(chunk)
            self._update_state_after_chunk(meeting_id, chunk)
        return results

    async def rebind_voiceprint(
        self,
        *,
        speaker_id: str,
        start_ms: int,
        end_ms: int,
    ) -> bool:
        """Merge one still-buffered utterance into an existing speaker centroid."""
        provider = self._provider
        if provider is None or not provider.is_available:
            return False
        speaker = self._meeting_repo.get_speaker(speaker_id)
        if speaker is None or speaker.role != "other":
            return False
        pcm = self._timeline.slice_pcm(start_ms, end_ms)
        if not pcm or _effective_speech_ms(pcm) < DEFAULT_MIN_UTTERANCE_MS:
            return False
        try:
            embedding = await asyncio.to_thread(provider.extract_embedding, pcm)
        except Exception as exc:
            logger.warning("Voiceprint rebind embedding failed: %s", type(exc).__name__)
            return False
        if embedding is None:
            return False
        self._update_centroid(speaker, embedding, _effective_speech_ms(pcm))
        return True
