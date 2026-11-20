"""Abstract provider interfaces for Audio, ASR, LLM, and Embedding."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

ConnectivityTarget = Literal["asr", "llm", "embedding"]


@dataclass(frozen=True)
class ConnectivityResult:
    """Result returned by provider connectivity checks (Contract 01 Section 3.5)."""

    target: ConnectivityTarget
    provider: str
    ok: bool
    latency_ms: int
    message: str
    is_mock: bool


class ConnectivityTestable(ABC):
    """Common interface for providers supporting M1 connectivity tests."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier of the configured provider (e.g., 'mock', 'openai', 'tencent')."""

    @abstractmethod
    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        """Execute a lightweight connectivity probe."""


class ASRProvider(ConnectivityTestable, ABC):
    """Speech-to-text provider abstraction (real streaming implemented in M3)."""


class LLMProvider(ConnectivityTestable, ABC):
    """Large language model provider abstraction (real streaming implemented in M4)."""


class EmbeddingProvider(ConnectivityTestable, ABC):
    """Text embedding provider abstraction (real indexing implemented in M2)."""


class AudioCaptureProvider(ABC):
    """Dual-channel audio capture abstraction (real WASAPI loopback implemented in M3)."""

    @property
    @abstractmethod
    def is_mock(self) -> bool:
        """Whether this capture provider is simulated."""

    @abstractmethod
    def list_devices(self) -> list[dict[str, str]]:
        """List available output/input device descriptors."""
