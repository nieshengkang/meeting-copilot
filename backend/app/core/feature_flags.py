"""Feature flags derived explicitly from RuntimeConfig (CCR-002)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.core.config import RuntimeConfig


@dataclass(frozen=True)
class FeatureFlags:
    """Explicit runtime feature flags without overlapping unused switches."""

    health: bool = True
    settings: bool = True
    connectivity_test: bool = True
    ws_gateway: bool = True
    mock_providers: bool = True
    real_audio_capture: bool = False

    @classmethod
    def from_runtime_config(cls, config: RuntimeConfig) -> FeatureFlags:
        is_prod = config.runtime_profile == "production"
        default_real_capture = True if is_prod else False
        resolved_real_capture = (
            default_real_capture
            if config.real_audio_capture_override is None
            else config.real_audio_capture_override
        )
        return cls(
            mock_providers=not is_prod,
            real_audio_capture=resolved_real_capture,
        )
