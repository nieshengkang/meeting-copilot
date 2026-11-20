"""Feature flags following fail-closed defaults for unverified capabilities."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureFlags:
    """M1 feature flags; future high-risk capabilities remain disabled by default."""

    # M1 enabled capabilities
    health: bool = True
    settings: bool = True
    connectivity_test: bool = True
    ws_gateway: bool = True
    mock_providers: bool = True

    # Fail-closed capabilities reserved for M2~M5
    real_audio_capture: bool = False
    real_asr_streaming: bool = False
    auto_reconnect_upload: bool = False
