"""Offline synthetic fixtures for CCR-030 B3-01 and B3-02."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from adjudicate import CRITERIA, SCOPE, adjudicate, lock
from split import FREEZE, PERMISSIONS, REAL_MINIMUM, header, partition, verify_seal


def task(key, **changes):
    return {
        "id": key, "group": "g" + key, "partition": "holdout", "stratum": "s", "reason": "eligible",
        "meetings": ["m" + key], "chains": [], "documents": [], "questions": [],
        "diagnosed": False, "exposed": False, "permissions": dict.fromkeys(PERMISSIONS, True),
        "revoked": False, **changes,
    }


def plan(*tasks, links=None):
    return {
        "schema": "ccr030/1", "mode": "synthetic", "run_id": "sample",
        "freeze": {k:k for k in FREEZE}, "gold_roles": ["A","B","C"],
        "task_count": len(tasks), "tasks": list(tasks), "links": links or [],
    }


def event(key, kind, status, **changes):
    return {
        "id": key, "kind": kind, "status": status, "evidence": ["e" + key],
        **{name: "a" + name for name in SCOPE}, **changes,
    }


def question(key, status, lifecycle="l", **changes):
    return event(key, "question", status, **{
        "lifecycle": lifecycle, "explicit": status == "pending",
        "reply_evidence": ["reply"] if status in ("possible", "answered") else [], **changes,
    })


def ballot(manifest, reviewer, events):
    return {
        **header(manifest), "reviewer": reviewer, "manifest_seal": manifest["seal"],
        "blind": True, "independent": True,
        "tasks": [dict(id=t["id"], group=t["group"], labels=events) for t in manifest["tasks"]],
    }


def rulings(manifest, first, second, *answers):
    return {
        **header(manifest), "reviewer": "C", "manifest_seal": manifest["seal"], "blind": True,
        "initial_seals": [first["seal"], second["seal"]],
        "tasks": [dict(id=t["id"], group=t["group"], rulings=list(answers)) for t in manifest["tasks"]],
    }


class PartitionTests(unittest.TestCase):
    def test_connected_components_and_known_examples(self):
        data = plan(
            task("a", diagnosed=True),
            task("b", meetings=["ma"], documents=[{"family": "d", "version": "v1"}]),
            task("c", documents=[{"family": "d", "version": "v2"}], questions=["q"]),
            task("d", questions=["q"]),
            task("e", chains=["chain"]),
            task("f", chains=["chain"]),
            task("unrelated"),
            links=[{"left": "d", "right": "e", "same_family": True}],
        )
        with self.assertRaisesRegex(ValueError, "development_only"):
            partition(data)
        for row in data["tasks"][:-1]:
            row["partition"] = "development"
        result = partition(data)
        self.assertEqual([t["group"] for t in result["tasks"]], ["ga"] * 6 + ["gunrelated"])
        for place in ("calibration", "holdout"):
            data["tasks"][5]["partition"] = place
            with self.assertRaisesRegex(ValueError, "contamination"):
                partition(data)
        data["links"][0]["same_family"] = None
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            partition(data)

    def test_duplicate_and_unauthorized_inputs(self):
        for invalid in (
            plan(task("a"), task("a")), plan(task("a", text="not-allowed")),
            dict(plan(task("a")), task_count=2), dict(plan(task("a")), mode="real"),
            plan(task("a", exposed=True)), plan(task("a", meetings=["a", "a"])),
            plan(task("a", meetings=["../example"])), plan(task("a", group="")),
        ):
            with self.assertRaises(ValueError):
                partition(invalid)
        for role in PERMISSIONS:
            permissions = dict.fromkeys(PERMISSIONS, True)
            permissions[role] = False
            with self.assertRaisesRegex(ValueError, "permission_missing"):
                partition(plan(task("a", permissions=permissions)))

    def test_revocation_blocks_whole_group_and_previously_frozen_answer(self):
        data = plan(task("a"), task("b", meetings=["ma"]), task("c"))
        before = partition(data)
        submitted = ballot(before, "A", [])
        data["tasks"][1]["revoked"] = True
        after = partition(data)
        self.assertEqual([t["enabled"] for t in after["tasks"]], [False, False, True])
        self.assertEqual(after["summary"]["revoked_groups"], 1)
        with self.assertRaisesRegex(ValueError, "revoked_selection"):
            lock(after, submitted)

    def test_synthetic_counts_cannot_satisfy_real_minimum(self):
        groups = [task(f"t{i}", meetings=[f"m{i}", f"n{i}"], chains=[f"c{i}"]) for i in range(30)]
        groups.append(task("overlap", meetings=["m0", "n0"], chains=["extra"]))
        summary = partition(plan(*groups))["summary"]
        self.assertEqual(summary["synthetic_holdout"], {"meetings": 60, "chains": 30})
        self.assertEqual(summary["real_gaps"], REAL_MINIMUM)
        self.assertFalse(any(summary["real_counts"].values()))


class AdjudicationTests(unittest.TestCase):
    def setUp(self):
        self.manifest = partition(plan(task("a")))

    def pair(self, left, right):
        a = lock(self.manifest, ballot(self.manifest, "A", left))
        b = lock(self.manifest, ballot(self.manifest, "B", right))
        return a, b

    def test_lifecycles_and_equivalent_exact_sources(self):
        labels = [
            question("q1", "pending"), question("q2", "ordinary"), question("q3", "answered"),
            question("q4", "pending", "reopened"), question("q5", "possible", "reopened"),
            question("q6", "ordinary", "other"),
            event("clause", "clause", "positive", accepted=["v2p9", "v1p3"],
                  distractors=["v3p1"], exclusion="time"),
            event("decision", "decision", "withdrawn", related=["withdrawal"], chain="chain"),
            event("case", "case", "testable", criteria=dict.fromkeys(CRITERIA, True),
                  purpose="p", expected="r"),
        ]
        other = deepcopy(labels)
        other[6]["accepted"].reverse()
        a, b = self.pair(labels, other)
        out = adjudicate(self.manifest, a, b, rulings(self.manifest, a, b))
        verify_seal(out)
        gold = {e["id"]: e for e in out["tasks"][0]["gold"]}
        self.assertEqual(gold["q1"]["evidence"], ["eq1", "eq2", "eq3"])
        self.assertFalse(gold["q1"]["high"])
        self.assertTrue(gold["q4"]["high"])
        self.assertEqual(gold["q4"]["status"], "possible")
        self.assertFalse(gold["q6"]["high"])
        self.assertEqual(gold["clause"]["accepted"], ["v1p3", "v2p9"])
        self.assertEqual(out["summary"]["classification_agreement"], 1.0)
        self.assertTrue(out["summary"]["ready_for_scoring"])

    def test_discovery_classification_disputes_and_unknown(self):
        left = [question("q", "pending"), question("extra", "ordinary", "x")]
        right = [question("q", "ordinary"), question("partial", "possible", "p")]
        a, b = self.pair(left, right)
        answers = [
            {"id": "q", "reason": "explicit", "answer": left[0]},
            {"id": "extra", "reason": "not_event", "answer": None},
            {"id": "partial", "reason": "ambiguous", "answer":
                event("partial", "question", "undetermined", reason="insufficient", evidence=[])},
        ]
        with self.assertRaisesRegex(ValueError, "missing_ruling"):
            adjudicate(self.manifest, a, b, rulings(self.manifest, a, b, *answers[:-1]))
        out = adjudicate(self.manifest, a, b, rulings(self.manifest, a, b, *answers))
        stats = out["summary"]
        self.assertEqual((stats["missing_first"], stats["missing_second"], stats["discovered_both"]), (1, 1, 1))
        self.assertEqual(stats["classification_agreement"], 0)
        self.assertEqual((stats["ruled"], stats["excluded_non_events"], stats["unresolved"]), (3, 1, 1))
        self.assertFalse(stats["ready_for_scoring"])

    def test_role_separation_and_frozen_task_order(self):
        a, b = self.pair([], [])
        r = rulings(self.manifest, a, b)
        self.assertIsNone(adjudicate(self.manifest, a, b, r)["summary"]["classification_agreement"])
        for invalid in (dict(r, reviewer="A"), dict(r, blind=False), dict(r, run_id="other"),
                        dict(r, initial_seals=[]), dict(r, tasks=[]), dict(r, mode="real")):
            with self.assertRaises(ValueError):
                adjudicate(self.manifest, a, b, invalid)
        a["tasks"][0]["labels"].append(question("new", "pending"))
        with self.assertRaisesRegex(ValueError, "frozen_ledger_changed"):
            adjudicate(self.manifest, a, b, r)
        two = partition(plan(task("a"), task("b")))
        submitted = ballot(two, "A", [])
        submitted["tasks"].reverse()
        with self.assertRaisesRegex(ValueError, "wrong_task"):
            lock(two, submitted)

    def test_invalid_or_unblinded_ballot(self):
        negative = event("n", "clause", "negative", accepted=[], distractors=["similar"], exclusion="scope")
        lock(self.manifest, ballot(self.manifest, "A", [negative]))
        for labels in (
            [dict(negative, distractors=[])], [dict(negative, accepted=["similar"])],
            [negative, dict(negative, id="n2")], [question("q", "answered", reply_evidence=[])],
            [question("q", "answered"), question("q2", "pending")],
            [question("q", "pending", candidate_output=True)],
        ):
            with self.assertRaises(ValueError):
                lock(self.manifest, ballot(self.manifest, "A", labels))
        for extra in ({"product": "candidate"}, {"independent": False}, {"blind": False}):
            with self.assertRaises(ValueError):
                lock(self.manifest, dict(ballot(self.manifest, "A", []), **extra))

    def test_explicit_cli_roundtrip_and_private_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            def invoke(script, *args, ok=True):
                cmd = [sys.executable, str(Path(__file__).with_name(script))]
                for i, arg in enumerate(args):
                    if type(arg) is dict:
                        path = Path(tmp, f"input{i}.json")
                        path.write_text(json.dumps(arg), encoding="utf-8")
                        arg = str(path)
                    cmd.append(arg)
                run = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=15)
                self.assertEqual(run.returncode, 0 if ok else 2)
                if ok:
                    return json.loads(run.stdout)
                self.assertNotIn("SYNTHETIC_SENTINEL", run.stdout + run.stderr)

            m = invoke("split.py", plan(task("a")))
            a, b = [invoke("adjudicate.py", "lock", m, ballot(m, role, [])) for role in ("A", "B")]
            out = invoke("adjudicate.py", "resolve", m, a, b, rulings(m, a, b))
            self.assertTrue(out["summary"]["synthetic_only"])
            invoke("split.py", dict(plan(task("a")), mode="SYNTHETIC_SENTINEL"), ok=False)


if __name__ == "__main__":
    unittest.main()
