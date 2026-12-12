"""Version-aware ranking helpers (OD-038, Contract 02 §2.4).

Applied *after* RRF fusion: hits that belong to the same document family (filename stem without
its version suffix) but carry different versions are re-weighted so that

* versions explicitly mentioned in the query win, otherwise the highest version of the family
  wins (boosted);
* the other versions of that family are demoted but never dropped.

Families with a single version among the hits are left untouched. A document whose version cannot be
parsed is treated as the lowest version: it is left untouched when no parsable version of the same
family is among the hits, and demoted like any other non-preferred version otherwise. The weighted
score replaces ``score`` so the exposed ranking score matches the final order; no field is added or
removed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import PurePosixPath

from .search import HybridSearchHit

PREFERRED_VERSION_BOOST = 1.005
SUPERSEDED_VERSION_FACTOR = 0.995
# When the query names a version explicitly the preference is a clear user signal, so it is
# weighted strongly; without an explicit version the weights only break near-ties (≤ 1 % RRF
# gap) in favour of the highest version of a family, leaving content relevance in charge
# across sections and families (OD-038; magnitudes tuned on the retrieval eval).
EXPLICIT_VERSION_BOOST = 1.15
EXPLICIT_SUPERSEDED_FACTOR = 0.85

_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)$")
# A trailing version is either ``<separator>[v]N[.N...]`` or ``vN[.N...]`` glued to the stem.
# Plain digit suffixes glued to a code (``error_E035``) are intentionally not treated as versions.
_VERSION_SUFFIX_RE = re.compile(r"(?:[-_ .]+[vV]?\d+(?:\.\d+)*|[vV]\d+(?:\.\d+)*)$")
_QUERY_VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[vV](\d+(?:\.\d+)*)(?![A-Za-z0-9])(?!\.\d)")


def parse_version_key(version: str) -> tuple[int, ...] | None:
    """``"V2.3"`` → ``(2, 3)``; ``None`` when the version cannot be parsed (treated as lowest)."""
    match = _VERSION_RE.match((version or "").strip())
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def canonical_version_key(key: tuple[int, ...] | None) -> tuple[int, ...] | None:
    """Comparison key: trailing zeros are dropped so ``V2.0`` and ``V2`` are the same version."""
    if key is None:
        return None
    parts = list(key)
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def normalize_doc_family(doc_name: str) -> str:
    """Filename stem without extension and trailing version suffix, lower-cased."""
    name = (doc_name or "").replace("\\", "/").strip()
    stem = PurePosixPath(name).stem
    for _ in range(3):
        stripped = _VERSION_SUFFIX_RE.sub("", stem)
        if stripped == stem or not stripped.strip():
            break
        stem = stripped
    return stem.strip().lower()


def extract_query_versions(query: str) -> frozenset[tuple[int, ...]]:
    """Version keys explicitly mentioned in ``query`` (``V2``, ``v2.0``, ``V3.0.1``)."""
    keys: set[tuple[int, ...]] = set()
    for match in _QUERY_VERSION_RE.finditer(query or ""):
        keys.add(tuple(int(part) for part in match.group(1).split(".")))
    return frozenset(keys)


def apply_version_weights(hits: Sequence[HybridSearchHit], query: str) -> list[HybridSearchHit]:
    """Re-rank RRF-fused ``hits`` with OD-038 version weights (order otherwise preserved)."""
    if len(hits) < 2:
        return list(hits)

    mentioned = {canonical_version_key(key) for key in extract_query_versions(query)}
    keys: list[tuple[int, ...] | None] = []
    by_family: dict[tuple[str, str], list[int]] = {}
    for idx, hit in enumerate(hits):
        key = canonical_version_key(parse_version_key(hit.version))
        keys.append(key)
        by_family.setdefault((hit.kb_id, normalize_doc_family(hit.doc_name)), []).append(idx)

    weights = [1.0] * len(hits)
    for indexes in by_family.values():
        present = {keys[idx] for idx in indexes}
        if len(present) < 2:
            # Single version (or only unparsable ones) among the hits: nothing to prefer.
            continue
        explicit = {key for key in present if key is not None and key in mentioned}
        if explicit:
            preferred = explicit
            boost, demote = EXPLICIT_VERSION_BOOST, EXPLICIT_SUPERSEDED_FACTOR
        else:
            parsable = {key for key in present if key is not None}
            if not parsable:
                continue
            preferred = {max(parsable)}
            boost, demote = PREFERRED_VERSION_BOOST, SUPERSEDED_VERSION_FACTOR
        for idx in indexes:
            weights[idx] = boost if keys[idx] in preferred else demote

    if all(weight == 1.0 for weight in weights):
        return list(hits)

    weighted = [
        replace(hit, score=round(hit.score * weight, 6))
        for hit, weight in zip(hits, weights, strict=True)
    ]
    weighted.sort(key=lambda h: (h.score, h.vector_score, h.bm25_score), reverse=True)
    return weighted
