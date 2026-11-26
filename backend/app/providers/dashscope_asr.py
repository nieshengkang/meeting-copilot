"""Alibaba Cloud DashScope real-time ASR provider (Paraformer / Fun-ASR WebSocket inference)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import inspect
import json
import logging
import time
from typing import Any
import uuid

import websockets

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy
from app.providers.base import (
    DEFAULT_RING_BUFFER_MAX_FRAMES,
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
DEFAULT_DASHSCOPE_ASR_MODEL = "paraformer-realtime-v2"
DEFAULT_MAX_SENTENCE_SILENCE_MS = 500
SUPPORTED_DASHSCOPE_ASR_MODELS = frozenset(
    {
        "paraformer-realtime-v2",
        "fun-asr-realtime",
    }
)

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
        self._ring_buffer = BoundedPCMFrameBuffer(max_frames=ring_buffer_max_frames)
        self._base_backoff_s = max(0.0, float(base_backoff_s))
        self._max_backoff_s = max(self._base_backoff_s, float(max_backoff_s))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
        self._start_timeout_s = max(1.0, float(start_timeout_s))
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
        await self._connect_once()

    async def _connect_once(self) -> None:
        await self._set_status("connecting")
        self._task_started.clear()
        self._last_task_failure = None
        self._task_base_timeline_ms = None
        task_id = uuid.uuid4().hex
        headers = {
            "Authorization": f"bearer {self._api_key}",
            "X-DashScope-DataInspection": "enable",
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
        self._task_id = task_id

        await ws.send(
            _build_run_task_message(
                task_id=task_id,
                model=self._model,
                max_sentence_silence_ms=self._max_sentence_silence_ms,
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

    async def _flush_ring_buffer(self) -> bool:
        if self._ws is None or len(self._ring_buffer) == 0:
            return True
        buffered_frames = self._ring_buffer.drain_with_timeline()
        for idx, (frame, frame_timeline_ms) in enumerate(buffered_frames):
            if self._task_base_timeline_ms is None and frame_timeline_ms is not None:
                self._task_base_timeline_ms = frame_timeline_ms
            try:
                async with self._send_lock:
                    if self._ws is None:
                        raise ConnectionError("WebSocket closed during buffer replay")
                    await self._ws.send(frame)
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

        if self._task_base_timeline_ms is None and timeline_ms is not None:
            self._task_base_timeline_ms = timeline_ms
        try:
            async with self._send_lock:
                if self._ws is None:
                    raise ConnectionError("DashScope ASR socket unavailable")
                await self._ws.send(pcm_frame)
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
            while not self._stopped:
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
            self._task_started.set()
            await self._close_ws_quietly()
            if self._on_error is not None:
                await self._on_error(self._channel, err_code, err_msg)
            return

        if event == "task-finished":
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
                await ws.close()
            except Exception:
                pass

    async def stop(self) -> None:
        self._stopped = True
        self._paused = False
        if self._reconnect_task is not None and not self._reconnect_task.done():
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
        self._reconnect_task = None

        ws = self._ws
        task_id = self._task_id
        if ws is not None and task_id is not None:
            try:
                async with self._send_lock:
                    await ws.send(_build_finish_task_message(task_id=task_id))
            except Exception:
                pass
            await asyncio.sleep(0.05)

        if self._recv_task is not None and not self._recv_task.done():
            self._recv_task.cancel()
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass
        self._recv_task = None

        await self._close_ws_quietly()
        await self._set_status("closed")


class DashScopeASRProvider(ASRProvider):
    """Alibaba Cloud DashScope real-time ASR provider (Paraformer / Fun-ASR)."""

    def __init__(
        self,
        *,
        provider: str = "dashscope",
        model: str = DEFAULT_DASHSCOPE_ASR_MODEL,
        hotwords_enabled: bool = False,
        api_key: str | None = None,
        ws_url: str = DEFAULT_DASHSCOPE_ASR_WS_URL,
        ws_connector: DashScopeWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
    ) -> None:
        self._provider = provider
        self._model = normalize_dashscope_asr_model(model)
        self._hotwords_enabled = hotwords_enabled
        self._api_key = api_key
        self._ws_url = ws_url.strip() or DEFAULT_DASHSCOPE_ASR_WS_URL
        self._ws_connector = ws_connector or _default_dashscope_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._max_sentence_silence_ms = (
            max(250, min(1200, int(max_sentence_silence_ms)))
            if max_sentence_silence_ms is not None
            else None
        )

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        cleaned_key = _validate_dashscope_api_key(self._api_key)
        timeout_sec = max(1.0, timeout_ms / 1000.0)
        headers = {
            "Authorization": f"bearer {cleaned_key}",
            "X-DashScope-DataInspection": "enable",
        }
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
            await ws.send(_build_run_task_message(task_id=task_id, model=self._model))

            deadline = time.perf_counter() + timeout_sec
            while True:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    raise TimeoutError("Timed out awaiting DashScope ASR task-started")
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=remaining)
                if isinstance(raw_msg, bytes):
                    raw_msg = raw_msg.decode("utf-8", errors="replace")
                data = json.loads(str(raw_msg)) if raw_msg else {}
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
            hotwords=hotwords if self._hotwords_enabled else None,
            max_sentence_silence_ms=self._max_sentence_silence_ms,
        )
