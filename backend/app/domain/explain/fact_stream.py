"""Packet-independent, bounded framing for protected text (CCR-026 T3)."""

from __future__ import annotations

import re
from collections.abc import Iterator


FACT_LIMIT = 1200
_END = frozenset("。！？!?；;\n")
_REF = re.compile(r"\[#[0-9]+\]")
_LEAD_IN = ("参见", "详见", "来源", "依据", "参考", "出自", "见上", "见")
_LABELS = re.compile(r"^(?:(?:" + "|".join(_LEAD_IN) + r")[:：]?)+$")
# A line wrap inside an attribution is not a new statement.
_BREAK = re.compile(r"[。！？!?；;][。！？!?；;\s]*")
_DISCUSSION = re.compile(r"(?:先|再|我们|请|现在|今天|接下来)*(?:梳理|讨论|确认|核对|同步)(?:一下)?(?:待办|问题|进度|议题|方案)?[。！？!?；;]+")


def _could_be_attribution(text: str) -> bool:
    """A bare number or '详见：[#2]' may arrive one character at a time."""
    rest = re.sub(r"\s+", "", text)
    while rest:
        if rest.startswith("["):
            return bool(re.fullmatch(r"(?:\[#[0-9]+\])*(?:\[(?:#[0-9]*)?)?", rest))
        word = next((key for key in _LEAD_IN if rest.startswith(key)), None)
        if not word:
            return any(key.startswith(rest) for key in _LEAD_IN)
        rest = rest[len(word):].lstrip(":：")
    return True


def pending_clause_start(text: str) -> int:
    """Keep the last completed claim until its successor is itself complete.

    A citation can follow arbitrary prose, including newlines and labels that
    have never been seen before. A partial successor proves nothing. Only a
    standalone discussion cue has no predicate that could be misattributed.
    """
    start = previous = 0
    for boundary in _BREAK.finditer(text):
        previous, start = start, boundary.end()
    if start and _DISCUSSION.fullmatch(text[previous:start].strip()):
        return start
    return previous


def strip_attribution(text: str) -> str:
    """Discard only a complete, citation-only suffix after a sentence terminator."""
    parts = re.split(r"[。！？!?；;\n]", text)
    if len(parts) > 1 and _LABELS.fullmatch(re.sub(r"\s+", "", parts[-1])):
        return text[: -len(parts[-1])]
    return text


class FactUnits:
    """Emit complete units, or None once for a discarded oversized unit.

    A sentence ending without a marker may have an independent attribution immediately
    following. Hold that sentence until either the attribution or the next fact arrives.
    Packet boundaries themselves are never permission to expose text.
    """

    def __init__(self) -> None:
        self._pending = ""
        self._end = 0
        self._discard = False

    def feed(self, text: str) -> Iterator[str | None]:
        for char in text:
            if self._discard:
                if char in _END:
                    self._discard = False
                continue

            if self._end:
                tail = self._pending[self._end:] + char
                if char not in _END and not _could_be_attribution(tail):
                    stop = len(self._pending) if _REF.search(tail[:-1]) else self._end
                    yield self._pending[:stop]
                    self._pending = self._pending[stop:]
                    self._end = 0

            if len(self._pending) >= FACT_LIMIT:
                if self._pending.strip():
                    yield None
                    self._discard = char not in _END
                self._pending = ""
                self._end = 0
                if self._discard or char in _END:
                    continue

            self._pending += char
            if char in _END and self._pending.strip():
                if _REF.search(self._pending):
                    yield self._pending
                    self._pending = ""
                    self._end = 0
                elif not self._end:
                    self._end = len(self._pending)

    def finish(self) -> Iterator[str]:
        if self._pending.strip():
            yield self._pending
        self._pending = ""
        self._end = 0
