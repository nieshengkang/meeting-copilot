"""M3 realtime dual-channel audio, streaming ASR, persistence, and replay service.

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.session_state`, or `app.api.*`.
- Emits WebSocket events strictly through an injected async `event_sink` callback.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from app.core.config import RuntimeProfileLiteral
from app.core.errors import AppError, ErrorCode
from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.providers.audio_resampler import FRAME_DURATION_MS, compute_pcm_rms
from app.providers.audio_wasapi import DeviceCaptureWorker, WasapiAudioCaptureProvider
from app.providers.base import (
    ASRSession,
    ASRTranscriptEvent,
    AudioCaptureProvider,
    AudioChannel,
    AudioDeviceInventory,
    SpeakerDiarizationProvider,
)
from app.providers.diarization import SherpaOnnxDiarizationProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import utc_now_iso
from app.storage.meeting_repo import (
    MeetingRecord,
    MeetingRepository,
    SPEAKER_COLOR_PALETTE,
    SpeakerRecord,
    UtteranceView,
)
from app.storage.settings_repo import SettingsRepository

from .dedup import EchoDeduplicator
from .diarizer import (
    DEFAULT_MATCH_THRESHOLD,
    AudioTimelineRingBuffer,
    DiarizedChunk,
    SpeakerDiarizer,
)
from .recluster import (
    ReclusterResult,
    SpeakerVoiceprint,
    UtteranceVoiceprint,
    build_recluster_result,
    is_new_speaker_key,
)
from .replay import PreparedReplay, parse_replay_upload
from .silence import SilenceMonitor

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, Any]], Awaitable[None]]
UtteranceFinalCallback = Callable[[UtteranceView], Awaitable[Any]]
SessionEndingCallback = Callable[[str], Awaitable[Any]]
HotwordsProviderCallback = Callable[[Sequence[str] | None], list[str]]
KBLookupCallback = Callable[[str], bool | None]
UsageRecorderCallback = Callable[..., Any]
SessionStateLiteral = Literal["idle", "listening", "paused"]
SourceModeLiteral = Literal["live", "replay", "mock"]


class InvalidRealtimeStateError(ValueError):
    """Raised when a WS control command is invalid for the current realtime session state."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ReplayAcceptedResult:
    meeting_id: str
    source_mode: Literal["replay"]
    is_mock: bool
    frame_count: int
    duration_ms: int


@dataclass(frozen=True)
class ReclusterApplyOutcome:
    """Result of `POST /meetings/{id}/speakers/recluster/apply`."""

    meeting_id: str
    updated_count: int
    created_speakers: list[SpeakerRecord]
    updated_speakers: list[SpeakerRecord]
    removed_speaker_ids: list[str]


@dataclass(frozen=True)
class VoiceprintClearOutcome:
    """Result of the voiceprint clearing endpoints (speakers + utterance vectors)."""

    speaker: SpeakerRecord | None
    cleared_count: int
    utterance_voiceprint_count: int


def _make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class RealtimeService:
    """Orchestrates dual-channel audio capture, independent ASR sessions, and replay."""

    def __init__(
        self,
        *,
        meeting_repo: MeetingRepository,
        settings_repo: SettingsRepository,
        secret_store: InMemorySecretStore,
        provider_registry: ProviderRegistry,
        audio_provider: AudioCaptureProvider | None = None,
        feature_flags: FeatureFlags | None = None,
        runtime_profile: RuntimeProfileLiteral = "development",
        event_sink: EventSink | None = None,
        on_utterance_final: UtteranceFinalCallback | None = None,
        on_session_ending: SessionEndingCallback | None = None,
        hotwords_provider: HotwordsProviderCallback | None = None,
        kb_lookup_fn: KBLookupCallback | None = None,
        usage_recorder: UsageRecorderCallback | None = None,
        diarization_provider: SpeakerDiarizationProvider | None = None,
        silence_rms_threshold: float = 0.005,
        silence_duration_ms: int = 60_000,
        echo_window_ms: int = 3000,
        level_broadcast_interval_s: float = 0.15,
    ) -> None:
        self._meeting_repo = meeting_repo
        self._settings_repo = settings_repo
        self._secret_store = secret_store
        self._provider_registry = provider_registry
        self._audio_provider: AudioCaptureProvider = audio_provider or WasapiAudioCaptureProvider()
        self._feature_flags = feature_flags or FeatureFlags()
        self._runtime_profile: RuntimeProfileLiteral = runtime_profile
        self._event_sink = event_sink
        self._on_utterance_final = on_utterance_final
        self._on_session_ending = on_session_ending
        self._hotwords_provider = hotwords_provider
        self._kb_lookup_fn = kb_lookup_fn
        self._usage_recorder = usage_recorder
        self._diarization_provider: SpeakerDiarizationProvider = (
            diarization_provider or SherpaOnnxDiarizationProvider()
        )
        self._diarizer = SpeakerDiarizer(
            meeting_repo=meeting_repo,
            timeline=AudioTimelineRingBuffer(),
            provider=self._diarization_provider,
            enabled=True,
            match_threshold=0.54,
        )
        self._channel_timeline_ms: dict[AudioChannel, int] = {"loopback": 0, "mic": 0}
        self._used_asr_channels: set[AudioChannel] = set()
        self._active_hotwords: list[str] = []
        self._level_broadcast_interval_s = max(0.05, float(level_broadcast_interval_s))

        self._lock = asyncio.Lock()
        self._state: SessionStateLiteral = "idle"
        self._meeting_id: str | None = None
        self._meeting_title: str | None = None
        self._source_mode: SourceModeLiteral = (
            "live" if runtime_profile == "production" else "mock"
        )
        self._is_mock: bool = runtime_profile != "production"
        self._mic_enabled: bool = self._load_default_mic_enabled()
        self._audio_backend: Literal["wasapi", "mock"] | None = None
        self._active_asr_provider: str | None = None
        self._active_output_device_id: str = "default"
        self._active_output_device_name: str = "跟随系统默认输出设备"
        self._audio_levels: dict[AudioChannel, float] = {"loopback": 0.0, "mic": 0.0}
        self._asr_status: dict[AudioChannel, str] = {"loopback": "idle", "mic": "idle"}
        self._error: str | None = None

        self._started_monotonic: float | None = None
        self._accumulated_active_ms: int = 0
        self._last_level_broadcast_monotonic: float = 0.0
        self._suppress_status_push: bool = False

        self._silence_monitor = SilenceMonitor(
            rms_threshold=silence_rms_threshold,
            silence_duration_ms=silence_duration_ms,
        )
        self._echo_dedup = EchoDeduplicator(window_ms=echo_window_ms)

        self._asr_sessions: dict[AudioChannel, ASRSession] = {}
        self._capture_workers: dict[AudioChannel, DeviceCaptureWorker] = {}
        self._replay_task: asyncio.Task[None] | None = None
        self._replay_resume_event = asyncio.Event()
        self._replay_resume_event.set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def _load_default_mic_enabled(self) -> bool:
        try:
            settings = self._settings_repo.get_settings()
            return bool(settings.get("audio", {}).get("mic_enabled", True))
        except Exception:
            return True

    def _apply_diarization_settings(self, settings: dict[str, Any]) -> None:
        audio_cfg = settings.get("audio", {}) if isinstance(settings, dict) else {}
        enabled = bool(audio_cfg.get("remote_diarization_enabled", True))
        try:
            threshold = float(audio_cfg.get("diarization_match_threshold", 0.54))
        except (TypeError, ValueError):
            threshold = 0.54
        threshold = max(0.40, min(0.75, threshold))
        self._diarizer.configure(
            enabled=enabled,
            match_threshold=threshold,
            provider=self._diarization_provider,
        )

    def set_event_sink(self, sink: EventSink | None) -> None:
        self._event_sink = sink

    def set_utterance_final_callback(self, cb: UtteranceFinalCallback | None) -> None:
        self._on_utterance_final = cb

    def set_session_ending_callback(self, cb: SessionEndingCallback | None) -> None:
        self._on_session_ending = cb

    def is_meeting_active(self, meeting_id: str) -> bool:
        return self._state in ("listening", "paused") and self._meeting_id == meeting_id

    @property
    def active_hotwords(self) -> list[str]:
        return list(self._active_hotwords)

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._event_sink is not None:
            await self._event_sink(event_type, payload)

    def _compute_elapsed_ms(self) -> int:
        if self._state == "idle":
            return 0
        if self._state == "listening" and self._started_monotonic is not None:
            delta = int(max(0.0, (time.monotonic() - self._started_monotonic) * 1000.0))
            return self._accumulated_active_ms + delta
        return self._accumulated_active_ms

    def _sync_diagnostic_snapshot(
        self,
        *,
        settings: dict[str, Any] | None = None,
        inventory: AudioDeviceInventory | None = None,
    ) -> None:
        cfg = settings
        if cfg is None:
            try:
                cfg = self._settings_repo.get_settings()
            except Exception:
                cfg = {}
        asr_cfg = cfg.get("asr", {}) if isinstance(cfg, dict) else {}
        audio_cfg = cfg.get("audio", {}) if isinstance(cfg, dict) else {}
        if cfg:
            self._apply_diarization_settings(cfg)
        self._active_asr_provider = (
            str(asr_cfg.get("provider", "mock")).strip().lower() or "mock"
        )
        out_id = str(audio_cfg.get("output_device_id", "default")).strip() or "default"
        self._active_output_device_id = out_id

        inv = inventory
        if inv is None and self._audio_backend is None:
            try:
                inv = self._audio_provider.list_device_inventory()
            except Exception:
                inv = None

        if inv is not None:
            self._audio_backend = inv.backend
            matched = next((d for d in inv.outputs if d.id == out_id), None)
            if matched is not None:
                self._active_output_device_name = matched.name
            elif inv.outputs:
                self._active_output_device_name = inv.outputs[0].name
            else:
                self._active_output_device_name = out_id

    def status_payload(self) -> dict[str, Any]:
        """Build Contract 03 Section 5.1 status payload (backward compatible with M1)."""
        if self._audio_backend is None or self._active_asr_provider is None:
            self._sync_diagnostic_snapshot()
        elif self._state == "idle":
            # Reflect latest saved settings when idle without re-enumerating PyAudio
            self._sync_diagnostic_snapshot(inventory=None)

        return {
            "state": self._state,
            "backend_ready": True,
            "ws_connected": True,
            "runtime_profile": self._runtime_profile,
            "real_audio_capture": bool(self._feature_flags.real_audio_capture),
            "audio_backend": self._audio_backend or ("mock" if self._audio_provider.is_mock else "wasapi"),
            "asr_provider": self._active_asr_provider or "mock",
            "output_device_id": self._active_output_device_id,
            "output_device_name": self._active_output_device_name,
            "meeting_id": self._meeting_id,
            "meeting_title": self._meeting_title,
            "elapsed_ms": self._compute_elapsed_ms(),
            "source_mode": self._source_mode,
            "is_mock": self._is_mock,
            "mic_enabled": self._mic_enabled,
            "silence_warning": self._silence_monitor.warning,
            "audio_levels": {
                "loopback": self._audio_levels["loopback"],
                "mic": self._audio_levels["mic"],
            },
            "asr_status": {
                "loopback": self._asr_status["loopback"],
                "mic": self._asr_status["mic"],
            },
            "diarization_backend": self._diarizer.backend_name,
            "error": self._error,
        }

    # ------------------------------------------------------------------
    # REST Query & Management Methods (Contract 03 Sections 4.1 & 4.2)
    # ------------------------------------------------------------------

    def list_audio_devices(self) -> AudioDeviceInventory:
        inv = self._audio_provider.list_device_inventory()
        self._sync_diagnostic_snapshot(inventory=inv)
        return inv

    def get_current_meeting(self) -> MeetingRecord | None:
        if self._meeting_id is not None:
            current = self._meeting_repo.get_meeting(self._meeting_id)
            if current is not None:
                return current
        return self._meeting_repo.get_current_or_latest_meeting()

    def list_meeting_utterances(self, meeting_id: str) -> list[UtteranceView]:
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        return self._meeting_repo.list_utterances(meeting_id)

    def update_meeting_kb_scope(
        self,
        meeting_id: str,
        kb_ids: Sequence[str],
    ) -> MeetingRecord:
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )

        canonical_ids: list[str] = []
        seen: set[str] = set()
        for raw_id in kb_ids:
            cleaned = str(raw_id).strip()
            if not cleaned:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Knowledge base ID must not be empty",
                )
            if cleaned not in seen:
                seen.add(cleaned)
                canonical_ids.append(cleaned)

        if self._kb_lookup_fn is not None and canonical_ids:
            disabled_ids: list[str] = []
            for kb_id in canonical_ids:
                enabled_state = self._kb_lookup_fn(kb_id)
                if enabled_state is None:
                    raise AppError(
                        code=ErrorCode.KB_NOT_FOUND,
                        status_code=404,
                        message=f"Knowledge base {kb_id!r} not found",
                        details={"kb_id": kb_id},
                    )
                if not enabled_state:
                    disabled_ids.append(kb_id)
            if disabled_ids:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="One or more knowledge bases are disabled",
                    details={"disabled_kb_ids": disabled_ids},
                )

        updated = self._meeting_repo.update_meeting_kb_ids(meeting_id, canonical_ids)
        if updated is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        return updated

    async def rename_speaker(self, speaker_id: str, name: str) -> SpeakerRecord:
        cleaned = name.strip()
        if not cleaned:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Speaker name must not be empty",
            )
        updated = self._meeting_repo.rename_speaker(speaker_id, cleaned)
        if updated is None:
            raise AppError(
                code=ErrorCode.SPEAKER_NOT_FOUND,
                status_code=404,
                message=f"Speaker {speaker_id!r} not found",
                details={"speaker_id": speaker_id},
            )
        await self._emit("speaker.updated", self._speaker_payload(updated))
        return updated

    @staticmethod
    def _speaker_payload(speaker: SpeakerRecord) -> dict[str, Any]:
        return {
            "speaker_id": speaker.id,
            "id": speaker.id,
            "name": speaker.name,
            "speaker_name": speaker.name,
            "role": speaker.role,
            "color": speaker.color,
            "meeting_id": speaker.meeting_id,
            "is_persistent": speaker.is_persistent,
            "has_voiceprint": speaker.has_voiceprint,
            "sample_duration_ms": speaker.sample_duration_ms,
            "updated_at": speaker.updated_at,
        }

    def list_speakers(
        self,
        *,
        scope: str | None = None,
        meeting_id: str | None = None,
    ) -> list[SpeakerRecord]:
        normalized_scope = (scope or "").strip().lower() or None
        if normalized_scope not in {None, "persistent", "meeting"}:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="scope must be 'persistent' or 'meeting'",
            )
        return self._meeting_repo.list_speakers(scope=normalized_scope, meeting_id=meeting_id)

    async def update_utterance_speaker(
        self,
        *,
        meeting_id: str,
        utterance_id: str,
        target_speaker_id: str | None = None,
        new_speaker_name: str | None = None,
        rebind_voiceprint: bool = False,
    ) -> UtteranceView:
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        utterance = self._meeting_repo.get_utterance(utterance_id)
        if utterance is None or utterance.meeting_id != meeting_id:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=404,
                message=f"Utterance {utterance_id!r} not found in meeting {meeting_id!r}",
                details={"meeting_id": meeting_id, "utterance_id": utterance_id},
            )

        cleaned_target = (target_speaker_id or "").strip() or None
        cleaned_name = (new_speaker_name or "").strip() or None
        if (cleaned_target is None) == (cleaned_name is None):
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Provide exactly one of target_speaker_id or new_speaker_name",
            )

        if cleaned_target is not None:
            target = self._meeting_repo.get_speaker(cleaned_target)
            if target is None:
                raise AppError(
                    code=ErrorCode.SPEAKER_NOT_FOUND,
                    status_code=404,
                    message=f"Speaker {cleaned_target!r} not found",
                    details={"speaker_id": cleaned_target},
                )
        else:
            assert cleaned_name is not None
            index = self._meeting_repo.next_other_speaker_index(meeting_id)
            target = self._meeting_repo.create_speaker(
                speaker_id=_make_id("spk"),
                name=cleaned_name,
                role="other",
                color=SPEAKER_COLOR_PALETTE[(index - 1) % len(SPEAKER_COLOR_PALETTE)],
                meeting_id=meeting_id,
                is_persistent=False,
            )

        updated = self._meeting_repo.reassign_utterance(
            utterance_id,
            speaker_id=target.id,
            speaker_confidence=1.0,
        )
        if updated is None:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=404,
                message=f"Utterance {utterance_id!r} not found",
                details={"utterance_id": utterance_id},
            )

        if rebind_voiceprint and self._meeting_id == meeting_id and target.role == "other":
            rebound = await self._diarizer.rebind_voiceprint(
                speaker_id=target.id,
                start_ms=updated.start_ms,
                end_ms=updated.end_ms,
            )
            if rebound:
                if cleaned_name is not None:
                    promoted = self._meeting_repo.rename_speaker(target.id, cleaned_name)
                    if promoted is not None:
                        target = promoted
                else:
                    refreshed = self._meeting_repo.get_speaker(target.id)
                    if refreshed is not None:
                        target = refreshed

        await self._emit(
            "utterance.speaker_updated",
            {
                "utterance_id": updated.utterance_id,
                "meeting_id": updated.meeting_id,
                "channel": updated.channel,
                "speaker_id": updated.speaker_id,
                "speaker_name": updated.speaker_name,
                "speaker_color": updated.speaker_color,
                "speaker_confidence": updated.speaker_confidence,
                "text": updated.text,
                "start_ms": updated.start_ms,
                "end_ms": updated.end_ms,
            },
        )
        if target.has_voiceprint:
            await self._emit("speaker.updated", self._speaker_payload(target))
        return updated

    async def clear_speaker_voiceprint(self, speaker_id: str) -> VoiceprintClearOutcome:
        cleared, utterance_count = self._meeting_repo.clear_speaker_voiceprint(speaker_id)
        if not cleared:
            raise AppError(
                code=ErrorCode.SPEAKER_NOT_FOUND,
                status_code=404,
                message=f"Speaker {speaker_id!r} not found",
                details={"speaker_id": speaker_id},
            )
        updated = self._meeting_repo.get_speaker(speaker_id)
        assert updated is not None
        await self._emit("speaker.updated", self._speaker_payload(updated))
        return VoiceprintClearOutcome(
            speaker=updated,
            cleared_count=1,
            utterance_voiceprint_count=utterance_count,
        )

    async def clear_all_speaker_voiceprints(self) -> VoiceprintClearOutcome:
        cleared_count, utterance_count = self._meeting_repo.clear_all_voiceprints()
        return VoiceprintClearOutcome(
            speaker=None,
            cleared_count=cleared_count,
            utterance_voiceprint_count=utterance_count,
        )

    # ------------------------------------------------------------------
    # Global Re-clustering (CCR-018 / Schema v7)
    # ------------------------------------------------------------------

    def _resolve_recluster_match_threshold(self) -> float:
        try:
            settings = self._settings_repo.get_settings()
        except Exception:
            settings = {}
        audio_cfg = settings.get("audio", {}) if isinstance(settings, dict) else {}
        try:
            threshold = float(
                audio_cfg.get("diarization_match_threshold", DEFAULT_MATCH_THRESHOLD)
            )
        except (TypeError, ValueError):
            threshold = DEFAULT_MATCH_THRESHOLD
        return max(0.40, min(0.75, threshold))

    def _ensure_meeting_reclusterable(self, meeting_id: str) -> MeetingRecord:
        """Resolve a meeting for re-clustering (404) and reject listening sessions (409)."""
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        is_listening = self._state == "listening" and self._meeting_id == meeting_id
        if meeting.status == "active" or is_listening:
            raise AppError(
                code=ErrorCode.MEETING_ALREADY_ACTIVE,
                status_code=409,
                message="会议仍在进行中，结束或暂停后才能重新聚类",
                details={"meeting_id": meeting_id, "status": meeting.status},
            )
        return meeting

    def _build_recluster_result(self, meeting_id: str) -> ReclusterResult:
        records = self._meeting_repo.list_utterance_voiceprints(meeting_id)
        utterances: list[UtteranceVoiceprint] = []
        for record in records:
            blob = record.embedding_blob
            vector = (
                np.frombuffer(blob, dtype="<f4")
                if len(blob) % 4 == 0
                else np.empty(0, dtype=np.float32)
            )
            utterances.append(
                UtteranceVoiceprint(
                    utterance_id=record.utterance_id,
                    current_speaker_id=record.speaker_id,
                    current_speaker_name=record.speaker_name,
                    text=record.text,
                    embedding=vector,
                )
            )
        speakers = [
            SpeakerVoiceprint(
                speaker_id=speaker.id,
                name=speaker.name,
                is_persistent=speaker.is_persistent,
                embedding=vector,
            )
            for speaker, vector in self._meeting_repo.list_voiceprint_candidates(
                meeting_id=meeting_id
            )
        ]
        return build_recluster_result(
            utterances,
            speakers,
            match_threshold=self._resolve_recluster_match_threshold(),
        )

    async def suggest_recluster(self, meeting_id: str) -> ReclusterResult:
        """Return read-only, idempotent re-clustering suggestions for one meeting."""
        self._ensure_meeting_reclusterable(meeting_id)
        return await asyncio.to_thread(self._build_recluster_result, meeting_id)

    def _validate_recluster_assignments(
        self,
        meeting_id: str,
        assignments: Sequence[tuple[str, str]],
    ) -> list[tuple[str, str]]:
        if not assignments:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="assignments must not be empty",
                details={"meeting_id": meeting_id},
            )
        known_utterances = {
            utterance.utterance_id for utterance in self._meeting_repo.list_utterances(meeting_id)
        }
        speaker_exists: dict[str, bool] = {}
        normalized: list[tuple[str, str]] = []
        seen: set[str] = set()
        for raw_utterance_id, raw_speaker_id in assignments:
            utterance_id = str(raw_utterance_id).strip()
            speaker_id = str(raw_speaker_id).strip()
            if not utterance_id or not speaker_id:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Each assignment needs a non-empty utterance_id and speaker_id",
                    details={"utterance_id": utterance_id, "speaker_id": speaker_id},
                )
            if utterance_id in seen:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message=f"Duplicate utterance_id in assignments: {utterance_id!r}",
                    details={"utterance_id": utterance_id},
                )
            if utterance_id not in known_utterances:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message=(
                        f"Utterance {utterance_id!r} does not belong to meeting {meeting_id!r}"
                    ),
                    details={"meeting_id": meeting_id, "utterance_id": utterance_id},
                )
            if not is_new_speaker_key(speaker_id):
                exists = speaker_exists.get(speaker_id)
                if exists is None:
                    exists = self._meeting_repo.get_speaker(speaker_id) is not None
                    speaker_exists[speaker_id] = exists
                if not exists:
                    raise AppError(
                        code=ErrorCode.VALIDATION_ERROR,
                        status_code=422,
                        message=f"Unknown speaker_id in assignments: {speaker_id!r}",
                        details={"speaker_id": speaker_id},
                    )
            seen.add(utterance_id)
            normalized.append((utterance_id, speaker_id))
        return normalized

    async def apply_recluster(
        self,
        meeting_id: str,
        assignments: Sequence[tuple[str, str]],
    ) -> ReclusterApplyOutcome:
        """Apply user-confirmed `(utterance_id, speaker_id_or_new_key)` assignments.

        Runs as one transaction in the repository: utterances and derived segments
        are reassigned, affected centroids recomputed from member vectors, and
        empty speakers pruned fail-safely — only never-renamed temporary speakers
        (default names ``我`` / ``他人`` / ``他人 N``) that lost their last utterance
        are removed; user-renamed, persistent, and segment-referenced speakers are
        always kept (lead ruling 2026-12-14). Emits `utterance.speaker_updated`
        per changed sentence and `speaker.updated` per created / recomputed /
        removed speaker (`removed: true` for removed ones).
        """
        self._ensure_meeting_reclusterable(meeting_id)
        normalized = self._validate_recluster_assignments(meeting_id, assignments)
        result = await asyncio.to_thread(
            self._meeting_repo.apply_speaker_assignments,
            meeting_id=meeting_id,
            assignments=normalized,
        )
        for utterance in result.updated_utterances:
            await self._emit(
                "utterance.speaker_updated",
                {
                    "utterance_id": utterance.utterance_id,
                    "meeting_id": utterance.meeting_id,
                    "channel": utterance.channel,
                    "speaker_id": utterance.speaker_id,
                    "speaker_name": utterance.speaker_name,
                    "speaker_color": utterance.speaker_color,
                    "speaker_confidence": utterance.speaker_confidence,
                    "text": utterance.text,
                    "start_ms": utterance.start_ms,
                    "end_ms": utterance.end_ms,
                },
            )
        for speaker in [*result.created_speakers, *result.updated_speakers]:
            await self._emit("speaker.updated", self._speaker_payload(speaker))
        for speaker in result.removed_speakers:
            payload = self._speaker_payload(speaker)
            payload["removed"] = True
            await self._emit("speaker.updated", payload)
        return ReclusterApplyOutcome(
            meeting_id=meeting_id,
            updated_count=len(result.updated_utterances),
            created_speakers=result.created_speakers,
            updated_speakers=result.updated_speakers,
            removed_speaker_ids=[speaker.id for speaker in result.removed_speakers],
        )

    # ------------------------------------------------------------------
    # Internal Channel Callbacks (ASR & Audio Workers)
    # ------------------------------------------------------------------

    async def _on_asr_status(self, channel: AudioChannel, new_status: str) -> None:
        self._asr_status[channel] = new_status
        if not self._suppress_status_push:
            await self._emit("status", self.status_payload())

    async def _on_asr_error(self, channel: AudioChannel, code: str, message: str) -> None:
        self._error = message
        await self._emit(
            "error",
            {"code": code, "message": message, "channel": channel},
        )
        if not self._suppress_status_push:
            await self._emit("status", self.status_payload())

    async def _on_transcript(self, event: ASRTranscriptEvent) -> None:
        meeting_id = self._meeting_id
        if meeting_id is None:
            return

        default_speaker = self._meeting_repo.get_speaker_for_channel(event.channel)
        if not event.is_final:
            await self._emit(
                "transcript.partial",
                {
                    "meeting_id": meeting_id,
                    "channel": event.channel,
                    "speaker_id": default_speaker.id,
                    "speaker_name": default_speaker.name,
                    "speaker_color": default_speaker.color,
                    "text": event.text,
                    "start_ms": event.start_ms,
                    "is_mock": event.is_mock,
                },
            )
            return

        # Echo deduplication on finalized transcripts: mic ("我") takes precedence over loopback
        event_ts_ms = event.end_ms if event.end_ms > 0 else self._compute_elapsed_ms()
        if event.channel == "mic":
            self._echo_dedup.record_mic_final(event.text, event_ts_ms)
        elif event.channel == "loopback":
            if self._echo_dedup.is_echo_duplicate(event.text, event_ts_ms):
                logger.debug("Dropped duplicate loopback echo final for meeting=%s", meeting_id)
                return

        chunks: list[DiarizedChunk]
        if event.channel == "loopback" and not event.is_mock:
            try:
                chunks = await self._diarizer.process_final(event, meeting_id=meeting_id)
            except Exception as exc:
                logger.warning("Speaker diarization failed; falling back to spk_other: %s", type(exc).__name__)
                chunks = [
                    DiarizedChunk(
                        text=event.text,
                        start_ms=event.start_ms,
                        end_ms=max(event.start_ms, event.end_ms),
                        speaker_id=default_speaker.id,
                        speaker_name=default_speaker.name,
                        speaker_color=default_speaker.color,
                        speaker_confidence=1.0,
                    )
                ]
        else:
            chunks = [
                DiarizedChunk(
                    text=event.text,
                    start_ms=event.start_ms,
                    end_ms=max(event.start_ms, event.end_ms),
                    speaker_id=default_speaker.id,
                    speaker_name=default_speaker.name,
                    speaker_color=default_speaker.color,
                    speaker_confidence=1.0,
                )
            ]

        for chunk in chunks:
            saved = self._meeting_repo.create_utterance(
                utterance_id=_make_id("utt"),
                meeting_id=meeting_id,
                speaker_id=chunk.speaker_id,
                channel=event.channel,
                text=chunk.text,
                start_ms=chunk.start_ms,
                end_ms=chunk.end_ms,
                speaker_confidence=chunk.speaker_confidence,
            )
            # Schema v7: persist only the 192-d vector of real loopback audio
            # (never mic, replay, mock, or sentences without a vector; no audio).
            if (
                chunk.embedding is not None
                and event.channel == "loopback"
                and not event.is_mock
                and self._source_mode != "replay"
            ):
                try:
                    self._meeting_repo.create_utterance_voiceprint(
                        utterance_id=saved.utterance_id,
                        meeting_id=meeting_id,
                        speaker_id=saved.speaker_id,
                        embedding_blob=chunk.embedding,
                        duration_ms=max(0, saved.end_ms - saved.start_ms),
                    )
                except Exception as exc:
                    logger.warning(
                        "Utterance voiceprint persistence failed for %s: %s",
                        saved.utterance_id,
                        exc,
                    )
            await self._emit(
                "transcript.final",
                {
                    "utterance_id": saved.utterance_id,
                    "meeting_id": saved.meeting_id,
                    "channel": saved.channel,
                    "speaker_id": saved.speaker_id,
                    "speaker_name": saved.speaker_name,
                    "speaker_color": saved.speaker_color,
                    "speaker_confidence": saved.speaker_confidence,
                    "text": saved.text,
                    "start_ms": saved.start_ms,
                    "end_ms": saved.end_ms,
                    "is_mock": event.is_mock,
                },
            )
            if self._on_utterance_final is not None:
                try:
                    await self._on_utterance_final(saved)
                except Exception as exc:
                    logger.warning("Utterance final callback failed for %s: %s", saved.utterance_id, exc)

    async def ingest_pcm_frame(
        self,
        channel: AudioChannel,
        pcm_frame: bytes,
        *,
        rms: float | None = None,
        force_status_broadcast: bool = False,
    ) -> None:
        """Process a single 40ms 16kHz/16bit/mono PCM frame for one channel."""
        if self._state != "listening":
            return

        level = compute_pcm_rms(pcm_frame) if rms is None else rms
        self._audio_levels[channel] = level
        timeline_ms = self._channel_timeline_ms[channel]
        self._channel_timeline_ms[channel] = timeline_ms + FRAME_DURATION_MS

        silence_changed = False
        if channel == "loopback":
            self._diarizer.timeline.append(timeline_ms, pcm_frame)
            prev_warn = self._silence_monitor.warning
            new_warn = self._silence_monitor.observe(
                level,
                frame_duration_ms=FRAME_DURATION_MS,
                is_listening=(self._state == "listening"),
            )
            silence_changed = new_warn != prev_warn

        session = self._asr_sessions.get(channel)
        if session is not None:
            await session.send_frame(pcm_frame, timeline_ms=timeline_ms)

        now = time.monotonic()
        if (
            force_status_broadcast
            or silence_changed
            or (now - self._last_level_broadcast_monotonic) >= self._level_broadcast_interval_s
        ):
            self._last_level_broadcast_monotonic = now
            await self._emit("status", self.status_payload())

    def _on_worker_frame_threadsafe(
        self,
        channel: AudioChannel,
        pcm_frame: bytes,
        rms: float,
    ) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self.ingest_pcm_frame(channel, pcm_frame, rms=rms))
        )

    def _on_worker_error_threadsafe(
        self,
        channel: AudioChannel,
        code: str,
        message: str,
    ) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        async def _handle() -> None:
            self._audio_levels[channel] = 0.0
            self._asr_status[channel] = "error"
            self._error = message
            await self._emit("error", {"code": code, "message": message, "channel": channel})
            await self._emit("status", self.status_payload())

        loop.call_soon_threadsafe(lambda: asyncio.create_task(_handle()))

    # ------------------------------------------------------------------
    # Channel Lifecycle Helpers
    # ------------------------------------------------------------------

    async def _open_asr_channel(
        self,
        channel: AudioChannel,
        *,
        settings: dict[str, Any],
        kb_ids_override: Sequence[str] | None = None,
        meeting_title_override: str | None = None,
        emit_frame_transcripts: bool = False,
        force_mock: bool = False,
    ) -> ASRSession:
        if force_mock:
            asr_provider = self._provider_registry.resolve_mock_asr_for_simulation()
        else:
            asr_provider = self._provider_registry.resolve_asr(settings, self._secret_store)

        hotwords: list[str] = []
        if bool(settings.get("asr", {}).get("hotwords_enabled", False)) and self._hotwords_provider is not None:
            kb_ids: list[str] | None = None
            resolved_title = (
                meeting_title_override.strip()
                if meeting_title_override and meeting_title_override.strip()
                else self._meeting_title
            )
            if kb_ids_override is not None:
                cleaned_override = [str(k).strip() for k in kb_ids_override if str(k).strip()]
                kb_ids = cleaned_override if cleaned_override else None
            if self._meeting_id is not None:
                mtg = self._meeting_repo.get_meeting(self._meeting_id)
                if mtg is not None:
                    if kb_ids_override is None and mtg.kb_ids:
                        kb_ids = mtg.kb_ids
                    if not resolved_title and mtg.title:
                        resolved_title = mtg.title
            try:
                sig = inspect.signature(self._hotwords_provider)
                try:
                    sig.bind(kb_ids, resolved_title)
                    raw_hotwords = self._hotwords_provider(kb_ids, resolved_title)  # type: ignore[call-arg]
                except TypeError:
                    raw_hotwords = self._hotwords_provider(kb_ids)
                hotwords = list(raw_hotwords)[:100]
            except Exception as exc:
                logger.warning("Failed to fetch active hotwords for ASR: %s", exc)
                hotwords = []
        self._active_hotwords = hotwords

        session = asr_provider.create_session(
            channel=channel,
            on_transcript=self._on_transcript,
            on_status=self._on_asr_status,
            on_error=self._on_asr_error,
            emit_frame_transcripts=emit_frame_transcripts,
            hotwords=hotwords if hotwords else None,
        )
        self._asr_sessions[channel] = session
        try:
            await session.start()
        except AppError:
            self._asr_sessions.pop(channel, None)
            raise
        except TimeoutError as exc:
            self._asr_sessions.pop(channel, None)
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message=f"语音识别通道（{channel}）连接超时，请检查网络或服务商状态",
            ) from exc
        except Exception as exc:
            self._asr_sessions.pop(channel, None)
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message=f"语音识别通道（{channel}）握手失败：{exc}",
            ) from exc
        self._used_asr_channels.add(channel)
        return session

    def _start_capture_worker_if_live(
        self,
        channel: AudioChannel,
        *,
        settings: dict[str, Any],
    ) -> None:
        if self._source_mode != "live":
            return
        if not isinstance(self._audio_provider, WasapiAudioCaptureProvider):
            return
        audio_cfg = settings.get("audio", {})
        device_id = str(
            audio_cfg.get("input_device_id", "default")
            if channel == "mic"
            else audio_cfg.get("output_device_id", "default")
        )
        worker = self._audio_provider.create_capture_worker(
            channel=channel,
            device_id=device_id,
            on_frame=self._on_worker_frame_threadsafe,
            on_error=self._on_worker_error_threadsafe,
            max_retries=3,
        )
        self._capture_workers[channel] = worker
        worker.start()

    async def _stop_channel(self, channel: AudioChannel) -> None:
        worker = self._capture_workers.pop(channel, None)
        if worker is not None:
            await asyncio.to_thread(worker.stop)

        session = self._asr_sessions.pop(channel, None)
        if session is not None:
            try:
                await session.stop()
            except Exception as exc:
                logger.warning("Error stopping ASR session for %s: %s", channel, exc)

        self._audio_levels[channel] = 0.0
        self._asr_status[channel] = "disabled" if (channel == "mic" and not self._mic_enabled) else "idle"

    async def _stop_all_channels(self) -> None:
        for ch in ("loopback", "mic"):
            worker = self._capture_workers.pop(ch, None)
            if worker is not None:
                await asyncio.to_thread(worker.stop)

        sessions = list(self._asr_sessions.values())
        self._asr_sessions.clear()
        if sessions:
            await asyncio.gather(*(s.stop() for s in sessions), return_exceptions=True)

        self._audio_levels = {"loopback": 0.0, "mic": 0.0}
        self._asr_status = {"loopback": "idle", "mic": "idle"}

    # ------------------------------------------------------------------
    # WebSocket Control Actions (Contract 03 Section 5.4)
    # ------------------------------------------------------------------

    async def handle_control(
        self,
        *,
        action: str,
        meeting_title: str | None = None,
        kb_ids: Sequence[str] | None = None,
        mic_enabled: bool | None = None,
        source_mode: str | None = None,
    ) -> dict[str, Any]:
        async with self._lock:
            self._loop = asyncio.get_running_loop()
            self._suppress_status_push = True
            try:
                if action == "start":
                    if self._state == "paused":
                        await self._resume_locked()
                    elif self._state == "listening":
                        raise InvalidRealtimeStateError(
                            "MEETING_ALREADY_ACTIVE",
                            "A meeting session is already listening",
                        )
                    else:
                        await self._start_live_or_mock_locked(
                            meeting_title=meeting_title,
                            kb_ids=kb_ids,
                            mic_enabled=mic_enabled,
                            requested_source_mode=source_mode,
                        )
                elif action == "pause":
                    if self._state == "idle":
                        raise InvalidRealtimeStateError(
                            "INVALID_STATE_TRANSITION",
                            "Cannot pause when session is idle",
                        )
                    await self._pause_locked()
                elif action == "resume":
                    if self._state != "paused":
                        raise InvalidRealtimeStateError(
                            "INVALID_STATE_TRANSITION",
                            "Cannot resume when session is not paused",
                        )
                    await self._resume_locked()
                elif action == "stop":
                    await self._stop_locked(cancel_replay=True)
                elif action == "toggle_mic":
                    await self._toggle_mic_locked(mic_enabled)
                elif action == "explain_now":
                    if self._state == "idle":
                        raise InvalidRealtimeStateError(
                            "INVALID_STATE_TRANSITION",
                            "Cannot trigger explain_now when session is idle",
                        )
                    self._error = None
                else:
                    raise InvalidRealtimeStateError(
                        "VALIDATION_ERROR",
                        f"Unsupported control action: {action!r}",
                    )
                return self.status_payload()
            finally:
                self._suppress_status_push = False

    async def _start_live_or_mock_locked(
        self,
        *,
        meeting_title: str | None,
        kb_ids: Sequence[str] | None,
        mic_enabled: bool | None,
        requested_source_mode: str | None,
    ) -> None:
        settings = self._settings_repo.get_settings()
        resolved_mic = (
            bool(mic_enabled)
            if mic_enabled is not None
            else bool(settings.get("audio", {}).get("mic_enabled", True))
        )
        norm_req_mode = (requested_source_mode or "").strip().lower() or None
        if norm_req_mode not in {None, "live", "mock"}:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message=f"Unsupported source_mode: {requested_source_mode!r}",
            )

        must_run_live = self._runtime_profile == "production" or norm_req_mode == "live"
        if self._runtime_profile == "production" and norm_req_mode == "mock":
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="生产运行模式下已禁用模拟（Mock）实时会议，请使用真实音频与语音识别服务",
            )

        if must_run_live:
            if not self._feature_flags.real_audio_capture:
                raise AppError(
                    code=ErrorCode.REAL_CAPTURE_DISABLED,
                    status_code=503,
                    message="当前运行配置未启用真实音频采集（REAL_CAPTURE_DISABLED），拒绝降级为模拟会议",
                )
            asr_provider = self._provider_registry.resolve_asr(settings, self._secret_store)
            if asr_provider.is_mock:
                raise AppError(
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                    status_code=400,
                    message="实时会议需要配置真实语音识别服务（阿里云百炼或腾讯云），禁止使用 Mock ASR",
                    details={"target": "asr"},
                )

            audio_cfg = settings.get("audio", {}) if isinstance(settings, dict) else {}
            out_dev_id = str(audio_cfg.get("output_device_id", "default")).strip() or "default"
            out_info = await asyncio.to_thread(
                self._audio_provider.probe_live_device,
                "loopback",
                out_dev_id,
            )
            if resolved_mic:
                in_dev_id = str(audio_cfg.get("input_device_id", "default")).strip() or "default"
                await asyncio.to_thread(
                    self._audio_provider.probe_live_device,
                    "mic",
                    in_dev_id,
                )

            inv = await asyncio.to_thread(self._audio_provider.list_device_inventory)
            self._sync_diagnostic_snapshot(settings=settings, inventory=inv)
            self._active_output_device_id = out_dev_id
            self._active_output_device_name = out_info.name
            resolved_mode: SourceModeLiteral = "live"
            is_mock = False
        else:
            asr_provider = self._provider_registry.resolve_asr(settings, self._secret_store)
            inv = await asyncio.to_thread(self._audio_provider.list_device_inventory)
            self._sync_diagnostic_snapshot(settings=settings, inventory=inv)
            if norm_req_mode == "mock" or asr_provider.is_mock:
                resolved_mode = "mock"
                is_mock = True
            elif self._feature_flags.real_audio_capture and not inv.is_mock:
                resolved_mode = "live"
                is_mock = False
            else:
                resolved_mode = "mock"
                is_mock = True

        if resolved_mode == "live":
            await asyncio.to_thread(self._audio_provider.prepare_live_capture)

        # Open ASR channel(s) BEFORE persisting the active meeting row so handshake/auth errors
        # never leave behind an orphaned or fake meeting record in SQLite.
        self._asr_status = {
            "loopback": "idle",
            "mic": "idle" if resolved_mic else "disabled",
        }
        self._used_asr_channels = set()
        title = (meeting_title or "").strip() or "未命名会议"
        force_mock_asr = is_mock
        try:
            await self._open_asr_channel(
                "loopback",
                settings=settings,
                kb_ids_override=kb_ids,
                meeting_title_override=title,
                emit_frame_transcripts=False,
                force_mock=force_mock_asr,
            )
            if resolved_mic:
                await self._open_asr_channel(
                    "mic",
                    settings=settings,
                    kb_ids_override=kb_ids,
                    meeting_title_override=title,
                    emit_frame_transcripts=False,
                    force_mock=force_mock_asr,
                )
        except Exception:
            await self._stop_all_channels()
            self._asr_status = {
                "loopback": "idle",
                "mic": "idle" if resolved_mic else "disabled",
            }
            raise

        meeting_id = _make_id("mtg")
        self._meeting_repo.create_meeting(
            meeting_id=meeting_id,
            title=title,
            kb_ids=list(kb_ids or ()),
            source_mode=resolved_mode,
            status="active",
        )

        self._meeting_id = meeting_id
        self._meeting_title = title
        self._source_mode = resolved_mode
        self._is_mock = is_mock
        self._mic_enabled = resolved_mic
        self._error = None
        self._audio_levels = {"loopback": 0.0, "mic": 0.0}
        self._silence_monitor.reset()
        self._echo_dedup.reset()
        self._apply_diarization_settings(settings)
        self._diarizer.reset_meeting()
        self._channel_timeline_ms = {"loopback": 0, "mic": 0}
        self._accumulated_active_ms = 0
        self._started_monotonic = time.monotonic()
        self._last_level_broadcast_monotonic = time.monotonic()
        self._state = "listening"

        self._start_capture_worker_if_live("loopback", settings=settings)
        if resolved_mic:
            self._start_capture_worker_if_live("mic", settings=settings)

    async def _pause_locked(self) -> None:
        if self._state == "listening" and self._started_monotonic is not None:
            delta = int(max(0.0, (time.monotonic() - self._started_monotonic) * 1000.0))
            self._accumulated_active_ms += delta
            self._started_monotonic = None

        self._state = "paused"
        self._error = None
        self._replay_resume_event.clear()
        self._diarizer.clear_audio()

        for worker in self._capture_workers.values():
            worker.pause()
        if self._asr_sessions:
            await asyncio.gather(
                *(s.pause() for s in self._asr_sessions.values()),
                return_exceptions=True,
            )
        if self._meeting_id is not None:
            self._meeting_repo.update_meeting_status(self._meeting_id, status="paused")

    async def _resume_locked(self) -> None:
        self._state = "listening"
        self._error = None
        self._started_monotonic = time.monotonic()
        self._last_level_broadcast_monotonic = time.monotonic()
        self._replay_resume_event.set()

        for worker in self._capture_workers.values():
            worker.resume()
        if self._asr_sessions:
            await asyncio.gather(
                *(s.resume() for s in self._asr_sessions.values()),
                return_exceptions=True,
            )
        if self._meeting_id is not None:
            self._meeting_repo.update_meeting_status(self._meeting_id, status="active")

    async def _toggle_mic_locked(self, mic_enabled: bool | None) -> None:
        target = (not self._mic_enabled) if mic_enabled is None else bool(mic_enabled)
        self._mic_enabled = target
        self._error = None

        if self._state == "idle":
            self._asr_status["mic"] = "idle" if target else "disabled"
            self._audio_levels["mic"] = 0.0
            return

        if not target:
            await self._stop_channel("mic")
        else:
            if "mic" not in self._asr_sessions:
                settings = self._settings_repo.get_settings()
                session = await self._open_asr_channel(
                    "mic",
                    settings=settings,
                    emit_frame_transcripts=False,
                    force_mock=self._is_mock,
                )
                if self._state == "paused":
                    await session.pause()
                self._start_capture_worker_if_live("mic", settings=settings)

    async def _stop_locked(
        self,
        *,
        cancel_replay: bool,
        final_duration_ms: int | None = None,
    ) -> None:
        if cancel_replay and self._replay_task is not None:
            task = self._replay_task
            self._replay_task = None
            self._replay_resume_event.set()
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

        elapsed_ms = (
            final_duration_ms
            if final_duration_ms is not None
            else self._compute_elapsed_ms()
        )
        meeting_id = self._meeting_id
        used_asr_channels = sorted(self._used_asr_channels)
        channel_timelines = dict(self._channel_timeline_ms)

        await self._stop_all_channels()

        if meeting_id is not None:
            if self._on_session_ending is not None:
                try:
                    await self._on_session_ending(meeting_id)
                except Exception as exc:
                    logger.warning("Session ending callback failed for meeting=%s: %s", meeting_id, exc)
            duration_s = max(0, int(round(elapsed_ms / 1000.0)))
            if elapsed_ms > 0 and duration_s == 0:
                duration_s = 1
            self._meeting_repo.update_meeting_status(
                meeting_id,
                status="ended",
                ended_at=utc_now_iso(),
                duration_s=duration_s,
            )
            if self._usage_recorder is not None and elapsed_ms > 0:
                try:
                    settings = self._settings_repo.get_settings()
                    asr_cfg = settings.get("asr", {}) if isinstance(settings, dict) else {}
                    asr_provider_name = (
                        "mock"
                        if self._is_mock
                        else str(asr_cfg.get("provider", "tencent")).strip().lower()
                    )
                    asr_model_name = (
                        "mock-asr"
                        if self._is_mock
                        else str(asr_cfg.get("engine", "16k_zh")).strip()
                    )
                    # OD-020: record one ASR usage entry per active independent ASR channel
                    channels_to_bill: list[AudioChannel | None] = (
                        list(used_asr_channels) if used_asr_channels else [None]
                    )
                    for ch in channels_to_bill:
                        ch_ms = int(channel_timelines.get(ch, 0)) if ch is not None else 0
                        audio_ms_for_ch = ch_ms if ch_ms > 0 else int(elapsed_ms)
                        self._usage_recorder(
                            meeting_id=meeting_id,
                            kind="asr",
                            provider=asr_provider_name,
                            model=asr_model_name,
                            is_mock=self._is_mock,
                            audio_ms=audio_ms_for_ch,
                        )
                except Exception as exc:
                    logger.warning("Failed to record ASR usage for meeting=%s: %s", meeting_id, exc)

        self._state = "idle"
        self._meeting_id = None
        self._meeting_title = None
        self._source_mode = "live" if self._runtime_profile == "production" else "mock"
        self._is_mock = self._runtime_profile != "production"
        self._error = None
        self._started_monotonic = None
        self._accumulated_active_ms = 0
        self._silence_monitor.reset()
        self._echo_dedup.reset()
        self._diarizer.clear_audio()
        self._channel_timeline_ms = {"loopback": 0, "mic": 0}
        self._used_asr_channels = set()
        self._replay_resume_event.set()

    # ------------------------------------------------------------------
    # Replay Pipeline (`.wav` & `.json`, Contract 03 Section 4.3)
    # ------------------------------------------------------------------

    async def start_replay(
        self,
        *,
        raw_filename: str | None,
        file_bytes: bytes,
        meeting_title: str | None = None,
        channel: str = "loopback",
        speed: float = 1.0,
    ) -> ReplayAcceptedResult:
        if not math.isfinite(speed) or speed < 0.5 or speed > 20.0:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Replay speed must be between 0.5 and 20.0",
                details={"speed": speed},
            )

        # Decode & resample off the event loop (also cleans up temp file immediately)
        prepared = await asyncio.to_thread(
            parse_replay_upload,
            raw_filename=raw_filename,
            file_bytes=file_bytes,
            meeting_title=meeting_title,
            default_channel=channel,
        )

        async with self._lock:
            if self._state != "idle":
                raise AppError(
                    code=ErrorCode.MEETING_ALREADY_ACTIVE,
                    status_code=409,
                    message="Another listening or replay meeting session is already active",
                    details={"active_meeting_id": self._meeting_id},
                )

            self._loop = asyncio.get_running_loop()
            settings = self._settings_repo.get_settings()
            # JSON script replay is always simulated; WAV replay follows configured ASR provider
            if prepared.kind == "json":
                is_mock = True
            else:
                asr_provider = self._provider_registry.resolve_asr(settings, self._secret_store)
                is_mock = asr_provider.is_mock

            meeting_id = _make_id("mtg")
            self._meeting_repo.create_meeting(
                meeting_id=meeting_id,
                title=prepared.title,
                kb_ids=[],
                source_mode="replay",
                status="active",
            )

            channels_needed: set[AudioChannel] = {prepared.default_channel}
            if prepared.kind == "json":
                channels_needed.update(u.channel for u in prepared.utterances)
            mic_active = "mic" in channels_needed or bool(
                settings.get("audio", {}).get("mic_enabled", True)
            )

            self._meeting_id = meeting_id
            self._meeting_title = prepared.title
            self._source_mode = "replay"
            self._is_mock = is_mock
            self._mic_enabled = mic_active
            self._error = None
            self._audio_levels = {"loopback": 0.0, "mic": 0.0}
            self._asr_status = {
                "loopback": "idle",
                "mic": "idle" if mic_active else "disabled",
            }
            self._silence_monitor.reset()
            self._echo_dedup.reset()
            self._apply_diarization_settings(settings)
            self._diarizer.reset_meeting()
            self._channel_timeline_ms = {"loopback": 0, "mic": 0}
            self._used_asr_channels = set()
            self._accumulated_active_ms = 0
            self._started_monotonic = time.monotonic()
            self._last_level_broadcast_monotonic = 0.0
            self._replay_resume_event.set()
            self._state = "listening"

            self._suppress_status_push = True
            try:
                emit_frame_asr = prepared.kind == "wav" and is_mock
                for ch in sorted(channels_needed):
                    ch_typed: AudioChannel = "mic" if ch == "mic" else "loopback"
                    await self._open_asr_channel(
                        ch_typed,
                        settings=settings,
                        emit_frame_transcripts=emit_frame_asr,
                        force_mock=is_mock,
                    )
            except Exception:
                await self._stop_locked(cancel_replay=False, final_duration_ms=0)
                raise
            finally:
                self._suppress_status_push = False

            self._replay_task = asyncio.create_task(
                self._run_replay_task(prepared=prepared, speed=speed, meeting_id=meeting_id)
            )

        return ReplayAcceptedResult(
            meeting_id=meeting_id,
            source_mode="replay",
            is_mock=is_mock,
            frame_count=len(prepared.frames),
            duration_ms=prepared.duration_ms,
        )

    async def _run_replay_task(
        self,
        *,
        prepared: PreparedReplay,
        speed: float,
        meeting_id: str,
    ) -> None:
        try:
            await self._emit("status", self.status_payload())
            frame_delay = max(0.001, (FRAME_DURATION_MS / 1000.0) / speed)

            if prepared.kind == "wav":
                first_nonzero_pushed = False
                for frame in prepared.frames:
                    await self._replay_resume_event.wait()
                    if self._meeting_id != meeting_id:
                        return
                    rms = compute_pcm_rms(frame)
                    force_push = not first_nonzero_pushed and rms > 0.0
                    if force_push:
                        first_nonzero_pushed = True
                    await self.ingest_pcm_frame(
                        prepared.default_channel,
                        frame,
                        rms=rms,
                        force_status_broadcast=force_push,
                    )
                    await asyncio.sleep(frame_delay)
            else:
                await self._run_json_script_replay(
                    prepared=prepared,
                    speed=speed,
                    meeting_id=meeting_id,
                )

            # Gracefully finalize replay, persist ended_at & duration_s, and emit state="idle"
            async with self._lock:
                if self._meeting_id == meeting_id:
                    self._replay_task = None
                    self._suppress_status_push = True
                    try:
                        await self._stop_locked(
                            cancel_replay=False,
                            final_duration_ms=prepared.duration_ms,
                        )
                    finally:
                        self._suppress_status_push = False
                    await self._emit("status", self.status_payload())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Replay task failed for meeting=%s: %s", meeting_id, type(exc).__name__)
            async with self._lock:
                if self._meeting_id == meeting_id:
                    self._replay_task = None
                    self._suppress_status_push = True
                    try:
                        await self._stop_locked(cancel_replay=False)
                    finally:
                        self._suppress_status_push = False
                    await self._emit(
                        "error",
                        {"code": "INTERNAL_ERROR", "message": f"Replay failed: {type(exc).__name__}"},
                    )
                    await self._emit("status", self.status_payload())

    async def _run_json_script_replay(
        self,
        *,
        prepared: PreparedReplay,
        speed: float,
        meeting_id: str,
    ) -> None:
        total_frames = len(prepared.frames)
        step_delay = max(0.004, 0.08 / speed)

        for idx, utt in enumerate(prepared.utterances):
            await self._replay_resume_event.wait()
            if self._meeting_id != meeting_id:
                return

            # Pick non-zero synthesized PCM frames belonging to this utterance window
            start_frame = min(total_frames - 1, max(0, utt.start_ms // FRAME_DURATION_MS))
            end_frame = min(total_frames, max(start_frame + 1, utt.end_ms // FRAME_DURATION_MS))
            sample_frames = prepared.frames[start_frame : min(end_frame, start_frame + 3)]
            if not sample_frames and prepared.frames:
                sample_frames = [prepared.frames[idx % total_frames]]

            for f_idx, pcm_frame in enumerate(sample_frames):
                await self._replay_resume_event.wait()
                if self._meeting_id != meeting_id:
                    return
                await self.ingest_pcm_frame(
                    utt.channel,
                    pcm_frame,
                    force_status_broadcast=(f_idx == 0),
                )

            # Emit progressive transcript.partial events
            for partial_text in utt.partials:
                await self._replay_resume_event.wait()
                if self._meeting_id != meeting_id:
                    return
                await self._on_transcript(
                    ASRTranscriptEvent(
                        channel=utt.channel,
                        is_final=False,
                        text=partial_text,
                        start_ms=utt.start_ms,
                        end_ms=utt.end_ms,
                        is_mock=True,
                    )
                )
                await asyncio.sleep(step_delay)

            # Emit finalized transcript.final (runs echo dedup + SQLite persistence + WS broadcast)
            await self._replay_resume_event.wait()
            if self._meeting_id != meeting_id:
                return
            await self._on_transcript(
                ASRTranscriptEvent(
                    channel=utt.channel,
                    is_final=True,
                    text=utt.text,
                    start_ms=utt.start_ms,
                    end_ms=utt.end_ms,
                    is_mock=True,
                )
            )
            await asyncio.sleep(step_delay)

    async def shutdown(self) -> None:
        """Stop all active sessions/workers cleanly during application shutdown."""
        async with self._lock:
            self._suppress_status_push = True
            try:
                await self._stop_locked(cancel_replay=True)
            finally:
                self._suppress_status_push = False
