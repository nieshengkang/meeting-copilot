"""Mock providers for CI and offline/no-key development (Anti-Fake compliant)."""

from __future__ import annotations

import hashlib
import math
import re
import time

from app.providers.base import (
    ASRProvider,
    AudioCaptureProvider,
    ConnectivityResult,
    EmbeddingBatchResult,
    EmbeddingProvider,
    LLMProvider,
)

MOCK_EMBEDDING_DIM = 64
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _extract_ngram_features(text: str) -> list[tuple[str, float]]:
    """Extract deterministic Chinese/English n-gram features for Mock Embedding."""
    normalized = text.strip().lower()
    if not normalized:
        return [("__empty__", 1.0)]

    features: list[tuple[str, float]] = []

    # English / alphanumeric word tokens and character 3-grams
    for word in _ASCII_TOKEN_RE.findall(normalized):
        features.append((f"w:{word}", 1.5))
        if len(word) >= 3:
            for idx in range(len(word) - 2):
                features.append((f"c3:{word[idx : idx + 3]}", 0.5))

    # CJK character unigrams and bigrams
    for run in _CJK_RUN_RE.findall(normalized):
        for ch in run:
            features.append((f"zh1:{ch}", 1.0))
        for idx in range(len(run) - 1):
            features.append((f"zh2:{run[idx : idx + 2]}", 1.8))

    if not features:
        features.append((f"raw:{normalized}", 1.0))

    return features


def _deterministic_mock_vector(text: str, dim: int = MOCK_EMBEDDING_DIM) -> list[float]:
    """Hash-project text features into a deterministic L2-normalized vector."""
    vec = [0.0] * dim
    for feat, weight in _extract_ngram_features(text):
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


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

    def __init__(self, *, model: str = "mock-embed") -> None:
        self._model = model.strip() or "mock-embed"

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return True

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

    async def embed_texts(
        self,
        texts: list[str],
        *,
        timeout_ms: int = 30000,
    ) -> EmbeddingBatchResult:
        vectors = [_deterministic_mock_vector(text, MOCK_EMBEDDING_DIM) for text in texts]
        return EmbeddingBatchResult(
            vectors=vectors,
            dim=MOCK_EMBEDDING_DIM,
            provider=self.provider_name,
            model=self._model,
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
