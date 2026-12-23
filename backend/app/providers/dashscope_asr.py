"""Alibaba Cloud DashScope real-time ASR provider (Paraformer / Fun-ASR WebSocket inference)."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable, Sequence
import hashlib
import inspect
import json
import logging
import os
import time
from typing import Any
from urllib.parse import urlparse
import uuid

import httpx
import websockets

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy, is_loopback_host
from app.providers.base import (
    DEFAULT_ASR_STOP_CLOSE_GRACE_S,
    DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S,
    DEFAULT_RING_BUFFER_MAX_FRAMES,
    bounded_asr_stop_sequence,
    ASRErrorCallback,
    ASRProvider,
    ASRSession,
    ASRStatusCallback,
    ASRTranscriptCallback,
    ASRTranscriptEvent,
    ASRWordTiming,
    AudioChannel,
    BoundedPCMFrameBuffer,
    ConnectivityResult,
)

logger = logging.getLogger(__name__)

DEFAULT_DASHSCOPE_ASR_WS_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
DEFAULT_DASHSCOPE_REALTIME_WS_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)


def _resolve_loopback_ws_override(env_var: str, official_url: str) -> str:
    if os.environ.get("MC_RUNTIME_PROFILE", "").strip().lower() == "production":
        return official_url
    override = os.environ.get(env_var, "").strip()
    if override:
        parsed = urlparse(override)
        if parsed.scheme.lower() in {"ws", "wss"} and is_loopback_host(parsed.hostname or ""):
            return override
        logger.warning("Ignoring non-loopback %s override", env_var)
    return official_url


def resolve_default_dashscope_realtime_ws_url() -> str:
    return _resolve_loopback_ws_override(
        "MC_DASHSCOPE_REALTIME_ASR_WS_URL",
        DEFAULT_DASHSCOPE_REALTIME_WS_URL,
    )
DEFAULT_DASHSCOPE_CUSTOMIZATION_URL = (
    "https://dashscope.aliyuncs.com/api/v1/services/audio/asr/customization"
)
DEFAULT_DASHSCOPE_ASR_MODEL = "paraformer-realtime-v2"
QWEN3_REALTIME_ASR_MODEL = "qwen3-asr-flash-realtime"
DEFAULT_MAX_SENTENCE_SILENCE_MS = 500
SUPPORTED_DASHSCOPE_ASR_MODELS = frozenset(
    {
        "paraformer-realtime-v2",
        "fun-asr-realtime",
        QWEN3_REALTIME_ASR_MODEL,
    }
)

_VOCABULARY_ID_CACHE: dict[tuple[str, str, str], str] = {}
_MAX_VOCAB_CACHE_ENTRIES = 64


def clear_dashscope_vocabulary_cache() -> None:
    """Clear in-memory DashScope speech-biasing vocabulary_id cache (for tests)."""
    _VOCABULARY_ID_CACHE.clear()

DashScopeWSConnector = Callable[..., Awaitable[Any]]

_CONNECT_PARAMS = inspect.signature(websockets.connect).parameters
_HEADERS_KWARG = "additional_headers" if "additional_headers" in _CONNECT_PARAMS else "extra_headers"
_SUPPORTS_PROXY_KWARG = "proxy" in _CONNECT_PARAMS


def normalize_dashscope_asr_model(engine: str | None) -> str:
    """Resolve a valid DashScope real-time ASR model name from settings.asr.engine."""
    cleaned = (engine or "").strip()
    if cleaned in SUPPORTED_DASHSCOPE_ASR_MODELS:
        return cleaned
    if cleaned and cleaned.lower() not in {"16k_zh", "bigmodel", "mock"}:
        logger.warning(
            "Unsupported DashScope real-time ASR engine %r; normalizing to %r",
            cleaned,
            DEFAULT_DASHSCOPE_ASR_MODEL,
        )
    return DEFAULT_DASHSCOPE_ASR_MODEL


def _validate_dashscope_api_key(api_key: str | None) -> str:
    cleaned = (api_key or "").strip()
    if not cleaned:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message="DashScope ASR API key is not configured in runtime memory",
        )
    try:
        cleaned.encode("ascii")
    except UnicodeEncodeError as exc:
        raise AppError(
            code=ErrorCode.PROVIDER_AUTH_FAILED,
            status_code=400,
            message="DashScope ASR API key contains invalid non-ASCII characters; please check and re-save",
        ) from exc
    return cleaned


async def _default_dashscope_ws_connector(
    url: str,
    headers: dict[str, str],
    open_timeout: float,
    proxy_url: str | None = None,
) -> Any:
    if proxy_url and not _SUPPORTS_PROXY_KWARG:
        raise AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=502,
            message="当前 websockets 版本不支持显式代理，请升级依赖或改用直连",
            details={
                "network": {
                    "stage": "config",
                    "advice": "升级 websockets 或切换到直连网络模式",
                }
            },
        )
    kwargs: dict[str, Any] = {
        _HEADERS_KWARG: headers,
        "open_timeout": open_timeout,
        "ping_interval": 20,
        "ping_timeout": 20,
    }
    if _SUPPORTS_PROXY_KWARG:
        kwargs["proxy"] = proxy_url
    return await websockets.connect(url, **kwargs)


async def _invoke_ws_connector(
    connector: DashScopeWSConnector,
    url: str,
    headers: dict[str, str],
    open_timeout: float,
    proxy_url: str | None,
) -> Any:
    """Call injected connectors with proxy support while keeping legacy 3-arg fakes working."""

    try:
        signature = inspect.signature(connector)
        signature.bind(url, headers, open_timeout, proxy_url)
    except (TypeError, ValueError):
        return await connector(url, headers, open_timeout)
    return await connector(url, headers, open_timeout, proxy_url)


async def _open_dashscope_ws(
    *,
    connector: DashScopeWSConnector,
    network_policy: NetworkPolicy,
    url: str,
    headers: dict[str, str],
    open_timeout: float,
    timeout_ms: int,
) -> Any:
    attempts = network_policy.iter_attempts(url)
    last_error: AppError | None = None
    for attempt in attempts:
        try:
            return await asyncio.wait_for(
                _invoke_ws_connector(
                    connector,
                    url,
                    headers,
                    open_timeout,
                    network_policy.websocket_proxy_url(attempt),
                ),
                timeout=open_timeout,
            )
        except AppError:
            raise
        except Exception as exc:
            error = network_policy.map_websocket_exception(
                exc,
                target_label="DashScope ASR",
                attempt=attempt,
                timeout_ms=timeout_ms,
            )
            network_policy.log_network_failure(error, target_label="DashScope ASR")
            last_error = error
            if network_policy.should_retry(attempt, attempts, error):
                continue
            raise error from exc
    if last_error is not None:
        raise last_error
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message="DashScope ASR endpoint is unreachable",
    )


def _build_run_task_message(
    *,
    task_id: str,
    model: str,
    sample_rate: int = 16000,
    max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
    vocabulary_id: str | None = None,
) -> str:
    parameters: dict[str, Any] = {
        "format": "pcm",
        "sample_rate": sample_rate,
        "language_hints": ["zh", "en"],
    }
    if max_sentence_silence_ms is not None:
        clamped = max(250, min(1200, int(max_sentence_silence_ms)))
        parameters.update(
            {
                "semantic_punctuation_enabled": False,
                "punctuation_prediction_enabled": True,
                "max_sentence_silence": clamped,
            }
        )
    if vocabulary_id and vocabulary_id.strip():
        parameters["vocabulary_id"] = vocabulary_id.strip()
    payload: dict[str, Any] = {
        "header": {
            "action": "run-task",
            "task_id": task_id,
            "streaming": "duplex",
        },
        "payload": {
            "task_group": "audio",
            "task": "asr",
            "function": "recognition",
            "model": model,
            "parameters": parameters,
            "input": {},
        },
    }
    return json.dumps(payload, ensure_ascii=False)


async def _resolve_dashscope_vocabulary_id(
    *,
    api_key: str,
    target_model: str,
    hotwords: Sequence[str],
    network_policy: NetworkPolicy,
    http_transport: httpx.AsyncBaseTransport | None = None,
    customization_url: str = DEFAULT_DASHSCOPE_CUSTOMIZATION_URL,
    timeout_s: float = 4.0,
) -> str | None:
    """Create or reuse a cached DashScope speech-biasing vocabulary_id; gracefully returns None on failure."""
    cleaned_words = [str(w).strip()[:32] for w in hotwords if str(w).strip()][:100]
    if not cleaned_words:
        return None

    key_fp = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
    words_fp = hashlib.sha256("\n".join(cleaned_words).encode("utf-8")).hexdigest()
    cache_key = (key_fp, target_model, words_fp)
    cached = _VOCABULARY_ID_CACHE.get(cache_key)
    if cached:
        return cached

    body = {
        "model": "speech-biasing",
        "input": {
            "action": "create_vocabulary",
            "target_model": target_model,
            "prefix": "mc",
            "vocabulary": [{"text": w, "weight": 4} for w in cleaned_words],
        },
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        attempts = network_policy.iter_attempts(customization_url)
    except Exception as exc:
        logger.warning(
            "DashScope speech-biasing skipped due to network policy error (%s); proceeding without vocabulary_id",
            type(exc).__name__,
        )
        return None

    for attempt in attempts:
        try:
            client_kwargs: dict[str, Any] = {
                "timeout": httpx.Timeout(max(0.5, timeout_s)),
                "trust_env": False,
            }
            if http_transport is not None:
                client_kwargs["transport"] = http_transport
            else:
                proxy = network_policy.httpx_proxy(attempt)
                if proxy is not None:
                    client_kwargs["proxy"] = proxy

            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(customization_url, headers=headers, json=body)

            if resp.status_code != 200:
                logger.warning(
                    "DashScope speech-biasing HTTP %d for model=%s (hotword_count=%d); proceeding without vocabulary_id",
                    resp.status_code,
                    target_model,
                    len(cleaned_words),
                )
                return None

            data = resp.json()
            vocab_id = str(
                (data.get("output") or {}).get("vocabulary_id", "") if isinstance(data, dict) else ""
            ).strip()
            if vocab_id:
                if len(_VOCABULARY_ID_CACHE) >= _MAX_VOCAB_CACHE_ENTRIES:
                    _VOCABULARY_ID_CACHE.pop(next(iter(_VOCABULARY_ID_CACHE)))
                _VOCABULARY_ID_CACHE[cache_key] = vocab_id
                return vocab_id
            return None
        except Exception as exc:
            logger.warning(
                "DashScope speech-biasing attempt %s failed (%s); proceeding without vocabulary_id",
                attempt.label,
                type(exc).__name__,
            )
            continue
    return None


def _build_qwen_session_update_message(
    *,
    hotwords: Sequence[str] | None = None,
    max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
) -> str:
    silence_ms = (
        max(250, min(1200, int(max_sentence_silence_ms)))
        if max_sentence_silence_ms is not None
        else DEFAULT_MAX_SENTENCE_SILENCE_MS
    )
    transcription_cfg: dict[str, Any] = {
        "model": QWEN3_REALTIME_ASR_MODEL,
        "language": "zh",
    }
    cleaned_words = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
    if cleaned_words:
        transcription_cfg["corpus"] = {"text": " ".join(cleaned_words)}

    payload: dict[str, Any] = {
        "event_id": f"evt_{uuid.uuid4().hex[:12]}",
        "type": "session.update",
        "session": {
            "modalities": ["text"],
            "input_audio_format": "pcm",
            "sample_rate": 16000,
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.2,
                "silence_duration_ms": silence_ms,
            },
            "input_audio_transcription": transcription_cfg,
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _build_finish_task_message(*, task_id: str) -> str:
    payload: dict[str, Any] = {
        "header": {
            "action": "finish-task",
            "task_id": task_id,
            "streaming": "duplex",
        },
        "payload": {
            "input": {},
        },
    }
    return json.dumps(payload, ensure_ascii=False)


class DashScopeRealtimeASRSession(ASRSession):
    """Alibaba Cloud DashScope Paraformer WebSocket streaming ASR session."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        api_key: str,
        model: str = DEFAULT_DASHSCOPE_ASR_MODEL,
        ws_url: str = DEFAULT_DASHSCOPE_ASR_WS_URL,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        ws_connector: DashScopeWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        ring_buffer_max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES,
        base_backoff_s: float = 0.5,
        max_backoff_s: float = 10.0,
        hotwords: Sequence[str] | None = None,
        start_timeout_s: float = 10.0,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
        http_transport: httpx.AsyncBaseTransport | None = None,
        customization_url: str = DEFAULT_DASHSCOPE_CUSTOMIZATION_URL,
        stop_drain_timeout_s: float = DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S,
    ) -> None:
        self._channel = channel
        self._api_key = _validate_dashscope_api_key(api_key)
        self._model = normalize_dashscope_asr_model(model)
        self._ws_url = ws_url.strip() or DEFAULT_DASHSCOPE_ASR_WS_URL
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_error = on_error
        self._ws_connector = ws_connector or _default_dashscope_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._http_transport = http_transport
        self._customization_url = customization_url
        self._ring_buffer = BoundedPCMFrameBuffer(max_frames=ring_buffer_max_frames)
        self._base_backoff_s = max(0.0, float(base_backoff_s))
        self._max_backoff_s = max(self._base_backoff_s, float(max_backoff_s))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
        self._start_timeout_s = max(1.0, float(start_timeout_s))
        self._stop_drain_timeout_s = max(0.0, float(stop_drain_timeout_s))
        self._max_sentence_silence_ms = (
            max(250, min(1200, int(max_sentence_silence_ms)))
            if max_sentence_silence_ms is not None
            else None
        )

        self._status = "idle"
        self._paused = False
        self._stopped = False
        self._ws: Any = None
        self._task_id: str | None = None
        self._task_started = asyncio.Event()
        self._last_task_failure: tuple[str, str] | None = None
        self._send_lock = asyncio.Lock()
        self._recv_task: asyncio.Task[None] | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_attempts = 0
        self._task_base_timeline_ms: int | None = None
        self._sent_audio_ms: int = 0
        self._next_timeline_ms: int | None = None
        self._stop_terminal = asyncio.Event()
        self._stop_terminal_received = False
        self._stop_error_received = False
        self._stop_draining = False
        self._stop_completed = False
        self._last_stop_complete = True
        self._last_stop_reason = "idle"
        self._emitted_finals: set[tuple[int, str]] = set()

    @property
    def last_stop_complete(self) -> bool:
        return self._last_stop_complete

    @property
    def last_stop_reason(self) -> str:
        return self._last_stop_reason

    @property
    def channel(self) -> AudioChannel:
        return self._channel

    @property
    def is_mock(self) -> bool:
        return False

    @property
    def status(self) -> str:
        return self._status

    @property
    def ring_buffer(self) -> BoundedPCMFrameBuffer:
        return self._ring_buffer

    @property
    def hotwords(self) -> list[str]:
        return list(self._hotwords)

    async def _set_status(self, new_status: str) -> None:
        if self._status == new_status:
            return
        self._status = new_status
        if self._on_status is not None:
            await self._on_status(self._channel, new_status)

    async def start(self) -> None:
        self._stopped = False
        self._paused = False
        self._stop_completed = False
        self._stop_draining = False
        await self._connect_once()

    async def _connect_once(self) -> None:
        await self._set_status("connecting")
        self._task_started.clear()
        self._stop_terminal.clear()
        self._last_task_failure = None
        self._task_base_timeline_ms = None
        self._sent_audio_ms = 0
        self._next_timeline_ms = None
        task_id = uuid.uuid4().hex
        headers = {
            "Authorization": f"bearer {self._api_key}",
            "X-DashScope-DataInspection": "enable",
        }
        vocab_id: str | None = None
        if self._hotwords:
            vocab_id = await _resolve_dashscope_vocabulary_id(
                api_key=self._api_key,
                target_model=self._model,
                hotwords=self._hotwords,
                network_policy=self._network_policy,
                http_transport=self._http_transport,
                customization_url=self._customization_url,
                timeout_s=min(4.0, self._start_timeout_s),
            )

        ws = await _open_dashscope_ws(
            connector=self._ws_connector,
            network_policy=self._network_policy,
            url=self._ws_url,
            headers=headers,
            open_timeout=self._start_timeout_s,
            timeout_ms=int(self._start_timeout_s * 1000),
        )

        self._ws = ws
        self._task_id = task_id

        await ws.send(
            _build_run_task_message(
                task_id=task_id,
                model=self._model,
                max_sentence_silence_ms=self._max_sentence_silence_ms,
                vocabulary_id=vocab_id,
            )
        )
        self._recv_task = asyncio.create_task(self._recv_loop(ws))

        try:
            await asyncio.wait_for(self._task_started.wait(), timeout=self._start_timeout_s)
        except TimeoutError as exc:
            await self._close_ws_quietly()
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message="DashScope ASR did not emit task-started within timeout",
            ) from exc

        if self._last_task_failure is not None:
            err_code, err_msg = self._last_task_failure
            lower_code = err_code.lower()
            if any(k in lower_code for k in ("auth", "invalidapikey", "unauthorized", "forbidden", "accessdenied")):
                raise AppError(
                    code=ErrorCode.PROVIDER_AUTH_FAILED,
                    status_code=502,
                    message=f"DashScope ASR authentication failed: {err_msg}",
                )
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message=f"DashScope ASR task failed ({err_code}): {err_msg}",
            )

        if self._ws is None or self._stopped:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="DashScope ASR task closed before streaming started",
            )

        if not await self._flush_ring_buffer():
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="DashScope ASR disconnected while replaying buffered audio",
            )
        self._reconnect_attempts = 0
        await self._set_status("connected")

    def _note_sent_frame_timeline(self, pcm_frame: bytes, timeline_ms: int | None) -> None:
        """Advance the session engine clock; re-anchor on a timeline discontinuity.

        DashScope reports sentence times relative to the audio sent in this task. A
        pause/resume or a service-side channel anchor can leave a gap between the next
        frame's meeting timeline and the previous burst, so a new burst maps engine 0 to
        `timeline_ms - 已发送音频时长` instead of the first frame's original anchor.
        """
        frame_ms = max(1, len(pcm_frame) // 32)
        if timeline_ms is not None:
            needs_anchor = self._task_base_timeline_ms is None
            if (
                not needs_anchor
                and self._next_timeline_ms is not None
                and abs(int(timeline_ms) - self._next_timeline_ms) > 20
            ):
                needs_anchor = True
            if needs_anchor:
                self._task_base_timeline_ms = int(timeline_ms) - self._sent_audio_ms
            self._next_timeline_ms = int(timeline_ms) + frame_ms
        self._sent_audio_ms += frame_ms

    async def _flush_ring_buffer(self) -> bool:
        if self._ws is None or len(self._ring_buffer) == 0:
            return True
        buffered_frames = self._ring_buffer.drain_with_timeline()
        for idx, (frame, frame_timeline_ms) in enumerate(buffered_frames):
            try:
                async with self._send_lock:
                    if self._ws is None:
                        raise ConnectionError("WebSocket closed during buffer replay")
                    await self._ws.send(frame)
                self._note_sent_frame_timeline(frame, frame_timeline_ms)
            except Exception:
                for unsent in buffered_frames[idx:]:
                    self._ring_buffer.push(unsent[0], unsent[1])
                self._schedule_reconnect("DashScope ASR interrupted while flushing buffered frames")
                return False
        return True

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        if self._stopped or self._paused:
            return
        if self._ws is None or self._status != "connected" or not self._task_started.is_set():
            evicted = self._ring_buffer.push(pcm_frame, timeline_ms)
            if evicted and self._ring_buffer.dropped_frames % 25 == 1:
                logger.warning(
                    "DashScope ASR %s ring buffer overflow: dropped %d oldest PCM frame(s)",
                    self._channel,
                    self._ring_buffer.dropped_frames,
                )
            return

        try:
            async with self._send_lock:
                if self._ws is None:
                    raise ConnectionError("DashScope ASR socket unavailable")
                await self._ws.send(pcm_frame)
            self._note_sent_frame_timeline(pcm_frame, timeline_ms)
        except Exception as exc:
            logger.warning(
                "DashScope ASR %s send_frame failed (%s); buffering & reconnecting",
                self._channel,
                type(exc).__name__,
            )
            self._ring_buffer.push(pcm_frame, timeline_ms)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"DashScope ASR disconnected: {type(exc).__name__}")

    def _schedule_reconnect(self, reason: str) -> None:
        if self._stopped:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = asyncio.create_task(self._reconnect_loop(reason))

    async def _reconnect_loop(self, reason: str) -> None:
        await self._set_status("reconnecting")
        if self._on_error is not None:
            await self._on_error(self._channel, "ASR_RECONNECTING", reason)

        while not self._stopped:
            delay = min(self._max_backoff_s, self._base_backoff_s * (2**self._reconnect_attempts))
            self._reconnect_attempts += 1
            if delay > 0:
                await asyncio.sleep(delay)
            if self._stopped:
                return
            try:
                await self._connect_once()
                return
            except Exception as exc:
                logger.warning(
                    "DashScope ASR %s reconnect attempt %d failed: %s",
                    self._channel,
                    self._reconnect_attempts,
                    type(exc).__name__,
                )
                await self._set_status("reconnecting")

    async def _recv_loop(self, ws: Any) -> None:
        try:
            while not self._stopped or self._stop_draining:
                raw_msg = await ws.recv()
                if raw_msg is None:
                    break
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8", errors="replace")
                await self._handle_server_message(str(raw_msg))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._stopped:
                return
            logger.warning("DashScope ASR %s receive loop disconnected: %s", self._channel, type(exc).__name__)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"DashScope ASR receive closed: {type(exc).__name__}")
        finally:
            self._stop_terminal.set()

    async def _handle_server_message(self, raw_text: str) -> None:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return

        header = data.get("header")
        if not isinstance(header, dict):
            return
        event = str(header.get("event", "")).strip()

        if event == "task-started":
            self._task_started.set()
            return

        if event == "task-failed":
            err_code = str(header.get("error_code", "ASR_TASK_FAILED")).strip() or "ASR_TASK_FAILED"
            err_msg = str(header.get("error_message", "DashScope ASR task failed")).strip()
            self._last_task_failure = (err_code, err_msg)
            self._stop_error_received = True
            try:
                await self._close_ws_quietly()
                if self._on_error is not None:
                    await self._on_error(self._channel, err_code, err_msg)
            finally:
                # Signal waiters only after close and _on_error dispatch so callers that
                # clear the callback token on failure cannot race ahead (Py 3.11 CI).
                self._task_started.set()
                self._stop_terminal.set()
            return

        if event == "task-finished":
            # DashScope Paraformer 终态
            self._stop_terminal_received = True
            self._stop_terminal.set()
            return

        if event != "result-generated":
            return

        payload = data.get("payload")
        if not isinstance(payload, dict):
            return
        output = payload.get("output")
        if not isinstance(output, dict):
            return
        sentence = output.get("sentence")
        if not isinstance(sentence, dict):
            return

        text = str(sentence.get("text", "")).strip()
        if not text:
            return

        is_final = bool(sentence.get("sentence_end", False))
        begin_time = sentence.get("begin_time")
        end_time = sentence.get("end_time")
        base_ms = self._task_base_timeline_ms or 0
        raw_start_ms = max(0, int(begin_time)) if isinstance(begin_time, (int, float)) else 0
        raw_end_ms = max(raw_start_ms, int(end_time)) if isinstance(end_time, (int, float)) else raw_start_ms

        if is_final:
            dedupe_key = (raw_start_ms, text)
            if dedupe_key in self._emitted_finals:
                return
            self._emitted_finals.add(dedupe_key)

        words: list[ASRWordTiming] = []
        raw_words = sentence.get("words")
        if isinstance(raw_words, list):
            for raw_word in raw_words:
                if not isinstance(raw_word, dict):
                    continue
                word_text = str(raw_word.get("text", "")).strip()
                if not word_text:
                    continue
                w_begin = raw_word.get("begin_time")
                w_end = raw_word.get("end_time")
                w_start = (
                    max(0, int(w_begin)) if isinstance(w_begin, (int, float)) else raw_start_ms
                )
                w_end_ms = (
                    max(w_start, int(w_end))
                    if isinstance(w_end, (int, float))
                    else w_start
                )
                words.append(
                    ASRWordTiming(
                        text=word_text,
                        start_ms=base_ms + w_start,
                        end_ms=base_ms + w_end_ms,
                        punctuation=str(raw_word.get("punctuation", "") or ""),
                    )
                )

        evt = ASRTranscriptEvent(
            channel=self._channel,
            text=text,
            is_final=is_final,
            start_ms=base_ms + raw_start_ms,
            end_ms=base_ms + raw_end_ms,
            is_mock=False,
            words=tuple(words),
        )
        await self._on_transcript(evt)

    async def pause(self) -> None:
        self._paused = True
        await self._set_status("paused")

    async def resume(self) -> None:
        self._paused = False
        if self._ws is not None and self._task_started.is_set():
            await self._set_status("connected")
        elif not self._stopped:
            self._schedule_reconnect("Resuming DashScope ASR session")

    async def _close_ws_quietly(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), timeout=DEFAULT_ASR_STOP_CLOSE_GRACE_S)
            except Exception:
                pass

    async def stop(self) -> None:
        if self._stop_completed:
            return
        was_connected = self._status != "idle"
        self._stopped = True
        self._paused = False
        self._stop_draining = True
        self._stop_terminal.clear()
        self._stop_terminal_received = False
        self._stop_error_received = False
        reconnect_task = self._reconnect_task
        self._reconnect_task = None
        recv_task = self._recv_task
        ws = self._ws
        task_id = self._task_id

        try:
            complete, reason = await bounded_asr_stop_sequence(
                ws=ws,
                send_lock=self._send_lock,
                send_payload=_build_finish_task_message(task_id=task_id)
                if (ws is not None and task_id is not None)
                else None,
                recv_task=recv_task,
                terminal_event=self._stop_terminal,
                terminal_received_fn=lambda: self._stop_terminal_received,
                error_received_fn=lambda: self._stop_error_received,
                budget_s=self._stop_drain_timeout_s,
                was_connected=was_connected,
                reconnect_task=reconnect_task,
            )
        finally:
            self._stop_draining = False

        self._recv_task = None
        self._last_stop_complete = complete
        self._last_stop_reason = reason
        if not complete and reason != "not_connected":
            logger.warning("DashScope ASR %s stop incomplete: reason=%s", self._channel, reason)

        await self._close_ws_quietly()
        await self._set_status("closed")
        self._stop_completed = True


class DashScopeQwenRealtimeASRSession(ASRSession):
    """Alibaba Cloud DashScope Qwen3-ASR-Flash-Realtime WebSocket session (/api-ws/v1/realtime)."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        api_key: str,
        ws_url: str = DEFAULT_DASHSCOPE_REALTIME_WS_URL,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        ws_connector: DashScopeWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        ring_buffer_max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES,
        base_backoff_s: float = 0.5,
        max_backoff_s: float = 10.0,
        hotwords: Sequence[str] | None = None,
        start_timeout_s: float = 10.0,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
        stop_drain_timeout_s: float = DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S,
    ) -> None:
        self._channel = channel
        self._api_key = _validate_dashscope_api_key(api_key)
        self._ws_url = ws_url.strip() or DEFAULT_DASHSCOPE_REALTIME_WS_URL
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_error = on_error
        self._ws_connector = ws_connector or _default_dashscope_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._ring_buffer = BoundedPCMFrameBuffer(max_frames=ring_buffer_max_frames)
        self._base_backoff_s = max(0.0, float(base_backoff_s))
        self._max_backoff_s = max(self._base_backoff_s, float(max_backoff_s))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
        self._start_timeout_s = max(1.0, float(start_timeout_s))
        self._stop_drain_timeout_s = max(0.0, float(stop_drain_timeout_s))
        self._max_sentence_silence_ms = (
            max(250, min(1200, int(max_sentence_silence_ms)))
            if max_sentence_silence_ms is not None
            else None
        )

        self._status = "idle"
        self._paused = False
        self._stopped = False
        self._ws: Any = None
        self._session_ready = asyncio.Event()
        self._last_session_failure: tuple[str, str] | None = None
        self._send_lock = asyncio.Lock()
        self._recv_task: asyncio.Task[None] | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_attempts = 0
        self._task_base_timeline_ms: int | None = None
        self._stop_terminal = asyncio.Event()
        self._stop_terminal_received = False
        self._stop_error_received = False
        self._stop_draining = False
        self._stop_completed = False
        self._last_stop_complete = True
        self._last_stop_reason = "idle"
        self._emitted_finals: set[tuple[int, str]] = set()
        self._sent_audio_ms: int = 0
        self._next_timeline_ms: int | None = None
        self._current_utt_start_ms: int = 0
        self._partial_delta_buffer: str = ""

    @property
    def last_stop_complete(self) -> bool:
        return self._last_stop_complete

    @property
    def last_stop_reason(self) -> str:
        return self._last_stop_reason

    @property
    def channel(self) -> AudioChannel:
        return self._channel

    @property
    def is_mock(self) -> bool:
        return False

    @property
    def status(self) -> str:
        return self._status

    @property
    def ring_buffer(self) -> BoundedPCMFrameBuffer:
        return self._ring_buffer

    @property
    def hotwords(self) -> list[str]:
        return list(self._hotwords)

    async def _set_status(self, new_status: str) -> None:
        if self._status == new_status:
            return
        self._status = new_status
        if self._on_status is not None:
            await self._on_status(self._channel, new_status)

    async def start(self) -> None:
        self._stopped = False
        self._paused = False
        self._stop_completed = False
        self._stop_draining = False
        await self._connect_once()

    async def _connect_once(self) -> None:
        await self._set_status("connecting")
        self._session_ready.clear()
        self._stop_terminal.clear()
        self._last_session_failure = None
        self._task_base_timeline_ms = None
        self._sent_audio_ms = 0
        self._next_timeline_ms = None
        self._current_utt_start_ms = 0
        self._partial_delta_buffer = ""

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "OpenAI-Beta": "realtime=v1",
        }
        ws = await _open_dashscope_ws(
            connector=self._ws_connector,
            network_policy=self._network_policy,
            url=self._ws_url,
            headers=headers,
            open_timeout=self._start_timeout_s,
            timeout_ms=int(self._start_timeout_s * 1000),
        )
        self._ws = ws
        await ws.send(
            _build_qwen_session_update_message(
                hotwords=self._hotwords,
                max_sentence_silence_ms=self._max_sentence_silence_ms,
            )
        )
        self._recv_task = asyncio.create_task(self._recv_loop(ws))

        try:
            await asyncio.wait_for(self._session_ready.wait(), timeout=self._start_timeout_s)
        except TimeoutError as exc:
            await self._close_ws_quietly()
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message="DashScope Qwen3 Realtime ASR did not acknowledge session within timeout",
            ) from exc

        if self._last_session_failure is not None:
            err_code, err_msg = self._last_session_failure
            lower_code = f"{err_code} {err_msg}".lower()
            if any(k in lower_code for k in ("auth", "invalid", "api_key", "unauthorized", "forbidden", "accessdenied")):
                raise AppError(
                    code=ErrorCode.PROVIDER_AUTH_FAILED,
                    status_code=502,
                    message=f"DashScope Qwen3 Realtime authentication failed: {err_msg}",
                )
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message=f"DashScope Qwen3 Realtime rejected session ({err_code}): {err_msg}",
            )

        if self._ws is None or self._stopped:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="DashScope Qwen3 Realtime closed before streaming started",
            )

        if not await self._flush_ring_buffer():
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="DashScope Qwen3 Realtime disconnected while replaying buffered audio",
            )
        self._reconnect_attempts = 0
        await self._set_status("connected")

    def _encode_append_event(self, pcm_frame: bytes) -> str:
        return json.dumps(
            {
                "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm_frame).decode("ascii"),
            }
        )

    def _note_sent_frame_timeline(self, pcm_frame: bytes, timeline_ms: int | None) -> None:
        """Advance the session engine clock; re-anchor on a timeline discontinuity."""
        frame_ms = max(1, len(pcm_frame) // 32)
        if timeline_ms is not None:
            needs_anchor = self._task_base_timeline_ms is None
            if (
                not needs_anchor
                and self._next_timeline_ms is not None
                and abs(int(timeline_ms) - self._next_timeline_ms) > 20
            ):
                needs_anchor = True
            if needs_anchor:
                self._task_base_timeline_ms = int(timeline_ms) - self._sent_audio_ms
            self._next_timeline_ms = int(timeline_ms) + frame_ms
        self._sent_audio_ms += frame_ms

    async def _flush_ring_buffer(self) -> bool:
        if self._ws is None or len(self._ring_buffer) == 0:
            return True
        buffered_frames = self._ring_buffer.drain_with_timeline()
        for idx, (frame, frame_timeline_ms) in enumerate(buffered_frames):
            try:
                async with self._send_lock:
                    if self._ws is None:
                        raise ConnectionError("WebSocket closed during buffer replay")
                    await self._ws.send(self._encode_append_event(frame))
                self._note_sent_frame_timeline(frame, frame_timeline_ms)
            except Exception:
                for unsent in buffered_frames[idx:]:
                    self._ring_buffer.push(unsent[0], unsent[1])
                self._schedule_reconnect("DashScope Qwen3 Realtime interrupted while flushing buffered frames")
                return False
        return True

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        if self._stopped or self._paused:
            return
        if self._ws is None or self._status != "connected" or not self._session_ready.is_set():
            evicted = self._ring_buffer.push(pcm_frame, timeline_ms)
            if evicted and self._ring_buffer.dropped_frames % 25 == 1:
                logger.warning(
                    "DashScope Qwen3 ASR %s ring buffer overflow: dropped %d oldest PCM frame(s)",
                    self._channel,
                    self._ring_buffer.dropped_frames,
                )
            return

        try:
            async with self._send_lock:
                if self._ws is None:
                    raise ConnectionError("DashScope Qwen3 ASR socket unavailable")
                await self._ws.send(self._encode_append_event(pcm_frame))
            self._note_sent_frame_timeline(pcm_frame, timeline_ms)
        except Exception as exc:
            logger.warning(
                "DashScope Qwen3 ASR %s send_frame failed (%s); buffering & reconnecting",
                self._channel,
                type(exc).__name__,
            )
            self._ring_buffer.push(pcm_frame, timeline_ms)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"DashScope Qwen3 ASR disconnected: {type(exc).__name__}")

    def _schedule_reconnect(self, reason: str) -> None:
        if self._stopped:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = asyncio.create_task(self._reconnect_loop(reason))

    async def _reconnect_loop(self, reason: str) -> None:
        await self._set_status("reconnecting")
        if self._on_error is not None:
            await self._on_error(self._channel, "ASR_RECONNECTING", reason)

        while not self._stopped:
            delay = min(self._max_backoff_s, self._base_backoff_s * (2**self._reconnect_attempts))
            self._reconnect_attempts += 1
            if delay > 0:
                await asyncio.sleep(delay)
            if self._stopped:
                return
            try:
                await self._connect_once()
                return
            except Exception as exc:
                logger.warning(
                    "DashScope Qwen3 ASR %s reconnect attempt %d failed: %s",
                    self._channel,
                    self._reconnect_attempts,
                    type(exc).__name__,
                )
                await self._set_status("reconnecting")

    async def _recv_loop(self, ws: Any) -> None:
        try:
            while not self._stopped or self._stop_draining:
                raw_msg = await ws.recv()
                if raw_msg is None:
                    break
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8", errors="replace")
                await self._handle_server_message(str(raw_msg))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._stopped:
                return
            logger.warning("DashScope Qwen3 ASR %s receive loop disconnected: %s", self._channel, type(exc).__name__)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"DashScope Qwen3 ASR receive closed: {type(exc).__name__}")
        finally:
            self._stop_terminal.set()

    async def _handle_server_message(self, raw_text: str) -> None:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return

        event_type = str(data.get("type", "")).strip()
        if event_type in {"session.created", "session.updated"}:
            self._session_ready.set()
            return

        if event_type == "error":
            err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
            err_code = str(err_obj.get("code") or err_obj.get("type") or "ASR_ERROR").strip()
            err_msg = str(err_obj.get("message") or "DashScope Qwen3 Realtime error").strip()
            self._last_session_failure = (err_code, err_msg)
            self._stop_error_received = True
            try:
                await self._close_ws_quietly()
                if self._on_error is not None:
                    await self._on_error(self._channel, err_code, err_msg)
            finally:
                # Signal waiters only after close and _on_error dispatch so callers that
                # clear the callback token on failure cannot race ahead (Py 3.11 CI).
                self._session_ready.set()
                self._stop_terminal.set()
            return

        if event_type == "input_audio_buffer.speech_started":
            audio_start = data.get("audio_start_ms")
            self._current_utt_start_ms = (
                max(0, int(audio_start))
                if isinstance(audio_start, (int, float))
                else self._sent_audio_ms
            )
            self._partial_delta_buffer = ""
            return

        base_ms = self._task_base_timeline_ms or 0
        if event_type == "conversation.item.input_audio_transcription.text":
            fixed = str(data.get("text", "") or "")
            stash = str(data.get("stash", "") or "")
            partial_text = (fixed + stash).strip()
            if partial_text:
                await self._on_transcript(
                    ASRTranscriptEvent(
                        channel=self._channel,
                        is_final=False,
                        text=partial_text,
                        start_ms=base_ms + self._current_utt_start_ms,
                        end_ms=base_ms + max(self._current_utt_start_ms, self._sent_audio_ms),
                        is_mock=False,
                    )
                )
            return

        if event_type == "conversation.item.input_audio_transcription.delta":
            delta = str(data.get("delta", "") or "")
            if delta:
                self._partial_delta_buffer += delta
                partial_text = self._partial_delta_buffer.strip()
                if partial_text:
                    await self._on_transcript(
                        ASRTranscriptEvent(
                            channel=self._channel,
                            is_final=False,
                            text=partial_text,
                            start_ms=base_ms + self._current_utt_start_ms,
                            end_ms=base_ms + max(self._current_utt_start_ms, self._sent_audio_ms),
                            is_mock=False,
                        )
                    )
            return

        if event_type == "conversation.item.input_audio_transcription.completed":
            final_text = str(data.get("transcript") or data.get("text") or "").strip()
            self._partial_delta_buffer = ""
            if not final_text:
                # F7: silent commit still terminates stop draining cleanly instead of timing out.
                if self._stop_draining:
                    self._stop_terminal_received = True
                    self._stop_terminal.set()
                return
            raw_start = data.get("begin_time", data.get("audio_start_ms", self._current_utt_start_ms))
            raw_end = data.get("end_time", data.get("audio_end_ms", self._sent_audio_ms))
            start_ms = max(0, int(raw_start)) if isinstance(raw_start, (int, float)) else self._current_utt_start_ms
            end_ms = max(start_ms, int(raw_end)) if isinstance(raw_end, (int, float)) else max(start_ms, self._sent_audio_ms)

            dedupe_key = (start_ms, final_text)
            if dedupe_key in self._emitted_finals:
                if self._stop_draining:
                    self._stop_terminal_received = True
                    self._stop_terminal.set()
                return
            self._emitted_finals.add(dedupe_key)

            words: list[ASRWordTiming] = []
            raw_words = data.get("words")
            if isinstance(raw_words, list):
                for rw in raw_words:
                    if not isinstance(rw, dict):
                        continue
                    w_text = str(rw.get("text") or rw.get("word") or "").strip()
                    if not w_text:
                        continue
                    w_b = rw.get("begin_time", rw.get("start_ms", rw.get("start_time", start_ms)))
                    w_e = rw.get("end_time", rw.get("end_ms", w_b))
                    w_start = max(0, int(w_b)) if isinstance(w_b, (int, float)) else start_ms
                    w_end = max(w_start, int(w_e)) if isinstance(w_e, (int, float)) else w_start
                    words.append(
                        ASRWordTiming(
                            text=w_text,
                            start_ms=base_ms + w_start,
                            end_ms=base_ms + w_end,
                            punctuation=str(rw.get("punctuation", "") or ""),
                        )
                    )
            self._current_utt_start_ms = self._sent_audio_ms
            await self._on_transcript(
                ASRTranscriptEvent(
                    channel=self._channel,
                    is_final=True,
                    text=final_text,
                    start_ms=base_ms + start_ms,
                    end_ms=base_ms + end_ms,
                    is_mock=False,
                    words=tuple(words),
                )
            )
            # DashScope Qwen3-Realtime 终态：commit 后的 transcription.completed
            self._stop_terminal_received = True
            self._stop_terminal.set()

    async def pause(self) -> None:
        self._paused = True
        await self._set_status("paused")

    async def resume(self) -> None:
        self._paused = False
        if self._ws is not None and self._session_ready.is_set():
            await self._set_status("connected")
        elif not self._stopped:
            self._schedule_reconnect("Resuming DashScope Qwen3 ASR session")

    async def _close_ws_quietly(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), timeout=DEFAULT_ASR_STOP_CLOSE_GRACE_S)
            except Exception:
                pass

    async def stop(self) -> None:
        if self._stop_completed:
            return
        was_connected = self._status != "idle"
        self._stopped = True
        self._paused = False
        self._stop_draining = True
        self._stop_terminal.clear()
        self._stop_terminal_received = False
        self._stop_error_received = False
        reconnect_task = self._reconnect_task
        self._reconnect_task = None
        recv_task = self._recv_task
        ws = self._ws
        commit_payload = (
            json.dumps(
                {
                    "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                    "type": "input_audio_buffer.commit",
                }
            )
            if ws is not None
            else None
        )

        try:
            complete, reason = await bounded_asr_stop_sequence(
                ws=ws,
                send_lock=self._send_lock,
                send_payload=commit_payload,
                recv_task=recv_task,
                terminal_event=self._stop_terminal,
                terminal_received_fn=lambda: self._stop_terminal_received,
                error_received_fn=lambda: self._stop_error_received,
                budget_s=self._stop_drain_timeout_s,
                was_connected=was_connected,
                reconnect_task=reconnect_task,
            )
        finally:
            self._stop_draining = False

        self._recv_task = None
        self._last_stop_complete = complete
        self._last_stop_reason = reason
        if not complete and reason != "not_connected":
            logger.warning("DashScope Qwen3 ASR %s stop incomplete: reason=%s", self._channel, reason)

        await self._close_ws_quietly()
        await self._set_status("closed")
        self._stop_completed = True


class DashScopeASRProvider(ASRProvider):
    """Alibaba Cloud DashScope real-time ASR provider (Paraformer / Fun-ASR / Qwen3-Realtime)."""

    def __init__(
        self,
        *,
        provider: str = "dashscope",
        model: str = DEFAULT_DASHSCOPE_ASR_MODEL,
        hotwords_enabled: bool = False,
        api_key: str | None = None,
        ws_url: str | None = None,
        ws_connector: DashScopeWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
        http_transport: httpx.AsyncBaseTransport | None = None,
        customization_url: str = DEFAULT_DASHSCOPE_CUSTOMIZATION_URL,
    ) -> None:
        self._provider = provider
        self._model = normalize_dashscope_asr_model(model)
        self._hotwords_enabled = hotwords_enabled
        self._api_key = api_key
        cleaned_url = (ws_url or "").strip()
        if cleaned_url and not (
            self._model == QWEN3_REALTIME_ASR_MODEL and cleaned_url == DEFAULT_DASHSCOPE_ASR_WS_URL
        ):
            self._ws_url = cleaned_url
        else:
            self._ws_url = (
                resolve_default_dashscope_realtime_ws_url()
                if self._model == QWEN3_REALTIME_ASR_MODEL
                else _resolve_loopback_ws_override(
                    "MC_DASHSCOPE_ASR_WS_URL",
                    DEFAULT_DASHSCOPE_ASR_WS_URL,
                )
            )
        self._ws_connector = ws_connector or _default_dashscope_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._max_sentence_silence_ms = (
            max(250, min(1200, int(max_sentence_silence_ms)))
            if max_sentence_silence_ms is not None
            else None
        )
        self._http_transport = http_transport
        self._customization_url = customization_url

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        cleaned_key = _validate_dashscope_api_key(self._api_key)
        timeout_sec = max(1.0, timeout_ms / 1000.0)
        is_qwen_realtime = self._model == QWEN3_REALTIME_ASR_MODEL
        headers = (
            {
                "Authorization": f"Bearer {cleaned_key}",
                "OpenAI-Beta": "realtime=v1",
            }
            if is_qwen_realtime
            else {
                "Authorization": f"bearer {cleaned_key}",
                "X-DashScope-DataInspection": "enable",
            }
        )
        task_id = uuid.uuid4().hex
        start = time.perf_counter()

        ws: Any = None
        try:
            ws = await _open_dashscope_ws(
                connector=self._ws_connector,
                network_policy=self._network_policy,
                url=self._ws_url,
                headers=headers,
                open_timeout=timeout_sec,
                timeout_ms=timeout_ms,
            )
            if is_qwen_realtime:
                await ws.send(
                    _build_qwen_session_update_message(
                        max_sentence_silence_ms=self._max_sentence_silence_ms,
                    )
                )
            else:
                await ws.send(_build_run_task_message(task_id=task_id, model=self._model))

            deadline = time.perf_counter() + timeout_sec
            while True:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    raise TimeoutError("Timed out awaiting DashScope ASR handshake acknowledgement")
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=remaining)
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8", errors="replace")
                data = json.loads(str(raw_msg)) if raw_msg else {}
                if is_qwen_realtime:
                    ev_type = str(data.get("type", "")).strip() if isinstance(data, dict) else ""
                    if ev_type in {"session.created", "session.updated"}:
                        break
                    if ev_type == "error":
                        err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
                        err_code = str(err_obj.get("code") or err_obj.get("type") or "").strip()
                        err_msg = str(err_obj.get("message") or "DashScope Qwen3 Realtime rejected session").strip()
                        lower_code = f"{err_code} {err_msg}".lower()
                        if any(k in lower_code for k in ("auth", "invalid", "api_key", "unauthorized", "forbidden", "accessdenied")):
                            raise AppError(
                                code=ErrorCode.PROVIDER_AUTH_FAILED,
                                status_code=502,
                                message=f"DashScope ASR authentication failed: {err_msg}",
                            )
                        raise AppError(
                            code=ErrorCode.PROVIDER_UNREACHABLE,
                            status_code=502,
                            message=f"DashScope ASR rejected model '{self._model}' ({err_code or 'error'}): {err_msg}",
                        )
                    continue

                header = data.get("header", {}) if isinstance(data, dict) else {}
                event = str(header.get("event", "")).strip()
                if event == "task-started":
                    break
                if event == "task-failed":
                    err_code = str(header.get("error_code", "")).strip()
                    err_msg = str(header.get("error_message", "DashScope ASR rejected task")).strip()
                    lower_code = err_code.lower()
                    if any(k in lower_code for k in ("auth", "invalidapikey", "unauthorized", "forbidden", "accessdenied")):
                        raise AppError(
                            code=ErrorCode.PROVIDER_AUTH_FAILED,
                            status_code=502,
                            message=f"DashScope ASR authentication failed: {err_msg}",
                        )
                    raise AppError(
                        code=ErrorCode.PROVIDER_UNREACHABLE,
                        status_code=502,
                        message=f"DashScope ASR rejected model '{self._model}' ({err_code or 'task-failed'}): {err_msg}",
                    )

            if not is_qwen_realtime:
                try:
                    await ws.send(_build_finish_task_message(task_id=task_id))
                except Exception:
                    pass
        except AppError:
            raise
        except TimeoutError as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message=f"DashScope ASR connectivity test timed out after {timeout_ms}ms",
                details={
                    "network": {
                        "stage": "timeout",
                        "advice": "检查网络质量或代理连接后重试",
                    }
                },
            ) from exc
        except Exception as exc:
            attempts = self._network_policy.iter_attempts(self._ws_url)
            attempt = attempts[0] if attempts else None
            if attempt is None:
                raise
            error = self._network_policy.map_websocket_exception(
                exc,
                target_label="DashScope ASR",
                attempt=attempt,
                timeout_ms=timeout_ms,
            )
            raise AppError(
                code=error.code,
                status_code=error.status_code,
                message=error.message,
                details=error.details,
            ) from exc
        finally:
            if ws is not None:
                try:
                    await ws.close()
                except Exception:
                    pass

        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="asr",
            provider=self._provider,
            ok=True,
            latency_ms=latency_ms,
            message=f"Connected to Alibaba Cloud DashScope ASR ({self._model})",
            is_mock=False,
        )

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
        _ = emit_frame_transcripts
        cleaned_key = _validate_dashscope_api_key(self._api_key)
        effective_hotwords = hotwords if self._hotwords_enabled else None
        if self._model == QWEN3_REALTIME_ASR_MODEL:
            return DashScopeQwenRealtimeASRSession(
                channel=channel,
                api_key=cleaned_key,
                ws_url=self._ws_url,
                on_transcript=on_transcript,
                on_status=on_status,
                on_error=on_error,
                ws_connector=self._ws_connector,
                network_policy=self._network_policy,
                hotwords=effective_hotwords,
                max_sentence_silence_ms=self._max_sentence_silence_ms,
            )
        return DashScopeRealtimeASRSession(
            channel=channel,
            api_key=cleaned_key,
            model=self._model,
            ws_url=self._ws_url,
            on_transcript=on_transcript,
            on_status=on_status,
            on_error=on_error,
            ws_connector=self._ws_connector,
            network_policy=self._network_policy,
            hotwords=effective_hotwords,
            max_sentence_silence_ms=self._max_sentence_silence_ms,
            http_transport=self._http_transport,
            customization_url=self._customization_url,
        )
