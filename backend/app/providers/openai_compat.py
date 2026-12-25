"""OpenAI-compatible LLM and Embedding providers (zero-cost /models probe in M1)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
import json
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import AppError, ErrorCode
from app.core.network import (
    ADVICE_BY_CODE,
    MAX_UPSTREAM_ERROR_BODY_BYTES,
    NetworkAttempt,
    NetworkPolicy,
    is_pre_connect_exception,
)
from app.providers.base import (
    LLM_COMPLETION_SINGLE_TIMEOUT_CAP_S,
    ConnectivityResult,
    ConnectivityTarget,
    EmbeddingBatchResult,
    EmbeddingProvider,
    LLMCompletionBudget,
    LLMCompletionResponse,
    LLMProvider,
    LLMToolCall,
)

EMBEDDING_BATCH_SIZE = 64
DASHSCOPE_EMBEDDING_BATCH_SIZE = 10

_RESPONSE_FORMAT_PARAM_RE = re.compile(r"response[_\s-]?format", re.IGNORECASE)
_RESPONSE_FORMAT_UNSUPPORTED_MARKERS = (
    "not supported",
    "unsupported",
    "does not support",
    "do not support",
    "not support",
    "unknown parameter",
    "unrecognized",
    "unsupported parameter",
    "not allow",
    "not allowed",
    "不支持",
    "无法识别",
)
_RESPONSE_FORMAT_EXCLUDED_MARKERS = (
    "arrearage",
    "good standing",
    "insufficient_balance",
    "insufficient balance",
    "freetier",
    "free tier",
    "allocationquota",
    "datainspection",
    "data_inspection",
    "content_filter",
    "inappropriate",
)


def _is_response_format_unsupported_error(error: AppError) -> bool:
    """Decide format-compatibility eligibility using CCR-019 whitelisted, redacted details only.

    Never scans the raw upstream body or `error.param`, and never triggers when upstream
    detail was suppressed (fail-closed without runtime secrets) or evidence is ambiguous.
    """
    if not isinstance(error.details, dict):
        return False
    network = error.details.get("network")
    if not isinstance(network, dict):
        return False
    if network.get("stage") != "http_status" or network.get("http_status") not in (400, 422):
        return False
    upstream_message = network.get("upstream_message")
    if not isinstance(upstream_message, str) or not upstream_message.strip():
        return False
    upstream_code = network.get("upstream_code")
    combined = f"{upstream_code or ''} {upstream_message}".lower()
    if any(marker in combined for marker in _RESPONSE_FORMAT_EXCLUDED_MARKERS):
        return False
    if not _RESPONSE_FORMAT_PARAM_RE.search(combined):
        return False
    return any(marker in combined for marker in _RESPONSE_FORMAT_UNSUPPORTED_MARKERS)


def _sanitize_usage(raw: Any) -> dict[str, int] | None:
    """Extract only valid non-bool, non-negative integer token counts from upstream usage."""
    if not isinstance(raw, dict):
        return None
    cleaned: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        val = raw.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            cleaned[key] = val
    return cleaned or None


def _parse_completion_tool_calls(raw: Any) -> tuple[LLMToolCall, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned malformed tool_calls payload",
            details={"reason": "malformed_tool_calls"},
        )
    calls: list[LLMToolCall] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("function"), dict):
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="LLM provider returned malformed tool_calls entry",
                details={"reason": "malformed_tool_calls"},
            )
        fn = item["function"]
        name = fn.get("name")
        if not isinstance(name, str) or not name.strip():
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="LLM provider returned tool call without function name",
                details={"reason": "malformed_tool_calls"},
            )
        raw_args = fn.get("arguments", "")
        if isinstance(raw_args, str):
            arguments = raw_args
        elif raw_args is None:
            arguments = ""
        else:
            try:
                arguments = json.dumps(raw_args, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                raise AppError(
                    code=ErrorCode.PROVIDER_UNREACHABLE,
                    status_code=502,
                    message="LLM provider returned malformed tool call arguments",
                    details={"reason": "malformed_tool_calls"},
                ) from exc
        call_id = item.get("id")
        calls.append(
            LLMToolCall(
                id=call_id if isinstance(call_id, str) else "",
                name=name,
                arguments=arguments,
            )
        )
    return tuple(calls)


def _parse_non_stream_completion_payload(
    response: httpx.Response,
    *,
    tools_requested: bool,
    provider_name: str,
    model_name: str,
    is_mock: bool,
) -> LLMCompletionResponse:
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned non-JSON chat completion payload",
            details={"reason": "invalid_json"},
        ) from exc
    if not isinstance(payload, dict):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned non-object chat completion payload",
            details={"reason": "invalid_payload"},
        )
    if payload.get("error") is not None:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned an error object with HTTP 200",
            details={"reason": "error_payload"},
        )

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned empty or invalid choices",
            details={"reason": "empty_choices"},
        )
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider response is missing message object",
            details={"reason": "missing_message"},
        )

    finish_raw = choice.get("finish_reason")
    finish_reason = finish_raw if isinstance(finish_raw, str) else None
    finish_norm = (finish_reason or "").strip().lower()
    refusal = message.get("refusal")
    has_refusal = (
        refusal is not None
        and refusal is not False
        and (not isinstance(refusal, str) or bool(refusal.strip()))
    )
    if has_refusal or finish_norm in {"refusal", "content_filter"}:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider refused or filtered the completion",
            details={"reason": "provider_refusal"},
        )

    tool_calls = _parse_completion_tool_calls(message.get("tool_calls"))
    raw_content = message.get("content")
    if raw_content is not None and not isinstance(raw_content, str):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned non-text message content",
            details={"reason": "non_text_content"},
        )
    if tool_calls and not tools_requested:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned unexpected tool calls when no tools were requested",
            details={"reason": "unexpected_tool_calls"},
        )
    if not tool_calls and (raw_content is None or not raw_content.strip()):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider returned empty completion content",
            details={"reason": "empty_content"},
        )

    usage = _sanitize_usage(payload.get("usage"))
    content = raw_content if isinstance(raw_content, str) and raw_content else None
    return LLMCompletionResponse(
        content=content,
        tool_calls=tool_calls,
        finish_reason=finish_reason,
        usage=usage,
        provider=provider_name,
        model=model_name,
        is_mock=is_mock,
    )


def _resolve_embedding_batch_size(provider: str, base_url: str) -> int:
    """Alibaba Cloud DashScope text-embedding-v3/v4 enforces max 10 items per batch."""
    norm_provider = provider.strip().lower()
    norm_url = base_url.strip().lower()
    if norm_provider in {"qwen", "dashscope", "aliyun", "alibaba"} or "dashscope.aliyuncs.com" in norm_url:
        return DASHSCOPE_EMBEDDING_BATCH_SIZE
    return EMBEDDING_BATCH_SIZE


async def _read_error_body(
    response: httpx.Response,
    *,
    streaming: bool = False,
    max_bytes: int = MAX_UPSTREAM_ERROR_BODY_BYTES,
) -> str | None:
    """Return at most `max_bytes` bytes of an error body for parsing.

    Never raises. The streaming path also stops reading at the cap, so an oversized error page
    from a gateway is abandoned early; for buffered responses httpx has already read the body,
    so the cap bounds what is parsed and copied, not transport memory. Decoding uses
    `errors="ignore"` so a byte cap that splits a multi-byte character can never inflate the
    decoded text beyond the cap.
    """
    try:
        if streaming:
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) >= max_bytes:
                    break
            if not buffer:
                return None
            return bytes(buffer[:max_bytes]).decode("utf-8", errors="ignore")
        raw = response.content[:max_bytes]
        return raw.decode("utf-8", errors="ignore") or None
    except Exception:
        return None


def _build_auth_headers(cleaned_key: str, label: str, *, json_content: bool = False) -> dict[str, str]:
    headers: dict[str, str] = {}
    if json_content:
        headers["Content-Type"] = "application/json"
    if cleaned_key:
        try:
            cleaned_key.encode("ascii")
        except UnicodeEncodeError as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_AUTH_FAILED,
                status_code=400,
                message=f"{label} API key contains invalid non-ASCII characters; please check and re-save",
            ) from exc
        headers["Authorization"] = f"Bearer {cleaned_key}"
    return headers


def _validate_http_url(url: str, label: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message=f"{label} base_url is not configured",
        )
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message=f"{label} base_url must be a valid http(s) URL",
        )
    return cleaned.rstrip("/")


async def _probe_openai_compat(
    *,
    target: ConnectivityTarget,
    provider: str,
    base_url: str,
    model: str,
    api_key: str | None,
    timeout_ms: int,
    network_policy: NetworkPolicy,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ConnectivityResult:
    label = "LLM" if target == "llm" else "Embedding"
    normalized_url = _validate_http_url(base_url, label)
    if not model.strip():
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message=f"{label} model is not configured",
        )

    is_ollama = provider.strip().lower() == "ollama"
    cleaned_key = (api_key or "").strip()
    if not is_ollama and not cleaned_key:
        raise AppError(
            code=ErrorCode.PROVIDER_NOT_CONFIGURED,
            status_code=400,
            message=f"{label} API key is not configured in runtime memory",
        )

    probe_url = f"{normalized_url}/models"
    timeout_sec = max(0.1, timeout_ms / 1000.0)
    headers = _build_auth_headers(cleaned_key, label)
    attempts = network_policy.iter_attempts(probe_url)

    last_error: AppError | None = None
    for attempt in attempts:
        start = time.perf_counter()
        try:
            async with network_policy.acquire_async_client(
                attempt,
                timeout_sec=timeout_sec,
                transport=transport,
            ) as client:
                response = await client.get(
                    probe_url,
                    headers=headers,
                    timeout=httpx.Timeout(timeout_sec),
                )
        except httpx.HTTPError as exc:
            error = network_policy.map_http_exception(
                exc,
                target_label=label,
                attempt=attempt,
                timeout_ms=timeout_ms,
            )
            network_policy.log_network_failure(error, target_label=label)
            last_error = error
            if network_policy.should_retry(attempt, attempts, error):
                continue
            raise error from exc

        if not (200 <= response.status_code < 300):
            raise network_policy.map_http_status(
                response.status_code,
                target_label=label,
                attempt=attempt,
                response_text=await _read_error_body(response),
            )

        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target=target,
            provider=provider,
            ok=True,
            latency_ms=latency_ms,
            message=f"Connected to {label} provider ({provider})",
            is_mock=False,
        )

    if last_error is not None:
        raise last_error
    raise AppError(
        code=ErrorCode.PROVIDER_UNREACHABLE,
        status_code=502,
        message=f"{label} provider endpoint is unreachable",
    )


class OpenAICompatLLMProvider(LLMProvider):
    """OpenAI-compatible LLM provider."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        model: str,
        api_key: str | None,
        network_policy: NetworkPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._base_url = base_url
        self._model = model
        self._api_key = api_key
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return await _probe_openai_compat(
            target="llm",
            provider=self._provider,
            base_url=self._base_url,
            model=self._model,
            api_key=self._api_key,
            timeout_ms=timeout_ms,
            network_policy=self._network_policy,
            transport=self._transport,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        normalized_url = _validate_http_url(self._base_url, "LLM")
        cleaned_model = self._model.strip()
        if not cleaned_model:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="LLM model is not configured",
            )

        is_ollama = self._provider.strip().lower() == "ollama"
        cleaned_key = (self._api_key or "").strip()
        if not is_ollama and not cleaned_key:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="LLM API key is not configured in runtime memory",
            )

        endpoint_url = f"{normalized_url}/chat/completions"
        timeout_sec = max(0.05, timeout_ms / 1000.0)
        headers = _build_auth_headers(cleaned_key, "LLM", json_content=True)

        attempts = self._network_policy.iter_attempts(endpoint_url)
        use_pool = self._transport is None and self._network_policy.has_http_client_pool
        last_error: AppError | None = None
        for attempt in attempts:
            for stale_retry in range(2 if use_pool else 1):
                emitted_any = False
                try:
                    async with self._network_policy.acquire_async_client(
                        attempt,
                        timeout_sec=timeout_sec,
                        transport=self._transport,
                    ) as client:
                        async with client.stream(
                            "POST",
                            endpoint_url,
                            headers=headers,
                            timeout=httpx.Timeout(timeout_sec),
                            json={
                                "model": cleaned_model,
                                "messages": messages,
                                "stream": True,
                                "temperature": temperature,
                            },
                        ) as response:
                            if not (200 <= response.status_code < 300):
                                raise self._network_policy.map_http_status(
                                    response.status_code,
                                    target_label="LLM",
                                    attempt=attempt,
                                    response_text=await _read_error_body(response, streaming=True),
                                )

                            saw_sse = False
                            saw_done = False
                            non_sse_lines: list[str] = []

                            async for raw_line in response.aiter_lines():
                                line = raw_line.strip()
                                if not line or line.startswith(":"):
                                    continue
                                if line.startswith("data:"):
                                    saw_sse = True
                                    data_str = line[5:].strip()
                                    if data_str == "[DONE]":
                                        saw_done = True
                                        break
                                    try:
                                        chunk_obj = json.loads(data_str)
                                    except json.JSONDecodeError:
                                        continue
                                    if not isinstance(chunk_obj, dict):
                                        continue
                                    if chunk_obj.get("error") is not None:
                                        err_obj = chunk_obj.get("error")
                                        err_text = ""
                                        if isinstance(err_obj, dict):
                                            err_text = str(err_obj.get("message") or err_obj.get("type") or "")
                                        elif isinstance(err_obj, str):
                                            err_text = err_obj
                                        suffix = f": {err_text[:200]}" if err_text else ""
                                        raise AppError(
                                            code=ErrorCode.PROVIDER_UNREACHABLE,
                                            status_code=502,
                                            message=f"LLM provider returned an error frame in the stream{suffix}",
                                            details={"reason": "provider_error_frame"},
                                        )
                                    choices = chunk_obj.get("choices")
                                    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                                        delta_obj = choices[0].get("delta") or choices[0].get("message") or {}
                                        if isinstance(delta_obj, dict):
                                            piece = delta_obj.get("content")
                                            if isinstance(piece, str) and piece:
                                                emitted_any = True
                                                yield piece
                                else:
                                    non_sse_lines.append(line)

                            if not saw_sse and non_sse_lines:
                                raw_body = "\n".join(non_sse_lines)
                                try:
                                    payload = json.loads(raw_body)
                                except json.JSONDecodeError as exc:
                                    raise AppError(
                                        code=ErrorCode.PROVIDER_UNREACHABLE,
                                        status_code=502,
                                        message="LLM provider returned malformed chat completion payload",
                                    ) from exc
                                if isinstance(payload, dict):
                                    choices = payload.get("choices")
                                    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                                        msg_obj = choices[0].get("message") or choices[0].get("delta") or {}
                                        if isinstance(msg_obj, dict):
                                            content = msg_obj.get("content")
                                            if isinstance(content, str) and content:
                                                emitted_any = True
                                                yield content

                            if saw_sse and not saw_done and emitted_any:
                                raise AppError(
                                    code=ErrorCode.PROVIDER_UNREACHABLE,
                                    status_code=502,
                                    message="LLM provider stream ended before the [DONE] marker",
                                    details={"reason": "incomplete_stream"},
                                )
                    return
                except AppError:
                    raise
                except httpx.RemoteProtocolError as exc:
                    if use_pool and not emitted_any and stale_retry == 0:
                        await self._network_policy.discard_pooled_client(attempt)
                        continue
                    error = self._network_policy.map_http_exception(
                        exc,
                        target_label="LLM",
                        attempt=attempt,
                        timeout_ms=timeout_ms,
                    )
                    self._network_policy.log_network_failure(error, target_label="LLM")
                    last_error = error
                    if not emitted_any and self._network_policy.should_retry(attempt, attempts, error):
                        break
                    raise error from exc
                except httpx.HTTPError as exc:
                    error = self._network_policy.map_http_exception(
                        exc,
                        target_label="LLM",
                        attempt=attempt,
                        timeout_ms=timeout_ms,
                    )
                    self._network_policy.log_network_failure(error, target_label="LLM")
                    last_error = error
                    if not emitted_any and self._network_policy.should_retry(attempt, attempts, error):
                        break
                    raise error from exc

        if last_error is not None:
            raise last_error
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider endpoint is unreachable",
        )

    async def complete_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> str:
        parts: list[str] = []
        async for piece in self.stream_chat(
            messages,
            timeout_ms=timeout_ms,
            temperature=temperature,
        ):
            parts.append(piece)
        return "".join(parts)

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
        """Native non-streaming (`stream=False`) completion without tool execution.

        Never replays after request-send failures (`RemoteProtocolError` / `ReadError` /
        `WriteError` / `ReadTimeout` only evict the pooled connection and fail immediately).
        Only pre-connect failures may fall back via `NetworkPolicy` in `auto` mode, and at
        most one `response_format` compatibility retry is allowed per logical task budget.
        """
        normalized_url = _validate_http_url(self._base_url, "LLM")
        cleaned_model = self._model.strip()
        if not cleaned_model:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="LLM model is not configured",
            )
        is_ollama = self._provider.strip().lower() == "ollama"
        cleaned_key = (self._api_key or "").strip()
        if not is_ollama and not cleaned_key:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="LLM API key is not configured in runtime memory",
            )
        if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence):
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Non-streaming chat messages must be a sequence of text messages",
            )
        clean_messages: list[dict[str, Any]] = []
        for item in messages:
            if not isinstance(item, Mapping):
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Non-streaming chat message must be an object",
                )
            role = item.get("role")
            content = item.get("content")
            if not isinstance(role, str) or not role.strip() or not isinstance(content, str):
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Non-streaming chat messages require string role and plain text content",
                )
            clean_messages.append({"role": role, "content": content})

        task_budget = budget if budget is not None else LLMCompletionBudget()
        task_budget.window_requests += 1

        first_response_format = None if task_budget.plain_format_mode else response_format
        for format_pass in (0, 1):
            current_rf = first_response_format if format_pass == 0 else None
            try:
                result = await self._send_non_stream_once(
                    endpoint_url=f"{normalized_url}/chat/completions",
                    messages=clean_messages,
                    response_format=current_rf,
                    tools=tools,
                    tool_choice=tool_choice,
                    timeout_ms=timeout_ms,
                    temperature=temperature,
                    api_key=cleaned_key,
                    budget=task_budget,
                )
            except AppError as exc:
                if (
                    format_pass == 1
                    or current_rf is None
                    or task_budget.format_retry_used
                    or not _is_response_format_unsupported_error(exc)
                ):
                    raise
                task_budget.format_retry_used = True
                task_budget.format_retries += 1
                continue
            if format_pass == 1:
                task_budget.plain_format_mode = True
            return result

        raise AppError(  # pragma: no cover - defensive fallback, loop returns or raises
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM non-streaming completion failed",
        )

    async def _send_non_stream_once(
        self,
        *,
        endpoint_url: str,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any] | None,
        tools: list[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        timeout_ms: int,
        temperature: float,
        api_key: str,
        budget: LLMCompletionBudget,
    ) -> LLMCompletionResponse:
        headers = _build_auth_headers(api_key, "LLM", json_content=True)
        payload: dict[str, Any] = {
            "model": self._model.strip(),
            "messages": messages,
            "stream": False,
            "temperature": temperature,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice

        attempts = self._network_policy.iter_attempts(endpoint_url)
        last_error: AppError | None = None
        for attempt_index, attempt in enumerate(attempts):
            remaining_s = budget.remaining_seconds()
            if remaining_s <= 0.0:
                raise AppError(
                    code=ErrorCode.PROVIDER_TIMEOUT,
                    status_code=504,
                    message="LLM non-streaming total budget exhausted before request",
                    details={
                        "network": {
                            "mode": self._network_policy.mode,
                            "attempt": attempt.label,
                            "proxy_used": attempt.kind == "proxy",
                            "proxy_source": attempt.source,
                            "stage": "total_budget",
                            "advice": ADVICE_BY_CODE[ErrorCode.PROVIDER_TIMEOUT],
                        }
                    },
                )
            per_req_timeout_sec = min(
                LLM_COMPLETION_SINGLE_TIMEOUT_CAP_S,
                max(0.001, float(timeout_ms) / 1000.0),
                remaining_s,
            )
            # Keep pre-connect timers strictly shorter than wait_for so real ConnectTimeout/
            # PoolTimeout surface into except httpx.HTTPError for safe auto proxy fallback,
            # while wait_for still enforces the hard wall-clock cap on slow-drip bodies.
            connect_timeout_sec = max(
                0.001,
                per_req_timeout_sec - min(0.05, per_req_timeout_sec * 0.1),
            )
            httpx_timeout = httpx.Timeout(
                per_req_timeout_sec,
                connect=connect_timeout_sec,
                pool=connect_timeout_sec,
            )
            use_pool = self._transport is None and self._network_policy.has_http_client_pool
            try:
                async with self._network_policy.acquire_async_client(
                    attempt,
                    timeout_sec=per_req_timeout_sec,
                    transport=self._transport,
                ) as client:
                    budget.connect_attempts += 1
                    # Monotonic deadline also bounds slow/trickling bodies, not just socket idle gaps.
                    response = await asyncio.wait_for(
                        client.post(
                            endpoint_url,
                            headers=headers,
                            timeout=httpx_timeout,
                            json=payload,
                        ),
                        timeout=per_req_timeout_sec,
                    )
            except AppError:
                raise
            except (TimeoutError, asyncio.TimeoutError) as exc:
                error = self._network_policy.map_http_exception(
                    exc,
                    target_label="LLM",
                    attempt=attempt,
                    timeout_ms=max(1, int(per_req_timeout_sec * 1000)),
                )
                self._network_policy.log_network_failure(error, target_label="LLM")
                if use_pool:
                    await self._network_policy.discard_pooled_client(attempt)
                    budget.pool_discards += 1
                raise error from exc
            except httpx.HTTPError as exc:
                error = self._network_policy.map_http_exception(
                    exc,
                    target_label="LLM",
                    attempt=attempt,
                    timeout_ms=max(1, int(per_req_timeout_sec * 1000)),
                )
                self._network_policy.log_network_failure(error, target_label="LLM")
                # Evict bad pooled connection, then NEVER replay post-send failures.
                if use_pool:
                    await self._network_policy.discard_pooled_client(attempt)
                    budget.pool_discards += 1
                if is_pre_connect_exception(exc):
                    should_fallback = self._network_policy.should_retry(attempt, attempts, error)
                    if (
                        not should_fallback
                        and isinstance(exc, (httpx.ConnectTimeout, httpx.PoolTimeout))
                        and self._network_policy.mode == "auto"
                        and attempt.kind == "direct"
                        and attempt_index + 1 < len(attempts)
                    ):
                        # network.py classifies ConnectTimeout/PoolTimeout as stage="timeout",
                        # which `should_retry` excludes; they are strictly pre-connect so
                        # auto direct->proxy fallback is safe without touching ReadTimeout.
                        should_fallback = True
                    if should_fallback:
                        last_error = error
                        continue
                raise error from exc

            if not (200 <= response.status_code < 300):
                raise self._network_policy.map_http_status(
                    response.status_code,
                    target_label="LLM",
                    attempt=attempt,
                    response_text=await _read_error_body(response),
                )

            return _parse_non_stream_completion_payload(
                response,
                tools_requested=bool(tools),
                provider_name=self.provider_name,
                model_name=self.model_name,
                is_mock=self.is_mock,
            )

        if last_error is not None:
            raise last_error
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message="LLM provider endpoint is unreachable",
        )


class OpenAICompatEmbeddingProvider(EmbeddingProvider):
    """OpenAI-compatible Embedding provider."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        model: str,
        api_key: str | None,
        network_policy: NetworkPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._base_url = base_url
        self._model = model
        self._api_key = api_key
        self._network_policy = network_policy or NetworkPolicy(mode="direct")
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return False

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return await _probe_openai_compat(
            target="embedding",
            provider=self._provider,
            base_url=self._base_url,
            model=self._model,
            api_key=self._api_key,
            timeout_ms=timeout_ms,
            network_policy=self._network_policy,
            transport=self._transport,
        )

    async def embed_texts(
        self,
        texts: list[str],
        *,
        timeout_ms: int = 30000,
    ) -> EmbeddingBatchResult:
        normalized_url = _validate_http_url(self._base_url, "Embedding")
        cleaned_model = self._model.strip()
        if not cleaned_model:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="Embedding model is not configured",
            )

        is_ollama = self._provider.strip().lower() == "ollama"
        cleaned_key = (self._api_key or "").strip()
        if not is_ollama and not cleaned_key:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="Embedding API key is not configured in runtime memory",
            )

        if not texts:
            return EmbeddingBatchResult(
                vectors=[],
                dim=0,
                provider=self._provider,
                model=cleaned_model,
                is_mock=False,
            )

        endpoint_url = f"{normalized_url}/embeddings"
        timeout_sec = max(1.0, timeout_ms / 1000.0)
        headers = _build_auth_headers(cleaned_key, "Embedding", json_content=True)
        batch_size = _resolve_embedding_batch_size(self._provider, normalized_url)

        all_vectors: list[list[float]] = []
        dim: int | None = None
        attempts = self._network_policy.iter_attempts(endpoint_url)
        use_pool = self._transport is None and self._network_policy.has_http_client_pool
        last_error: AppError | None = None

        for attempt in attempts:
            done = False
            for stale_retry in range(2 if use_pool else 1):
                all_vectors = []
                dim = None
                try:
                    async with self._network_policy.acquire_async_client(
                        attempt,
                        timeout_sec=timeout_sec,
                        transport=self._transport,
                    ) as client:
                        for offset in range(0, len(texts), batch_size):
                            batch = texts[offset : offset + batch_size]
                            response = await client.post(
                                endpoint_url,
                                headers=headers,
                                timeout=httpx.Timeout(timeout_sec),
                                json={"model": cleaned_model, "input": batch},
                            )

                            if not (200 <= response.status_code < 300):
                                raise self._network_policy.map_http_status(
                                    response.status_code,
                                    target_label="Embedding",
                                    attempt=attempt,
                                    response_text=await _read_error_body(response),
                                )

                            try:
                                payload = response.json()
                                raw_data = payload.get("data")
                                if not isinstance(raw_data, list) or len(raw_data) != len(batch):
                                    raise ValueError("Mismatched embedding batch length")
                                ordered = sorted(
                                    enumerate(raw_data),
                                    key=lambda pair: int(pair[1].get("index", pair[0])),
                                )
                                for _pos, item in ordered:
                                    raw_vec = item.get("embedding")
                                    if not isinstance(raw_vec, list) or not raw_vec:
                                        raise ValueError("Invalid embedding vector payload")
                                    vec = [float(x) for x in raw_vec]
                                    if dim is None:
                                        dim = len(vec)
                                    elif len(vec) != dim:
                                        raise ValueError("Inconsistent embedding vector dimensions")
                                    all_vectors.append(vec)
                            except (ValueError, TypeError, AttributeError) as exc:
                                raise AppError(
                                    code=ErrorCode.PROVIDER_UNREACHABLE,
                                    status_code=502,
                                    message="Embedding provider returned malformed embedding payload",
                                ) from exc
                    done = True
                    break
                except AppError as exc:
                    if (
                        not all_vectors
                        and self._network_policy.should_retry(attempt, attempts, exc)
                    ):
                        last_error = exc
                        break
                    raise
                except httpx.RemoteProtocolError as exc:
                    if use_pool and not all_vectors and stale_retry == 0:
                        await self._network_policy.discard_pooled_client(attempt)
                        continue
                    error = self._network_policy.map_http_exception(
                        exc,
                        target_label="Embedding",
                        attempt=attempt,
                        timeout_ms=timeout_ms,
                    )
                    self._network_policy.log_network_failure(error, target_label="Embedding")
                    last_error = error
                    if not all_vectors and self._network_policy.should_retry(attempt, attempts, error):
                        break
                    raise error from exc
                except httpx.HTTPError as exc:
                    error = self._network_policy.map_http_exception(
                        exc,
                        target_label="Embedding",
                        attempt=attempt,
                        timeout_ms=timeout_ms,
                    )
                    self._network_policy.log_network_failure(error, target_label="Embedding")
                    last_error = error
                    if not all_vectors and self._network_policy.should_retry(attempt, attempts, error):
                        break
                    raise error from exc
            if done:
                break
        else:
            if last_error is not None:
                raise last_error
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="Embedding provider endpoint is unreachable",
            )

        return EmbeddingBatchResult(
            vectors=all_vectors,
            dim=dim or 0,
            provider=self._provider,
            model=cleaned_model,
            is_mock=False,
        )
