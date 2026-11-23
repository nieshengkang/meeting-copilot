"""Provider registry resolving Mock or Real provider instances from settings + memory secrets."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.base import ASRProvider, EmbeddingProvider, LLMProvider
from app.providers.dashscope_asr import DashScopeASRProvider
from app.providers.mock import MockASRProvider, MockEmbeddingProvider, MockLLMProvider
from app.providers.openai_compat import (
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
)
from app.providers.tencent_asr import TencentASRProvider


class ProviderRegistry:
    """Factory resolving concrete providers without coupling API routes to provider SDKs."""

    def __init__(
        self,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http_transport = http_transport

    def resolve_asr(
        self,
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
    ) -> ASRProvider:
        asr_cfg = settings.get("asr", {})
        provider_name = str(asr_cfg.get("provider", "mock")).strip().lower()
        if provider_name == "mock":
            return MockASRProvider()
        secret_id, secret_key = secrets.get_asr_credentials()
        if provider_name in {"dashscope", "aliyun", "alibaba"}:
            return DashScopeASRProvider(
                provider=provider_name,
                model=str(asr_cfg.get("engine", "paraformer-realtime-v2")).strip(),
                hotwords_enabled=bool(asr_cfg.get("hotwords_enabled", False)),
                api_key=secret_key,
            )
        return TencentASRProvider(
            provider=provider_name,
            app_id=str(asr_cfg.get("app_id", "")).strip(),
            engine=str(asr_cfg.get("engine", "16k_zh")).strip() or "16k_zh",
            hotwords_enabled=bool(asr_cfg.get("hotwords_enabled", False)),
            secret_id=secret_id,
            secret_key=secret_key,
            transport=self._http_transport,
        )

    def resolve_llm(
        self,
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
        profile_id: str | None = None,
    ) -> LLMProvider:
        llm_cfg = settings.get("llm", {})
        profiles = llm_cfg.get("profiles", [])
        target_id = profile_id or llm_cfg.get("primary_profile_id")
        matched = next(
            (p for p in profiles if isinstance(p, dict) and p.get("id") == target_id),
            None,
        )
        if matched is None:
            raise AppError(
                code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                status_code=400,
                message=f"LLM profile {target_id!r} is not configured",
            )
        provider_name = str(matched.get("provider", "mock")).strip().lower()
        model_name = str(matched.get("model", "")).strip()
        if provider_name == "mock":
            return MockLLMProvider(model=model_name or "mock-gpt")
        api_key = secrets.get_llm_key(str(matched["id"]))
        return OpenAICompatLLMProvider(
            provider=provider_name,
            base_url=str(matched.get("base_url", "")),
            model=model_name,
            api_key=api_key,
            transport=self._http_transport,
        )

    def resolve_embedding(
        self,
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
    ) -> EmbeddingProvider:
        embed_cfg = settings.get("embedding", {})
        provider_name = str(embed_cfg.get("provider", "mock")).strip().lower()
        model_name = str(embed_cfg.get("model", "")).strip()
        if provider_name == "mock":
            return MockEmbeddingProvider(model=model_name or "mock-embed")
        return OpenAICompatEmbeddingProvider(
            provider=provider_name,
            base_url=str(embed_cfg.get("base_url", "")),
            model=model_name,
            api_key=secrets.get_embedding_key(),
            transport=self._http_transport,
        )
