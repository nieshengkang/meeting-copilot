"""Unit tests for tools/eval/retrieval_eval.py (metrics + golden set + fixtures).

Standard library on purpose: ``python -m unittest discover -s tools -p "test_*.py"`` must
stay dependency-free. Tests that exercise the explain-path gate or the version metric need
the backend modules (``app.domain.kb.relevance`` / ``app.domain.kb.versioning``) and are
skipped when the backend dependencies are unavailable.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
EVAL_SCRIPT = TOOLS_DIR / "eval" / "retrieval_eval.py"
FIXTURES_DIR = TOOLS_DIR / "eval" / "fixtures"
GOLDEN_PATH = TOOLS_DIR / "eval" / "golden_set.jsonl"
BACKEND_MAIN = REPO_ROOT / "backend" / "app" / "main.py"

from eval import retrieval_eval as ev  # noqa: E402


def _backend_available() -> bool:
    try:
        ev._backend_module("relevance")
        ev._backend_module("versioning")
    except Exception:  # pragma: no cover - environment without backend deps
        return False
    return True


BACKEND_AVAILABLE = _backend_available()
requires_backend = unittest.skipUnless(
    BACKEND_AVAILABLE, "backend dependencies (jieba / rank_bm25) unavailable"
)


def _hit(
    doc: str,
    path: str,
    *,
    vector: float = 0.5,
    bm25: float = 1.0,
    content: str = "",
    version: str = "",
) -> dict[str, object]:
    return {
        "doc_name": doc,
        "heading_path": path,
        "content": content,
        "version": version,
        "score": 0.03,
        "vector_score": vector,
        "bm25_score": bm25,
    }


def _query(
    qid: str,
    qtype: str,
    expected: tuple[tuple[str, str], ...],
) -> ev.GoldenQuery:
    return ev.GoldenQuery(
        id=qid,
        type=qtype,
        query=f"query {qid}",
        expected=tuple(ev.ExpectedTarget(doc=d, heading_path=p) for d, p in expected),
    )


class HitMatchingTest(unittest.TestCase):
    def test_requires_same_document(self) -> None:
        target = ev.ExpectedTarget(doc="A.md", heading_path="A › 1. 规则")
        self.assertFalse(ev.hit_matches(_hit("B.md", "A › 1. 规则"), target))

    def test_exact_and_deeper_subsection_match(self) -> None:
        target = ev.ExpectedTarget(doc="A.md", heading_path="A › 1. 规则")
        self.assertTrue(ev.hit_matches(_hit("A.md", "A › 1. 规则"), target))
        self.assertTrue(ev.hit_matches(_hit("A.md", "A › 1. 规则 › 1.1 细则"), target))

    def test_sibling_section_with_shared_prefix_does_not_match(self) -> None:
        target = ev.ExpectedTarget(doc="A.md", heading_path="A › 1. 规则")
        self.assertFalse(ev.hit_matches(_hit("A.md", "A › 1. 规则2"), target))
        self.assertFalse(ev.hit_matches(_hit("A.md", "A › 2. 规则"), target))

    def test_first_rank_returns_earliest_match(self) -> None:
        target = ev.ExpectedTarget(doc="A.md", heading_path="A › 1")
        hits = [_hit("B.md", "B › 1"), _hit("A.md", "A › 2"), _hit("A.md", "A › 1")]
        self.assertEqual(ev.first_rank(hits, target), 3)
        self.assertIsNone(ev.first_rank(hits[:1], target))


@requires_backend
class ExplainFilterTest(unittest.TestCase):
    """The gate is the backend CCR-016 rule; the eval only delegates to it."""

    def test_vector_branch_threshold(self) -> None:
        hit = _hit("A.md", "A › 1", vector=0.27, bm25=0.0, content="无关内容")
        self.assertFalse(ev.is_explain_eligible(hit, query="积分 过期 策略", max_bm25_score=0.0))
        hit["vector_score"] = 0.28
        self.assertTrue(ev.is_explain_eligible(hit, query="积分 过期 策略", max_bm25_score=0.0))

    def test_lexical_branch_requires_two_terms_and_score_ratio(self) -> None:
        query = "积分 过期 策略"
        self.assertEqual(len(ev._backend_module("relevance").extract_content_terms(query)), 3)
        strong = _hit("A.md", "A › 1", vector=0.10, bm25=1.0, content="积分过期策略说明")
        self.assertTrue(ev.is_explain_eligible(strong, query=query, max_bm25_score=1.0))
        one_term = _hit("A.md", "A › 1", vector=0.10, bm25=1.0, content="积分说明")
        self.assertFalse(ev.is_explain_eligible(one_term, query=query, max_bm25_score=1.0))
        below_ratio = _hit("A.md", "A › 1", vector=0.10, bm25=0.34, content="积分过期策略说明")
        self.assertFalse(ev.is_explain_eligible(below_ratio, query=query, max_bm25_score=1.0))
        below_ratio["bm25_score"] = 0.35
        self.assertTrue(ev.is_explain_eligible(below_ratio, query=query, max_bm25_score=1.0))
        no_candidates = _hit("A.md", "A › 1", vector=0.10, bm25=0.0, content="积分过期策略说明")
        self.assertFalse(ev.is_explain_eligible(no_candidates, query=query, max_bm25_score=0.0))

    def test_explain_view_preserves_order_and_drops_ineligible(self) -> None:
        hits = [
            _hit("A.md", "A › 1", vector=0.9, bm25=2.0, content="积分过期策略"),
            _hit("A.md", "A › 2", vector=0.05, bm25=0.0, content="无关"),
            _hit("A.md", "A › 3", vector=0.4, bm25=0.0, content="无关"),
        ]
        view = ev.explain_view(hits, query="积分 过期 策略")
        self.assertEqual([h["heading_path"] for h in view], ["A › 1", "A › 3"])

    def test_decisions_expose_cause_and_term_hits(self) -> None:
        hits = [
            _hit("A.md", "A › 1", vector=0.9, bm25=0.0, content="无关"),
            _hit("A.md", "A › 2", vector=0.1, bm25=2.0, content="积分过期策略"),
        ]
        decisions = ev.explain_decisions(hits, query="积分 过期 策略")
        self.assertEqual(
            [(d.effective, d.vector_pass, d.lexical_pass, d.term_hits) for d in decisions],
            [(True, True, False, 0), (True, False, True, 3)],
        )


@requires_backend
class MetricsTest(unittest.TestCase):
    def test_recall_counts_each_expected_target(self) -> None:
        query = _query("M", "multi_hop", (("A.md", "A › 1"), ("A.md", "A › 4")))
        hits = [
            _hit("A.md", "A › 1"),
            _hit("B.md", "B › 1"),
            _hit("B.md", "B › 2"),
            _hit("A.md", "A › 4"),
            _hit("B.md", "B › 3"),
        ]
        detail = ev.evaluate_query(query, hits)
        metrics = ev.aggregate([detail], "raw", ks=(1, 3, 5))
        self.assertEqual(metrics["recall@1"], 0.5)
        self.assertEqual(metrics["recall@3"], 0.5)
        self.assertEqual(metrics["recall@5"], 1.0)
        self.assertEqual(metrics["hit_rate@1"], 1.0)
        self.assertEqual(metrics["hit_rate@3"], 1.0)
        self.assertEqual(metrics["mrr"], 1.0)
        self.assertEqual(metrics["citation_coverage"], 1.0)

    def test_mrr_uses_first_relevant_rank(self) -> None:
        query = _query("S", "single_hop", (("A.md", "A › 2"),))
        hits = [_hit("B.md", "B › 1"), _hit("B.md", "B › 2"), _hit("A.md", "A › 2")]
        detail = ev.evaluate_query(query, hits)
        self.assertEqual(detail["first_rank"]["raw"], 3)
        self.assertAlmostEqual(detail["reciprocal_rank"]["raw"], 1 / 3, places=5)
        metrics = ev.aggregate([detail], "raw")
        self.assertEqual(metrics["recall@1"], 0.0)
        self.assertEqual(metrics["recall@3"], 1.0)
        self.assertEqual(metrics["hit_rate@1"], 0.0)
        self.assertAlmostEqual(metrics["mrr"], round(1 / 3, 4), places=4)

    def test_missing_target_scores_zero(self) -> None:
        query = _query("S", "single_hop", (("A.md", "A › 1"),))
        detail = ev.evaluate_query(query, [_hit("B.md", "B › 1")])
        metrics = ev.aggregate([detail], "raw")
        self.assertEqual(metrics["recall@5"], 0.0)
        self.assertEqual(metrics["mrr"], 0.0)
        self.assertEqual(metrics["citation_coverage"], 0.0)

    def test_explain_view_ranks_are_recomputed(self) -> None:
        query = _query("S", "single_hop", (("A.md", "A › 2"),))
        hits = [
            _hit("B.md", "B › 1", vector=0.9, bm25=3.0),
            _hit("A.md", "A › 2", vector=0.1, bm25=0.0),  # filtered out in explain view
            _hit("C.md", "C › 1", vector=0.5, bm25=1.0),
        ]
        detail = ev.evaluate_query(query, hits)
        self.assertEqual(detail["first_rank"]["raw"], 2)
        self.assertIsNone(detail["first_rank"]["explain"])
        self.assertEqual(detail["hits"][1]["explain_eligible"], False)
        self.assertEqual(detail["hits"][2]["explain_rank"], 2)
        self.assertTrue(detail["hits"][1]["relevant"])
        self.assertFalse(detail["hits"][0]["relevant"])

    def test_no_hit_queries_are_excluded_from_aggregates(self) -> None:
        no_hit = _query("N", "no_hit", ())
        detail = ev.evaluate_query(no_hit, [_hit("A.md", "A › 1", vector=0.9, bm25=2.0)])
        self.assertEqual(detail["expected"], [])
        self.assertIsNone(detail["first_rank"]["raw"])
        metrics = ev.aggregate([detail], "raw")
        self.assertEqual(metrics["count"], 0)
        self.assertEqual(metrics["recall@5"], 0.0)
        self.assertEqual(metrics["mrr"], 0.0)
        summary = ev.no_hit_summary([detail])
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["explain_leak_count"], 1)
        self.assertEqual(summary["leaked_ids"], ["N"])

    def test_no_hit_summary_splits_by_style(self) -> None:
        short = ev.evaluate_query(
            _query("N1", "no_hit", ()), [_hit("A.md", "A › 1", vector=0.9, bm25=2.0)]
        )
        transcript = ev.evaluate_query(
            ev.GoldenQuery(
                id="N2",
                type="no_hit",
                query="刚才运营同学讲，直播间里主播带货的佣金要按月结算，平台抽成比例和积分抵扣是不是要分开算？",
                expected=(),
                style="transcript",
            ),
            [_hit("A.md", "A › 1", vector=0.05, bm25=0.0, content="无关")],
        )
        self.assertEqual(short["style"], "short")
        self.assertEqual(transcript["style"], "transcript")
        summary = ev.no_hit_summary([short, transcript])
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["explain_leak_count"], 1)
        self.assertEqual(set(summary["by_style"]), {"short", "transcript"})
        self.assertEqual(summary["by_style"]["short"]["explain_leak_count"], 1)
        self.assertEqual(summary["by_style"]["short"]["vector_only_leak_count"], 1)
        self.assertEqual(summary["by_style"]["transcript"]["explain_leak_count"], 0)

    def test_mixed_details_only_aggregate_answerable(self) -> None:
        good = ev.evaluate_query(
            _query("S", "single_hop", (("A.md", "A › 1"),)),
            [_hit("A.md", "A › 1")],
        )
        bad = ev.evaluate_query(_query("N", "no_hit", ()), [_hit("A.md", "A › 1")])
        metrics = ev.aggregate([good, bad], "raw")
        self.assertEqual(metrics["count"], 1)
        self.assertEqual(metrics["recall@1"], 1.0)
        views = ev.summarize([good, bad])
        self.assertEqual(views["raw"]["answerable"]["count"], 1)
        self.assertEqual(views["raw"]["no_hit"]["count"], 1)
        self.assertIn("single_hop", views["raw"]["by_type"])
        self.assertNotIn("no_hit", views["raw"]["by_type"])

    def test_percentile_nearest_rank(self) -> None:
        self.assertEqual(ev._percentile([1, 2, 3, 4], 95), 4)
        self.assertEqual(ev._percentile(list(range(1, 41)), 95), 38)
        self.assertEqual(ev._percentile([], 95), 0)


class GoldenSetValidationTest(unittest.TestCase):
    def _write(self, tmp: str, lines: list[str]) -> Path:
        path = Path(tmp) / "golden.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_real_golden_set_schema_and_coverage(self) -> None:
        golden = ev.load_golden_set(GOLDEN_PATH)
        self.assertGreaterEqual(len(golden), 30)
        self.assertLessEqual(len(golden), 60)
        types = {q.type for q in golden}
        self.assertEqual(types, set(ev.QUERY_TYPES))
        for query in golden:
            self.assertIn(query.style, ev.STYLES, query.id)
            if query.type == "single_hop":
                self.assertEqual(len(query.expected), 1, query.id)
            elif query.type == "multi_hop":
                self.assertGreaterEqual(len(query.expected), 2, query.id)
            else:
                self.assertEqual(query.expected, (), query.id)
        # transcript-like no-hit utterances (H3): multi-sentence, 80~150 chars
        transcript = [q for q in golden if q.type == "no_hit" and q.style == "transcript"]
        self.assertGreaterEqual(len(transcript), 5)
        for query in transcript:
            self.assertGreaterEqual(len(query.query), 80, query.id)
            self.assertLessEqual(len(query.query), 150, query.id)

    def test_real_golden_set_matches_fixtures(self) -> None:
        golden = ev.load_golden_set(GOLDEN_PATH)
        self.assertEqual(ev.validate_golden_against_fixtures(golden, FIXTURES_DIR), [])

    def test_rejects_duplicate_ids(self) -> None:
        entry = {"id": "S01", "type": "single_hop", "query": "q", "expected": [{"doc": "a", "heading_path": "h"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [json.dumps(entry), json.dumps(entry)])
            with self.assertRaisesRegex(ev.GoldenSetError, "duplicate id"):
                ev.load_golden_set(path)

    def test_rejects_invalid_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [json.dumps({"id": "X", "type": "other", "query": "q", "expected": []})])
            with self.assertRaisesRegex(ev.GoldenSetError, "'type' must be one of"):
                ev.load_golden_set(path)

    def test_rejects_invalid_style(self) -> None:
        entry = {"id": "X", "type": "no_hit", "query": "q", "expected": [], "style": "long"}
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, [json.dumps(entry)])
            with self.assertRaisesRegex(ev.GoldenSetError, "'style' must be one of"):
                ev.load_golden_set(path)

    def test_rejects_wrong_expected_arity(self) -> None:
        two = [{"doc": "a", "heading_path": "h"}, {"doc": "b", "heading_path": "h2"}]
        with tempfile.TemporaryDirectory() as tmp:
            single = self._write(
                tmp, [json.dumps({"id": "S", "type": "single_hop", "query": "q", "expected": two})]
            )
            with self.assertRaisesRegex(ev.GoldenSetError, "exactly 1"):
                ev.load_golden_set(single)
            multi = self._write(
                tmp, [json.dumps({"id": "M", "type": "multi_hop", "query": "q", "expected": two[:1]})]
            )
            with self.assertRaisesRegex(ev.GoldenSetError, ">= 2"):
                ev.load_golden_set(multi)
            no_hit = self._write(
                tmp, [json.dumps({"id": "N", "type": "no_hit", "query": "q", "expected": two[:1]})]
            )
            with self.assertRaisesRegex(ev.GoldenSetError, "empty 'expected'"):
                ev.load_golden_set(no_hit)

    def test_rejects_invalid_json_and_empty_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = self._write(tmp, ["{not json}"])
            with self.assertRaisesRegex(ev.GoldenSetError, "invalid JSON"):
                ev.load_golden_set(bad)
            empty = self._write(tmp, [""])
            with self.assertRaisesRegex(ev.GoldenSetError, "empty"):
                ev.load_golden_set(empty)
            with self.assertRaisesRegex(ev.GoldenSetError, "not found"):
                ev.load_golden_set(Path(tmp) / "missing.jsonl")

    def test_validate_reports_missing_doc_and_heading(self) -> None:
        golden = [
            _query("S1", "single_hop", (("不存在的文档.md", "X › 1"),)),
            _query("S2", "single_hop", (("积分体系-PRD-V1.0.md", "积分体系 PRD V1.0 › 9. 不存在"),)),
        ]
        errors = ev.validate_golden_against_fixtures(golden, FIXTURES_DIR)
        self.assertEqual(len(errors), 2)
        self.assertIn("not found in", errors[0])
        self.assertIn("heading_path", errors[1])


class FixturesTest(unittest.TestCase):
    def test_fixture_count_and_synthetic_marker(self) -> None:
        files = sorted(FIXTURES_DIR.glob("*.md"))
        self.assertGreaterEqual(len(files), 12)
        for path in files:
            text = path.read_text(encoding="utf-8")
            self.assertIn(ev.SYNTHETIC_MARKER, text, path.name)
            self.assertTrue(text.lstrip().startswith("# "), path.name)

    def test_multi_version_tables_and_heading_hierarchy(self) -> None:
        files = sorted(FIXTURES_DIR.glob("*.md"))
        stems: dict[str, int] = {}
        table_docs = 0
        for path in files:
            stem = path.stem.rsplit("-V", 1)[0]
            stems[stem] = stems.get(stem, 0) + 1
            text = path.read_text(encoding="utf-8")
            if "\n| ---" in text:
                table_docs += 1
            levels = {
                len(line.split(" ", 1)[0])
                for line in text.splitlines()
                if line.startswith("#")
            }
            self.assertGreaterEqual(len(levels), 3, f"{path.name} should use H1/H2/H3")
        self.assertGreaterEqual(sum(1 for count in stems.values() if count >= 2), 3)
        self.assertGreaterEqual(table_docs, 3)

    def test_heading_path_parser_ignores_fenced_code(self) -> None:
        text = "# T\n\n## 1. A\n\n```md\n# not a heading\n```\n\n### 1.1 B\n"
        paths = ev.parse_fixture_heading_paths(text)
        self.assertIn("T", paths)
        self.assertIn("T › 1. A", paths)
        self.assertIn("T › 1. A › 1.1 B", paths)
        self.assertNotIn("not a heading", paths)
        self.assertNotIn("T › not a heading", paths)


class BackendMirrorTest(unittest.TestCase):
    @unittest.skipUnless(BACKEND_MAIN.is_file(), "backend/app/main.py not present")
    def test_main_uses_relevance_gate_and_not_the_old_inline_filter(self) -> None:
        source = BACKEND_MAIN.read_text(encoding="utf-8")
        self.assertIn("select_effective_hits(query, search_res.hits)", source)
        self.assertNotIn("h.bm25_score > 0.0 or h.vector_score >= 0.28", source)

    @unittest.skipUnless(BACKEND_MAIN.is_file(), "backend/app/main.py not present")
    def test_eval_has_no_threshold_constants_of_its_own(self) -> None:
        self.assertFalse(hasattr(ev, "EXPLAIN_BM25_THRESHOLD"))
        self.assertFalse(hasattr(ev, "EXPLAIN_VECTOR_THRESHOLD"))

    @requires_backend
    def test_eval_delegates_to_backend_relevance(self) -> None:
        relevance = ev._backend_module("relevance")
        self.assertEqual(relevance.VECTOR_THRESHOLD, 0.28)
        self.assertEqual(relevance.MIN_TERM_HITS, 2)
        self.assertEqual(relevance.TERM_HIT_RATIO, 0.25)
        self.assertEqual(relevance.BM25_RATIO, 0.35)
        hit = _hit("A.md", "A › 1", vector=0.10, bm25=1.0, content="积分过期策略")
        terms = relevance.extract_content_terms("积分 过期 策略")
        expected = relevance.is_effective_hit(
            terms=terms,
            text="A › 1 积分过期策略",
            bm25_score=1.0,
            vector_score=0.10,
            max_bm25_score=1.0,
        )
        self.assertTrue(expected)
        self.assertEqual(ev.is_explain_eligible(hit, query="积分 过期 策略", max_bm25_score=1.0), expected)


@requires_backend
class VersionMetricTest(unittest.TestCase):
    def test_top1_version_match_and_first_rank(self) -> None:
        query = ev.GoldenQuery(
            id="S",
            type="single_hop",
            query="积分过期规则",
            expected=(ev.ExpectedTarget(doc="积分体系-PRD-V2.0.md", heading_path="积分体系 › 2.2"),),
        )
        hits = [
            _hit("积分体系-PRD-V3.0.md", "积分体系 › 2.2", content="积分过期规则", version="V3.0"),
            _hit("积分体系-PRD-V2.0.md", "积分体系 › 2.2", content="积分过期规则", version="V2.0"),
        ]
        detail = ev.evaluate_query(query, hits)
        self.assertFalse(detail["version"]["top1_matches"]["raw"])
        self.assertEqual(detail["version"]["first_rank"]["raw"], 2)
        metrics = ev.aggregate([detail], "raw")
        self.assertEqual(metrics["version_count"], 1)
        self.assertEqual(metrics["version_hit@1"], 0.0)

        swapped = ev.evaluate_query(query, list(reversed(hits)))
        self.assertTrue(swapped["version"]["top1_matches"]["raw"])
        self.assertEqual(ev.aggregate([swapped], "raw")["version_hit@1"], 1.0)

    def test_queries_without_expected_version_are_excluded(self) -> None:
        detail = ev.evaluate_query(_query("S", "single_hop", (("A.md", "A › 1"),)), [_hit("A.md", "A › 1")])
        self.assertIsNone(detail["version"]["top1_matches"]["raw"])
        metrics = ev.aggregate([detail], "raw")
        self.assertEqual(metrics["version_count"], 0)
        self.assertEqual(metrics["version_hit@1"], 0.0)

    def test_explicit_query_versions_are_reported(self) -> None:
        detail = ev.evaluate_query(
            _query("S", "single_hop", (("A.md", "A › 1"),)), [_hit("A.md", "A › 1")]
        )
        self.assertEqual(detail["version"]["explicit_query_versions"], [])
        query = ev.GoldenQuery(
            id="S2",
            type="single_hop",
            query="V2.0 的规则是什么",
            expected=(ev.ExpectedTarget(doc="A.md", heading_path="A › 1"),),
        )
        detail2 = ev.evaluate_query(query, [_hit("A.md", "A › 1")])
        self.assertEqual(detail2["version"]["explicit_query_versions"], ["2.0"])


@requires_backend
class ReportRenderingTest(unittest.TestCase):
    def test_render_markdown_contains_key_sections(self) -> None:
        good = ev.evaluate_query(
            _query("S01", "single_hop", (("A.md", "A › 1"),)),
            [_hit("A.md", "A › 1")],
        )
        no_hit = ev.evaluate_query(_query("N01", "no_hit", ()), [_hit("A.md", "A › 1")])
        details = [good, no_hit]
        report = {
            "generated_at": "2026-12-12T00:00:00Z",
            "ks": list(ev.KS),
            "top_k": 5,
            "embedding": {"mode": "mock", "provider": "mock", "model": "mock-embed", "is_mock": True},
            "corpus": {"fixtures_dir": "tools/eval/fixtures", "document_count": 14, "chunk_count": 100},
            "golden_set": {"total": 2, "by_type": {"single_hop": 1, "multi_hop": 0, "no_hit": 1}},
            "latency_ms": {"mean": 1.0, "p95": 2},
            "views": ev.summarize(details),
            "details": details,
        }
        markdown = ev.render_markdown(report)
        self.assertIn("Anti-Fake", markdown)
        self.assertIn("recall@5", markdown)
        self.assertIn("无命中类", markdown)
        self.assertIn("S01", markdown)
        self.assertIn("N01", markdown)
        self.assertIn("（无命中类）", markdown)


class CliTest(unittest.TestCase):
    def _run(self, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        run_env = dict(os.environ if env is None else env)
        # Deterministic child stdout encoding regardless of the host console code page.
        run_env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, str(EVAL_SCRIPT), *args],
            cwd=str(REPO_ROOT),
            env=run_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
        )

    def test_validate_only_passes_on_real_files(self) -> None:
        proc = self._run(["--validate-only"])
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("golden set OK", proc.stdout)

    def test_openai_mode_without_env_exits_2_and_never_falls_back(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MC_EVAL_")}
        proc = self._run(["--embedding", "openai"], env=env)
        self.assertEqual(proc.returncode, 2, msg=proc.stdout + proc.stderr)
        self.assertIn("MC_EVAL_EMBEDDING_API_KEY", proc.stderr)
        self.assertNotIn("reports written", proc.stdout)

    def test_invalid_top_k_is_rejected(self) -> None:
        proc = self._run(["--top-k", "0", "--validate-only"])
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
