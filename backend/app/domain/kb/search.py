"""Hybrid retrieval engine: LanceDB Vector + BM25 (jieba) with RRF fusion (Contract 02 Section 2.4)."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import logging
import re
import threading

import jieba
from rank_bm25 import BM25Okapi

from app.storage.kb_repo import SearchCandidateChunk
from app.storage.vector_store import VectorHit

jieba.setLogLevel(logging.WARNING)

RRF_K = 60
_VALID_TOKEN_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")


@dataclass(frozen=True)
class HybridSearchHit:
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    content: str
    score: float
    vector_score: float
    bm25_score: float


def build_effective_query(
    query: str,
    *,
    meeting_topic: str | None = None,
    terms: Sequence[str] | None = None,
) -> str:
    """Expand query with optional meeting_topic and domain terms."""
    parts: list[str] = [query.strip()]
    if meeting_topic and meeting_topic.strip():
        parts.append(meeting_topic.strip())
    if terms:
        for term in terms:
            cleaned = term.strip()
            if cleaned:
                parts.append(cleaned)
    return " ".join(p for p in parts if p)


def tokenize_text(text: str) -> list[str]:
    """Tokenize mixed Chinese/English text using jieba search mode + lowercase ASCII terms."""
    if not text or not text.strip():
        return []
    tokens: list[str] = []
    for raw in jieba.cut_for_search(text.lower()):
        cleaned = raw.strip()
        if not cleaned:
            continue
        for match in _VALID_TOKEN_RE.findall(cleaned):
            if match:
                tokens.append(match)
    return tokens


@dataclass(frozen=True)
class BM25CacheEntry:
    """Immutable generation-keyed BM25 index + chunk lookup snapshot (M21-BE-008)."""

    chunk_ids: tuple[str, ...]
    corpus_tokens: tuple[tuple[str, ...], ...]
    bm25: BM25Okapi
    candidates_by_id: dict[str, SearchCandidateChunk]
    allowed_docs_by_kb: dict[str, set[str]]
    estimated_bytes: int


def build_bm25_entry(candidates: Sequence[SearchCandidateChunk]) -> BM25CacheEntry:
    """Tokenize candidate chunks and construct an immutable BM25Okapi snapshot."""
    chunk_ids: list[str] = []
    corpus_tokens_list: list[list[str]] = []
    corpus_tokens_frozen: list[tuple[str, ...]] = []
    candidates_by_id: dict[str, SearchCandidateChunk] = {}
    allowed_docs_by_kb: dict[str, set[str]] = {}
    estimated_bytes = 0

    for cand in candidates:
        chunk_ids.append(cand.chunk_id)
        candidates_by_id[cand.chunk_id] = cand
        allowed_docs_by_kb.setdefault(cand.kb_id, set()).add(cand.doc_id)
        combined = f"{cand.heading_path} {cand.content}" if cand.heading_path else cand.content
        toks = tokenize_text(combined)
        safe_toks = toks if toks else ["__empty__"]
        corpus_tokens_list.append(safe_toks)
        corpus_tokens_frozen.append(tuple(safe_toks))
        estimated_bytes += len(combined) * 2 + sum(len(t) + 16 for t in safe_toks) + 128

    bm25 = BM25Okapi(corpus_tokens_list)
    return BM25CacheEntry(
        chunk_ids=tuple(chunk_ids),
        corpus_tokens=tuple(corpus_tokens_frozen),
        bm25=bm25,
        candidates_by_id=candidates_by_id,
        allowed_docs_by_kb=allowed_docs_by_kb,
        estimated_bytes=estimated_bytes,
    )


def score_bm25_entry(
    effective_query: str,
    entry: BM25CacheEntry,
    *,
    top_n: int,
) -> list[tuple[str, float]]:
    """Score ``effective_query`` against a pre-tokenized :class:`BM25CacheEntry`."""
    if not entry.chunk_ids or top_n <= 0:
        return []
    query_tokens = tokenize_text(effective_query)
    if not query_tokens:
        return []

    raw_scores = entry.bm25.get_scores(query_tokens)
    query_token_set = set(query_tokens)
    total = len(entry.chunk_ids)
    scored: list[tuple[str, float]] = []
    for idx, chunk_id in enumerate(entry.chunk_ids):
        score = float(raw_scores[idx])
        # Handle tiny-corpus BM25Okapi IDF edge case (when N <= 2 and query terms appear in all docs)
        if score <= 0.0 and total <= 2:
            overlap = sum(1 for tok in entry.corpus_tokens[idx] if tok in query_token_set)
            if overlap > 0:
                score = overlap / (len(query_tokens) + 1.0)
        if score > 0.0:
            scored.append((chunk_id, score))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_n]


class BoundedBM25Cache:
    """Thread-safe LRU cache with cold-build coalescing per generation key (M21-BE-008)."""

    def __init__(
        self,
        *,
        max_entries: int = 8,
        max_bytes: int = 64 * 1024 * 1024,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(1, int(max_bytes))
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[tuple[str, ...], str], BM25CacheEntry] = OrderedDict()
        self._total_bytes = 0
        self._inflight: dict[tuple[tuple[str, ...], str], threading.Event] = {}
        self._invalidation_epoch = 0
        self.hits = 0
        self.misses = 0
        self.builds = 0
        self.evictions = 0

    def get_or_build(
        self,
        key: tuple[tuple[str, ...], str],
        builder: Callable[[], BM25CacheEntry],
    ) -> BM25CacheEntry:
        start_epoch = 0
        while True:
            wait_event: threading.Event | None = None
            is_builder = False
            with self._lock:
                existing = self._entries.get(key)
                if existing is not None:
                    self._entries.move_to_end(key)
                    self.hits += 1
                    return existing
                inflight = self._inflight.get(key)
                if inflight is not None:
                    wait_event = inflight
                else:
                    self.misses += 1
                    start_epoch = self._invalidation_epoch
                    self._inflight[key] = threading.Event()
                    is_builder = True
            if wait_event is not None:
                wait_event.wait()
                continue
            if is_builder:
                break

        try:
            entry = builder()
            with self._lock:
                self.builds += 1
                # Guard against concurrent invalidate() while builder() was running: never write
                # a potentially stale snapshot back into the cache.
                if self._invalidation_epoch == start_epoch:
                    old = self._entries.pop(key, None)
                    if old is not None:
                        self._total_bytes = max(0, self._total_bytes - old.estimated_bytes)
                    self._entries[key] = entry
                    self._entries.move_to_end(key)
                    self._total_bytes += entry.estimated_bytes
                    # Keep at least 1 entry if a single corpus exceeds max_bytes to avoid thrashing
                    while (
                        len(self._entries) > self._max_entries
                        or (self._total_bytes > self._max_bytes and len(self._entries) > 1)
                    ):
                        _, evicted = self._entries.popitem(last=False)
                        self._total_bytes = max(0, self._total_bytes - evicted.estimated_bytes)
                        self.evictions += 1
            return entry
        finally:
            with self._lock:
                ev = self._inflight.pop(key, None)
                if ev is not None:
                    ev.set()

    def invalidate(self) -> None:
        with self._lock:
            self._invalidation_epoch += 1
            self._entries.clear()
            self._total_bytes = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self.hits,
                "misses": self.misses,
                "builds": self.builds,
                "evictions": self.evictions,
                "entries": len(self._entries),
                "bytes": self._total_bytes,
            }


def bm25_rank(
    effective_query: str,
    candidates: Sequence[SearchCandidateChunk],
    *,
    top_n: int,
) -> list[tuple[str, float]]:
    """Rank candidate chunks with BM25Okapi over jieba-tokenized text."""
    if not candidates or top_n <= 0:
        return []
    return score_bm25_entry(effective_query, build_bm25_entry(candidates), top_n=top_n)


def rrf_fuse(
    *,
    vector_hits: Sequence[VectorHit],
    bm25_hits: Sequence[tuple[str, float]],
    candidates_by_id: dict[str, SearchCandidateChunk],
    top_k: int,
    rrf_k: int = RRF_K,
) -> list[HybridSearchHit]:
    """Combine Vector Top-(K*3) and BM25 Top-(K*3) using Reciprocal Rank Fusion (k=60)."""
    vector_rank: dict[str, int] = {}
    vector_score_map: dict[str, float] = {}
    for rank, hit in enumerate(vector_hits, start=1):
        if hit.chunk_id in candidates_by_id and hit.chunk_id not in vector_rank:
            vector_rank[hit.chunk_id] = rank
            vector_score_map[hit.chunk_id] = float(hit.vector_score)

    bm25_rank_map: dict[str, int] = {}
    bm25_score_map: dict[str, float] = {}
    for rank, (chunk_id, score) in enumerate(bm25_hits, start=1):
        if chunk_id in candidates_by_id and chunk_id not in bm25_rank_map:
            bm25_rank_map[chunk_id] = rank
            bm25_score_map[chunk_id] = float(score)

    all_ids = set(vector_rank.keys()) | set(bm25_rank_map.keys())
    fused: list[HybridSearchHit] = []

    for chunk_id in all_ids:
        cand = candidates_by_id[chunk_id]
        rrf_score = 0.0
        if chunk_id in vector_rank:
            rrf_score += 1.0 / (rrf_k + vector_rank[chunk_id])
        if chunk_id in bm25_rank_map:
            rrf_score += 1.0 / (rrf_k + bm25_rank_map[chunk_id])

        fused.append(
            HybridSearchHit(
                chunk_id=cand.chunk_id,
                doc_id=cand.doc_id,
                kb_id=cand.kb_id,
                doc_name=cand.doc_name,
                version=cand.version,
                heading_path=cand.heading_path,
                content=cand.content,
                score=round(rrf_score, 6),
                vector_score=round(vector_score_map.get(chunk_id, 0.0), 6),
                bm25_score=round(bm25_score_map.get(chunk_id, 0.0), 6),
            )
        )

    fused.sort(
        key=lambda h: (h.score, h.vector_score, h.bm25_score),
        reverse=True,
    )
    return fused[:top_k]
