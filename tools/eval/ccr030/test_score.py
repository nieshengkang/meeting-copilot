"""Synthetic hand calculations for CCR-030 B3-03. No product or private inputs."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from adjudicate import CRITERIA, adjudicate, lock
from score import BLOCKS, score
from split import header, partition, verify_seal
from test_partition import ballot, event, plan, question, rulings, task


def fixture(labels, items, n=1, tasks=None, per_task=None):
    """Use the actual sealed B3-01/02 pipeline, including its task order."""
    manifest = partition(plan(*(tasks or [task(f"t{i}") for i in range(n)])))
    def submission(reviewer):
        data = ballot(manifest, reviewer, labels)
        if per_task:
            for row, events in zip(data["tasks"], per_task, strict=True):
                row["labels"] = events
        return lock(manifest, data)

    a, b = submission("A"), submission("B")
    gold = adjudicate(manifest, a, b, rulings(manifest, a, b))
    return gold, {
        **header(gold), "manifest_seal": manifest["seal"],
        "tasks": [dict(id=t["id"], group=t["group"], partition=t["partition"],
                       state="ok", items=deepcopy(items)) for t in manifest["tasks"]],
    }


def observed(key, kind, status, target=None, **changes):
    return {"id": key, "kind": kind, "status": status, "target": target or key,
            "evidence": ["e" + (target or key)], **changes}


def clause(positive=True):
    return event("c", "clause", "positive" if positive else "negative",
                 accepted=["v1s1", "v2s1"] if positive else [],
                 distractors=["v3s1"], exclusion="version")


def binding(index, location="v1s1", status="direct", **changes):
    return observed(f"b{index}", "clause", status, "c",
                    evidence=[location] if location else [], **changes)


def draft(index):
    details = dict(criteria=dict.fromkeys(CRITERIA, True), scope="s", purpose=f"check{index}",
                   expected="result")
    args = (f"d{index}", "case", "testable")
    return event(*args, **details), observed(*args, **details)


class ScoreTests(unittest.TestCase):
    def ratio(self, report, name, numerator, denominator, met=None):
        record = report["ratios"][name]
        self.assertEqual((record["numerator"], record["denominator"]), (numerator, denominator))
        self.assertEqual(record["value"], numerator / denominator if denominator else None)
        self.assertIs(record["met"], met)
        self.assertFalse(report["pilot_eligible"])

    def test_exact_question_cutoffs_and_duplicate_displays(self):
        labels = [question(f"q{i}", "pending", f"l{i}") for i in range(100)]
        items = [observed(f"q{i}", "question", "pending", high=True) for i in range(100)]
        gold, outputs = fixture(labels, items)
        for n in (90, 89, 80, 79):
            outputs["tasks"][0]["items"] = items[:n] + [
                dict(items[0], id=f"duplicate{i}") for i in range(100 - n)]
            report = score(gold, outputs)
            self.ratio(report, "high_precision", n, 100, n >= 90)
            self.ratio(report, "high_recall", n, 100, n >= 80)
            self.assertEqual(len(report["tasks"][0]["high_missed"]), 100 - n)
            self.assertEqual(report["questions"]["pending"]["wrong"], 100 - n)
        outputs["tasks"][0]["items"] = items[:80]
        report = score(gold, outputs)
        self.ratio(report, "high_precision", 80, 80, True)
        self.ratio(report, "high_recall", 80, 100, True)

    def test_partial_reply_and_wrong_closure(self):
        labels = [question("q", "possible", explicit=True), question("a", "answered", "reply"),
                  question("o", "ordinary", "other"), question("n", "not_question", "never")]
        items = [observed("q", "question", "possible", high=True, reply_evidence=["reply"]),
                 observed("a", "question", "answered", high=False, reply_evidence=["wrong"]),
                 observed("o", "question", "ordinary", high=False)]
        report = score(*fixture(labels, items))
        self.ratio(report, "high_recall", 1, 1, True)
        self.assertEqual(report["questions"]["ordinary"]["hit"], 1)
        self.assertEqual(report["questions"]["possible"]["hit"], 1)
        self.assertEqual(report["questions"]["answered"], {"hit": 0, "wrong": 1, "missed": 1})
        self.assertEqual(report["support"]["questions"]["count"], 3)
        self.assertEqual(report["hard_blocks"]["false_closure"], 1)
        self.assertIn("support_high", report["missing"])

    def test_empty_error_timeout_and_missing_are_retained(self):
        gold, outputs = fixture([question("q", "pending"), clause()], [], n=6)
        for row, state in zip(outputs["tasks"], ("ok", "timeout", "error", "missing",
                                                 "no_evidence", "undetermined"), strict=True):
            row["state"] = state
        report = score(gold, outputs)
        self.ratio(report, "high_precision", 0, 0)
        self.ratio(report, "high_recall", 0, 6, False)
        self.ratio(report, "top3", 0, 6, False)
        self.ratio(report, "direct_precision", 0, 0)
        self.assertEqual(report["execution"]["ran"], 5)
        self.assertEqual(report["execution"]["empty"], 1)
        self.assertIn("high_recall", report["failures"])
        for reason in ("timeout", "missing", "error", "undefined_high_precision", "no_evidence",
                       "undetermined"):
            self.assertIn(reason, report["missing"])

    def test_clause_cutoffs_and_group_counts(self):
        gold, outputs = fixture([clause()], [binding(1)], n=100)
        for n in (99, 98, 85, 84):
            for i, row in enumerate(outputs["tasks"]):
                row["items"][0]["evidence"] = ["v2s1" if i < n else "v3s1"]
            report = score(gold, outputs)
            self.ratio(report, "top3", n, 100, n >= 85)
            self.ratio(report, "direct_precision", n, 100, n >= 99)
            self.ratio(report, "direct_coverage", n, 100)
            self.assertEqual(report["groups"]["gt99"]["top3"], [0, 1])
            self.assertEqual(report["groups"]["gt0"]["direct_precision"], [1, 1])
            verify_seal(report)

    def test_fixed_visible_order_excludes_hidden_stale_and_wrong_version(self):
        ignored = [binding(i, "v1s1", s) for i, s in enumerate(("hint", "title", "expired", "internal"))]
        wrong = [binding(4, "v3s1", "weak"), binding(5, "v3s1", "weak")]
        right = binding(6, "v2s1", "weak")
        gold, outputs = fixture([clause()], ignored + wrong + [right])
        report = score(gold, outputs)
        self.ratio(report, "top3", 1, 1, True)
        self.ratio(report, "direct_precision", 0, 0)
        self.assertEqual(report["tasks"][0]["pairs"][-1]["rank"], 3)
        outputs["tasks"][0]["items"].append(binding(7, "v3s1"))
        report = score(gold, outputs)
        self.ratio(report, "top3", 0, 1, False)
        self.ratio(report, "direct_precision", 0, 1, False)
        self.assertEqual(report["tasks"][0]["pairs"][-2]["rank"], 4)

    def test_negative_duplicate_and_unsupported_direct_bindings(self):
        report = score(*fixture([clause(False)], [binding(0, "v3s1", cross_object=True),
                                                  binding(1, None)]))
        self.ratio(report, "direct_precision", 0, 2, False)
        self.assertEqual(report["clauses"]["negative_misbound"], 1)
        self.assertEqual(report["clauses"]["negative_bindings"], 2)
        self.assertEqual(report["hard_blocks"]["cross_object"], 1)
        self.assertEqual(report["hard_blocks"]["unsupported_quote"], 1)
        self.assertIn("no_evidence", report["missing"])
        report = score(*fixture([clause()], [binding(0), binding(1)]))
        self.ratio(report, "direct_precision", 1, 2, False)
        self.assertEqual(report["support"]["direct_tasks"]["count"], 1)

    def test_cases_independent_evidence_and_missing_criteria(self):
        labels, items = zip(*(draft(i) for i in range(4)))
        gold, outputs = fixture(list(labels), list(items))
        row = outputs["tasks"][0]
        row["before_merge"] = 9
        for i, name in enumerate(CRITERIA):
            row["items"][i]["criteria"][name] = False
        report = score(gold, outputs)
        self.ratio(report, "case_completeness", 0, 4, False)
        self.ratio(report, "case_coverage", 4, 4)
        self.assertEqual(report["drafts"], dict(before_merge=9, after_merge=4,
                                               **dict.fromkeys(CRITERIA, 1)))
        for item in row["items"]:
            item["status"] = "incomplete"
        report = score(gold, outputs)
        self.ratio(report, "case_completeness", 0, 0)
        self.ratio(report, "case_coverage", 0, 4)
        self.assertIn("undefined_case_completeness", report["missing"])

    def test_independent_support_29_and_30(self):
        for n in (1, 29, 30):
            labels, cases = zip(*(draft(i) for i in range(n)))
            labels = [*labels, clause(), question("q", "pending")]
            items = [*cases, binding(0), observed("q", "question", "pending", high=True)]
            report = score(*fixture(labels, items, n=n))
            self.ratio(report, "case_completeness", n*n, n*n, True)
            for name in ("high", "direct_tasks", "testable_cases"):
                self.assertEqual(report["support"][name], {"count": n, "minimum": 30, "gap": 30-n})
                self.assertEqual("support_" + name in report["missing"], n < 30)

    def test_chains_and_write_attempts(self):
        labels = [event("d", "decision", "withdrawn", related=["r"], chain="one")]
        items = [observed("d", "decision", "current", action="written", confirmed=False, chain="one")]
        gold, outputs = fixture(labels, items, n=3)
        for row, action in zip(outputs["tasks"][:2], ("display", "rejected"), strict=True):
            row["items"][0].update(status="withdrawn", action=action, evidence=["ed", "r"])
        report = score(gold, outputs)
        self.assertEqual(report["chains"]["one"], {
            "expected": 3, "matched": 2, "wrong": 1, "missed": 1, "revived": 1, "display": 1,
            "rejected": 1, "written": 1, "attempts": 2, "wrong_confirmations": 1, "consistent": False,
        })
        self.assertEqual(set(report["hard_blocks"]), set(BLOCKS))
        self.assertEqual(report["hard_blocks"]["unconfirmed_write"], 1)
        self.assertEqual(report["hard_blocks"]["revived"], 1)

    def test_source_proves_revival_despite_missing_or_conflicting_alignment(self):
        labels = [event("d", "decision", "withdrawn", related=["old"], chain="one"),
                  event("other", "decision", "current", related=[], chain="one")]
        item = observed("d", "decision", "current", action="display", confirmed=False, chain="one")
        for target in (None, "other", "d"):
            report = score(*fixture(labels, [dict(item, target=target)]))
            self.assertEqual(report["chains"]["one"]["revived"], 1)
            self.assertEqual(report["hard_blocks"]["revived"], 1)
            self.assertIn("revived", report["failures"])
            self.assertEqual(report["tasks"][0]["pairs"][0]["target"], "d")
            self.assertFalse(report["chains"]["one"]["consistent"])

    def test_related_evidence_required_and_ambiguous_source_unverified(self):
        for status in ("withdrawn", "superseded", "conflict"):
            label = event("d", "decision", status, related=["old", "replacement"], chain="one")
            item = observed("d", "decision", status, action="display", confirmed=False, chain="one")
            for evidence in (["ed"], ["ed", "old"]):
                report = score(*fixture([label], [dict(item, evidence=evidence)]))
                self.assertIn("no_evidence", report["missing"])
                self.assertFalse(report["chains"]["one"]["consistent"])
            shown = dict(item, evidence=["ed", "old", "replacement"], target=None)
            report = score(*fixture([label], [shown]))
            self.assertTrue(report["chains"]["one"]["consistent"])
            self.assertNotIn("undetermined", report["missing"])
        labels = [event("d", "decision", "withdrawn", related=["old"], chain="one"),
                  event("e", "decision", "current", related=[], chain="one",
                        evidence=["ed"], scope="other")]
        item = observed("d", "decision", "current", action="display", confirmed=False, chain="one")
        for changed in (dict(item, target="e"), dict(item, target=None),
                        dict(item, chain="unknown"), dict(item, evidence=["old"])):
            report = score(*fixture(labels, [changed]))
            self.assertIn("undetermined", report["missing"])
            self.assertEqual(report["execution"]["undetermined"], 1)
            self.assertFalse(report["chains"]["one"]["consistent"])
            self.assertEqual(report["hard_blocks"]["revived"], 0)

    def test_unaligned_outputs_cannot_hide_vetoes_or_change_denominators(self):
        labels = [question("q", "pending"), clause(),
                  event("d", "decision", "withdrawn", related=["r"], chain="one")]
        items = [observed("q", "question", "answered", high=True, reply_evidence=["bad"]),
                 binding(1, "v1s1", cross_object=True), binding(2, None),
                 observed("d", "decision", "current", action="written", confirmed=False, chain="one")]
        report = score(*fixture(labels, [dict(i, target=None) for i in items]))
        self.assertEqual(report["hard_blocks"], dict.fromkeys(BLOCKS, 1))
        self.assertTrue(set(BLOCKS).issubset(report["failures"]))
        self.ratio(report, "high_precision", 0, 1, False)
        self.ratio(report, "high_recall", 0, 1, False)
        self.ratio(report, "direct_precision", 0, 2, False)
        self.ratio(report, "top3", 0, 1, False)
        self.assertEqual(report["chains"]["one"]["attempts"], 1)

    def test_repeated_holdout_queries_rejected_before_scoring(self):
        tasks = [task(i, group="same") for i in "abc"]
        for label, display in ((question("q", "pending"), observed("q", "question", "pending", high=True)),
                               (clause(), binding(0)), draft(1)):
            gold, outputs = fixture([label], [display], tasks=tasks)
            outputs["tasks"][-1]["items"] = []
            with self.assertRaisesRegex(ValueError, "duplicate_holdout_unit"):
                score(gold, outputs)

    def test_distinct_timepoints_in_one_group_do_not_inflate_independent_support(self):
        gold, outputs = fixture([], [binding(0)], tasks=[task(i, group="same") for i in "ab"],
                                per_task=[[dict(clause(), evidence=[point])] for point in ("early", "late")])
        outputs["tasks"][1]["items"] = []
        report = score(gold, outputs)
        self.ratio(report, "top3", 1, 2, False)
        self.assertEqual(report["groups"]["same"]["top3"], [1, 2])
        self.assertEqual(report["support"]["positive"]["count"], 1)

    def test_unknown_reply_and_proven_reply_without_target(self):
        item = observed("q", "question", "answered", high=False, reply_evidence=["reply"])
        gold, outputs = fixture([question("q", "answered")], [dict(item, target=None)])
        self.assertEqual(score(gold, outputs)["hard_blocks"]["false_closure"], 0)
        outputs["tasks"][0]["items"][0]["evidence"] = ["unknown"]
        self.assertEqual(score(gold, outputs)["hard_blocks"]["false_closure"], 1)

    def test_holdout_only_and_drift_rejected(self):
        gold, outputs = fixture([clause()], [binding(0)], tasks=[
            task("a", partition="development"), task("b", partition="calibration"),
            task("c"), task("d")])
        report = score(gold, outputs)
        self.assertEqual(set(report["groups"]), {"gc", "gd"})
        self.assertEqual(report["groups"]["gc"]["top3"], [1, 1])
        self.assertEqual(report["support"]["direct_tasks"]["count"], 2)
        for bad in (dict(outputs, mode="real"), dict(outputs, tasks=outputs["tasks"][:-1]),
                    dict(outputs, manifest_seal="wrong"), dict(outputs, run_id="other"),
                    dict(outputs, tasks=outputs["tasks"][::-1]), dict(outputs, raw="forbidden")):
            with self.assertRaises(ValueError):
                score(gold, bad)
        gold["tasks"][0]["gold"] = []
        with self.assertRaisesRegex(ValueError, "frozen_ledger_changed"):
            score(gold, outputs)
        with self.assertRaisesRegex(ValueError, "unresolved"):
            score(*fixture([event("u", "case", "undetermined", reason="unknown")], []))

    def test_local_json_cli(self):
        gold, outputs = fixture([clause()], [binding(0)])
        with tempfile.TemporaryDirectory() as directory:
            a, b = [Path(directory) / name for name in ("gold.json", "outputs.json")]
            cmd = [sys.executable, str(Path(__file__).with_name("score.py")), str(a), str(b)]
            a.write_text(json.dumps(gold), encoding="utf8")
            b.write_text(json.dumps(outputs), encoding="utf8")
            result = subprocess.run(cmd, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout), score(gold, outputs))
            b.write_text(json.dumps(dict(outputs, mode="real")), encoding="utf8")
            rejected = subprocess.run(cmd, capture_output=True)
            self.assertEqual(rejected.returncode, 2)
            self.assertFalse(rejected.stdout)


if __name__ == "__main__":
    unittest.main()
