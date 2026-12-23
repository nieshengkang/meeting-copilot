"""Volcengine (ByteDance Doubao Seed-ASR / BigModel) real-time streaming ASR provider (WebSocket v3)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import contextlib
from dataclasses import dataclass
import gzip
import inspect
import json
import logging
import os
import struct
import time
from typing import Any
from urllib.parse import urlparse
import uuid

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

DEFAULT_VOLCENGINE_ASR_WS_URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async"


def resolve_default_volcengine_ws_url() -> str:
    """Resolve official Volcengine WS URL; allow loopback-only override strictly outside production."""
    if os.environ.get("MC_RUNTIME_PROFILE", "").strip().lower() == "production":
        return DEFAULT_VOLCENGINE_ASR_WS_URL
    override = os.environ.get("MC_VOLCENGINE_ASR_WS_URL", "").strip()
    if override:
        parsed = urlparse(override)
        if parsed.scheme.lower() in {"ws", "wss"} and is_loopback_host(parsed.hostname or ""):
            return override
        logger.warning("Ignoring non-loopback MC_VOLCENGINE_ASR_WS_URL override")
    return DEFAULT_VOLCENGINE_ASR_WS_URL
DEFAULT_VOLCENGINE_ASR_ENGINE = "seedasr_twopass"
DEFAULT_MAX_SENTENCE_SILENCE_MS = 500
DEFAULT_VOLCENGINE_KEEPALIVE_INTERVAL_S = 3.0
_SILENCE_KEEPALIVE_FRAME = b"\x00" * 1280  # 40ms @ 16kHz / 16bit / mono PCM

# Engine -> (X-Api-Resource-Id, enable_nonstream two-pass refinement)
VOLCENGINE_ENGINE_SPECS: dict[str, tuple[str, bool]] = {
    "seedasr_twopass": ("volc.seedasr.sauc.duration", True),
    "seedasr_streaming": ("volc.seedasr.sauc.duration", False),
    "bigmodel_twopass": ("volc.bigasr.sauc.duration", True),
}
SUPPORTED_VOLCENGINE_ASR_ENGINES = frozenset(VOLCENGINE_ENGINE_SPECS.keys())

_PROTO_VERSION = 0x1
_HEADER_SIZE_WORDS = 0x1
_MSG_FULL_CLIENT_REQUEST = 0x1
_MSG_AUDIO_ONLY_REQUEST = 0x2
_MSG_FULL_SERVER_RESPONSE = 0x9
_MSG_SERVER_ERROR_RESPONSE = 0xF

_SERIALIZATION_NONE = 0x0
_SERIALIZATION_JSON = 0x1
_COMPRESSION_NONE = 0x0
_COMPRESSION_GZIP = 0x1

_PLACEHOLDER_SECRET_IDS = frozenset(
    {"volcengine", "__volcengine_access_token__", "__dashscope_api_key__", "dashscope"}
)

VolcengineWSConnector = Callable[..., Awaitable[Any]]

_CONNECT_PARAMS = inspect.signature(websockets.connect).parameters
_HEADERS_KWARG = "additional_headers" if "additional_headers" in _CONNECT_PARAMS else "extra_headers"
_SUPPORTS_PROXY_KWARG = "proxy" in _CONNECT_PARAMS


def normalize_volcengine_asr_engine(engine: str | None) -> str:
    """Resolve a supported Volcengine streaming ASR engine preset."""
    cleaned = (engine or "").strip().lower()
    if cleaned in SUPPORTED_VOLCENGINE_ASR_ENGINES:
        return cleaned
    if cleaned and cleaned not in {"16k_zh", "paraformer-realtime-v2", "mock"}:
        logger.warning(
            "Unsupported Volcengine ASR engine %r; normalizing to %r",
            engine,
            DEFAULT_VOLCENGINE_ASR_ENGINE,
        )
    return DEFAULT_VOLCENGINE_ASR_ENGINE


def _validate_volcengine_credentials(
    *,
    app_id: str | None,
    secret_id: str | None,
    access_key: str | None,
) -> tuple[str, str]:
    """Validate Volcengine ASR credentials.

    Supports both:
    - New Doubao Speech console single-key auth (``app_id=""`` -> ``X-Api-Key`` header)
    - Legacy Speech console dual-field auth (non-empty ``app_id`` -> ``X-Api-App-Key`` + ``X-Api-Access-Key``)
    """
    resolved_app_id = (app_id or "").strip()
    if app_id is None and secret_id:
        candidate_sid = secret_id.strip()
        if candidate_sid and candidate_sid.lower() not in _PLACEHOLDER_SECRET_IDS:
            resolved_app_id = candidate_sid

    resolved_access_key = (access_key or "").strip()
    if not resolved_access_key:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message="火山引擎豆包语音识别未完成配置，请在「系统设置」中填写新版控制台 API Key（或旧版 APP ID + Access Token）",
            details={
                "target": "asr",
                "provider": "volcengine",
                "missing_app_id": False,
                "missing_access_key": True,
            },
        )
    fields_to_check: list[tuple[str, str]] = [("API Key / Access Token", resolved_access_key)]
    if resolved_app_id:
        fields_to_check.insert(0, ("APP ID", resolved_app_id))
    for field_label, value in fields_to_check:
        try:
            value.encode("ascii")
        except UnicodeEncodeError as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_AUTH_FAILED,
                status_code=400,
                message=f"火山引擎 {field_label} 包含非法非 ASCII 字符，请检查后重新保存",
            ) from exc
    return resolved_app_id, resolved_access_key


def _pack_v3_header(
    *,
    msg_type: int,
    flags: int = 0,
    serialization: int = _SERIALIZATION_NONE,
    compression: int = _COMPRESSION_NONE,
) -> bytes:
    b0 = ((_PROTO_VERSION & 0x0F) << 4) | (_HEADER_SIZE_WORDS & 0x0F)
    b1 = ((msg_type & 0x0F) << 4) | (flags & 0x0F)
    b2 = ((serialization & 0x0F) << 4) | (compression & 0x0F)
    return bytes((b0, b1, b2, 0x00))


def encode_volcengine_full_request(
    *,
    enable_nonstream: bool = True,
    max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
    hotwords: Sequence[str] | None = None,
    uid: str = "meeting-copilot",
) -> bytes:
    """Build a binary Volcengine SAUC v3 Full Client Request frame (JSON + Gzip)."""
    request_cfg: dict[str, Any] = {
        "model_name": "bigmodel",
        "enable_itn": True,
        "enable_punc": True,
        "enable_ddc": True,
        "show_utterances": True,
        "result_type": "single",
        "enable_nonstream": bool(enable_nonstream),
    }
    if max_sentence_silence_ms is not None:
        clamped = max(300, min(5000, int(max_sentence_silence_ms)))
        request_cfg["end_window_size"] = clamped

    cleaned_hotwords = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
    if cleaned_hotwords:
        context_json = json.dumps(
            {"hotwords": [{"word": w} for w in cleaned_hotwords]},
            ensure_ascii=False,
        )
        request_cfg["corpus"] = {"context": context_json}

    body = {
        "user": {"uid": uid},
        "audio": {
            "format": "pcm",
            "codec": "raw",
            "rate": 16000,
            "bits": 16,
            "channel": 1,
        },
        "request": request_cfg,
    }
    raw_json = json.dumps(body, ensure_ascii=False).encode("utf-8")
    compressed = gzip.compress(raw_json)
    header = _pack_v3_header(
        msg_type=_MSG_FULL_CLIENT_REQUEST,
        flags=0x0,
        serialization=_SERIALIZATION_JSON,
        compression=_COMPRESSION_GZIP,
    )
    return header + struct.pack(">I", len(compressed)) + compressed


def encode_volcengine_audio_frame(pcm_bytes: bytes, *, is_last: bool = False) -> bytes:
    """Build a binary Volcengine SAUC v3 Audio-Only Request frame."""
    flags = 0x2 if is_last else 0x0
    if pcm_bytes:
        compressed = gzip.compress(pcm_bytes)
        header = _pack_v3_header(
            msg_type=_MSG_AUDIO_ONLY_REQUEST,
            flags=flags,
            serialization=_SERIALIZATION_NONE,
            compression=_COMPRESSION_GZIP,
        )
        return header + struct.pack(">I", len(compressed)) + compressed

    header = _pack_v3_header(
        msg_type=_MSG_AUDIO_ONLY_REQUEST,
        flags=flags,
        serialization=_SERIALIZATION_NONE,
        compression=_COMPRESSION_NONE,
    )
    return header + struct.pack(">I", 0)


@dataclass(frozen=True)
class VolcengineServerFrame:
    """Decoded Volcengine v3 server WebSocket frame."""

    is_error: bool
    is_last: bool = False
    sequence: int | None = None
    error_code: int = 0
    error_message: str = ""
    payload: dict[str, Any] | None = None


def decode_volcengine_server_frame(raw: bytes) -> VolcengineServerFrame | None:
    """Decode a binary Volcengine v3 server response or error frame."""
    if len(raw) < 4:
        return None
    header_words = raw[0] & 0x0F
    header_bytes = max(4, header_words * 4)
    if len(raw) < header_bytes:
        return None

    msg_type = (raw[1] >> 4) & 0x0F
    flags = raw[1] & 0x0F
    serialization = (raw[2] >> 4) & 0x0F
    compression = raw[2] & 0x0F

    offset = header_bytes
    if msg_type == _MSG_SERVER_ERROR_RESPONSE:
        if len(raw) < offset + 8:
            return VolcengineServerFrame(
                is_error=True,
                error_code=500,
                error_message="Malformed Volcengine error frame",
            )
        err_code, msg_size = struct.unpack_from(">II", raw, offset)
        offset += 8
        err_bytes = raw[offset : offset + msg_size]
        if compression == _COMPRESSION_GZIP and err_bytes:
            try:
                err_bytes = gzip.decompress(err_bytes)
            except Exception:
                pass
        err_text = err_bytes.decode("utf-8", errors="replace").strip()
        try:
            parsed_err = json.loads(err_text)
            if isinstance(parsed_err, dict):
                err_text = str(
                    parsed_err.get("message")
                    or parsed_err.get("error")
                    or err_text
                )
        except Exception:
            pass
        return VolcengineServerFrame(
            is_error=True,
            error_code=int(err_code),
            error_message=err_text or f"Volcengine ASR error {err_code}",
        )

    if msg_type != _MSG_FULL_SERVER_RESPONSE:
        return None

    remaining = len(raw) - offset
    sequence: int | None = None
    has_seq = bool(flags & 0x01)
    if not has_seq and remaining >= 8:
        direct_len = struct.unpack_from(">I", raw, offset)[0]
        seq_len = struct.unpack_from(">I", raw, offset + 4)[0]
        if direct_len != remaining - 4 and seq_len == remaining - 8:
            has_seq = True

    if has_seq:
        if len(raw) < offset + 8:
            return None
        sequence = struct.unpack_from(">i", raw, offset)[0]
        offset += 4

    if len(raw) < offset + 4:
        return None
    payload_size = struct.unpack_from(">I", raw, offset)[0]
    offset += 4
    payload_bytes = raw[offset : offset + payload_size]
    if compression == _COMPRESSION_GZIP and payload_bytes:
        payload_bytes = gzip.decompress(payload_bytes)

    payload_dict: dict[str, Any] = {}
    if serialization == _SERIALIZATION_JSON and payload_bytes:
        decoded = json.loads(payload_bytes.decode("utf-8", errors="replace"))
        if isinstance(decoded, dict):
            payload_dict = decoded

    is_last = bool(flags & 0x02) or (sequence is not None and sequence < 0)
    return VolcengineServerFrame(
        is_error=False,
        is_last=is_last,
        sequence=sequence,
        payload=payload_dict,
    )


def _map_volcengine_error(err_code: int | str, err_msg: str) -> AppError:
    code_str = str(err_code).strip()
    lower_msg = f"{code_str} {err_msg}".lower()
    if any(k in lower_msg for k in ("resource", "grant", "45000030", "requested resource not granted")):
        return AppError(
            code=ErrorCode.PROVIDER_AUTH_FAILED,
            status_code=502,
            message=(
                f"火山引擎资源包未开通或档位不匹配（{code_str}）：请在控制台确认已开通豆包流式语音识别大模型，"
                f"或在系统设置中切换 2.0 / 1.0 兼容档位。原始信息：{err_msg}"
            ),
        )
    if any(
        k in lower_msg
        for k in (
            "auth",
            "token",
            "app_key",
            "appid",
            "access_key",
            "unauthorized",
            "forbidden",
            "permission",
            "45000010",
            "45000001",
            "401",
            "403",
        )
    ):
        return AppError(
            code=ErrorCode.PROVIDER_AUTH_FAILED,
            status_code=502,
            message=f"火山引擎鉴权失败（{code_str}）：请检查 APP ID 与 Access Token 是否正确（{err_msg}）",
        )
    return AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message=f"火山引擎实时语音识别服务返回异常（{code_str}）：{err_msg}",
    )


async def _default_volcengine_ws_connector(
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
        "max_size": 8 * 1024 * 1024,
    }
    if _SUPPORTS_PROXY_KWARG:
        kwargs["proxy"] = proxy_url
    return await websockets.connect(url, **kwargs)


async def _invoke_ws_connector(
    connector: VolcengineWSConnector,
    url: str,
    headers: dict[str, str],
    open_timeout: float,
    proxy_url: str | None,
) -> Any:
    try:
        signature = inspect.signature(connector)
        signature.bind(url, headers, open_timeout, proxy_url)
    except (TypeError, ValueError):
        return await connector(url, headers, open_timeout)
    return await connector(url, headers, open_timeout, proxy_url)


def _extract_ws_handshake_error(exc: Exception) -> tuple[int | None, str, str | None, str | None]:
    """Extract (http_status, server_detail, api_status_code, log_id) from websockets handshake failure."""
    resp = getattr(exc, "response", None)
    status_code: int | None = None
    api_code: str | None = None
    api_msg: str | None = None
    log_id: str | None = None
    body_detail = ""

    if resp is not None:
        raw_status = getattr(resp, "status_code", None)
        if isinstance(raw_status, int):
            status_code = raw_status
        resp_headers = getattr(resp, "headers", None)
        if resp_headers is not None and hasattr(resp_headers, "get"):
            try:
                api_code = resp_headers.get("X-Api-Status-Code") or resp_headers.get("x-api-status-code")
                api_msg = resp_headers.get("X-Api-Message") or resp_headers.get("x-api-message")
                log_id = resp_headers.get("X-Tt-Logid") or resp_headers.get("x-tt-logid")
            except Exception:
                pass
        raw_body = getattr(resp, "body", None)
        if raw_body:
            if isinstance(raw_body, (bytes, bytearray)):
                text_body = bytes(raw_body).decode("utf-8", errors="replace").strip()
            else:
                text_body = str(raw_body).strip()
            if text_body:
                try:
                    parsed = json.loads(text_body)
                    if isinstance(parsed, dict):
                        body_detail = str(
                            parsed.get("error")
                            or parsed.get("message")
                            or parsed.get("msg")
                            or text_body
                        ).strip()
                    else:
                        body_detail = text_body
                except Exception:
                    body_detail = text_body

    if status_code is None:
        raw_status = getattr(exc, "status_code", None)
        if isinstance(raw_status, int):
            status_code = raw_status
        else:
            lower_exc = str(exc).lower()
            for candidate in (401, 403):
                if f"http {candidate}" in lower_exc or f"status code {candidate}" in lower_exc:
                    status_code = candidate
                    break

    detail_parts: list[str] = []
    if api_msg:
        detail_parts.append(str(api_msg).strip())
    if body_detail and body_detail not in detail_parts:
        detail_parts.append(body_detail)
    detail = " / ".join(detail_parts)[:240]
    return status_code, detail, (str(api_code).strip() if api_code else None), (str(log_id).strip() if log_id else None)


def _build_ws_auth_error(exc: Exception, headers: dict[str, str]) -> AppError | None:
    status_code, detail, api_code, log_id = _extract_ws_handshake_error(exc)
    if status_code not in {401, 403}:
        return None

    using_api_key = "X-Api-Key" in headers
    auth_mode = "X-Api-Key（新版单密钥）" if using_api_key else "APP ID + Access Token（旧版双字段）"
    resource_id = headers.get("X-Api-Resource-Id", "")
    lower_detail = detail.lower()

    if status_code == 403 or any(k in lower_detail for k in ("not granted", "resource", "permission", "quota")):
        hint = (
            f"请确认已在豆包语音控制台为当前项目开通对应资源（{resource_id}），"
            "或在系统设置中切换 2.0 / 1.0 档位"
        )
    elif not using_api_key:
        hint = "若您使用的是新版豆包语音控制台「API Key 管理」中的 API Key，请将 APP ID 留空并仅填写 API Key"
    else:
        hint = "请核对豆包语音控制台「API Key 管理」中的 API Key；若使用旧版控制台 Access Token，请同时填写 APP ID"

    extra_segments = [f"鉴权模式：{auth_mode}"]
    if resource_id:
        extra_segments.append(f"资源：{resource_id}")
    if api_code:
        extra_segments.append(f"状态码：{api_code}")
    if detail:
        extra_segments.append(f"服务端返回：{detail}")
    if log_id:
        extra_segments.append(f"LogID：{log_id}")

    return AppError(
        code=ErrorCode.PROVIDER_AUTH_FAILED,
        status_code=502,
        message=f"火山引擎 WebSocket 握手鉴权被拒绝（HTTP {status_code}）：{hint}。[{'; '.join(extra_segments)}]",
        details={
            "target": "asr",
            "provider": "volcengine",
            "http_status": status_code,
            "auth_mode": "api_key" if using_api_key else "app_access_key",
            "resource_id": resource_id,
            "api_status_code": api_code,
            "server_error": detail or None,
            "log_id": log_id,
        },
    )


async def _open_volcengine_ws(
    *,
    connector: VolcengineWSConnector,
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
            auth_err = _build_ws_auth_error(exc, headers)
            if auth_err is not None:
                logger.warning(
                    "Volcengine ASR WS handshake rejected (http_status=%s, auth_mode=%s, resource=%s, log_id=%s, error=%s)",
                    auth_err.details.get("http_status"),
                    auth_err.details.get("auth_mode"),
                    auth_err.details.get("resource_id"),
                    auth_err.details.get("log_id"),
                    auth_err.details.get("server_error"),
                )
                raise auth_err from exc
            error = network_policy.map_websocket_exception(
                exc,
                target_label="Volcengine ASR",
                attempt=attempt,
                timeout_ms=timeout_ms,
            )
            network_policy.log_network_failure(error, target_label="Volcengine ASR")
            last_error = error
            if network_policy.should_retry(attempt, attempts, error):
                continue
            raise error from exc
    if last_error is not None:
        raise last_error
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message="Volcengine ASR endpoint is unreachable",
    )


def _build_volcengine_headers(
    *,
    app_id: str,
    access_key: str,
    resource_id: str,
    connect_id: str | None = None,
) -> dict[str, str]:
    request_id = connect_id or str(uuid.uuid4())
    cleaned_app_id = (app_id or "").strip()
    if cleaned_app_id:
        return {
            "X-Api-App-Key": cleaned_app_id,
            "X-Api-Access-Key": access_key,
            "X-Api-Resource-Id": resource_id,
            "X-Api-Request-Id": request_id,
            "X-Api-Connect-Id": request_id,
        }
    return {
        "X-Api-Key": access_key,
        "X-Api-Resource-Id": resource_id,
        "X-Api-Request-Id": request_id,
        "X-Api-Connect-Id": request_id,
    }


class VolcengineRealtimeASRSession(ASRSession):
    """Volcengine Doubao Seed-ASR / BigModel streaming WebSocket v3 session."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        app_id: str = "",
        access_key: str,
        engine: str = DEFAULT_VOLCENGINE_ASR_ENGINE,
        ws_url: str = DEFAULT_VOLCENGINE_ASR_WS_URL,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        ws_connector: VolcengineWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        ring_buffer_max_frames: int = DEFAULT_RING_BUFFER_MAX_FRAMES,
        base_backoff_s: float = 0.5,
        max_backoff_s: float = 10.0,
        hotwords: Sequence[str] | None = None,
        start_timeout_s: float = 10.0,
        handshake_grace_s: float = 0.06,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
        stop_drain_timeout_s: float = DEFAULT_ASR_STOP_DRAIN_TIMEOUT_S,
        keepalive_interval_s: float = DEFAULT_VOLCENGINE_KEEPALIVE_INTERVAL_S,
    ) -> None:
        self._channel = channel
        self._app_id, self._access_key = _validate_volcengine_credentials(
            app_id=app_id,
            secret_id=None,
            access_key=access_key,
        )
        self._engine = normalize_volcengine_asr_engine(engine)
        self._resource_id, self._enable_nonstream = VOLCENGINE_ENGINE_SPECS[self._engine]
        self._ws_url = ws_url.strip() or DEFAULT_VOLCENGINE_ASR_WS_URL
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_error = on_error
        self._ws_connector = ws_connector or _default_volcengine_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._ring_buffer = BoundedPCMFrameBuffer(max_frames=ring_buffer_max_frames)
        self._base_backoff_s = max(0.0, float(base_backoff_s))
        self._max_backoff_s = max(self._base_backoff_s, float(max_backoff_s))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]
        self._start_timeout_s = max(1.0, float(start_timeout_s))
        self._handshake_grace_s = max(0.0, float(handshake_grace_s))
        self._stop_drain_timeout_s = max(0.0, float(stop_drain_timeout_s))
        self._max_sentence_silence_ms = (
            max(300, min(5000, int(max_sentence_silence_ms)))
            if max_sentence_silence_ms is not None
            else None
        )

        self._status = "idle"
        self._paused = False
        self._stopped = False
        self._ws: Any = None
        self._send_lock = asyncio.Lock()
        self._recv_task: asyncio.Task[None] | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._reconnect_attempts = 0
        self._session_base_timeline_ms: int | None = None
        self._sent_audio_ms: int = 0
        self._next_timeline_ms: int | None = None
        self._emitted_finals: set[tuple[int, str]] = set()
        self._startup_failure: AppError | None = None
        self._startup_event = asyncio.Event()
        self._stop_terminal = asyncio.Event()
        self._stop_terminal_received = False
        self._stop_error_received = False
        self._stop_draining = False
        self._stop_completed = False
        self._last_stop_complete = True
        self._last_stop_reason = "idle"
        self._keepalive_interval_s = max(0.0, float(keepalive_interval_s))
        self._keepalive_task: asyncio.Task[None] | None = None
        self._last_audio_send_monotonic: float = 0.0
        self._paused_idle_closed: bool = False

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

    def _cancel_keepalive(self) -> None:
        task = self._keepalive_task
        self._keepalive_task = None
        if task is not None and not task.done():
            task.cancel()

    def _start_keepalive(self) -> None:
        self._cancel_keepalive()
        if self._keepalive_interval_s <= 0 or self._stopped or self._paused or self._stop_draining:
            return
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        try:
            poll_s = min(0.5, max(0.01, self._keepalive_interval_s / 2.0))
            while not self._stopped and not self._paused and not self._stop_draining:
                await asyncio.sleep(poll_s)
                if (
                    self._ws is None
                    or self._status != "connected"
                    or self._paused
                    or self._stopped
                    or self._stop_draining
                ):
                    continue
                if (time.monotonic() - self._last_audio_send_monotonic) < self._keepalive_interval_s:
                    continue
                try:
                    async with self._send_lock:
                        if (
                            self._ws is None
                            or self._status != "connected"
                            or self._paused
                            or self._stopped
                            or self._stop_draining
                        ):
                            continue
                        await self._ws.send(
                            encode_volcengine_audio_frame(_SILENCE_KEEPALIVE_FRAME, is_last=False)
                        )
                        self._last_audio_send_monotonic = time.monotonic()
                    self._note_sent_frame_timeline(_SILENCE_KEEPALIVE_FRAME, None)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if self._stopped or self._paused or self._stop_draining:
                        return
                    logger.warning(
                        "Volcengine ASR %s keepalive send failed (%s); reconnecting",
                        self._channel,
                        type(exc).__name__,
                    )
                    await self._close_ws_quietly()
                    self._schedule_reconnect(
                        f"Volcengine ASR keepalive disconnected: {type(exc).__name__}"
                    )
                    return
        except asyncio.CancelledError:
            return

    async def _connect_once(self) -> None:
        self._paused_idle_closed = False
        self._cancel_keepalive()
        await self._set_status("connecting")
        self._session_base_timeline_ms = None
        self._sent_audio_ms = 0
        self._next_timeline_ms = None
        self._emitted_finals.clear()
        self._startup_failure = None
        self._startup_event.clear()
        self._stop_terminal.clear()

        headers = _build_volcengine_headers(
            app_id=self._app_id,
            access_key=self._access_key,
            resource_id=self._resource_id,
        )
        ws = await _open_volcengine_ws(
            connector=self._ws_connector,
            network_policy=self._network_policy,
            url=self._ws_url,
            headers=headers,
            open_timeout=self._start_timeout_s,
            timeout_ms=int(self._start_timeout_s * 1000),
        )
        self._ws = ws

        init_packet = encode_volcengine_full_request(
            enable_nonstream=self._enable_nonstream,
            max_sentence_silence_ms=self._max_sentence_silence_ms,
            hotwords=self._hotwords,
            uid=f"mc-{self._channel}",
        )
        await ws.send(init_packet)
        self._last_audio_send_monotonic = time.monotonic()
        self._recv_task = asyncio.create_task(self._recv_loop(ws))

        # Allow immediate server-side parameter/resource error frame to surface before marking live
        if self._handshake_grace_s > 0:
            try:
                await asyncio.wait_for(self._startup_event.wait(), timeout=self._handshake_grace_s)
            except TimeoutError:
                pass

        if self._startup_failure is not None:
            err = self._startup_failure
            await self._close_ws_quietly()
            raise err

        if self._ws is None or self._stopped:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="火山引擎实时语音识别连接在启动阶段被提前关闭",
            )

        if not await self._flush_ring_buffer():
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="火山引擎实时语音识别在补发缓冲音频帧时断开",
            )
        self._reconnect_attempts = 0
        await self._set_status("connected")
        self._start_keepalive()

    def _note_sent_frame_timeline(self, pcm_frame: bytes, timeline_ms: int | None) -> None:
        """Advance the session engine clock; re-anchor on a timeline discontinuity."""
        frame_ms = max(1, len(pcm_frame) // 32)
        if timeline_ms is not None:
            needs_anchor = self._session_base_timeline_ms is None
            if (
                not needs_anchor
                and self._next_timeline_ms is not None
                and abs(int(timeline_ms) - self._next_timeline_ms) > 20
            ):
                needs_anchor = True
            if needs_anchor:
                self._session_base_timeline_ms = int(timeline_ms) - self._sent_audio_ms
            self._next_timeline_ms = int(timeline_ms) + frame_ms
        self._sent_audio_ms += frame_ms

    async def _flush_ring_buffer(self) -> bool:
        if self._ws is None or len(self._ring_buffer) == 0:
            return True
        buffered = self._ring_buffer.drain_with_timeline()
        for idx, (frame, frame_timeline_ms) in enumerate(buffered):
            try:
                async with self._send_lock:
                    if self._ws is None:
                        raise ConnectionError("WebSocket closed during buffer replay")
                    await self._ws.send(encode_volcengine_audio_frame(frame, is_last=False))
                    self._last_audio_send_monotonic = time.monotonic()
                self._note_sent_frame_timeline(frame, frame_timeline_ms)
            except Exception:
                for unsent_frame, unsent_ts in buffered[idx:]:
                    self._ring_buffer.push(unsent_frame, unsent_ts)
                self._schedule_reconnect("Volcengine ASR interrupted while flushing buffered frames")
                return False
        return True

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        if self._stopped or self._paused:
            return
        if self._ws is None or self._status != "connected":
            evicted = self._ring_buffer.push(pcm_frame, timeline_ms)
            if evicted and self._ring_buffer.dropped_frames % 25 == 1:
                logger.warning(
                    "Volcengine ASR %s ring buffer overflow: dropped %d oldest PCM frame(s)",
                    self._channel,
                    self._ring_buffer.dropped_frames,
                )
            return

        try:
            async with self._send_lock:
                if self._ws is None:
                    raise ConnectionError("Volcengine ASR socket unavailable")
                await self._ws.send(encode_volcengine_audio_frame(pcm_frame, is_last=False))
                self._last_audio_send_monotonic = time.monotonic()
            self._note_sent_frame_timeline(pcm_frame, timeline_ms)
        except Exception as exc:
            logger.warning(
                "Volcengine ASR %s send_frame failed (%s); buffering & reconnecting",
                self._channel,
                type(exc).__name__,
            )
            self._ring_buffer.push(pcm_frame, timeline_ms)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"Volcengine ASR disconnected: {type(exc).__name__}")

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
                    "Volcengine ASR %s reconnect attempt %d failed: %s",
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
                if isinstance(raw_msg, str):
                    await self._handle_json_payload(json.loads(raw_msg))
                elif isinstance(raw_msg, (bytes, bytearray)):
                    await self._handle_binary_frame(bytes(raw_msg))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._stopped:
                return
            if self._paused:
                self._paused_idle_closed = True
                logger.debug(
                    "Volcengine ASR %s receive loop closed while paused: %s",
                    self._channel,
                    type(exc).__name__,
                )
                await self._close_ws_quietly()
                return
            if self._status == "connecting" and self._startup_failure is None:
                self._startup_failure = AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message=f"火山引擎实时语音识别握手中断：{type(exc).__name__}",
                )
                self._startup_event.set()
                return
            logger.warning("Volcengine ASR %s receive loop disconnected: %s", self._channel, type(exc).__name__)
            await self._close_ws_quietly()
            self._schedule_reconnect(f"Volcengine ASR receive closed: {type(exc).__name__}")
        finally:
            self._stop_terminal.set()

    async def _handle_binary_frame(self, raw: bytes) -> None:
        decoded = decode_volcengine_server_frame(raw)
        if decoded is None:
            return
        if decoded.is_error:
            if self._paused and decoded.error_code == 45000081:
                logger.debug(
                    "Volcengine ASR %s closed by server idle timeout while paused (45000081); suppressing error",
                    self._channel,
                )
                self._paused_idle_closed = True
                self._stop_terminal.set()
                await self._close_ws_quietly()
                return
            mapped = _map_volcengine_error(decoded.error_code, decoded.error_message)
            if self._status == "connecting":
                self._startup_failure = mapped
                self._startup_event.set()
            if self._on_error is not None:
                await self._on_error(self._channel, str(decoded.error_code), mapped.message)
            self._stop_error_received = True
            self._stop_terminal.set()
            await self._close_ws_quietly()
            return

        self._startup_event.set()
        if decoded.payload:
            await self._handle_json_payload(decoded.payload)
        # Volcengine 终态：服务端在最后一包响应上打 is_last（flags bit 0x02 或负 sequence）
        if decoded.is_last:
            self._stop_terminal_received = True
            self._stop_terminal.set()

    async def _handle_json_payload(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        result = data.get("result")
        if not isinstance(result, dict):
            return

        base_ms = self._session_base_timeline_ms or 0
        utterances = result.get("utterances")
        if isinstance(utterances, list) and utterances:
            for utt in utterances:
                if not isinstance(utt, dict):
                    continue
                text = str(utt.get("text", "")).strip()
                if not text:
                    continue
                is_final = bool(utt.get("definite", False))
                raw_start = utt.get("start_time", 0)
                raw_end = utt.get("end_time", raw_start)
                start_ms = max(0, int(raw_start)) if isinstance(raw_start, (int, float)) else 0
                end_ms = max(start_ms, int(raw_end)) if isinstance(raw_end, (int, float)) else start_ms

                if is_final:
                    dedup_key = (start_ms, text)
                    if dedup_key in self._emitted_finals:
                        continue
                    self._emitted_finals.add(dedup_key)

                words: list[ASRWordTiming] = []
                raw_words = utt.get("words")
                if isinstance(raw_words, list):
                    for rw in raw_words:
                        if not isinstance(rw, dict):
                            continue
                        w_text = str(rw.get("text", "")).strip()
                        if not w_text:
                            continue
                        w_start_raw = rw.get("start_time", start_ms)
                        w_end_raw = rw.get("end_time", w_start_raw)
                        w_start = (
                            max(0, int(w_start_raw))
                            if isinstance(w_start_raw, (int, float))
                            else start_ms
                        )
                        w_end = (
                            max(w_start, int(w_end_raw))
                            if isinstance(w_end_raw, (int, float))
                            else w_start
                        )
                        words.append(
                            ASRWordTiming(
                                text=w_text,
                                start_ms=base_ms + w_start,
                                end_ms=base_ms + w_end,
                                punctuation=str(rw.get("punctuation", "") or ""),
                            )
                        )

                await self._on_transcript(
                    ASRTranscriptEvent(
                        channel=self._channel,
                        is_final=is_final,
                        text=text,
                        start_ms=base_ms + start_ms,
                        end_ms=base_ms + end_ms,
                        is_mock=False,
                        words=tuple(words),
                    )
                )
            return

        fallback_text = str(result.get("text", "")).strip()
        if fallback_text:
            await self._on_transcript(
                ASRTranscriptEvent(
                    channel=self._channel,
                    is_final=False,
                    text=fallback_text,
                    start_ms=base_ms,
                    end_ms=base_ms,
                    is_mock=False,
                )
            )

    async def pause(self) -> None:
        self._paused = True
        self._cancel_keepalive()
        await self._set_status("paused")

    async def resume(self) -> None:
        self._paused = False
        if self._ws is not None:
            self._last_audio_send_monotonic = time.monotonic()
            await self._set_status("connected")
            self._start_keepalive()
        elif not self._stopped:
            try:
                await self._connect_once()
            except Exception as exc:
                logger.warning(
                    "Volcengine ASR %s reconnect on resume failed (%s); scheduling retry",
                    self._channel,
                    type(exc).__name__,
                )
                self._schedule_reconnect("Resuming Volcengine ASR session")

    async def _close_ws_quietly(self) -> None:
        self._cancel_keepalive()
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
        keepalive_task = self._keepalive_task
        self._keepalive_task = None
        if keepalive_task is not None and not keepalive_task.done():
            keepalive_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await keepalive_task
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
                send_payload=encode_volcengine_audio_frame(b"", is_last=True) if ws is not None else None,
                recv_task=recv_task,
                terminal_event=self._stop_terminal,
                terminal_received_fn=lambda: self._stop_terminal_received,
                error_received_fn=lambda: self._stop_error_received,
                budget_s=self._stop_drain_timeout_s,
                was_connected=(was_connected and not self._paused_idle_closed),
                reconnect_task=reconnect_task,
            )
        finally:
            self._stop_draining = False

        self._recv_task = None
        self._last_stop_complete = complete
        self._last_stop_reason = reason
        if not complete and reason != "not_connected":
            logger.warning("Volcengine ASR %s stop incomplete: reason=%s", self._channel, reason)

        await self._close_ws_quietly()
        await self._set_status("closed")
        self._stop_completed = True


class VolcengineASRProvider(ASRProvider):
    """Volcengine Doubao Seed-ASR / BigModel real-time streaming ASR provider."""

    def __init__(
        self,
        *,
        provider: str = "volcengine",
        app_id: str = "",
        secret_id: str | None = None,
        access_key: str | None = None,
        engine: str = DEFAULT_VOLCENGINE_ASR_ENGINE,
        hotwords_enabled: bool = False,
        ws_url: str | None = None,
        ws_connector: VolcengineWSConnector | None = None,
        network_policy: NetworkPolicy | None = None,
        max_sentence_silence_ms: int | None = DEFAULT_MAX_SENTENCE_SILENCE_MS,
    ) -> None:
        self._provider = provider
        self._app_id = app_id
        self._secret_id = secret_id
        self._access_key = access_key
        self._engine = normalize_volcengine_asr_engine(engine)
        self._hotwords_enabled = hotwords_enabled
        self._ws_url = (ws_url or "").strip() or resolve_default_volcengine_ws_url()
        self._ws_connector = ws_connector or _default_volcengine_ws_connector
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._max_sentence_silence_ms = (
            max(300, min(5000, int(max_sentence_silence_ms)))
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
        resolved_app_id, resolved_access_key = _validate_volcengine_credentials(
            app_id=self._app_id,
            secret_id=self._secret_id,
            access_key=self._access_key,
        )
        resource_id, enable_nonstream = VOLCENGINE_ENGINE_SPECS[self._engine]
        timeout_sec = max(1.0, timeout_ms / 1000.0)
        headers = _build_volcengine_headers(
            app_id=resolved_app_id,
            access_key=resolved_access_key,
            resource_id=resource_id,
        )
        start = time.perf_counter()
        ws: Any = None
        try:
            ws = await _open_volcengine_ws(
                connector=self._ws_connector,
                network_policy=self._network_policy,
                url=self._ws_url,
                headers=headers,
                open_timeout=timeout_sec,
                timeout_ms=timeout_ms,
            )
            await ws.send(
                encode_volcengine_full_request(
                    enable_nonstream=enable_nonstream,
                    max_sentence_silence_ms=self._max_sentence_silence_ms,
                    uid="mc-connectivity-probe",
                )
            )
            # Send one silent 40ms PCM frame + negative finish frame so bigmodel_async responds immediately
            await ws.send(encode_volcengine_audio_frame(b"\x00" * 1280, is_last=False))
            await ws.send(encode_volcengine_audio_frame(b"", is_last=True))

            deadline = time.perf_counter() + timeout_sec
            while True:
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    raise TimeoutError("Timed out awaiting Volcengine ASR handshake response")
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=remaining)
                if raw_msg is None:
                    break
                if isinstance(raw_msg, (bytes, bytearray)):
                    decoded = decode_volcengine_server_frame(bytes(raw_msg))
                    if decoded is None:
                        continue
                    if decoded.is_error:
                        raise _map_volcengine_error(decoded.error_code, decoded.error_message)
                    break
                if isinstance(raw_msg, str):
                    data = json.loads(raw_msg) if raw_msg else {}
                    if isinstance(data, dict) and data.get("error"):
                        raise _map_volcengine_error("ERR", str(data.get("error")))
                    break
        except AppError:
            raise
        except TimeoutError as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message=f"火山引擎实时语音识别连通性测试超时（{timeout_ms}ms）",
                details={
                    "network": {
                        "stage": "timeout",
                        "advice": "检查网络连接或代理配置后重试",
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
                target_label="Volcengine ASR",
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
            message=f"Connected to Volcengine Doubao Seed-ASR ({self._engine})",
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
        resolved_app_id, resolved_access_key = _validate_volcengine_credentials(
            app_id=self._app_id,
            secret_id=self._secret_id,
            access_key=self._access_key,
        )
        return VolcengineRealtimeASRSession(
            channel=channel,
            app_id=resolved_app_id,
            access_key=resolved_access_key,
            engine=self._engine,
            ws_url=self._ws_url,
            on_transcript=on_transcript,
            on_status=on_status,
            on_error=on_error,
            ws_connector=self._ws_connector,
            network_policy=self._network_policy,
            hotwords=hotwords if self._hotwords_enabled else None,
            max_sentence_silence_ms=self._max_sentence_silence_ms,
        )
