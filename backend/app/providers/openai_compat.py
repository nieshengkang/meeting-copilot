"""OpenAI-compatible LLM and Embedding providers (zero-cost /models probe in M1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
import time
from urllib.parse import urlparse

import httpx

from app.core.errors import AppError, ErrorCode
from app.providers.base import (
    ConnectivityResult,
    ConnectivityTarget,
    EmbeddingBatchResult,
    EmbeddingProvider,
    LLMProvider,
)

EMBEDDING_BATCH_SIZE = 64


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

        parsed_url = urlparse(normalized_url)
        is_loopback = (parsed_url.hostname or "").lower() in {"127.0.0.1", "localhost"}

        endpoint_url = f"{normalized_url}/chat/completions"
        timeout_sec = max(0.05, timeout_ms / 1000.0)
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if cleaned_key:
            headers["Authorization"] = f"Bearer {cleaned_key}"

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_sec),
                transport=self._transport,
                trust_env=not is_loopback,
            ) as client:
                async with client.stream(
                    "POST",
                    endpoint_url,
                    headers=headers,
                    json={
                        "model": cleaned_model,
                        "messages": messages,
                        "stream": True,
                        "temperature": temperature,
                    },
                ) as response:
                    if response.status_code in (401, 403):
                        raise AppError(
                            code=ErrorCode.PROVIDER_AUTH_FAILED,
                            status_code=502,
                            message=f"LLM provider rejected credentials (HTTP {response.status_code})",
                        )
                    if not (200 <= response.status_code < 300):
                        raise AppError(
                            code=ErrorCode.PROVIDER_UNREACHABLE,
                            status_code=502,
                            message=f"LLM provider returned unexpected status HTTP {response.status_code}",
                        )

                    saw_sse = False
                    non_sse_lines: list[str] = []

                    async for raw_line in response.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            saw_sse = True
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk_obj = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(chunk_obj, dict):
                                continue
                            choices = chunk_obj.get("choices")
                            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                                delta_obj = choices[0].get("delta") or choices[0].get("message") or {}
                                if isinstance(delta_obj, dict):
                                    piece = delta_obj.get("content")
                                    if isinstance(piece, str) and piece:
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
                                        yield content
        except httpx.TimeoutException as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                status_code=504,
                message=f"LLM request timed out after {timeout_ms}ms",
            ) from exc
        except httpx.HTTPError as exc:
            raise AppError(
                code=ErrorCode.PROVIDER_UNREACHABLE,
                status_code=502,
                message="LLM provider endpoint is unreachable",
            ) from exc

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

        parsed_url = urlparse(normalized_url)
        is_loopback = (parsed_url.hostname or "").lower() in {"127.0.0.1", "localhost"}

        endpoint_url = f"{normalized_url}/embeddings"
        timeout_sec = max(1.0, timeout_ms / 1000.0)
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if cleaned_key:
            headers["Authorization"] = f"Bearer {cleaned_key}"

        all_vectors: list[list[float]] = []
        dim: int | None = None

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_sec),
            transport=self._transport,
            trust_env=not is_loopback,
        ) as client:
            for offset in range(0, len(texts), EMBEDDING_BATCH_SIZE):
                batch = texts[offset : offset + EMBEDDING_BATCH_SIZE]
                try:
                    response = await client.post(
                        endpoint_url,
                        headers=headers,
                        json={"model": cleaned_model, "input": batch},
                    )
                except httpx.TimeoutException as exc:
                    raise AppError(
                        code=ErrorCode.PROVIDER_TIMEOUT,
                        status_code=504,
                        message=f"Embedding request timed out after {timeout_ms}ms",
                    ) from exc
                except httpx.HTTPError as exc:
                    raise AppError(
                        code=ErrorCode.PROVIDER_UNREACHABLE,
                        status_code=502,
                        message="Embedding provider endpoint is unreachable",
                    ) from exc

                if response.status_code in (401, 403):
                    raise AppError(
                        code=ErrorCode.PROVIDER_AUTH_FAILED,
                        status_code=502,
                        message=f"Embedding provider rejected credentials (HTTP {response.status_code})",
                    )
                if not (200 <= response.status_code < 300):
                    raise AppError(
                        code=ErrorCode.PROVIDER_UNREACHABLE,
                        status_code=502,
                        message=f"Embedding provider returned unexpected status HTTP {response.status_code}",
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

        return EmbeddingBatchResult(
            vectors=all_vectors,
            dim=dim or 0,
            provider=self._provider,
            model=cleaned_model,
            is_mock=False,
        )
