"""Global meeting-level re-clustering over persisted per-utterance voiceprints (CCR-018).

Architectural boundary:
- Pure realtime domain module: numpy + stdlib only, no SQLite access, no audio.
- Average-linkage (UPGMA) agglomerative clustering on cosine distance, cut at
  `distance_threshold = 1 - match_threshold`; scipy is intentionally not used.
- Read-only and idempotent: identical input always yields identical suggestions.
- Only 192-d vectors are handled; anything else is skipped, never persisted.

Apply-side speaker removal rule (enforced in `MeetingRepository.apply_speaker_assignments`,
lead ruling 2026-12-14): only never-renamed temporary speakers (default names
``我`` / ``他人`` / ``他人 N``) that lose their last utterance may be removed;
user-renamed speakers, persistent voiceprint speakers, and speakers still
referenced by a segment are always kept, even when they end up empty.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

EMBEDDING_DIM = 192
SNIPPET_MAX_CHARS = 60
NEW_SPEAKER_KEY_RE = re.compile(r"^new_[1-9][0-9]*$")
TIE_EPSILON = 1e-6
# A dense N x N float32 distance matrix (64 MB at the limit) is used up to this
# size; larger meetings fall back to the O(N * dim) vector-sum linkage.
MATRIX_LINKAGE_MAX_N = 4000


def is_new_speaker_key(value: str) -> bool:
    """Return True for provisional `new_<n>` speaker keys produced by suggestions."""
    return bool(NEW_SPEAKER_KEY_RE.match(value))


@dataclass(frozen=True)
class UtteranceVoiceprint:
    """One utterance that owns a persisted voiceprint vector."""

    utterance_id: str
    current_speaker_id: str
    current_speaker_name: str
    text: str
    embedding: np.ndarray


@dataclass(frozen=True)
class SpeakerVoiceprint:
    """One existing speaker centroid candidate (persistent or meeting-scoped)."""

    speaker_id: str
    name: str
    is_persistent: bool
    embedding: np.ndarray


@dataclass(frozen=True)
class ReclusterSuggestion:
    utterance_id: str
    current_speaker_id: str
    current_speaker_name: str
    suggested_speaker_id: str
    suggested_speaker_name: str
    is_new_speaker: bool
    confidence: float
    text_snippet: str


@dataclass(frozen=True)
class ReclusterResult:
    cluster_count: int
    utterance_count: int
    match_threshold: float
    suggestions: list[ReclusterSuggestion]


def _normalize_vector(vector: np.ndarray | None) -> np.ndarray | None:
    if vector is None:
        return None
    arr = np.asarray(vector, dtype=np.float32).reshape(-1)
    if arr.size != EMBEDDING_DIM or not np.all(np.isfinite(arr)):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-8:
        return None
    return (arr / norm).astype(np.float32)


def _snippet(text: str, max_chars: int) -> str:
    cleaned = " ".join(text.split())
    limit = max(1, int(max_chars))
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


class _MatrixLinkage:
    """Lance-Williams average linkage over a dense N x N cosine distance matrix."""

    def __init__(self, vectors: np.ndarray) -> None:
        distances = (1.0 - vectors @ vectors.T).astype(np.float32, copy=False)
        np.fill_diagonal(distances, np.inf)
        self._distances = distances
        self._sizes = np.ones(vectors.shape[0], dtype=np.float64)

    def nearest(self, current: int, active: np.ndarray) -> tuple[int, float]:
        row = self._distances[current]
        index = int(np.argmin(row))
        return index, float(row[index])

    def merge(self, a: int, b: int, active: np.ndarray) -> None:
        distances = self._distances
        size_a, size_b = self._sizes[a], self._sizes[b]
        merged = (size_a * distances[a] + size_b * distances[b]) / (size_a + size_b)
        distances[a] = merged
        distances[:, a] = merged
        distances[a, a] = np.inf
        self._sizes[a] = size_a + size_b
        active[b] = False
        distances[b] = np.inf
        distances[:, b] = np.inf


class _SumsLinkage:
    """Average linkage from cluster vector sums: d(A,B) = 1 - (S_A . S_B) / (|A| |B|)."""

    def __init__(self, vectors: np.ndarray) -> None:
        self._sums = np.array(vectors, dtype=np.float32, copy=True)
        self._sizes = np.ones(vectors.shape[0], dtype=np.float32)

    def nearest(self, current: int, active: np.ndarray) -> tuple[int, float]:
        dots = self._sums @ self._sums[current]
        distances = 1.0 - dots / (self._sizes * self._sizes[current])
        distances[~active] = np.inf
        distances[current] = np.inf
        index = int(np.argmin(distances))
        return index, float(distances[index])

    def merge(self, a: int, b: int, active: np.ndarray) -> None:
        self._sums[a] += self._sums[b]
        self._sizes[a] += self._sizes[b]
        active[b] = False


def _nn_chain_merges(linkage: _MatrixLinkage | _SumsLinkage, n: int) -> list[tuple[int, int, float]]:
    """Run the nearest-neighbor chain and return every merge as `(a, b, distance)`.

    Average linkage is reducible, so merging reciprocal nearest neighbors yields
    the same hierarchy as greedy global-minimum merging while touching only
    O(N) rows (at most 3N nearest-neighbor scans, O(N^2) time overall).
    """
    active = np.ones(n, dtype=bool)
    in_chain = np.zeros(n, dtype=bool)
    chain: list[int] = []
    merges: list[tuple[int, int, float]] = []
    remaining = n
    while remaining > 1:
        if not chain:
            start = int(np.argmax(active))
            chain.append(start)
            in_chain[start] = True
        current = chain[-1]
        neighbor, distance = linkage.nearest(current, active)
        if len(chain) >= 2 and chain[-2] == neighbor:
            a, b = (neighbor, current) if neighbor < current else (current, neighbor)
            merges.append((a, b, distance))
            linkage.merge(a, b, active)
            remaining -= 1
            in_chain[a] = False
            in_chain[b] = False
            chain.pop()
            chain.pop()
        elif in_chain[neighbor]:
            # Defensive guard: lowest-index tie-breaking makes chain cycles
            # impossible, but if one ever occurred fall back to one greedy
            # globally-closest merge so the loop always makes progress.
            best: tuple[int, int, float] | None = None
            for candidate in np.flatnonzero(active):
                index = int(candidate)
                other, other_distance = linkage.nearest(index, active)
                if best is None or other_distance < best[2]:
                    best = (min(index, other), max(index, other), other_distance)
            assert best is not None
            a, b, distance = best
            merges.append((a, b, distance))
            linkage.merge(a, b, active)
            remaining -= 1
            for member in chain:
                in_chain[member] = False
            chain.clear()
        else:
            chain.append(neighbor)
            in_chain[neighbor] = True
    return merges


def _cut_dendrogram(
    merges: Sequence[tuple[int, int, float]],
    n: int,
    threshold: float,
) -> np.ndarray:
    """Apply every merge with `distance <= threshold` and label resulting clusters.

    Average linkage is reducible, so merge heights never decrease from children
    to parents and the sub-hierarchy below the threshold is a valid partition.
    Labels are ordered by each cluster's first (lowest-index) member.
    """
    parent = list(range(n))

    def find(index: int) -> int:
        root = index
        while parent[root] != root:
            root = parent[root]
        while parent[index] != root:
            parent[index], index = root, parent[index]
        return root

    for a, b, distance in merges:
        if distance <= threshold:
            root_a, root_b = find(a), find(b)
            if root_a != root_b:
                parent[root_b] = root_a

    first_member: dict[int, int] = {}
    for index in range(n):
        root = find(index)
        if root not in first_member:
            first_member[root] = index
    ordered_roots = sorted(first_member, key=lambda root: first_member[root])
    label_of = {root: label for label, root in enumerate(ordered_roots)}
    return np.array([label_of[find(index)] for index in range(n)], dtype=np.int64)


def average_linkage_cosine(
    vectors: np.ndarray,
    distance_threshold: float,
    *,
    method: str = "auto",
) -> np.ndarray:
    """Cluster rows (192-d) with average linkage on cosine distance.

    Two clusters merge while their average pairwise cosine distance is
    `<= distance_threshold`. `method` is `"matrix"`, `"sums"`, or `"auto"`
    (matrix up to `MATRIX_LINKAGE_MAX_N`, sums beyond). Returns integer labels
    ordered by each cluster's first member.
    """
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[1] != EMBEDDING_DIM:
        raise ValueError(f"vectors must be an (N, {EMBEDDING_DIM}) matrix")
    n = matrix.shape[0]
    if n == 0:
        return np.empty(0, dtype=np.int64)
    if n == 1:
        return np.zeros(1, dtype=np.int64)
    resolved = method
    if resolved == "auto":
        resolved = "matrix" if n <= MATRIX_LINKAGE_MAX_N else "sums"
    if resolved == "matrix":
        linkage: _MatrixLinkage | _SumsLinkage = _MatrixLinkage(matrix)
    elif resolved == "sums":
        linkage = _SumsLinkage(matrix)
    else:
        raise ValueError(f"unknown linkage method: {method!r}")
    merges = _nn_chain_merges(linkage, n)
    return _cut_dendrogram(merges, n, float(distance_threshold))


def build_recluster_result(
    utterances: Sequence[UtteranceVoiceprint],
    speakers: Sequence[SpeakerVoiceprint],
    *,
    match_threshold: float,
    snippet_max_chars: int = SNIPPET_MAX_CHARS,
    method: str = "auto",
) -> ReclusterResult:
    """Build read-only re-clustering suggestions for one finished meeting.

    Clusters are mapped to existing speakers by cosine similarity between the
    cluster centroid and each speaker centroid (`>= match_threshold`), with
    persistent (cross-meeting) voiceprints taking priority; unmatched clusters
    are marked as new speakers with deterministic `new_<n>` keys.
    """
    threshold = float(match_threshold)
    valid: list[tuple[UtteranceVoiceprint, np.ndarray]] = []
    for item in utterances:
        vector = _normalize_vector(item.embedding)
        if vector is not None:
            valid.append((item, vector))
    if not valid:
        return ReclusterResult(
            cluster_count=0,
            utterance_count=0,
            match_threshold=threshold,
            suggestions=[],
        )

    matrix = np.stack([vector for _, vector in valid]).astype(np.float32)
    labels = average_linkage_cosine(matrix, 1.0 - threshold, method=method)

    speaker_vectors: list[tuple[SpeakerVoiceprint, np.ndarray]] = []
    for speaker in speakers:
        vector = _normalize_vector(speaker.embedding)
        if vector is not None:
            speaker_vectors.append((speaker, vector))
    speaker_vectors.sort(key=lambda pair: (not pair[0].is_persistent, pair[0].speaker_id))

    cluster_members: dict[int, list[int]] = {}
    for index, label in enumerate(labels.tolist()):
        cluster_members.setdefault(int(label), []).append(index)

    cluster_targets: dict[int, tuple[str, str, bool, np.ndarray]] = {}
    new_speaker_count = 0
    for label in sorted(cluster_members, key=lambda key: cluster_members[key][0]):
        members = cluster_members[label]
        centroid = _normalize_vector(matrix[members].astype(np.float64).mean(axis=0))
        if centroid is None:
            centroid = matrix[members[0]]
        persistent_best: tuple[SpeakerVoiceprint, np.ndarray, float] | None = None
        other_best: tuple[SpeakerVoiceprint, np.ndarray, float] | None = None
        for speaker, vector in speaker_vectors:
            similarity = float(np.clip(np.dot(centroid, vector), -1.0, 1.0))
            if similarity < threshold:
                continue
            if speaker.is_persistent:
                if persistent_best is None or similarity > persistent_best[2] + TIE_EPSILON:
                    persistent_best = (speaker, vector, similarity)
            elif other_best is None or similarity > other_best[2] + TIE_EPSILON:
                other_best = (speaker, vector, similarity)
        chosen = persistent_best or other_best
        if chosen is not None:
            speaker, vector, _similarity = chosen
            cluster_targets[label] = (speaker.speaker_id, speaker.name, False, vector)
        else:
            new_speaker_count += 1
            cluster_targets[label] = (
                f"new_{new_speaker_count}",
                f"新说话人 {new_speaker_count}",
                True,
                centroid,
            )

    suggestions: list[ReclusterSuggestion] = []
    for index, (item, vector) in enumerate(valid):
        target_id, target_name, is_new, target_vector = cluster_targets[int(labels[index])]
        confidence = float(np.clip(np.dot(vector, target_vector), 0.0, 1.0))
        suggestions.append(
            ReclusterSuggestion(
                utterance_id=item.utterance_id,
                current_speaker_id=item.current_speaker_id,
                current_speaker_name=item.current_speaker_name,
                suggested_speaker_id=target_id,
                suggested_speaker_name=target_name,
                is_new_speaker=is_new,
                confidence=round(confidence, 4),
                text_snippet=_snippet(item.text, snippet_max_chars),
            )
        )

    return ReclusterResult(
        cluster_count=len(cluster_members),
        utterance_count=len(valid),
        match_threshold=threshold,
        suggestions=suggestions,
    )
