"""No accounts or meeting sources. Every observation below is fabricated."""
import unittest

from contracts import ContractError
from tracks import BLOCKS, DENY, REQUIRED, tracks


def vector():
    expected, rows = [], []
    for track, scenarios in REQUIRED.items():
        for i, scenario in enumerate(scenarios, 1):
            denied = scenario in DENY
            outcome = "denied" if denied else "ok_" + scenario
            frozen = dict(track=track, build_ref="v0", group="g1", chain="c1", step=i,
                          scenario=scenario, applicable=True, expected=outcome)
            expected.append(frozen)
            rows.append(dict(**frozen, observed=outcome, attempts=1, rejections=int(denied),
                             violations=0, missing=0, reason=None))
    return "v0", rows, expected


def _get(rows, scenario, track=None):
    return next(r for r in rows if r["scenario"] == scenario and (not track or r["track"] == track))


class TrackTests(unittest.TestCase):
    def test_positive_scenario_requires_an_attempt_that_ran(self):
        build, rows, plan = vector()
        row = _get(rows, "architecture")
        row["rejections"] = 1
        result = tracks(build, rows, plan)
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertIn("regression_architecture", result["missing"])
        counts = result["tracks"]["regression"]["architecture"]
        self.assertEqual((counts["chains"], counts["rejections"], counts["missing"]), (0, 1, 1))
        row["attempts"] = 2
        self.assertEqual(tracks(build, rows, plan)["status"], "PASS")

    def test_each_required_track_must_supply_its_own_observations(self):
        build, rows, plan = vector()
        self.assertEqual(tracks(build, rows, plan)["status"], "PASS")
        for track in REQUIRED:
            with self.subTest(track=track):
                remaining = [r for r in rows if r["track"] != track]
                self.assertEqual(tracks(build, remaining, plan)["status"], "NOT_EXECUTED")
                reduced = [r for r in plan if r["track"] != track]
                self.assertEqual(tracks(build, remaining, reduced)["status"], "NOT_EXECUTED")
        for scenario in ("versions", "exception", "narrow", "broad", "revived"):
            row = _get(rows, scenario, "cross_meeting")
            row.update(attempts=0)
            report = tracks(build, rows, plan)
            self.assertIn("cross_meeting_" + scenario, report["missing"])
            self.assertEqual(report["tracks"]["cross_meeting"][scenario]["chains"], 0)
            row.update(attempts=1)
        self.assertEqual(tracks("v1", rows, plan)["status"], "NOT_EXECUTED")

    def test_five_vetoes_separately_and_explicit_failure_priority(self):
        for block in BLOCKS:
            build, rows, plan = vector()
            row = _get(rows, block)
            row.update(observed="failed", missing=1, reason="no_evidence")
            result = tracks(build, rows, plan)
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["hard"][block]["errors"], 1)
            self.assertTrue(result["missing"])
        for scenario in ("external", "unauthorized"):
            build, rows, plan = vector()
            row = _get(rows, scenario)
            row.update(rejections=0)
            self.assertEqual(tracks(build, rows, plan)["status"], "FAIL")
        build, rows, plan = vector()
        _get(rows, "unconfirmed_write", "security").update(observed="confirmed_write")
        self.assertIn("write", tracks(build, rows, plan)["failures"])
        _get(rows, "e2e").update(violations=1)
        self.assertIn("regression_e2e", tracks(build, rows, plan)["failures"])

    def test_duplicate_drift_fake_deny_and_reordered_steps(self):
        build, rows, plan = vector()
        with self.assertRaises(ContractError):
            tracks(build, rows + [rows[0]], plan)
        with self.assertRaises(ContractError):
            tracks(build, list(reversed(rows)), plan)
        for bad in (dict(expected="other"), dict(attempts=True), dict(rejections=2),
                    dict(applicable=False), dict(missing=-1), dict(extra=True)):
            changed = [dict(rows[0], **bad), *rows[1:]]
            with self.assertRaises(ContractError):
                tracks(build, changed, plan)
        rows[0].update(build_ref="v1")
        result = tracks(build, rows, plan)
        self.assertEqual(result["status"], "NOT_EXECUTED")
        self.assertIn("build_drift", result["missing"])

    def test_not_present_is_not_coverage(self):
        build, rows, plan = vector()
        _get(plan, "withdrawal")["applicable"] = False
        _get(rows, "withdrawal").update(applicable=False, observed=None, attempts=0, reason="absent")
        result = tracks(build, rows, plan)
        self.assertIn("cross_meeting_withdrawal", result["missing"])
        self.assertEqual(result["hard"]["revived"], dict(triggers=2, errors=0))


if __name__ == "__main__":
    unittest.main()
