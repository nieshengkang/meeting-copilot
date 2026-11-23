"""Continuous silence monitor for the `loopback` channel (Contract 03 Section 2.3)."""

from __future__ import annotations


class SilenceMonitor:
    """Detects continuous silence on `loopback` while listening (default: 60s < 0.005 RMS)."""

    def __init__(
        self,
        *,
        rms_threshold: float = 0.005,
        silence_duration_ms: int = 60_000,
    ) -> None:
        self._rms_threshold = float(rms_threshold)
        self._silence_duration_ms = max(40, int(silence_duration_ms))
        self._accumulated_silent_ms = 0
        self._warning = False

    @property
    def warning(self) -> bool:
        return self._warning

    @property
    def accumulated_silent_ms(self) -> int:
        return self._accumulated_silent_ms

    def reset(self) -> None:
        self._accumulated_silent_ms = 0
        self._warning = False

    def observe(
        self,
        rms: float,
        *,
        frame_duration_ms: int = 40,
        is_listening: bool = True,
    ) -> bool:
        """Observe one loopback RMS sample; returns current `silence_warning` flag."""
        if not is_listening:
            return self._warning

        if rms < self._rms_threshold:
            self._accumulated_silent_ms += max(1, int(frame_duration_ms))
            if self._accumulated_silent_ms >= self._silence_duration_ms:
                self._warning = True
        else:
            self._accumulated_silent_ms = 0
            self._warning = False
        return self._warning
