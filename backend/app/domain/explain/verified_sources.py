"""Bounded, process-local attestations for Wave 23 summary source reuse.

Never reconstruct a historical prompt by re-ranking surviving candidates.
Only a successfully checked answer and its *original* ordered inputs qualify.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from hashlib import sha256

from app.storage.explain_repo import CitationRecord, MeetingQARecord, SegmentRecord

from .explainer import ExplainKBHit


SourceRow = SegmentRecord | MeetingQARecord
CurrentSources = Callable[[SourceRow, Sequence[CitationRecord]], list[str]]


def _digest(text: str) -> bytes:
    return sha256(text.encode("utf-8")).digest()


def _identity(row: SourceRow) -> tuple[str, str, str]:
    if isinstance(row, SegmentRecord):
        return row.meeting_id, "explain", row.segment_id
    return row.meeting_id, "ask", row.ask_id


def _fingerprint(row: SourceRow) -> bytes:
    if isinstance(row, SegmentRecord):
        exp = row.explanation
        return _digest(repr((row.raw_text, exp.relation_md if exp else "", row.utterance_ids)))
    return _digest(repr((row.segment_id, row.selected_text, row.question, row.answer_md)))


@dataclass(frozen=True)
class _Proof:
    answer: bytes
    candidates: bytes
    contents: tuple[bytes, ...]
    referenced: frozenset[int]


class VerifiedSources:
    def __init__(self, read_current: CurrentSources | None, capacity: int = 2048) -> None:
        self._read_current = read_current
        self._limit = capacity
        self._entries: OrderedDict[tuple[str, str, str], _Proof] = OrderedDict()

    def remember(
        self, row: SourceRow, hits: Sequence[ExplainKBHit], indices: Sequence[int]
    ) -> None:
        key = _identity(row)
        self._entries.pop(key, None)
        if not indices or self._read_current is None:
            return
        citations = self._citations(row)
        if not citations or len(citations) != len(hits):
            return
        for i, (cite, hit) in enumerate(zip(citations, hits), 1):
            if cite.citation_index != i or cite.chunk_id != hit.chunk_id:
                return
        if any(type(i) is not int or i < 1 or i > len(hits) for i in indices):
            return
        self._entries[key] = _Proof(
            _fingerprint(row), _digest(repr(citations)),
            tuple(_digest(h.content) for h in hits), frozenset(indices),
        )
        while len(self._entries) > self._limit:
            self._entries.popitem(last=False)

    @staticmethod
    def _citations(row: SourceRow) -> list[CitationRecord]:
        if isinstance(row, SegmentRecord):
            return row.explanation.citations if row.explanation else []
        return row.citations

    def resolve(self, row: SourceRow) -> tuple[CitationRecord, ...]:
        proof = self._entries.get(_identity(row))
        if not proof or row.status != "done" or self._read_current is None:
            return ()
        citations = self._citations(row)
        if proof.answer != _fingerprint(row) or proof.candidates != _digest(repr(citations)):
            return ()
        current = self._read_current(row, citations)
        if tuple(_digest(text) for text in current) != proof.contents:
            return ()
        return tuple(c for c in citations if c.citation_index in proof.referenced)

    def forget_meeting(self, meeting_id: str) -> None:
        for key in list(self._entries):
            if key[0] == meeting_id:
                del self._entries[key]

    def clear(self) -> None:
        self._entries.clear()
