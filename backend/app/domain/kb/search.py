"""Hybrid retrieval engine: LanceDB Vector + BM25 (jieba) with RRF fusion (Contract 02 Section 2.4)."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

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


def bm25_rank(
    effective_query: str,
    candidates: Sequence[SearchCandidateChunk],
    *,
    top_n: int,
) -> list[tuple[str, float]]:
    """Rank candidate chunks with BM25Okapi over jieba-tokenized text."""
    if not candidates or top_n <= 0:
        return []

    query_tokens = tokenize_text(effective_query)
    if not query_tokens:
        return []

    corpus_tokens: list[list[str]] = []
    for cand in candidates:
        combined = f"{cand.heading_path} {cand.content}" if cand.heading_path else cand.content
        toks = tokenize_text(combined)
        corpus_tokens.append(toks if toks else ["__empty__"])

    bm25 = BM25Okapi(corpus_tokens)
    raw_scores = bm25.get_scores(query_tokens)

    query_token_set = set(query_tokens)
    scored: list[tuple[str, float]] = []
    for idx, cand in enumerate(candidates):
        score = float(raw_scores[idx])
        # Handle tiny-corpus BM25Okapi IDF edge case (when N <= 2 and query terms appear in all docs)
        if score <= 0.0 and len(candidates) <= 2:
            overlap = sum(1 for tok in corpus_tokens[idx] if tok in query_token_set)
            if overlap > 0:
                score = overlap / (len(query_tokens) + 1.0)
        if score > 0.0:
            scored.append((cand.chunk_id, score))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:top_n]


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
