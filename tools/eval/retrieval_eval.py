#!/usr/bin/env python3
"""Retrieval evaluation harness for the Meeting Copilot knowledge base (Wave 16 / M16-QA-001).

Uploads the synthetic PRD corpus under ``tools/eval/fixtures/`` into an isolated
throwaway data directory, runs every query in ``tools/eval/golden_set.jsonl``
through ``POST /api/v1/kb/search`` and reports recall@1/3/5, hit-rate@1/3/5, MRR
and citation coverage as JSON + Markdown.

Anti-Fake scope:
- ``--embedding mock`` uses the deterministic 64-dim Mock Embedding provider
  (n-gram hash projection: lexical signal only, no semantics). It verifies the
  wiring of LanceDB + BM25 + RRF and the BM25 contribution; it does NOT measure
  real retrieval quality.
- ``--embedding openai`` requires an operator-supplied OpenAI-compatible endpoint
  (``MC_EVAL_EMBEDDING_BASE_URL`` / ``MC_EVAL_EMBEDDING_MODEL`` /
  ``MC_EVAL_EMBEDDING_API_KEY``). The key is never printed nor written to reports.
- The harness drives the real FastAPI application in-process (TestClient) against a
  temporary data directory; it does not start the packaged desktop app.

Metrics/validation helpers are pure standard library so
``python -m unittest discover -s tools -p "test_*.py"`` stays dependency-free. The
explain-path gate and the version metric delegate to the backend modules
(``app.domain.kb.relevance`` / ``app.domain.kb.versioning``) through a lazy import, so
tests that exercise them are skipped when the backend dependencies are unavailable.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import secrets
import shutil
import statistics
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parents[1]
DEFAULT_FIXTURES_DIR = EVAL_DIR / "fixtures"
DEFAULT_GOLDEN_PATH = EVAL_DIR / "golden_set.jsonl"
DEFAULT_OUT_DIR = EVAL_DIR / "out"

HEADING_SEPARATOR = " › "
QUERY_TYPES = ("single_hop", "multi_hop", "no_hit")
# Optional per-entry style, used to split the no-hit diagnostics: short question vs
# transcript-like multi-sentence utterance (the explain path is fed transcript segments).
STYLES = ("short", "transcript")
KS = (1, 3, 5)
VIEWS = ("raw", "explain")
SYNTHETIC_MARKER = "合成语料"

# The explain-path relevance gate (CCR-016 / Contract 04 §1.2) has a single source of truth:
# backend/app/domain/kb/relevance.py. The eval never duplicates the rule; it imports the backend
# module lazily (see `_backend_module`) so this file stays importable without backend deps.

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


class EvalError(RuntimeError):
    """Runtime failure while running the evaluation."""


class EvalConfigError(ValueError):
    """Invalid CLI / environment configuration."""


class GoldenSetError(ValueError):
    """Malformed golden set or mismatch between golden set and fixtures."""


@dataclass(frozen=True)
class ExpectedTarget:
    doc: str
    heading_path: str


@dataclass(frozen=True)
class GoldenQuery:
    id: str
    type: str
    query: str
    expected: tuple[ExpectedTarget, ...]
    note: str = ""
    style: str = "short"


# ---------------------------------------------------------------------------
# Golden set & fixture validation (pure stdlib)
# ---------------------------------------------------------------------------


def _parse_golden_entry(
    obj: Any,
    source: Path,
    lineno: int,
    seen_ids: set[str],
) -> GoldenQuery:
    where = f"{source}:{lineno}"
    if not isinstance(obj, dict):
        raise GoldenSetError(f"{where}: entry must be a JSON object")

    qid = obj.get("id")
    if not isinstance(qid, str) or not qid.strip():
        raise GoldenSetError(f"{where}: 'id' must be a non-empty string")
    qid = qid.strip()
    if qid in seen_ids:
        raise GoldenSetError(f"{where}: duplicate id {qid!r}")
    seen_ids.add(qid)

    qtype = obj.get("type")
    if qtype not in QUERY_TYPES:
        raise GoldenSetError(f"{where}: 'type' must be one of {list(QUERY_TYPES)}, got {qtype!r}")

    query = obj.get("query")
    if not isinstance(query, str) or not query.strip():
        raise GoldenSetError(f"{where}: 'query' must be a non-empty string")

    raw_expected = obj.get("expected")
    if not isinstance(raw_expected, list):
        raise GoldenSetError(f"{where}: 'expected' must be a list")

    targets: list[ExpectedTarget] = []
    for idx, item in enumerate(raw_expected):
        if not isinstance(item, dict):
            raise GoldenSetError(f"{where}: expected[{idx}] must be an object")
        doc = item.get("doc")
        heading_path = item.get("heading_path")
        if not isinstance(doc, str) or not doc.strip():
            raise GoldenSetError(f"{where}: expected[{idx}].doc must be a non-empty string")
        if not isinstance(heading_path, str) or not heading_path.strip():
            raise GoldenSetError(f"{where}: expected[{idx}].heading_path must be a non-empty string")
        targets.append(ExpectedTarget(doc=doc.strip(), heading_path=heading_path.strip()))

    if qtype == "no_hit" and targets:
        raise GoldenSetError(f"{where}: no_hit query {qid!r} must have an empty 'expected' list")
    if qtype == "single_hop" and len(targets) != 1:
        raise GoldenSetError(f"{where}: single_hop query {qid!r} must have exactly 1 expected target")
    if qtype == "multi_hop" and len(targets) < 2:
        raise GoldenSetError(f"{where}: multi_hop query {qid!r} must have >= 2 expected targets")

    note = obj.get("note", "")
    if not isinstance(note, str):
        raise GoldenSetError(f"{where}: 'note' must be a string when present")

    style = obj.get("style", "short")
    if not isinstance(style, str) or style not in STYLES:
        raise GoldenSetError(f"{where}: 'style' must be one of {list(STYLES)}, got {style!r}")

    return GoldenQuery(
        id=qid,
        type=qtype,
        query=query.strip(),
        expected=tuple(targets),
        note=note,
        style=style,
    )


def load_golden_set(path: Path) -> list[GoldenQuery]:
    """Load and schema-validate a JSONL golden set."""
    if not path.is_file():
        raise GoldenSetError(f"golden set not found: {path}")
    queries: list[GoldenQuery] = []
    seen_ids: set[str] = set()
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GoldenSetError(f"{path}:{lineno}: invalid JSON ({exc})") from exc
        queries.append(_parse_golden_entry(obj, path, lineno, seen_ids))
    if not queries:
        raise GoldenSetError(f"{path}: golden set is empty")
    return queries


def parse_fixture_heading_paths(text: str) -> set[str]:
    """Return every ``heading_path`` a Markdown document can produce.

    Mirrors the heading stack of ``backend/app/domain/kb/chunker.py`` (headings
    outside fenced code blocks, joined by `` › ``, H1 included).
    """
    stack: list[tuple[int, str]] = []
    paths: set[str] = set()
    in_fence = False
    fence_marker = ""
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if not in_fence:
                in_fence, fence_marker = True, marker
            elif marker == fence_marker:
                in_fence, fence_marker = False, ""
            continue
        if in_fence:
            continue
        heading_match = _HEADING_RE.match(line)
        if not heading_match:
            continue
        level = len(heading_match.group(1))
        title = heading_match.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        paths.add(HEADING_SEPARATOR.join(t for _, t in stack))
    return paths


def validate_golden_against_fixtures(
    golden: Sequence[GoldenQuery],
    fixtures_dir: Path,
) -> list[str]:
    """Return a list of human-readable errors (empty when consistent)."""
    errors: list[str] = []
    if not fixtures_dir.is_dir():
        return [f"fixtures directory not found: {fixtures_dir}"]

    path_cache: dict[str, set[str]] = {}
    for query in golden:
        for target in query.expected:
            doc_path = fixtures_dir / target.doc
            if not doc_path.is_file():
                errors.append(f"{query.id}: expected doc {target.doc!r} not found in {fixtures_dir}")
                continue
            if target.doc not in path_cache:
                path_cache[target.doc] = parse_fixture_heading_paths(
                    doc_path.read_text(encoding="utf-8")
                )
            if target.heading_path not in path_cache[target.doc]:
                errors.append(
                    f"{query.id}: heading_path {target.heading_path!r} not found in {target.doc}"
                )
    return errors


# ---------------------------------------------------------------------------
# Metrics (pure stdlib)
# ---------------------------------------------------------------------------


def hit_matches(hit: Mapping[str, Any], target: ExpectedTarget) -> bool:
    """A hit is relevant when it comes from the expected document and section.

    A hit in a deeper subsection of the expected section also counts
    (``"A › B"`` matches ``"A › B › C"`` but not ``"A › B2"``).
    """
    if str(hit.get("doc_name", "")) != target.doc:
        return False
    path = str(hit.get("heading_path", ""))
    return path == target.heading_path or path.startswith(target.heading_path + HEADING_SEPARATOR)


def first_rank(hits: Sequence[Mapping[str, Any]], target: ExpectedTarget) -> int | None:
    """1-based rank of the first hit matching ``target`` (None when absent)."""
    for idx, hit in enumerate(hits, start=1):
        if hit_matches(hit, target):
            return idx
    return None


def _backend_module(name: str) -> Any:
    """Import ``app.domain.kb.<name>`` from this repository (lazy; keeps metrics stdlib-only)."""
    backend_dir = REPO_ROOT / "backend"
    if backend_dir.is_dir() and str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    return importlib.import_module(f"app.domain.kb.{name}")


def _hit_text(hit: Mapping[str, Any]) -> str:
    return f"{hit.get('heading_path', '')} {hit.get('content', '')}"


def explain_decisions(hits: Sequence[Mapping[str, Any]], *, query: str) -> list[Any]:
    """Per-hit CCR-016 gate decisions for the explain / ask path (backend relevance module)."""
    relevance = _backend_module("relevance")
    terms = relevance.extract_content_terms(query)
    max_bm25 = max((float(hit.get("bm25_score", 0.0)) for hit in hits), default=0.0)
    return [
        relevance.evaluate_hit(
            terms=terms,
            text=_hit_text(hit),
            bm25_score=float(hit.get("bm25_score", 0.0)),
            vector_score=float(hit.get("vector_score", 0.0)),
            max_bm25_score=max_bm25,
        )
        for hit in hits
    ]


def is_explain_eligible(hit: Mapping[str, Any], *, query: str, max_bm25_score: float) -> bool:
    """Whether one hit passes the explain-path gate (exactly the backend rule, never mirrored)."""
    relevance = _backend_module("relevance")
    return bool(
        relevance.is_effective_hit(
            terms=relevance.extract_content_terms(query),
            text=_hit_text(hit),
            bm25_score=float(hit.get("bm25_score", 0.0)),
            vector_score=float(hit.get("vector_score", 0.0)),
            max_bm25_score=max_bm25_score,
        )
    )


def explain_view(hits: Sequence[Mapping[str, Any]], *, query: str) -> list[Mapping[str, Any]]:
    """Hits the explainer would actually receive (order preserved)."""
    decisions = explain_decisions(hits, query=query)
    return [hit for hit, decision in zip(hits, decisions, strict=True) if decision.effective]


def _version_key(versioning: Any, version: str) -> Any:
    return versioning.canonical_version_key(versioning.parse_version_key(version))


def _expected_version_keys(versioning: Any, query: GoldenQuery) -> set[tuple[str, Any]]:
    """``(family, canonical version key)`` pairs expected by a query (from its doc filenames)."""
    keys: set[tuple[str, Any]] = set()
    for target in query.expected:
        family = versioning.normalize_doc_family(target.doc)
        for key in versioning.extract_query_versions(target.doc):
            keys.add((family, versioning.canonical_version_key(key)))
    return keys


def version_first_rank(
    hits: Sequence[Mapping[str, Any]],
    expected_keys: set[tuple[str, Any]],
    *,
    versioning: Any,
) -> int | None:
    """1-based rank of the first hit whose ``(family, version)`` is expected (None when absent)."""
    if not expected_keys:
        return None
    for idx, hit in enumerate(hits, start=1):
        key = (
            versioning.normalize_doc_family(str(hit.get("doc_name", ""))),
            _version_key(versioning, str(hit.get("version", ""))),
        )
        if key in expected_keys:
            return idx
    return None


def evaluate_query(
    query: GoldenQuery,
    hits: Sequence[Mapping[str, Any]],
    *,
    latency_ms: int = 0,
) -> dict[str, Any]:
    """Per-query evaluation detail for both the raw and explain-filtered views."""
    decisions = explain_decisions(hits, query=query.query)
    eligible = [hit for hit, decision in zip(hits, decisions, strict=True) if decision.effective]
    explain_ranks = {id(hit): rank for rank, hit in enumerate(eligible, start=1)}

    expected_details: list[dict[str, Any]] = []
    for target in query.expected:
        expected_details.append(
            {
                "doc": target.doc,
                "heading_path": target.heading_path,
                "rank": {
                    "raw": first_rank(hits, target),
                    "explain": first_rank(eligible, target),
                },
            }
        )

    first_ranks: dict[str, int | None] = {}
    reciprocal_ranks: dict[str, float] = {}
    for view in VIEWS:
        ranks = [
            item["rank"][view]
            for item in expected_details
            if item["rank"][view] is not None
        ]
        best = min(ranks) if ranks else None
        first_ranks[view] = best
        reciprocal_ranks[view] = round(1.0 / best, 6) if best else 0.0

    versioning = _backend_module("versioning")
    expected_version_keys = _expected_version_keys(versioning, query)
    view_hits: dict[str, list[Mapping[str, Any]]] = {"raw": list(hits), "explain": eligible}
    version_ranks = {
        view: version_first_rank(view_hits[view], expected_version_keys, versioning=versioning)
        for view in VIEWS
    }
    version_top1_match: dict[str, bool | None] = {
        view: (version_ranks[view] == 1) if expected_version_keys else None for view in VIEWS
    }

    hit_details: list[dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        decision = decisions[rank - 1]
        hit_details.append(
            {
                "rank": rank,
                "doc_name": str(hit.get("doc_name", "")),
                "version": str(hit.get("version", "")),
                "heading_path": str(hit.get("heading_path", "")),
                "score": round(float(hit.get("score", 0.0)), 6),
                "vector_score": round(float(hit.get("vector_score", 0.0)), 6),
                "bm25_score": round(float(hit.get("bm25_score", 0.0)), 6),
                "explain_eligible": bool(decision.effective),
                "explain_cause": (
                    ("vector" if decision.vector_pass else "lexical") if decision.effective else None
                ),
                "explain_term_hits": int(decision.term_hits),
                "explain_rank": explain_ranks.get(id(hit)),
                "relevant": any(hit_matches(hit, target) for target in query.expected),
            }
        )

    return {
        "id": query.id,
        "type": query.type,
        "style": query.style,
        "query": query.query,
        "note": query.note,
        "expected": expected_details,
        "first_rank": first_ranks,
        "reciprocal_rank": reciprocal_ranks,
        "version": {
            "expected": sorted(
                f"{family}@{'.'.join(str(part) for part in key)}"
                for family, key in expected_version_keys
            ),
            "explicit_query_versions": sorted(
                ".".join(str(part) for part in key)
                for key in versioning.extract_query_versions(query.query)
            ),
            "first_rank": version_ranks,
            "top1_matches": version_top1_match,
        },
        "hits": hit_details,
        "raw_hit_count": len(hits),
        "explain_hit_count": len(eligible),
        "latency_ms": int(latency_ms),
    }


def aggregate(details: Sequence[Mapping[str, Any]], view: str, ks: Sequence[int] = KS) -> dict[str, Any]:
    """Aggregate metrics over answerable queries only (no_hit excluded)."""
    answerable = [d for d in details if d["type"] != "no_hit"]
    result: dict[str, Any] = {"count": len(answerable)}
    if not answerable:
        for k in ks:
            result[f"recall@{k}"] = 0.0
            result[f"hit_rate@{k}"] = 0.0
        result["mrr"] = 0.0
        result["citation_coverage"] = 0.0
        result["version_count"] = 0
        result["version_hit@1"] = 0.0
        return result

    for k in ks:
        recall_values = []
        hit_values = []
        for detail in answerable:
            targets = detail["expected"]
            found = sum(
                1
                for t in targets
                if t["rank"][view] is not None and t["rank"][view] <= k
            )
            recall_values.append(found / len(targets))
            first = detail["first_rank"][view]
            hit_values.append(1.0 if first is not None and first <= k else 0.0)
        result[f"recall@{k}"] = round(statistics.fmean(recall_values), 4)
        result[f"hit_rate@{k}"] = round(statistics.fmean(hit_values), 4)
    result["mrr"] = round(
        statistics.fmean(float(d["reciprocal_rank"][view]) for d in answerable), 4
    )
    result["citation_coverage"] = result[f"hit_rate@{max(ks)}"]
    version_items = [
        d for d in answerable if d["version"]["top1_matches"].get(view) is not None
    ]
    result["version_count"] = len(version_items)
    result["version_hit@1"] = (
        round(
            statistics.fmean(
                1.0 if d["version"]["top1_matches"][view] else 0.0 for d in version_items
            ),
            4,
        )
        if version_items
        else 0.0
    )
    return result


def _no_hit_stats(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Leak diagnostics for a set of no-hit query details."""
    if not items:
        return {
            "count": 0,
            "explain_leak_count": 0,
            "explain_leak_rate": 0.0,
            "lexical_leak_count": 0,
            "lexical_leak_ids": [],
            "vector_only_leak_count": 0,
            "vector_only_leak_ids": [],
            "leaked_ids": [],
        }
    leaked = [d for d in items if d["explain_hit_count"] > 0]
    lexical = [
        d for d in leaked if any(h.get("explain_cause") == "lexical" for h in d["hits"])
    ]
    vector_only = [d for d in leaked if d not in lexical]
    return {
        "count": len(items),
        "explain_leak_count": len(leaked),
        "explain_leak_rate": round(len(leaked) / len(items), 4),
        "lexical_leak_count": len(lexical),
        "lexical_leak_ids": [d["id"] for d in lexical],
        "vector_only_leak_count": len(vector_only),
        "vector_only_leak_ids": [d["id"] for d in vector_only],
        "mean_raw_hits": round(statistics.fmean(d["raw_hit_count"] for d in items), 2),
        "mean_explain_hits": round(statistics.fmean(d["explain_hit_count"] for d in items), 2),
        "leaked_ids": [d["id"] for d in leaked],
    }


def no_hit_summary(details: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Diagnostics for the no-hit class (never counted as a hit in recall/MRR).

    ``by_style`` splits the same diagnostics into short questions and transcript-like
    utterances (the explain path is fed transcript segments, not short questions).
    """
    items = [d for d in details if d["type"] == "no_hit"]
    summary = _no_hit_stats(items)
    summary["by_style"] = {
        style: _no_hit_stats([d for d in items if d.get("style", "short") == style])
        for style in STYLES
        if any(d.get("style", "short") == style for d in items)
    }
    return summary


def summarize(details: Sequence[Mapping[str, Any]], ks: Sequence[int] = KS) -> dict[str, Any]:
    """Full metric summary: per view, per type and no-hit diagnostics."""
    views: dict[str, Any] = {}
    for view in VIEWS:
        by_type: dict[str, Any] = {}
        for qtype in ("single_hop", "multi_hop"):
            subset = [d for d in details if d["type"] == qtype]
            if subset:
                by_type[qtype] = aggregate(subset, view, ks)
        views[view] = {
            "answerable": aggregate(details, view, ks),
            "by_type": by_type,
            "no_hit": no_hit_summary(details),
        }
    return views


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------


def _cell(text: Any, limit: int = 80) -> str:
    cleaned = " ".join(str(text).split()).replace("|", "\\|")
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def _metric_row(label: str, metrics: Mapping[str, Any], ks: Sequence[int]) -> str:
    cells = [label, str(metrics.get("count", 0))]
    cells += [f"{metrics.get(f'recall@{k}', 0.0):.3f}" for k in ks]
    cells += [f"{metrics.get(f'hit_rate@{k}', 0.0):.3f}" for k in ks]
    cells += [f"{metrics.get('mrr', 0.0):.3f}", f"{metrics.get('citation_coverage', 0.0):.3f}"]
    return "| " + " | ".join(cells) + " |"


def render_markdown(report: Mapping[str, Any]) -> str:
    ks: Sequence[int] = tuple(report.get("ks", KS))
    embedding = report["embedding"]
    corpus = report["corpus"]
    golden = report["golden_set"]
    lines: list[str] = []
    lines.append(f"# 检索评测基线报告（{embedding['mode']}）")
    lines.append("")
    lines.append(f"- 生成时间：`{report['generated_at']}`")
    lines.append(
        f"- Embedding：provider=`{embedding['provider']}` model=`{embedding['model']}` "
        f"is_mock=`{embedding['is_mock']}`"
    )
    lines.append(
        f"- 语料：{corpus['document_count']} 篇文档 / {corpus['chunk_count']} 个分块"
        f"（fixtures=`{corpus['fixtures_dir']}`）"
    )
    lines.append(
        f"- Golden set：{golden['total']} 条（"
        + " / ".join(f"{k} {v}" for k, v in golden["by_type"].items())
        + "）"
    )
    lines.append(f"- top_k：`{report['top_k']}`；检索延迟均值 `{report['latency_ms']['mean']} ms`"
                 f"、P95 `{report['latency_ms']['p95']} ms`")
    lines.append("")
    if embedding["is_mock"]:
        lines.append(
            "> **Anti-Fake 声明**：本次使用 Mock Embedding（n-gram 哈希投影，仅有字面重合信号、无语义）。"
            "本报告只验证 LanceDB + BM25 + RRF 接线与 BM25 贡献，**不代表真实检索质量**。"
        )
        lines.append("")

    header = (
        "| 视图 | 样本数 | "
        + " | ".join(f"recall@{k}" for k in ks)
        + " | "
        + " | ".join(f"hit@{k}" for k in ks)
        + " | MRR | 引用覆盖率 |"
    )
    sep = "| --- | ---: | " + " | ".join("---:" for _ in range(len(ks) * 2 + 2)) + " |"
    lines.append("## 汇总（仅可回答类，no_hit 不计入）")
    lines.append("")
    lines.append(header)
    lines.append(sep)
    for view in VIEWS:
        lines.append(_metric_row(view, report["views"][view]["answerable"], ks))
    lines.append("")

    lines.append("## 分类型")
    lines.append("")
    lines.append(header)
    lines.append(sep)
    for view in VIEWS:
        for qtype, metrics in report["views"][view]["by_type"].items():
            lines.append(_metric_row(f"{view} / {qtype}", metrics, ks))
    lines.append("")

    lines.append("## 版本感知（期望版本排第 1，OD-038）")
    lines.append("")
    lines.append("| 视图 | 样本数 | 期望版本排第 1 |")
    lines.append("| --- | ---: | ---: |")
    for view in VIEWS:
        metrics = report["views"][view]["answerable"]
        lines.append(
            f"| {view} | {metrics.get('version_count', 0)} | "
            f"{metrics.get('version_hit@1', 0.0):.3f} |"
        )
    lines.append("")
    mismatched = [
        d
        for d in report["details"]
        if d["type"] != "no_hit" and d["version"]["top1_matches"].get("raw") is False
    ]
    if mismatched:
        lines.append("raw 视图 top1 的（文档族, 版本）与期望不一致：")
        for detail in mismatched:
            top1 = detail["hits"][0] if detail["hits"] else {}
            lines.append(
                f"- `{detail['id']}` 期望 `{', '.join(detail['version']['expected'])}`；"
                f"top1 `{top1.get('doc_name', '')}`（{top1.get('version', '')}），"
                f"期望版本首个排名 {detail['version']['first_rank'].get('raw')}"
            )
        lines.append("")

    no_hit = report["views"]["explain"]["no_hit"]
    lines.append("## 无命中类（诊断，不计入 recall / MRR）")
    lines.append("")
    lines.append(
        f"- 样本 {no_hit['count']} 条；explain 视图仍有「有效命中」（CCR-016）的"
        f" {no_hit['explain_leak_count']} 条（leak_rate={no_hit['explain_leak_rate']}）"
    )
    lines.append(
        f"  - 词法分支泄漏 {no_hit.get('lexical_leak_count', 0)} 条"
        f"（`{', '.join(no_hit.get('lexical_leak_ids', [])) or '无'}`）；"
        f"仅向量分支泄漏 {no_hit.get('vector_only_leak_count', 0)} 条"
        f"（`{', '.join(no_hit.get('vector_only_leak_ids', [])) or '无'}`）"
    )
    for style, stats in (no_hit.get("by_style") or {}).items():
        lines.append(
            f"  - `{style}`：样本 {stats['count']} 条，泄漏 {stats['explain_leak_count']} 条"
            f"（leak_rate={stats['explain_leak_rate']}；词法 {stats['lexical_leak_count']} / "
            f"仅向量 {stats['vector_only_leak_count']}）"
        )
    if no_hit.get("leaked_ids"):
        lines.append(f"- 泄漏样本：`{', '.join(no_hit['leaked_ids'])}`")
    lines.append("")
    lines.append(
        "| id | 风格 | query | raw 命中 | explain 可用命中 | top1 vector | top1 bm25 | top1 判定 | top1 实词命中 |"
    )
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: |")
    for detail in report["details"]:
        if detail["type"] != "no_hit":
            continue
        top1 = detail["hits"][0] if detail["hits"] else {}
        lines.append(
            "| "
            + " | ".join(
                [
                    detail["id"],
                    str(detail.get("style", "short")),
                    _cell(detail["query"]),
                    str(detail["raw_hit_count"]),
                    str(detail["explain_hit_count"]),
                    f"{top1.get('vector_score', 0.0):.3f}",
                    f"{top1.get('bm25_score', 0.0):.3f}",
                    str(top1.get("explain_cause") or "-"),
                    str(top1.get("explain_term_hits", 0)),
                ]
            )
            + " |"
        )
    lines.append("")

    lines.append("## 逐条明细")
    lines.append("")
    lines.append("| id | 类型 | RR(raw) | RR(explain) | 首个命中排名(raw/explain) | 期望命中 | Top-3 命中 |")
    lines.append("| --- | --- | ---: | ---: | --- | --- | --- |")
    for detail in report["details"]:
        expected = "; ".join(
            f"{t['doc']} › {t['heading_path']}" for t in detail["expected"]
        ) or "（无命中类）"
        top3 = "; ".join(
            f"#{h['rank']} {h['doc_name']} › {h['heading_path']}"
            + (" ✔" if h["relevant"] else "")
            for h in detail["hits"][:3]
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    detail["id"],
                    detail["type"],
                    f"{detail['reciprocal_rank']['raw']:.3f}",
                    f"{detail['reciprocal_rank']['explain']:.3f}",
                    f"{detail['first_rank']['raw']} / {detail['first_rank']['explain']}",
                    _cell(expected, 120),
                    _cell(top3, 160),
                ]
            )
            + " |"
        )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Backend driver (lazy imports; only needed when actually running the eval)
# ---------------------------------------------------------------------------


class _InProcessBackend:
    """Drive the real FastAPI app through TestClient against an isolated data dir."""

    def __init__(self, data_dir: Path, token: str) -> None:
        backend_dir = REPO_ROOT / "backend"
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        from fastapi.testclient import TestClient  # noqa: PLC0415

        from app.core.config import RuntimeConfig  # noqa: PLC0415
        from app.main import create_app  # noqa: PLC0415

        config = RuntimeConfig(
            host="127.0.0.1",
            port=0,
            auth_token=token,
            data_dir=data_dir,
            log_level="WARNING",
            runtime_profile="development",
        )
        self._client = TestClient(create_app(config))
        self._client.__enter__()
        self._headers = {"X-MC-Token": token}

    def get(self, path: str) -> Any:
        return self._client.get(path, headers=self._headers)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self._client.post(path, headers=self._headers, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self._client.put(path, headers=self._headers, **kwargs)

    def close(self) -> None:
        self._client.__exit__(None, None, None)


def _json(response: Any, what: str) -> dict[str, Any]:
    if response.status_code < 200 or response.status_code >= 300:
        raise EvalError(f"{what} failed with HTTP {response.status_code}: {response.text[:400]}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise EvalError(f"{what} returned non-JSON body: {response.text[:200]}") from exc
    if not isinstance(payload, dict):
        raise EvalError(f"{what} returned unexpected payload type: {type(payload).__name__}")
    return payload


def _resolve_embedding_config(mode: str) -> dict[str, Any]:
    if mode == "mock":
        return {
            "mode": "mock",
            "provider": "mock",
            "model": "mock-embed",
            "base_url": "",
            "api_key": None,
        }
    base_url = os.environ.get("MC_EVAL_EMBEDDING_BASE_URL", "").strip()
    model = os.environ.get("MC_EVAL_EMBEDDING_MODEL", "").strip()
    api_key = os.environ.get("MC_EVAL_EMBEDDING_API_KEY", "").strip()
    missing = [
        name
        for name, value in (
            ("MC_EVAL_EMBEDDING_BASE_URL", base_url),
            ("MC_EVAL_EMBEDDING_MODEL", model),
            ("MC_EVAL_EMBEDDING_API_KEY", api_key),
        )
        if not value
    ]
    if missing:
        raise EvalConfigError(
            "--embedding openai requires environment variables: "
            + ", ".join(missing)
            + " (never falls back to Mock; see tools/eval/README.md)"
        )
    return {
        "mode": "openai",
        "provider": "openai",
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
    }


def _configure_embedding(backend: _InProcessBackend, cfg: Mapping[str, Any]) -> None:
    settings = _json(backend.get("/api/v1/settings"), "GET /api/v1/settings")
    embedding = settings.get("embedding")
    if not isinstance(embedding, dict):
        raise EvalError("settings payload has no 'embedding' object")
    desired = {
        "provider": cfg["provider"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
    }
    if any(embedding.get(key) != value for key, value in desired.items()):
        settings["embedding"] = {**embedding, **desired}
        _json(backend.put("/api/v1/settings", json=settings), "PUT /api/v1/settings")
    if cfg.get("api_key"):
        _json(
            backend.put(
                "/api/v1/runtime/secrets",
                json={"embedding_api_key": cfg["api_key"]},
            ),
            "PUT /api/v1/runtime/secrets",
        )


def _upload_fixtures(
    backend: _InProcessBackend,
    fixtures_dir: Path,
) -> dict[str, Any]:
    kb = _json(
        backend.post(
            "/api/v1/kbs",
            json={"name": "wave16-retrieval-eval", "description": "M16-QA-001 合成语料评测库"},
        ),
        "POST /api/v1/kbs",
    )
    kb_id = str(kb["id"])
    documents: list[dict[str, Any]] = []
    for path in sorted(fixtures_dir.glob("*.md")):
        response = backend.post(
            f"/api/v1/kbs/{kb_id}/documents/upload",
            files={"file": (path.name, path.read_bytes(), "text/markdown; charset=utf-8")},
            data={"conflict_policy": "overwrite"},
        )
        doc = _json(response, f"upload {path.name}")
        if doc.get("status") != "ready":
            raise EvalError(f"upload {path.name}: document status is {doc.get('status')!r}")
        documents.append(
            {
                "filename": doc["filename"],
                "version": doc["version"],
                "chunk_count": int(doc["chunk_count"]),
                "is_mock": bool(doc.get("is_mock", False)),
            }
        )
    if not documents:
        raise EvalError(f"no .md fixtures found under {fixtures_dir}")
    return {
        "kb_id": kb_id,
        "documents": documents,
        "document_count": len(documents),
        "chunk_count": sum(d["chunk_count"] for d in documents),
    }


def run_eval(args: argparse.Namespace) -> int:
    golden_path = Path(args.golden)
    fixtures_dir = Path(args.fixtures)
    golden = load_golden_set(golden_path)
    errors = validate_golden_against_fixtures(golden, fixtures_dir)
    if errors:
        raise GoldenSetError("golden set / fixtures mismatch:\n  - " + "\n  - ".join(errors))
    by_type = {qtype: sum(1 for q in golden if q.type == qtype) for qtype in QUERY_TYPES}
    print(
        f"[eval] golden set OK: {len(golden)} queries "
        f"({', '.join(f'{k}={v}' for k, v in by_type.items())})"
    )
    if args.validate_only:
        return 0

    embedding_cfg = _resolve_embedding_config(args.embedding)

    def _noop() -> None:
        return None

    if args.data_dir:
        data_dir = Path(args.data_dir).resolve()
        data_dir.mkdir(parents=True, exist_ok=True)
        cleanup = _noop  # operator-provided dir is never deleted
    else:
        data_dir = Path(tempfile.mkdtemp(prefix="mc-retrieval-eval-"))
        cleanup = _noop if args.keep_data else (lambda: shutil.rmtree(data_dir, ignore_errors=True))

    try:
        backend = _InProcessBackend(data_dir, secrets.token_hex(32))
        try:
            _configure_embedding(backend, embedding_cfg)
            corpus = _upload_fixtures(backend, fixtures_dir)
            kb_id = corpus["kb_id"]
            print(
                f"[eval] corpus uploaded: {corpus['document_count']} docs / "
                f"{corpus['chunk_count']} chunks (embedding={args.embedding})"
            )

            details: list[dict[str, Any]] = []
            provider = model = ""
            is_mock = True
            for query in golden:
                payload = _json(
                    backend.post(
                        "/api/v1/kb/search",
                        json={"query": query.query, "kb_ids": [kb_id], "top_k": args.top_k},
                    ),
                    f"search {query.id}",
                )
                provider = str(payload.get("embedding_provider", ""))
                model = str(payload.get("embedding_model", ""))
                is_mock = bool(payload.get("is_mock", False))
                details.append(
                    evaluate_query(
                        query,
                        payload.get("hits", []),
                        latency_ms=int(payload.get("latency_ms", 0)),
                    )
                )
        finally:
            backend.close()
    finally:
        cleanup()

    latencies = sorted(d["latency_ms"] for d in details) or [0]
    report: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ks": list(KS),
        "top_k": args.top_k,
        "embedding": {
            "mode": args.embedding,
            "provider": provider or embedding_cfg["provider"],
            "model": model or embedding_cfg["model"],
            "is_mock": is_mock,
            "base_url_host": urlparse(embedding_cfg["base_url"]).hostname if embedding_cfg["base_url"] else None,
        },
        "corpus": {
            "fixtures_dir": str(fixtures_dir.resolve()),
            "document_count": corpus["document_count"],
            "chunk_count": corpus["chunk_count"],
            "documents": corpus["documents"],
        },
        "golden_set": {
            "path": str(golden_path.resolve()),
            "total": len(golden),
            "by_type": by_type,
        },
        "latency_ms": {
            "mean": round(statistics.fmean(latencies), 2),
            "p95": _percentile(latencies, 95),
        },
        "views": summarize(details, KS),
        "details": details,
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report) + "\n", encoding="utf-8")

    explain = report["views"]["explain"]["answerable"]
    print(
        "[eval] explain view: "
        + " ".join(f"recall@{k}={explain[f'recall@{k}']:.3f}" for k in KS)
        + f" mrr={explain['mrr']:.3f} citation_coverage={explain['citation_coverage']:.3f}"
    )
    print(f"[eval] reports written: {json_path} , {md_path}")

    if args.min_explain_hit_rate5 is not None:
        actual = float(report["views"]["explain"]["answerable"].get("hit_rate@5", 0.0))
        if actual < args.min_explain_hit_rate5:
            print(
                f"[eval] FAIL: explain hit_rate@5 {actual:.3f} < {args.min_explain_hit_rate5:.3f}",
                file=sys.stderr,
            )
            return 3
    return 0


def _percentile(sorted_values: Sequence[int], pct: int) -> int:
    """Nearest-rank percentile of an ascending list."""
    if not sorted_values:
        return 0
    rank = (len(sorted_values) * pct + 99) // 100
    return sorted_values[max(0, min(len(sorted_values) - 1, rank - 1))]


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Meeting Copilot retrieval evaluation (synthetic corpus + golden set).",
    )
    parser.add_argument(
        "--embedding",
        choices=("mock", "openai"),
        default="mock",
        help="mock = deterministic 64-dim Mock Embedding (wiring regression); "
        "openai = operator-supplied OpenAI-compatible endpoint via MC_EVAL_EMBEDDING_* env vars.",
    )
    parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES_DIR), help="fixtures directory")
    parser.add_argument("--golden", default=str(DEFAULT_GOLDEN_PATH), help="golden set JSONL path")
    parser.add_argument("--top-k", type=int, default=5, help="search top_k (1..20)")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="report output directory")
    parser.add_argument("--data-dir", default="", help="reuse an explicit data dir (never deleted)")
    parser.add_argument("--keep-data", action="store_true", help="keep the temporary data dir")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="validate golden set + fixtures and exit (no backend, no network)",
    )
    parser.add_argument(
        "--min-explain-hit-rate5",
        type=float,
        default=None,
        help="optional gate: exit 3 when explain-view hit_rate@5 is below this value",
    )
    return parser


def _harden_stdio() -> None:
    """Never crash on unencodable characters (e.g. ``›`` on a GBK console)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="backslashreplace")
            except (ValueError, OSError):
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _harden_stdio()
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.top_k <= 20:
        parser.error("--top-k must be between 1 and 20")
    try:
        return run_eval(args)
    except (GoldenSetError, EvalConfigError) as exc:
        print(f"[eval] configuration error: {exc}", file=sys.stderr)
        return 2
    except EvalError as exc:
        print(f"[eval] runtime error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
