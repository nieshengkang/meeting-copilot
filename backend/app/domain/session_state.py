"""M1 meeting session state machine (idle | listening | paused)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from threading import RLock


class SessionState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    PAUSED = "paused"


class ControlAction(str, Enum):
    START = "start"
    PAUSE = "pause"
    STOP = "stop"
    EXPLAIN_NOW = "explain_now"


class InvalidStateTransitionError(ValueError):
    """Raised when a control command is invalid for the current session state."""


@dataclass(frozen=True)
class SessionSnapshot:
    """Immutable view of the session state for status events."""

    state: SessionState
    meeting_title: str | None
    loopback_level: float = 0.0
    mic_level: float = 0.0
    error: str | None = None


class SessionStateMachine:
    """Thread-safe M1 session state machine (no real audio capture in M1)."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._state: SessionState = SessionState.IDLE
        self._meeting_title: str | None = None
        self._error: str | None = None

    def snapshot(self) -> SessionSnapshot:
        with self._lock:
            return SessionSnapshot(
                state=self._state,
                meeting_title=self._meeting_title,
                loopback_level=0.0,
                mic_level=0.0,
                error=self._error,
            )

    def apply_control(
        self,
        action: ControlAction,
        meeting_title: str | None = None,
    ) -> SessionSnapshot:
        with self._lock:
            if action == ControlAction.START:
                self._state = SessionState.LISTENING
                if meeting_title is not None:
                    self._meeting_title = meeting_title.strip() or self._meeting_title
                self._error = None
            elif action == ControlAction.PAUSE:
                if self._state == SessionState.IDLE:
                    raise InvalidStateTransitionError("Cannot pause when session is idle")
                self._state = SessionState.PAUSED
                self._error = None
            elif action == ControlAction.STOP:
                self._state = SessionState.IDLE
                self._meeting_title = None
                self._error = None
            elif action == ControlAction.EXPLAIN_NOW:
                if self._state == SessionState.IDLE:
                    raise InvalidStateTransitionError(
                        "Cannot trigger explain_now when session is idle"
                    )
                self._error = None
            else:  # pragma: no cover - guarded by enum
                raise InvalidStateTransitionError(f"Unsupported control action: {action!r}")

            return SessionSnapshot(
                state=self._state,
                meeting_title=self._meeting_title,
                loopback_level=0.0,
                mic_level=0.0,
                error=self._error,
            )
