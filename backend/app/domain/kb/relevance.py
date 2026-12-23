"""Effective-hit relevance gate for the explain / ask retrieval path (CCR-016, Contract 04 §1.2).

A retrieved chunk counts as an *effective hit* when at least one of the following holds:

1. **Vector**: ``vector_score >= VECTOR_THRESHOLD``;
2. **Lexical**: at least ``min_term_hits(len(terms)) = max(MIN_TERM_HITS, ceil(TERM_HIT_RATIO * len(terms)))`` distinct query *content terms* occur in the chunk
   and ``bm25_score >= BM25_RATIO * max_bm25_score`` (the maximum BM25 score among the
   candidate hits).

Content terms are the query tokens (jieba precise mode, lower-cased) that are at least
``MIN_TERM_LENGTH`` characters long and are not stop words. Thresholds are code constants on
purpose (no settings surface). Only the explain / ask path uses this gate; ``POST
/api/v1/kb/search`` keeps returning every hit with its scores.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jieba

jieba.setLogLevel(logging.WARNING)

VECTOR_THRESHOLD = 0.60  # θ_v（CCR-020：2026-12-23 依 text-embedding-v4 实测分布由 0.28 校准至 0.60）
MIN_TERM_HITS = 2  # N（下限）
TERM_HIT_RATIO = 0.25  # ρ（CCR-017：门槛随查询实词数伸缩）
BM25_RATIO = 0.35  # α
MIN_TERM_LENGTH = 2

_TOKEN_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")
_ALNUM_TERM_RE = re.compile(r"[a-z0-9]+")

# Function words, question words, pronouns, degree / time words and a small set of generic
# verbs and nouns. Domain words (e.g. 积分 / 过期 / 触发 / 兑换) are deliberately absent.
_STOPWORDS = frozenset(
    """
    的 了 是 在 我 有 和 就 不 人 都 一 上 也 很 到 说 要 去 你 会 着 看 好 自己 这 那 个 们
    为 与 及 或 等 被 把 给 让 从 向 对 于 以 之 而 且 但 却 又 还 再 才 只 并 所
    如果 因为 所以 因此 但是 不过 而且 以及 或者 还是 既然 虽然 尽管 即使 只要 只有 除非 否则
    什么 怎么 怎样 如何 为什么 为何 哪些 哪个 哪里 哪儿 何时 多久 多少 几 谁 吗 呢 吧 啊 哦 嗯 呀 嘛 啦
    能否 是否 能不能 可不可以 是不是 有没有 可以 能 多高 几条 几次 几天 几个 多少钱 多少天
    我们 你们 他们 她们 它们 大家 咱们 这个 那个 这些 那些 这里 那里 这么
    时候 之后 之前 以后 以前 现在 目前 已经 曾经 正在 即将
    一下 一些 一样 一般 一直 一定 一共 一起 非常 特别 比较 更加 最好 至少 最多
    进行 实现 使用 通过 根据 按照 关于 对于 需要 应该 必须 可能 能够 支持 规定 要求 提供
    明确 说明 表示 包括 包含 涉及 相关 之类 等等
    出来 起来 下去 上来 过来 过去 知道 觉得 认为 发现 看到 听到 想到
    情况 问题 方式 方法 方面 内容 时间 地方 东西 事情 部分
    """.split()
)


def extract_content_terms(query: str) -> tuple[str, ...]:
    """Distinct content terms of ``query`` (order preserved).

    Segmentation uses jieba's precise mode so that overlapping sub-words are not counted
    several times. Tokens shorter than ``MIN_TERM_LENGTH`` and stop words are dropped.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for token in jieba.lcut((query or "").lower()):
        for match in _TOKEN_RE.findall(token):
            if len(match) < MIN_TERM_LENGTH or match in _STOPWORDS or match in seen:
                continue
            seen.add(match)
            terms.append(match)
    return tuple(terms)


@lru_cache(maxsize=4096)
def _alnum_term_pattern(term: str) -> re.Pattern[str]:
    """Word-boundary pattern for an ASCII alphanumeric term (``v2`` must not match ``v20``)."""
    return re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])")


def count_term_hits(terms: Iterable[str], text: str) -> int:
    """Number of distinct ``terms`` occurring in ``text`` (case-insensitive)."""
    normalized = (text or "").lower()
    if not normalized:
        return 0
    hits = 0
    for term in terms:
        if _ALNUM_TERM_RE.fullmatch(term):
            if _alnum_term_pattern(term).search(normalized):
                hits += 1
        elif term in normalized:
            hits += 1
    return hits


@dataclass(frozen=True)
class HitRelevance:
    """Gate decision for one hit (diagnostics for tests and the retrieval eval)."""

    effective: bool
    vector_pass: bool
    lexical_pass: bool
    term_hits: int


def min_term_hits(term_count: int) -> int:
    """Lexical hit threshold for a query with ``term_count`` content terms (CCR-017).

    ``max(N, ceil(rho * term_count))``: short questions keep the fixed floor ``N = 2``;
    transcript-style long queries must match a proportional share of their content terms.
    """
    if term_count <= 0:
        return MIN_TERM_HITS
    return max(MIN_TERM_HITS, math.ceil(TERM_HIT_RATIO * term_count))


def evaluate_hit(
    *,
    terms: Sequence[str],
    text: str,
    bm25_score: float,
    vector_score: float,
    max_bm25_score: float,
) -> HitRelevance:
    """Apply the CCR-016 effective-hit definition to one candidate."""
    term_hits = count_term_hits(terms, text)
    vector_pass = float(vector_score) >= VECTOR_THRESHOLD
    lexical_pass = (
        float(max_bm25_score) > 0.0
        and float(bm25_score) >= BM25_RATIO * float(max_bm25_score)
        and term_hits >= min_term_hits(len(set(terms)))
    )
    return HitRelevance(
        effective=vector_pass or lexical_pass,
        vector_pass=vector_pass,
        lexical_pass=lexical_pass,
        term_hits=term_hits,
    )


def is_effective_hit(**kwargs: Any) -> bool:
    """Boolean convenience wrapper around :func:`evaluate_hit`."""
    return evaluate_hit(**kwargs).effective


def max_bm25_score(hits: Iterable[Any]) -> float:
    """Maximum ``bm25_score`` among ``hits`` (0.0 when empty)."""
    return max((float(getattr(hit, "bm25_score", 0.0)) for hit in hits), default=0.0)


def select_effective_hits(query: str, hits: Sequence[Any]) -> list[Any]:
    """Keep only effective hits, preserving the fused order.

    ``hits`` are ``HybridSearchHit``-like objects (attributes: ``bm25_score``,
    ``vector_score``, ``heading_path``, ``content``).
    """
    terms = extract_content_terms(query)
    best_bm25 = max_bm25_score(hits)
    selected: list[Any] = []
    for hit in hits:
        text = f"{getattr(hit, 'heading_path', '') or ''} {getattr(hit, 'content', '') or ''}"
        if is_effective_hit(
            terms=terms,
            text=text,
            bm25_score=float(getattr(hit, "bm25_score", 0.0)),
            vector_score=float(getattr(hit, "vector_score", 0.0)),
            max_bm25_score=best_bm25,
        ):
            selected.append(hit)
    return selected
