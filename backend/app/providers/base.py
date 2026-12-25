"""Abstract provider interfaces for Audio, ASR, LLM, and Embedding."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict

import numpy as np

from app.core.errors import AppError, ErrorCode

ConnectivityTarget = Literal["asr", "llm", "embedding"]
AudioChannel = Literal["loopback", "mic"]

DEFAULT_RING_BUFFER_MAX_FRAMES = 750  # 30 seconds at 40ms/frame (~960KB)
# Internal safety ceiling for waiting for a provider terminal response after the stop signal.
# Implementation guard only: D1 has not set a contract-level「末句确认超时预算」.
DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S = 1.0
# Short internal bound for task cancel / ws.close cleanup after the stop deadline expires (R8).
DEFAULT_ASR_STOP_CLOSE_GRACE_S = 0.05


async def bounded_asr_stop_sequence(
    *,
    ws: Any,
    send_lock: asyncio.Lock,
    send_payload: Any | None,
    recv_task: asyncio.Task[Any] | None,
    terminal_event: asyncio.Event,
    terminal_received_fn: Callable[[], bool],
    error_received_fn: Callable[[], bool],
    budget_s: float,
    was_connected: bool,
    reconnect_task: asyncio.Task[Any] | None = None,
    close_grace_s: float = DEFAULT_ASR_STOP_CLOSE_GRACE_S,
) -> tuple[bool, str]:
    """Run ASR stop under a single monotonic deadline covering lock, send, wait, and cancel (R8)."""
    deadline = time.monotonic() + max(0.0, float(budget_s))

    def _remaining() -> float:
        return max(0.0, deadline - time.monotonic())

    if reconnect_task is not None and not reconnect_task.done():
        reconnect_task.cancel()
        try:
            await asyncio.wait_for(reconnect_task, timeout=max(_remaining(), close_grace_s))
        except (asyncio.CancelledError, TimeoutError, Exception):
            pass

    stop_complete = False
    stop_reason = "disconnected"

    if ws is None:
        if not was_connected:
            stop_complete = True
            stop_reason = "not_connected"
        elif terminal_received_fn():
            stop_complete = True
            stop_reason = "terminal"
        elif error_received_fn():
            stop_complete = False
            stop_reason = "provider_error"
        else:
            stop_complete = False
            stop_reason = "disconnected"
    elif send_payload is None:
        stop_complete = terminal_received_fn()
        stop_reason = "terminal" if stop_complete else "disconnected"
    else:
        sent_ok = False
        rem_send = _remaining()
        if rem_send <= 0.0:
            stop_complete = False
            stop_reason = "send_timeout"
        else:
            try:
                async def _send_locked() -> None:
                    async with send_lock:
                        await ws.send(send_payload)

                await asyncio.wait_for(_send_locked(), timeout=rem_send)
                sent_ok = True
            except (TimeoutError, asyncio.TimeoutError):
                stop_complete = False
                stop_reason = "send_timeout"
            except Exception:
                stop_complete = False
                stop_reason = "send_error"

        if sent_ok:
            if recv_task is not None and not recv_task.done():
                rem_wait = _remaining()
                if rem_wait <= 0.0:
                    stop_complete = False
                    stop_reason = "terminal_timeout"
                else:
                    try:
                        await asyncio.wait_for(terminal_event.wait(), timeout=rem_wait)
                    except (TimeoutError, asyncio.TimeoutError):
                        stop_complete = False
                        stop_reason = "terminal_timeout"
                    else:
                        if terminal_received_fn():
                            stop_complete = True
                            stop_reason = "terminal"
                        elif error_received_fn():
                            stop_complete = False
                            stop_reason = "provider_error"
                        else:
                            stop_complete = False
                            stop_reason = "disconnected"
            else:
                if terminal_received_fn():
                    stop_complete = True
                    stop_reason = "terminal"
                elif error_received_fn():
                    stop_complete = False
                    stop_reason = "provider_error"
                else:
                    stop_complete = False
                    stop_reason = "disconnected"

    if recv_task is not None and not recv_task.done():
        recv_task.cancel()
        try:
            await asyncio.wait_for(recv_task, timeout=max(0.01, close_grace_s))
        except (asyncio.CancelledError, TimeoutError, Exception):
            pass

    return stop_complete, stop_reason


@dataclass(frozen=True)
class ConnectivityResult:
    """Result returned by provider connectivity checks (Contract 01 Section 3.5)."""

    target: ConnectivityTarget
    provider: str
    ok: bool
    latency_ms: int
    message: str
    is_mock: bool


@dataclass(frozen=True)
class EmbeddingBatchResult:
    """Batch text embedding result (Contract 02 Section 2.3)."""

    vectors: list[list[float]]
    dim: int
    provider: str
    model: str
    is_mock: bool


@dataclass(frozen=True)
class AudioDeviceInfo:
    """Descriptor for an enumerated audio output (loopback) or input (mic) device."""

    id: str
    name: str
    is_default: bool
    is_loopback: bool
    sample_rate: int
    channels: int


@dataclass(frozen=True)
class AudioDeviceInventory:
    """Result returned by `GET /api/v1/audio/devices` (Contract 03 Section 4.1)."""

    outputs: list[AudioDeviceInfo]
    inputs: list[AudioDeviceInfo]
    backend: Literal["wasapi", "mock"]
    is_mock: bool


@dataclass(frozen=True)
class ASRWordTiming:
    """One word/phrase returned by a real-time ASR engine (stream-relative ms)."""

    text: str
    start_ms: int
    end_ms: int
    punctuation: str = ""


@dataclass(frozen=True)
class ASRTranscriptEvent:
    """Streaming speech recognition result emitted by an `ASRSession`."""

    channel: AudioChannel
    is_final: bool
    text: str
    start_ms: int
    end_ms: int
    is_mock: bool
    words: tuple[ASRWordTiming, ...] = ()


class BoundedPCMFrameBuffer:
    """Bounded FIFO ring buffer holding up to 30s (750 x 40ms) of PCM frames during reconnect."""

    def __init__(self, max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES) -> None:
        if max_frames <= 0:
            raise ValueError(f"max_frames must be > 0, got {max_frames}")
        self._max_frames = max_frames
        self._frames: deque[tuple[bytes, int | None]] = deque()
        self._dropped_frames = 0

    @property
    def max_frames(self) -> int:
        return self._max_frames

    @property
    def dropped_frames(self) -> int:
        return self._dropped_frames

    def __len__(self) -> int:
        return len(self._frames)

    def push(self, frame: bytes, timeline_ms: int | None = None) -> bool:
        """Append a 40ms PCM frame; evicts oldest if full. Returns True if a frame was evicted."""
        evicted = False
        if len(self._frames) >= self._max_frames:
            self._frames.popleft()
            self._dropped_frames += 1
            evicted = True
        self._frames.append((frame, timeline_ms))
        return evicted

    def drain(self) -> list[bytes]:
        """Remove and return all buffered frames in FIFO order."""
        items = [frame for frame, _ in self._frames]
        self._frames.clear()
        return items

    def drain_with_timeline(self) -> list[tuple[bytes, int | None]]:
        """Remove and return buffered frames together with their meeting timeline offsets."""
        items = list(self._frames)
        self._frames.clear()
        return items

    def clear(self) -> None:
        self._frames.clear()


ASRTranscriptCallback = Callable[[ASRTranscriptEvent], Awaitable[None]]
ASRStatusCallback = Callable[[AudioChannel, str], Awaitable[None]]
ASRErrorCallback = Callable[[AudioChannel, str, str], Awaitable[None]]


class ASRSession(ABC):
    """Single-channel streaming ASR session abstraction (`loopback` and `mic` run independently)."""

    @property
    @abstractmethod
    def channel(self) -> AudioChannel:
        """Audio channel owned by this session."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this ASR session is simulated."""

    @property
    @abstractmethod
    def status(self) -> str:
        """Current session status (idle|connecting|connected|reconnecting|paused|error)."""

    @abstractmethod
    async def start(self) -> None:
        """Open the ASR streaming session."""

    @abstractmethod
    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        """Send a single 40ms 16kHz/16bit/mono PCM frame (or buffer while reconnecting).

        `timeline_ms` is the meeting-relative offset of the first sample in this frame.
        Real streaming providers use it to map engine-relative timestamps back onto the
        in-memory meeting audio timeline. Legacy callers may omit it.
        """

    @abstractmethod
    async def pause(self) -> None:
        """Pause audio transmission while keeping session state."""

    @abstractmethod
    async def resume(self) -> None:
        """Resume audio transmission."""

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully flush and close the streaming session.

        Stop accepting new frames, send the provider's end-of-stream signal, and keep the
        receive loop alive until the provider's terminal response (or the bounded drain)
        before releasing the receive/reconnect tasks. Must not schedule a reconnect.
        """


class ConnectivityTestable(ABC):
    """Common interface for providers supporting M1 connectivity tests."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier of the configured provider (e.g., 'mock', 'openai', 'tencent')."""

    @abstractmethod
    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        """Execute a lightweight connectivity probe."""


class ASRProvider(ConnectivityTestable, ABC):
    """Speech-to-text provider abstraction (connectivity + dual-channel M3 streaming)."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this ASR provider is simulated."""

    @abstractmethod
    def create_session(
        self,
        *,
        channel: AudioChannel,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        emit_frame_transcripts: bool = False,
        hotwords: Sequence[str] | None = None,
    ) -> ASRSession:
        """Create an independent streaming ASR session for one audio channel."""


class LLMTextMessage(TypedDict):
    """Plain-text chat message for non-streaming completion (no multimodal arrays)."""

    role: str
    content: str


@dataclass(frozen=True)
class LLMToolCall:
    """One structured tool call requested by the model (never executed by the provider)."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class LLMCompletionResponse:
    """Non-streaming chat completion result with provenance taken from the Provider."""

    content: str | None
    tool_calls: tuple[LLMToolCall, ...] = ()
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    provider: str = ""
    model: str = ""
    is_mock: bool = False


# CCR-024 §3.1: every window shares one 300s logical-task budget; single send capped at 60s.
LLM_COMPLETION_TOTAL_BUDGET_S = 300.0
LLM_COMPLETION_SINGLE_TIMEOUT_CAP_S = 60.0


@dataclass
class LLMCompletionBudget:
    """Monotonic total budget and per-logical-task compatibility state.

    Share one instance across all windows of a logical extraction task so total budget,
    the single `response_format` compatibility retry, and sticky plain-format mode apply
    per logical task. Independent counters are tracked separately.
    """

    total_budget_s: float = LLM_COMPLETION_TOTAL_BUDGET_S
    started_monotonic: float = field(default_factory=time.monotonic)
    format_retry_used: bool = False
    plain_format_mode: bool = False
    logical_tasks: int = 1
    window_requests: int = 0
    format_retries: int = 0
    connect_attempts: int = 0
    pool_discards: int = 0

    def remaining_seconds(self) -> float:
        return max(0.0, float(self.total_budget_s) - (time.monotonic() - self.started_monotonic))


class LLMProvider(ConnectivityTestable, ABC):
    """Large language model provider abstraction (M4 streaming explain & follow-up Q&A)."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured LLM model identifier."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this LLM provider is simulated."""

    @abstractmethod
    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        """Stream chat completion text deltas for the given messages."""

    async def complete_chat_response(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        timeout_ms: int = 60000,
        temperature: float = 0.1,
        budget: LLMCompletionBudget | None = None,
    ) -> LLMCompletionResponse:
        """Non-streaming chat completion (`stream=False`) for structured extraction.

        Non-abstract default explicitly fails for stream-only legacy doubles: it never
        calls Mock and never concatenates `stream_chat` deltas as a structured result.
        """
        _ = (messages, response_format, tools, tool_choice, timeout_ms, temperature, budget)
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider does not support non-streaming chat completion responses",
            details={"reason": "non_stream_not_supported"},
        )


class EmbeddingProvider(ConnectivityTestable, ABC):
    """Text embedding provider abstraction (M2 indexing & hybrid search)."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured embedding model identifier."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this embedding provider is simulated."""

    @abstractmethod
    async def embed_texts(
        self,
        texts: list[str],
        *,
        timeout_ms: int = 30000,
    ) -> EmbeddingBatchResult:
        """Embed a batch of texts into dense float vectors."""


class AudioCaptureProvider(ABC):
    """Dual-channel audio capture abstraction (WASAPI loopback + mic or mock fallback)."""

    def prepare_live_capture(self) -> None:
        """Initialize provider-level resources needed before starting live workers."""

    def shutdown(self) -> None:
        """Release provider-level resources when the backend is shutting down."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this capture provider is simulated."""

    @abstractmethod
    def list_devices(self) -> list[dict[str, str]]:
        """List available output/input device descriptors (legacy summary)."""

    @abstractmethod
    def list_device_inventory(self) -> AudioDeviceInventory:
        """Return full Contract 03 Section 4.1 audio device inventory."""

    def probe_live_device(
        self,
        channel: AudioChannel,
        device_id: str = "default",
    ) -> AudioDeviceInfo:
        """Verify that a real non-mock capture device exists and can be opened."""
        inv = self.list_device_inventory()
        if inv.is_mock:
            raise AppError(
                code=ErrorCode.AUDIO_DEVICE_UNAVAILABLE,
                status_code=503,
                message="未检测到可用的 Windows WASAPI 真实音频采集设备",
                details={"channel": channel, "device_id": device_id},
            )
        target_id = (device_id or "default").strip() or "default"
        candidates = inv.outputs if channel == "loopback" else inv.inputs
        matched = next((d for d in candidates if d.id == target_id), None)
        if matched is None:
            label = "系统输出回采" if channel == "loopback" else "麦克风输入"
            raise AppError(
                code=ErrorCode.AUDIO_DEVICE_UNAVAILABLE,
                status_code=503,
                message=f"所选{label}设备（{target_id}）不存在或已拔出，请在系统设置中重新选择",
                details={"channel": channel, "device_id": target_id},
            )
        return matched


class SpeakerDiarizationProvider(ABC):
    """Local speaker segmentation + embedding provider (CPU ONNX, no audio persistence)."""

    @property
    @abstractmethod
    def backend_name(self) -> Literal["sherpa_onnx", "unavailable"]:
        """Diagnostic backend identifier exposed through `status.diarization_backend`."""

    @property
    @abstractmethod
    def is_available(self) -> bool:
        """Whether required model files and runtime dependencies are present."""

    @property
    @abstractmethod
    def models_dir(self) -> Path:
        """Directory containing the ONNX model files."""

    @abstractmethod
    def segment_turns(self, pcm_16k_mono: bytes) -> list[tuple[int, int, int]]:
        """Return ordered `(start_ms, end_ms, local_speaker_label)` turns for one utterance."""

    @abstractmethod
    def extract_embedding(self, pcm_16k_mono: bytes) -> np.ndarray | None:
        """Return an L2-normalized 192-d float32 speaker embedding, or None if too short/silent."""
