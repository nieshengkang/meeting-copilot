"""Mock providers for CI and offline/no-key development (Anti-Fake compliant)."""

from __future__ import annotations

import time

from app.providers.base import (
    ASRProvider,
    AudioCaptureProvider,
    ConnectivityResult,
    EmbeddingProvider,
    LLMProvider,
)


class MockASRProvider(ASRProvider):
    """Simulated ASR provider; always reports is_mock=True."""

    @property
    def provider_name(self) -> str:
        return "mock"

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="asr",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock ASR provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )


class MockLLMProvider(LLMProvider):
    """Simulated LLM provider; always reports is_mock=True."""

    @property
    def provider_name(self) -> str:
        return "mock"

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock LLM provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )


class MockEmbeddingProvider(EmbeddingProvider):
    """Simulated Embedding provider; always reports is_mock=True."""

    @property
    def provider_name(self) -> str:
        return "mock"

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="embedding",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock Embedding provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )


class MockAudioCaptureProvider(AudioCaptureProvider):
    """Simulated audio device provider for M1 skeleton."""

    @property
    def is_mock(self) -> bool:
        return True

    def list_devices(self) -> list[dict[str, str]]:
        return [
            {"id": "default", "name": "Mock Loopback Output (Simulated)", "kind": "output"},
            {"id": "default", "name": "Mock Microphone Input (Simulated)", "kind": "input"},
        ]
