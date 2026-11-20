"""Tencent Cloud ASR provider (M1 credential & endpoint reachability probe)."""

from __future__ import annotations

import time

import httpx

from app.core.errors import AppError, ErrorCode
from app.providers.base import ASRProvider, ConnectivityResult

DEFAULT_TENCENT_ASR_ENDPOINT = "https://asr.tencentcloudapi.com"


class TencentASRProvider(ASRProvider):
    """Tencent Cloud real-time ASR provider (connectivity check only in M1)."""

    def __init__(
        self,
        *,
        provider: str = "tencent",
        secret_id: str | None,
        secret_key: str | None,
        endpoint: str = DEFAULT_TENCENT_ASR_ENDPOINT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider = provider
        self._secret_id = secret_id
        self._secret_key = secret_key
        self._endpoint = endpoint
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return self._provider

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        if not self._secret_id or not self._secret_id.strip() or not self._secret_key or not self._secret_key.strip():
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message="ASR credentials (secret_id / secret_key) are not configured in runtime memory",
            )

        timeout_sec = max(0.1, timeout_ms / 1000.0)
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_sec),
                transport=self._transport,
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
