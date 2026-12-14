"""Lightweight in-memory counter of outgoing WebSocket events (CCR-014).

Only event names are counted. Payloads (transcript text, explanations, etc.) are never
inspected or stored, so the counter cannot leak meeting content into diagnostics.
"""

from __future__ import annotations

from threading import Lock


class WSEventCounter:
    """Thread-safe counter of WebSocket events grouped by event name."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counts: dict[str, int] = {}

    def increment(self, event_type: object) -> None:
        """Count one event; accepts `WSEventType`, plain strings, or any object."""
        name = getattr(event_type, "value", event_type)
        key = str(name).strip() or "unknown"
        with self._lock:
            self._counts[key] = self._counts.get(key, 0) + 1

    def snapshot(self) -> dict[str, int]:
        """Return a copy of the counts sorted by event name."""
        with self._lock:
            return dict(sorted(self._counts.items()))

    def total(self) -> int:
        with self._lock:
            return sum(self._counts.values())

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()
