"""Tencent Cloud real-time ASR provider (connectivity probe + WebSocket v2 streaming client)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import logging
import random
import re
import time
import urllib.parse
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import websockets

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy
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
    AudioChannel,
    BoundedPCMFrameBuffer,
    ConnectivityResult,
)

logger = logging.getLogger(__name__)

DEFAULT_TENCENT_ASR_ENDPOINT = "https://asr.tencentcloudapi.com"
TENCENT_ASR_WS_HOST = "asr.cloud.tencent.com"
TENCENT_ASR_WS_PATH_PREFIX = "/asr/v2/"

# 16 kHz / 16 bit / mono PCM -> 32 bytes per millisecond (engine clock accounting).
PCM_BYTES_PER_MS = 32
# Timeline jitter tolerated inside one burst (half a 40ms frame); larger gaps re-anchor.
TIMELINE_TOLERANCE_MS = 20


_HOTWORD_FORBIDDEN_CHARS_RE = re.compile(r"[,|&=\r\n\t]+")
_CONNECT_PARAMS = inspect.signature(websockets.connect).parameters
_SUPPORTS_PROXY_KWARG = "proxy" in _CONNECT_PARAMS


def format_tencent_hotword_list(hotwords: Sequence[str] | None, *, weight: int = 10) -> str:
    """Format inline Tencent ASR WS v2 `hotword_list` (`word|weight,...`, max 128 items, <=10 chars each)."""
    if not hotwords:
        return ""
    clamped_weight = max(1, min(11, int(weight)))
    entries: list[str] = []
    seen: set[str] = set()
    total_chars = 0
    for raw in hotwords:
        cleaned = _HOTWORD_FORBIDDEN_CHARS_RE.sub(" ", str(raw)).strip()
        if not cleaned or len(cleaned) > 10:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        piece = f"{cleaned}|{clamped_weight}"
        if entries and total_chars + 1 + len(piece) > 1024:
            break
        seen.add(key)
        entries.append(piece)
        total_chars += len(piece) + (1 if len(entries) > 1 else 0)
        if len(entries) >= 100:
            break
    return ",".join(entries)


@dataclass(frozen=True)
class SignedTencentASRUrl:
    """Signed Tencent Cloud Real-Time ASR WebSocket v2 URL and metadata."""

    url: str
    voice_id: str
    signature: str
    canonical_string: str
    params: dict[str, str]


def build_tencent_asr_ws_url(
    *,
    app_id: str,
    secret_id: str,
    secret_key: str,
    engine_model_type: str = "16k_zh",
    voice_id: str | None = None,
    timestamp: int | None = None,
    expired: int | None = None,
    nonce: int | None = None,
    voice_format: int = 1,
    needvad: int = 1,
    hotword_id: str | None = None,
    hotwords: Sequence[str] | None = None,
) -> SignedTencentASRUrl:
    """Build an HMAC-SHA1 signed Tencent Cloud Real-Time ASR WebSocket v2 URL.

    Specification:
      1. Sort query parameters lexicographically by key (excluding `signature`).
      2. Construct canonical string:
         `asr.cloud.tencent.com/asr/v2/{appid}?k1=v1&k2=v2...`
      3. Compute `Base64(HMAC-SHA1(secret_key, canonical_string))`, then URL-encode.
      4. Final URL: `wss://{canonical_string}&signature={encoded_signature}`.
    """
    clean_app_id = app_id.strip()
    clean_secret_id = secret_id.strip()
    clean_secret_key = secret_key.strip()
    if not clean_app_id or not clean_secret_id or not clean_secret_key:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message="Tencent ASR requires app_id, secret_id, and secret_key",
        )

    now_ts = int(time.time()) if timestamp is None else int(timestamp)
    exp_ts = (now_ts + 86400) if expired is None else int(expired)
    nonce_val = random.randint(1, 2_147_483_647) if nonce is None else int(nonce)
    resolved_voice_id = (voice_id or uuid.uuid4().hex).strip()
    resolved_engine = engine_model_type.strip() or "16k_zh"

    params: dict[str, str] = {
        "engine_model_type": resolved_engine,
        "expired": str(exp_ts),
        "needvad": str(int(needvad)),
        "nonce": str(nonce_val),
        "secretid": clean_secret_id,
        "timestamp": str(now_ts),
        "voice_format": str(int(voice_format)),
        "voice_id": resolved_voice_id,
    }
    if hotword_id and hotword_id.strip():
        params["hotword_id"] = hotword_id.strip()
    inline_hotword_list = format_tencent_hotword_list(hotwords)
    if inline_hotword_list:
        params["hotword_list"] = inline_hotword_list

    sorted_items = sorted(params.items(), key=lambda kv: kv[0])
    query_plain = "&".join(f"{k}={v}" for k, v in sorted_items)
    canonical = f"{TENCENT_ASR_WS_HOST}{TENCENT_ASR_WS_PATH_PREFIX}{clean_app_id}?{query_plain}"

    digest = hmac.new(
        clean_secret_key.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    raw_sig = base64.b64encode(digest).decode("ascii")
    encoded_sig = urllib.parse.quote(raw_sig, safe="")

    final_url = f"wss://{canonical}&signature={encoded_sig}"
    return SignedTencentASRUrl(
        url=final_url,
        voice_id=resolved_voice_id,
        signature=raw_sig,
        canonical_string=canonical,
        params=dict(sorted_items),
    )


WSConnector = Callable[..., Awaitable[Any]]


async def _default_ws_connector(url: str, proxy_url: str | None = None) -> Any:
    if proxy_url and not _SUPPORTS_PROXY_KWARG:
        raise AppError(
            code=ErrorCode.NETWORK_PROXY_FAILED,
            status_code=502,
            message="当前 websockets 版本不支持显式代理，请升级依赖或改用直连",
        )
    kwargs: dict[str, Any] = {
        "ping_interval": 20,
        "ping_timeout": 20,
        "open_timeout": 10,
    }
    if _SUPPORTS_PROXY_KWARG:
        kwargs["proxy"] = proxy_url
    return await websockets.connect(url, **kwargs)


async def _invoke_tencent_ws_connector(
    connector: WSConnector,
    url: str,
    proxy_url: str | None,
) -> Any:
    try:
        sig = inspect.signature(connector)
        sig.bind(url, proxy_url)
    except (TypeError, ValueError):
        return await connector(url)
    return await connector(url, proxy_url)


class TencentRealtimeASRSession(ASRSession):
    """Independent Tencent Cloud WS v2 streaming ASR session with 30s ring buffer & backoff."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        app_id: str,
        secret_id: str,
        secret_key: str,
        engine_model_type: str = "16k_zh",
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        ws_connector: WSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        ring_buffer_max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES,
        base_backoff_s: float = 0.5,
        max_backoff_s: float = 10.0,
        hotwords: Sequence[str] | None = None,
        stop_drain_timeout_s: float = DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S,
    ) -> None:
        self._channel = channel
        self._app_id = app_id
        self._secret_id = secret_id
        self._secret_key = secret_key
        self._engine_model_type = engine_model_type
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_error = on_error
        self._ws_connector = ws_connector or _default_ws_connector
        self._network_policy = network_policy
        self._ring_buffer = BoundedPCMFrameBuffer(max_frames=ring_buffer_max_frames)
        self._base_backoff_s = max(0.0, float(base_backoff_s))
        self._max_backoff_s = max(self._base_backoff_s, float(max_backoff_s))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
        self._stop_drain_timeout_s = max(0.0, float(stop_drain_timeout_s))

        self._status = "idle"
        self._paused = False
        self._stopped = False
        self._ws: Any = None
        self._send_lock = asyncio.Lock()
        self._recv_task: asyncio.Task[None] | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_attempts = 0
        # M17-BE-003: engine clock (audio ms sent in the current WS session) and the timeline
        # offset that maps engine time 0 onto the meeting timeline for the current send burst.
        self._sent_audio_ms = 0
        self._burst_base_timeline_ms: int | None = None
        self._burst_next_timeline_ms: int | None = None
        self._reanchor_pending = False
        self._resume_during_disconnect = False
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

    def _reset_engine_clock(self) -> None:
        """New WS session: the engine clock restarts at 0 and no burst anchor exists yet.

        `_reanchor_pending` / `_resume_during_disconnect` are intentionally preserved: a resume
        requested while disconnected must still re-anchor after the replay (review H1).
        """
        self._sent_audio_ms = 0
        self._burst_base_timeline_ms = None
        self._burst_next_timeline_ms = None

    def _is_timeline_contiguous(self, timeline_ms: int) -> bool:
        expected = self._burst_next_timeline_ms
        return expected is not None and abs(timeline_ms - expected) <= TIMELINE_TOLERANCE_MS

    def _advance_engine_clock(
        self, pcm_frame: bytes, timeline_ms: int | None
    ) -> tuple[int, int | None, bool, int | None]:
        """Account one frame that is about to be sent; returns the previous state for rollback."""
        previous = (
            self._sent_audio_ms,
            self._burst_base_timeline_ms,
            self._reanchor_pending,
            self._burst_next_timeline_ms,
        )
        frame_ms = max(1, len(pcm_frame) // PCM_BYTES_PER_MS)
        if timeline_ms is not None:
            needs_anchor = self._burst_base_timeline_ms is None or self._reanchor_pending
            if not needs_anchor and not self._is_timeline_contiguous(int(timeline_ms)):
                # Discontinuity inside the burst (pause gap, evicted frames, post-resume frames
                # inside a replay): the engine clock did not advance for the missing audio.
                needs_anchor = True
            if needs_anchor:
                # Engine time 0 maps to (frame timeline - audio already sent in this session).
                self._burst_base_timeline_ms = int(timeline_ms) - self._sent_audio_ms
                self._reanchor_pending = False
            self._burst_next_timeline_ms = int(timeline_ms) + frame_ms
        self._sent_audio_ms += frame_ms
        return previous

    def _restore_engine_clock(self, previous: tuple[int, int | None, bool, int | None]) -> None:
        (
            self._sent_audio_ms,
            self._burst_base_timeline_ms,
            self._reanchor_pending,
            self._burst_next_timeline_ms,
        ) = previous

    def _reanchor_after_flush(self) -> None:
        """A resume requested while disconnected must re-anchor on the first live frame after
        the replay (or immediately when the buffer was empty) — review H1."""
        if self._resume_during_disconnect:
            self._reanchor_pending = True
            self._resume_during_disconnect = False

    def _map_engine_time(self, engine_ms: int) -> int:
        """Map an engine-relative timestamp onto the meeting timeline (degrades when unanchored)."""
        base = self._burst_base_timeline_ms
        if base is None:
            return engine_ms
        return max(0, base + engine_ms)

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
        signed = build_tencent_asr_ws_url(
            app_id=self._app_id,
            secret_id=self._secret_id,
            secret_key=self._secret_key,
            engine_model_type=self._engine_model_type,
            hotwords=self._hotwords if self._hotwords else None,
        )
        if self._network_policy is not None:
            attempts = self._network_policy.iter_attempts(signed.url)
            ws = None
            last_error: AppError | None = None
            for attempt in attempts:
                try:
                    ws = await _invoke_tencent_ws_connector(
                        self._ws_connector,
                        signed.url,
                        self._network_policy.websocket_proxy_url(attempt),
                    )
                    break
                except AppError:
                    raise
                except Exception as exc:
                    err = self._network_policy.map_websocket_exception(
                        exc,
                        target_label="Tencent ASR",
                        attempt=attempt,
                        timeout_ms=10_000,
                    )
                    last_error = err
                    if self._network_policy.should_retry(attempt, attempts, err):
                        continue
                    raise err from exc
            if ws is None:
                if last_error is not None:
                    raise last_error
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message="Tencent ASR endpoint is unreachable",
                )
        else:
            ws = await _invoke_tencent_ws_connector(self._ws_connector, signed.url, None)
        self._ws = ws
        self._reconnect_attempts = 0
        self._stop_terminal.clear()
        self._emitted_finals.clear()
        self._reset_engine_clock()
        await self._set_status("connected")
        self._recv_task = asyncio.create_task(self._recv_loop(ws))
        await self._flush_ring_buffer()

    async def _flush_ring_buffer(self) -> None:
        if self._ws is None:
            return
        if len(self._ring_buffer) == 0:
            self._reanchor_after_flush()
            return
        # Replay starts a new burst: the first replayed frame re-anchors engine time 0 onto its
        # own timeline offset (M17-BE-003).
        buffered_frames = self._ring_buffer.drain_with_timeline()
        for idx, (frame, timeline_ms) in enumerate(buffered_frames):
            try:
                async with self._send_lock:
                    if self._ws is None:
                        raise ConnectionError("WebSocket closed during buffer replay")
                    previous = self._advance_engine_clock(frame, timeline_ms)
                    try:
                        await self._ws.send(frame)
                    except Exception:
                        self._restore_engine_clock(previous)
                        raise
            except Exception:
                # Re-buffer unsent frames in original order (with their timeline offsets)
                for unsent_frame, unsent_timeline in buffered_frames[idx:]:
                    self._ring_buffer.push(unsent_frame, unsent_timeline)
                self._schedule_reconnect("ASR connection interrupted while flushing buffered frames")
                return
        # Replay finished: a resume requested while disconnected re-anchors on the next frame.
        self._reanchor_after_flush()

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        if self._stopped or self._paused:
            return
        if self._ws is None or self._status != "connected":
            evicted = self._ring_buffer.push(pcm_frame, timeline_ms)
            if evicted and self._ring_buffer.dropped_frames % 25 == 1:
                logger.warning(
                    "ASR %s ring buffer overflow: dropped %d oldest PCM frame(s)",
                    self._channel,
                    self._ring_buffer.dropped_frames,
                )
            return

        try:
            async with self._send_lock:
                if self._ws is None:
                    raise ConnectionError("ASR socket unavailable")
                previous = self._advance_engine_clock(pcm_frame, timeline_ms)
                try:
                    await self._ws.send(pcm_frame)
                except Exception:
                    self._restore_engine_clock(previous)
                    raise
        except Exception as exc:
            logger.warning("ASR %s send_frame failed (%s); buffering & reconnecting", self._channel, type(exc).__name__)
            self._ring_buffer.push(pcm_frame, timeline_ms)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"ASR WebSocket disconnected: {type(exc).__name__}")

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
                    "ASR %s reconnect attempt %d failed: %s",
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
            logger.warning("ASR %s receive loop disconnected: %s", self._channel, type(exc).__name__)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"ASR WebSocket receive closed: {type(exc).__name__}")
        finally:
            self._stop_terminal.set()

    async def _handle_server_message(self, raw_text: str) -> None:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return

        final_flag = data.get("final")
        is_stream_final = final_flag is True or str(final_flag).strip().lower() in {"1", "true"}

        code = int(data.get("code", 0))
        if code != 0:
            msg = str(data.get("message", "Tencent ASR error"))
            if self._on_error is not None:
                await self._on_error(self._channel, "ASR_UPSTREAM_ERROR", msg)
            if is_stream_final:
                self._stop_error_received = True
                self._stop_terminal.set()
            return

        result = data.get("result")
        if not isinstance(result, dict):
            if is_stream_final:
                self._stop_terminal_received = True
                self._stop_terminal.set()
            return

        text = str(result.get("voice_text_str", "")).strip()
        if not text:
            if is_stream_final:
                self._stop_terminal_received = True
                self._stop_terminal.set()
            return

        slice_type = int(result.get("slice_type", 1))
        engine_start_ms = int(result.get("start_time", 0))
        engine_end_ms = int(result.get("end_time", engine_start_ms))
        is_final = slice_type == 2
        # M17-BE-003: engine timestamps are session-relative; map them onto the meeting timeline.
        start_ms = self._map_engine_time(engine_start_ms)
        end_ms = self._map_engine_time(engine_end_ms)

        if is_final:
            dedupe_key = (start_ms, text)
            if dedupe_key in self._emitted_finals:
                if is_stream_final:
                    self._stop_terminal_received = True
                    self._stop_terminal.set()
                return
            self._emitted_finals.add(dedupe_key)

        await self._on_transcript(
            ASRTranscriptEvent(
                channel=self._channel,
                is_final=is_final,
                text=text,
                start_ms=start_ms,
                end_ms=max(start_ms, end_ms),
                is_mock=False,
            )
        )
        if is_stream_final:
            self._stop_terminal_received = True
            self._stop_terminal.set()

    async def _close_ws_quietly(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), timeout=DEFAULT_ASR_STOP_CLOSE_GRACE_S)
            except Exception:
                pass

    async def pause(self) -> None:
        self._paused = True
        await self._set_status("paused")

    async def resume(self) -> None:
        self._paused = False
        # Frames during pause are dropped, so the engine clock stopped while the meeting
        # timeline advanced: the next frame carrying a timeline offset starts a new burst and
        # re-anchors the base. The previous base stays valid for late results of pre-pause
        # audio until that frame arrives (M17-BE-003).
        self._reanchor_pending = True
        if self._ws is None:
            # Disconnected: the resume intent must survive the reconnect and its replay so the
            # first post-resume frame re-anchors even when it arrives after the replay (review H1).
            self._resume_during_disconnect = True
        if self._ws is not None:
            await self._set_status("connected")
        elif not self._stopped:
            self._schedule_reconnect("Resuming ASR session")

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

        try:
            complete, reason = await bounded_asr_stop_sequence(
                ws=ws,
                send_lock=self._send_lock,
                send_payload=json.dumps({"type": "end"}) if ws is not None else None,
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
            logger.warning("Tencent ASR %s stop incomplete: reason=%s", self._channel, reason)

        await self._close_ws_quietly()
        self._ring_buffer.clear()
        self._reanchor_pending = False
        self._resume_during_disconnect = False
        self._reset_engine_clock()
        await self._set_status("idle")
        self._stop_completed = True


class TencentASRProvider(ASRProvider):
    """Tencent Cloud real-time ASR provider (connectivity probe + WS v2 streaming)."""

    def __init__(
        self,
        *,
        provider: str = "tencent",
        app_id: str = "",
        engine: str = "16k_zh",
        hotwords_enabled: bool = False,
        secret_id: str | None,
        secret_key: str | None,
        endpoint: str = DEFAULT_TENCENT_ASR_ENDPOINT,
        transport: httpx.AsyncBaseTransport | None = None,
        ws_connector: WSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
    ) -> None:
        self._provider = provider
        self._app_id = app_id.strip()
        self._engine = engine.strip() or "16k_zh"
        self._hotwords_enabled = hotwords_enabled
        self._secret_id = secret_id
        self._secret_key = secret_key
        self._endpoint = endpoint
        self._transport = transport
        self._ws_connector = ws_connector
        self._network_policy = network_policy

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        if (
            not self._secret_id
            or not self._secret_id.strip()
            or not self._secret_key
            or not self._secret_key.strip()
        ):
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="ASR credentials (secret_id / secret_key) are not configured in runtime memory",
            )

        timeout_sec = max(0.1, timeout_ms / 1000.0)
        start = time.perf_counter()
        response: httpx.Response | None = None
        if self._network_policy is not None and self._transport is None:
            attempts = self._network_policy.iter_attempts(self._endpoint)
            last_error: AppError | None = None
            for attempt in attempts:
                try:
                    proxy = self._network_policy.httpx_proxy(attempt)
                    client_kwargs: dict[str, Any] = {
                        "timeout": httpx.Timeout(timeout_sec),
                        "trust_env": False,
                    }
                    if proxy is not None:
                        client_kwargs["proxy"] = proxy
                    async with httpx.AsyncClient(**client_kwargs) as client:
                        response = await client.head(self._endpoint)
                    break
                except Exception as exc:
                    err = self._network_policy.map_httpx_exception(
                        exc,
                        target_label="Tencent ASR",
                        attempt=attempt,
                        timeout_ms=timeout_ms,
                    )
                    last_error = err
                    if self._network_policy.should_retry(attempt, attempts, err):
                        continue
                    raise err from exc
            if response is None:
                if last_error is not None:
                    raise last_error
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message="ASR provider endpoint is unreachable",
                )
        else:
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(timeout_sec),
                    transport=self._transport,
                    trust_env=False,
                ) as client:
                    response = await client.head(self._endpoint)
            except httpx.TimeoutException as exc:
                raise AppError(
                    code=ErrorCode.PROVIDER_TIMEOUT,
                    status_code=504,
                    message=f"ASR provider connectivity test timed out after {timeout_ms}ms",
                ) from exc
            except httpx.HTTPError as exc:
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message="ASR provider endpoint is unreachable",
                ) from exc

        latency_ms = max(1, int((time.perf_counter() - start) * 1000))

        if response.status_code in (401, 403):
            raise AppError(
                code=ErrorCode.PROVIDER_AUTH_FAILED,
                status_code=502,
                message=f"ASR provider rejected authentication (HTTP {response.status_code})",
            )
        if response.status_code >= 500:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message=f"ASR provider returned server error HTTP {response.status_code}",
            )

        return ConnectivityResult(
            target="asr",
            provider=self._provider,
            ok=True,
            latency_ms=latency_ms,
            message=f"ASR endpoint reachable and credentials present ({self._provider})",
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
        if (
            not self._app_id
            or not self._secret_id
            or not self._secret_id.strip()
            or not self._secret_key
            or not self._secret_key.strip()
        ):
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="Tencent ASR requires app_id, secret_id, and secret_key for real-time streaming",
            )
        active_hotwords = list(hotwords or ())[:100] if self._hotwords_enabled else []
        return TencentRealtimeASRSession(
            channel=channel,
            app_id=self._app_id,
            secret_id=self._secret_id.strip(),
            secret_key=self._secret_key.strip(),
            engine_model_type=self._engine,
            on_transcript=on_transcript,
            on_status=on_status,
            on_error=on_error,
            ws_connector=self._ws_connector,
            network_policy=self._network_policy,
            hotwords=active_hotwords,
        )
