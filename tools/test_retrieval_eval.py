"""Unit tests for tools/eval/retrieval_eval.py (metrics + golden set + fixtures).

Pure standard library on purpose: must run under
``python -m unittest discover -s tools -p "test_*.py"`` without backend dependencies.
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


def _hit(
    doc: str,
    path: str,
    *,
    vector: float = 0.5,
    bm25: float = 1.0,
) -> dict[str, object]:
    return {
        "doc_name": doc,
        "heading_path": path,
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


class ExplainFilterTest(unittest.TestCase):
    def test_thresholds(self) -> None:
        self.assertTrue(ev.is_explain_eligible(_hit("A.md", "p", vector=0.10, bm25=0.01)))
        self.assertFalse(ev.is_explain_eligible(_hit("A.md", "p", vector=0.10, bm25=0.0)))
        self.assertFalse(ev.is_explain_eligible(_hit("A.md", "p", vector=0.27, bm25=0.0)))
        self.assertTrue(ev.is_explain_eligible(_hit("A.md", "p", vector=0.28, bm25=0.0)))

    def test_explain_view_preserves_order_and_drops_ineligible(self) -> None:
        hits = [
            _hit("A.md", "A › 1", vector=0.9, bm25=2.0),
            _hit("A.md", "A › 2", vector=0.05, bm25=0.0),
            _hit("A.md", "A › 3", vector=0.4, bm25=0.0),
        ]
        view = ev.explain_view(hits)
        self.assertEqual([h["heading_path"] for h in view], ["A › 1", "A › 3"])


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
        self.assertLessEqual(len(golden), 50)
        types = {q.type for q in golden}
        self.assertEqual(types, set(ev.QUERY_TYPES))
        for query in golden:
            if query.type == "single_hop":
                self.assertEqual(len(query.expected), 1, query.id)
            elif query.type == "multi_hop":
                self.assertGreaterEqual(len(query.expected), 2, query.id)
            else:
                self.assertEqual(query.expected, (), query.id)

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
    def test_explain_threshold_matches_backend_main(self) -> None:
        source = BACKEND_MAIN.read_text(encoding="utf-8")
        self.assertIn("h.bm25_score > 0.0 or h.vector_score >= 0.28", source)
        self.assertEqual(ev.EXPLAIN_BM25_THRESHOLD, 0.0)
        self.assertEqual(ev.EXPLAIN_VECTOR_THRESHOLD, 0.28)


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
