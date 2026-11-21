"""Echo text deduplication: prioritize `mic` ("我") over duplicate `loopback` ("他人") finals."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from difflib import SequenceMatcher

# Strip whitespace plus common Chinese and ASCII punctuation marks
_STRIP_RE = re.compile(
    r"[\s\u3000,.;:!?\"'`~@#$%^&*()\-_=+\[\]{}\\|/<>"
    r"，。！？、；：‘’“”（）【】《》〈〉「」『』—…·～]+"
)


def normalize_utterance_text(text: str) -> str:
    """Normalize text by removing whitespace/punctuation and lowercasing."""
    if not text:
        return ""
    return _STRIP_RE.sub("", text).lower()


@dataclass(frozen=True)
class _MicFinalEntry:
    normalized_text: str
    ts_ms: int


class EchoDeduplicator:
    """Drops `loopback` final transcripts that echo a recent `mic` final within `window_ms`."""

    def __init__(
        self,
        *,
        window_ms: int = 3000,
        similarity_threshold: float = 0.80,
        min_containment_len: int = 4,
    ) -> None:
        self._window_ms = max(0, int(window_ms))
        self._similarity_threshold = float(similarity_threshold)
        self._min_containment_len = max(1, int(min_containment_len))
        self._recent_mic: deque[_MicFinalEntry] = deque(maxlen=64)

    def reset(self) -> None:
        self._recent_mic.clear()

    def _prune(self, current_ts_ms: int) -> None:
        while self._recent_mic and (current_ts_ms - self._recent_mic[0].ts_ms) > self._window_ms:
            self._recent_mic.popleft()

    def record_mic_final(self, text: str, ts_ms: int) -> None:
        """Record a finalized `mic` utterance for subsequent loopback echo checks."""
        norm = normalize_utterance_text(text)
        if not norm:
            return
        self._prune(ts_ms)
        self._recent_mic.append(_MicFinalEntry(normalized_text=norm, ts_ms=int(ts_ms)))

    def is_echo_duplicate(self, loopback_text: str, ts_ms: int) -> bool:
        """Return True if `loopback_text` duplicates a `mic` final within `window_ms`."""
        norm_lb = normalize_utterance_text(loopback_text)
        if not norm_lb:
            return False

        self._prune(ts_ms)
        for entry in reversed(self._recent_mic):
            if abs(int(ts_ms) - entry.ts_ms) > self._window_ms:
                continue
            norm_mic = entry.normalized_text
            if norm_lb == norm_mic:
                return True
            shorter_len = min(len(norm_lb), len(norm_mic))
            if shorter_len >= self._min_containment_len and (
                norm_lb in norm_mic or norm_mic in norm_lb
            ):
                return True
            ratio = SequenceMatcher(None, norm_lb, norm_mic).ratio()
            if ratio >= self._similarity_threshold:
                return True
        return False
