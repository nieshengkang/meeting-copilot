"""OpenAI-compatible LLM and Embedding providers (zero-cost /models probe in M1)."""

from __future__ import annotations

import time
from urllib.parse import urlparse

import httpx

from app.core.errors import AppError, ErrorCode
from app.providers.base import (
    ConnectivityResult,
    ConnectivityTarget,
    EmbeddingProvider,
    LLMProvider,
)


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

    parsed_url = urlparse(normalized_url)
    is_loopback = (parsed_url.hostname or "").lower() in {"127.0.0.1", "localhost"}

    probe_url = f"{normalized_url}/models"
    timeout_sec = max(0.1, timeout_ms / 1000.0)
    headers = {"Authorization": f"Bearer {cleaned_key}"} if cleaned_key else {}

    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_sec),
            transport=transport,
            trust_env=not is_loopback,
        ) as client:
            response = await client.get(probe_url, headers=headers)
    except httpx.TimeoutException as exc:
        raise AppError(
            code=ErrorCode.PROVIDER_TIMEOUT,
            status_code=504,
            message=f"{label} provider connectivity test timed out after {timeout_ms}ms",
        ) from exc
    except httpx.HTTPError as exc:
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"{label} provider endpoint is unreachable",
        ) from exc

    latency_ms = max(1, int((time.perf_counter() - start) * 1000))

    if response.status_code in (401, 403):
        raise AppError(
            code=ErrorCode.PROVIDER_AUTH_FAILED,
            status_code=502,
            message=f"{label} provider rejected credentials (HTTP {response.status_code})",
        )
    if not (200 <= response.status_code < 300):
        raise AppError(
            code=ErrorCode.PROVIDER_UNREACHABLE,
            status_code=502,
            message=f"{label} provider returned unexpected status HTTP {response.status_code}",
        )

    return ConnectivityResult(
        target=target,
        provider=provider,
        ok=True,
        latency_ms=latency_ms,
        message=f"Connected to {label} provider ({provider})",
        is_mock=False,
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
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._base_url = base_url
        self._model = model
        self._api_key = api_key
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._provider

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return await _probe_openai_compat(
            target="llm",
            provider=self._provider,
            base_url=self._base_url,
            model=self._model,
            api_key=self._api_key,
            timeout_ms=timeout_ms,
            transport=self._transport,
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
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._base_url = base_url
        self._model = model
        self._api_key = api_key
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._provider

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        return await _probe_openai_compat(
            target="embedding",
            provider=self._provider,
            base_url=self._base_url,
            model=self._model,
            api_key=self._api_key,
            timeout_ms=timeout_ms,
            transport=self._transport,
        )
