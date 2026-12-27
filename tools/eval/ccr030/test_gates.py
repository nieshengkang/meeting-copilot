from copy import deepcopy
import unittest

from gates import BLOCKS, TRACKS, assess
from split import FREEZE
from score import score
from split import sealed
from timing import timing
from test_timing import observations
from test_score import fixture, observed, question, binding, clause, draft


def run():
    manifest, events = observations()
    example, display = draft(1)
    gold, outputs = fixture([question("q", "pending"), clause(), example],
                            [observed("q", "question", "pending", high=True), binding(1), display], n=3)
    scores, times = score(gold, outputs), timing(manifest, events)
    tracks = dict(schema="ccr030/1", mode="synthetic", run_id="sample", manifest_seal=manifest["seal"],
                  score_seal=scores["seal"], time_seal=times["seal"], exposed=False,
                  freeze={k: k for k in FREEZE}, tracks={
                      k: dict(candidate="candidate", status="PASS", tasks=1, triggers=dict.fromkeys(BLOCKS, 1),
                              blocks=dict.fromkeys(BLOCKS, 0)) for k in TRACKS})
    return manifest, gold, outputs, events, tracks


class Gates(unittest.TestCase):
    def test_synthetic_never_authorizes_and_all_five_vetoes(self):
        m, gold, outputs, events, tracks = run()
        scores = score(gold, outputs)
        result = assess(m, gold, outputs, events, sealed(tracks))
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertFalse(result["failures"])
        self.assertFalse(result["resume_writes"] or result["release"] or result["pilot_eligible"])
        self.assertTrue(all(metric["met"] for metric in scores["ratios"].values() if metric["threshold"]))
        for kind in BLOCKS:
            change = deepcopy(tracks)
            change["tracks"]["security"]["blocks"][kind] = 1
            result = assess(m, gold, outputs, events, sealed(change))
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("security/" + kind, result["failures"])
            self.assertIn("real_holdout", result["missing"])

    def test_regression_denial_blinding_and_changed_build(self):
        m, gold, outputs, events, tracks = run()
        tracks["exposed"] = True
        tracks["tracks"]["regression"]["status"] = "FAIL"
        tracks["tracks"]["cross_meeting"]["status"] = "NOT_EXECUTED"
        prior = sealed(tracks)
        result = assess(m, gold, outputs, events, prior)
        self.assertIn("replace_exposed_groups", result["failures"])
        self.assertIn("regression", result["failures"])
        self.assertIn("cross_meeting", result["missing"])
        updated = deepcopy(tracks)
        updated["freeze"]["candidate"] = "new"
        for track in updated["tracks"].values():
            track["candidate"] = "new"
        with self.assertRaisesRegex(ValueError, "candidate_drift"):
            assess(m, gold, outputs, events, sealed(updated))
        self.assertEqual(assess(m, gold, outputs, events, prior), result)
        for track in tracks["tracks"].values():
            track["triggers"] = dict.fromkeys(BLOCKS, 0)
        empty = assess(m, gold, outputs, events, sealed(tracks))
        self.assertTrue(all("no_exercise_" + key in empty["missing"] for key in BLOCKS))
        with self.assertRaisesRegex(ValueError, "role_drift"):
            timing(m, dict(events, gold_roles=["M", "N", "O"]))
        gold["tasks"].clear()
        with self.assertRaisesRegex(ValueError, "frozen_ledger_changed"):
            assess(m, gold, outputs, events, prior)
