"""Provider registry resolving Mock or Real provider instances from settings + memory secrets."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.errors import AppError, ErrorCode
from app.core.network import NetworkPolicy, SharedHttpClientPool, SystemProxyState
from app.core.secrets import InMemorySecretStore
from app.providers.base import ASRProvider, EmbeddingProvider, LLMProvider
from app.providers.dashscope_asr import (
    DEFAULT_MAX_SENTENCE_SILENCE_MS,
    DashScopeASRProvider,
)
from app.providers.mock import MockASRProvider, MockEmbeddingProvider, MockLLMProvider
from app.providers.openai_compat import (
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
)
from app.providers.tencent_asr import TencentASRProvider
from app.providers.volcengine_asr import VolcengineASRProvider


class ProviderRegistry:
    """Factory resolving concrete providers without coupling API routes to provider SDKs."""

    def __init__(
        self,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
        allow_mock: bool = True,
        system_proxy_state: SystemProxyState = "unavailable",
        system_proxy_url: str | None = None,
    ) -> None:
        self._http_transport = http_transport
        self._allow_mock = bool(allow_mock)
        self._system_proxy_state = system_proxy_state
        self._system_proxy_url = system_proxy_url
        self._http_client_pool = SharedHttpClientPool()

    async def aclose(self) -> None:
        """Close pooled HTTP clients owned by the current event loop."""
        await self._http_client_pool.aclose()

    @property
    def allow_mock(self) -> bool:
        return self._allow_mock

    def resolve_mock_asr_for_simulation(self) -> ASRProvider:
        """Return MockASRProvider strictly for explicit dev/CI or .json script replay."""
        return MockASRProvider()

    def build_network_policy(
        self,
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
    ) -> NetworkPolicy:
        return NetworkPolicy.from_settings(
            settings,
            system_proxy_state=self._system_proxy_state,
            system_proxy_url=self._system_proxy_url,
            proxy_password=secrets.get_proxy_password(),
            # Lets the policy redact runtime secret values out of upstream error text before it
            # reaches the API response (CCR-019). Secrets stay in memory only.
            secret_values_provider=secrets.iter_secret_values,
            http_client_pool=self._http_client_pool if self._http_transport is None else None,
        )

    def resolve_asr(
        self,
        settings: dict[str, Any],
        secrets: InMemorySecretStore,
    ) -> ASRProvider:
        asr_cfg = settings.get("asr", {})
        provider_name = str(asr_cfg.get("provider", "mock")).strip().lower()
        if provider_name == "mock":
            if not self._allow_mock:
                raise AppError(
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                    status_code=400,
                    message=(
                        "生产环境已禁用模拟语音识别（Mock ASR），请前往「系统设置 → 模型与服务商」"
                        "配置火山引擎豆包、阿里云百炼或腾讯云真实语音识别及密钥"
                    ),
                    details={"target": "asr", "provider": "mock"},
                )
            return MockASRProvider()
        secret_id, secret_key = secrets.get_asr_credentials()
        audio_cfg = settings.get("audio", {}) if isinstance(settings, dict) else {}
        raw_silence = audio_cfg.get("asr_max_sentence_silence_ms", DEFAULT_MAX_SENTENCE_SILENCE_MS)
        try:
            max_silence_ms = max(250, min(1200, int(raw_silence)))
        except (TypeError, ValueError):
            max_silence_ms = DEFAULT_MAX_SENTENCE_SILENCE_MS

        network_policy = self.build_network_policy(settings, secrets)
        if provider_name in {"volcengine", "doubao", "bytedance"}:
            return VolcengineASRProvider(
                provider="volcengine",
                app_id=str(asr_cfg.get("app_id", "")).strip(),
                secret_id=secret_id,
                access_key=secret_key,
                engine=str(asr_cfg.get("engine", "seedasr_twopass")).strip(),
                hotwords_enabled=bool(asr_cfg.get("hotwords_enabled", False)),
                network_policy=network_policy,
                max_sentence_silence_ms=max_silence_ms,
            )
        if provider_name in {"dashscope", "aliyun", "alibaba"}:
            return DashScopeASRProvider(
                provider=provider_name,
                model=str(asr_cfg.get("engine", "paraformer-realtime-v2")).strip(),
                hotwords_enabled=bool(asr_cfg.get("hotwords_enabled", False)),
                api_key=secret_key,
                network_policy=network_policy,
                max_sentence_silence_ms=max_silence_ms,
                http_transport=self._http_transport,
            )
        return TencentASRProvider(
            provider=provider_name,
            app_id=str(asr_cfg.get("app_id", "")).strip(),
            engine=str(asr_cfg.get("engine", "16k_zh")).strip() or "16k_zh",
            hotwords_enabled=bool(asr_cfg.get("hotwords_enabled", False)),
            secret_id=secret_id,
            secret_key=secret_key,
            transport=self._http_transport,
            network_policy=network_policy,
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
            if not self._allow_mock:
                raise AppError(
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                    status_code=400,
                    message=(
                        "生产环境已禁用模拟大模型（mock-gpt），请前往「系统设置 → 模型与服务商」"
                        "配置真实大模型服务（如通义千问 / DeepSeek / Ollama）"
                    ),
                    details={"target": "llm", "profile_id": str(matched.get("id", ""))},
                )
            return MockLLMProvider(model=model_name or "mock-gpt")
        api_key = secrets.get_llm_key(str(matched["id"]))
        return OpenAICompatLLMProvider(
            provider=provider_name,
            base_url=str(matched.get("base_url", "")),
            model=model_name,
            api_key=api_key,
            network_policy=self.build_network_policy(settings, secrets),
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
            if not self._allow_mock:
                raise AppError(
                    code=ErrorCode.PROVIDER_NOT_CONFIGURED,
                    status_code=400,
                    message=(
                        "生产环境已禁用模拟向量模型（mock-embed），请前往「系统设置 → 模型与服务商」"
                        "配置真实向量模型服务（如 text-embedding-v4 / Ollama）"
                    ),
                    details={"target": "embedding", "provider": "mock"},
                )
            return MockEmbeddingProvider(model=model_name or "mock-embed")
        return OpenAICompatEmbeddingProvider(
            provider=provider_name,
            base_url=str(embed_cfg.get("base_url", "")),
            model=model_name,
            api_key=secrets.get_embedding_key(),
            network_policy=self.build_network_policy(settings, secrets),
            transport=self._http_transport,
        )
