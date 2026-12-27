"""Hand-checks for the synthetic crossover schedule and paired time ledger."""
from collections import Counter
from copy import deepcopy
import unittest

from contracts import ContractError, digest
from schedule import ARMS, STRATA, schedule, validate_plan
from timing import bootstrap, percentile, timing


def _master(layout):
    m = dict(targets=[], snapshots=[])
    for i, sizes in enumerate(layout):
        s = dict(group=f"G{i:02}", snapshot_ref=f"S{i:02}", timepoint=i)
        m["snapshots"].append(s)
        for j, size in enumerate(sizes):
            for k in range(size):
                key = f"T{i:02}{j}{k}"
                m["targets"].append(dict(**s, target=key, purpose=key, object=key, scope="A",
                                         lifecycle="current", scoring_owner=key, stratum=STRATA[j]))
    return m


def calibration(m):
    return {t["target"]: dict(prompt_ref="P" + t["target"], rubric_ref="R0", cap_ms=100)
            for t in m["targets"]}


def observations(p):
    rows = []
    for pair in p["pairs"]:
        first = pair["first"]
        for slot, arm in zip(pair["slots"], (first, *[a for a in ARMS if a != first]), strict=True):
            rows.append(dict(slot=slot, pair=pair["pair"], arm=arm, reader=pair[arm + "_reader"],
                             target=pair["target"], cap_ms=pair["cap_ms"], status="correct",
                             elapsed_ms=100 if arm == "baseline" else 70,
                             wrong_attempts=0, blind_ok=True))
    return rows


def vector():
    m = _master([(5, 5, 5, 5)] * 10)
    c = calibration(m)
    p = schedule(m, c)
    return m, p, c, observations(p)


def _compact(p):
    return " ".join(t["target"] + t["baseline_reader"] + t["first"][0] for t in p["pairs"])


# In pair/slot order: frozen target, baseline reader, first arm. Remaining
# columns are fixed by _master() and calibration(), checked here as a whole.
EXPECTED = (
    "T0430Xb T0920Xc T0532Yb T0504Yc T0723Xb T0620Yb T0400Xc T0103Yc T0900Xc T0324Yb "
    "T0013Yc T0301Yc T0201Xb T0704Xb T0831Xb T0132Yb T0513Yb T0814Xc T0600Yc T0932Xb "
    "T0611Yc T0411Xc T0214Xc T0334Yc T0731Xc T0520Yb T0113Yc T0024Yc T0030Yb T0311Yb "
    "T0424Xc T0820Xb T0633Yb T0222Xc T0123Yc T0910Xb T0713Xb T0232Xb T0003Yc T0802Xb"
)


class Sampling(unittest.TestCase):
    def assert_balanced(self, m, p):
        pairs = p["pairs"]
        self.assertEqual(len(pairs), 40)
        by_target = {t["target"]: t for t in m["targets"]}
        self.assertEqual(len(set(t["target"] for t in pairs)), 40)
        self.assertEqual(Counter(by_target[t["target"]]["stratum"] for t in pairs),
                         {kind: 10 for kind in STRATA})
        self.assertEqual(Counter(t["first"] for t in pairs), dict.fromkeys(ARMS, 20))
        self.assertEqual([s for t in pairs for s in t["slots"]], list(range(1, 81)))
        readers = {}
        for t in pairs:
            self.assertEqual(readers.setdefault(t["group"], t["baseline_reader"]),
                             t["baseline_reader"])
            self.assertNotEqual(t["baseline_reader"], t["candidate_reader"])
        self.assertGreaterEqual(len(readers), 10)
        for arm in ARMS:
            self.assertEqual(Counter(t[arm + "_reader"] for t in pairs), {"X": 20, "Y": 20})

    def test_frozen_40_from_200(self):
        m, p, c, _ = vector()
        self.assertEqual(len(m["targets"]), 200)
        self.assertEqual(_compact(p), EXPECTED)
        self.assertEqual(digest(p), "7e4d0169edb7f7b13c3ff243294d11a6c76bc1b1a0c8b74358c68a966d6f9b89")
        self.assert_balanced(m, p)
        self.assertEqual(Counter(t["group"] for t in p["pairs"]), {f"G{i:02}": 4 for i in range(10)})
        self.assertEqual(p, schedule(m, c))
        m["targets"].reverse()
        self.assertEqual(p["pairs"], schedule(m, c)["pairs"])
        with self.assertRaises(ContractError):
            validate_plan(m, p, c)  # sequence changed in the frozen receipt

    def test_unequal_groups_and_unsatisfiable(self):
        m = _master([(3, 0, 0, 0)] * 4 + [(0, 4, 0, 0)] * 3 +
                    [(0, 0, 5, 0)] * 3 + [(0, 0, 0, 2)] * 5)
        self.assert_balanced(m, schedule(m, calibration(m)))
        for layout in ([(2, 2, 2, 2)] * 9, [(0, 5, 5, 5)] * 10,
                       [(1, 0, 0, 0)] * 9 + [(1, 10, 10, 10)]):
            m = _master(layout)
            with self.assertRaises(ContractError):
                schedule(m, calibration(m))

    def test_all_plan_associations_are_sealed(self):
        m, p, c, _ = vector()
        for key, value in {**p["pairs"][1], "baseline_reader": "Z", "cap_ms": 101,
                           "timepoint": True, "rubric_ref": "R1"}.items():
            changed = deepcopy(p)
            if value == p["pairs"][0][key] and type(value) is type(p["pairs"][0][key]):
                continue
            changed["pairs"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ContractError):
                validate_plan(m, changed, c)
        for pairs in (p["pairs"][1:], p["pairs"] + [p["pairs"][0]]):
            with self.assertRaises(ContractError):
                validate_plan(m, dict(p, pairs=pairs), c)
        c[p["pairs"][0]["target"]]["cap_ms"] = 101
        with self.assertRaises(ContractError):
            validate_plan(m, p, c)


class TimeLedger(unittest.TestCase):
    def test_exact_threshold_and_strict_medians(self):
        m, p, c, events = vector()
        result = timing(m, p, c, events)
        self.assertEqual((result["gain"], result["met"], result["status"]), ("0.3", True, "PASS"))
        self.assertEqual(result["interval"]["ci95"], ["0.3", "0.3"])
        self.assertEqual(result["interval"]["valid"], 10000)
        self.assertTrue(result["interval"]["uncertain"])
        self.assertEqual(result["arms"]["candidate"]["quartiles_ms"], ["70.0"] * 3)
        candidates = [e for e in events if e["arm"] == "candidate"]
        for event in candidates:
            event["elapsed_ms"] = 71
        self.assertEqual(timing(m, p, c, events)["status"], "FAIL")
        for event in candidates[:20]:
            event["elapsed_ms"] = 69
        self.assertEqual(timing(m, p, c, events)["gain"], "0.3")
        for event in candidates[:20]:
            event["elapsed_ms"] = 70
        result = timing(m, p, c, events)
        self.assertEqual((result["gain"], result["met"]), ("0.295", False))
        for event in events:
            if event["arm"] == "baseline":
                event["elapsed_ms"] = 0
        self.assertIsNone(timing(m, p, c, events)["met"])

    def test_unpaired_not_completed(self):
        m, p, c, events = vector()
        for n in (29, 30, 39):
            result = timing(m, p, c, events[:2*n])
            self.assertEqual(result["status"], "NOT_EXECUTED")
            self.assertEqual(result["paired"], n)
            self.assertEqual(result["support_gap"], max(0, 30-n))
            self.assertIsNone(result["gain"])
        for status, ms, errors in (("correct", 101, 0), ("timeout", 100, 0),
                                   ("interrupted", None, 0), ("incorrect", 8, 1), ("omitted", None, 0)):
            event = dict(events[0], status=status, elapsed_ms=ms, wrong_attempts=errors)
            result = timing(m, p, c, [event, *events[1:]])
            self.assertEqual(result["paired"], 39)
            self.assertIsNone(result["met"])
            arm = result["arms"][event["arm"]]
            self.assertEqual(arm["timeout" if ms == 101 else status], 1)
            self.assertEqual(arm["errors"], errors)
        events[0].update(blind_ok=False, wrong_attempts=3)
        result = timing(m, p, c, events)
        self.assertIn("blind", result["missing"])
        self.assertEqual(result["arms"]["baseline"]["errors"], 3)

    def test_no_reordering_substitution_or_repeated_slots(self):
        m, p, c, events = vector()
        for invalid in ([events[1], events[0], *events[2:]], [events[0], *events],
                        [events[0], *events[:-1]]):
            with self.assertRaises(ContractError):
                timing(m, p, c, invalid)
        for key, value in (("pair", "P40"), ("reader", "Z"), ("reader", "Y"),
                           ("arm", "candidate"), ("cap_ms", 101), ("target", "S"),
                           ("elapsed_ms", True), ("wrong_attempts", -1), ("blind_ok", 1)):
            changed = [dict(events[0], **{key: value}), *events[1:]]
            with self.subTest(key=key), self.assertRaises(ContractError):
                timing(m, p, c, changed)

    def test_cluster_bootstrap(self):
        self.assertEqual(percentile([4, 1, 2, 3], .25), 1.75)
        sample = bootstrap({"A": [1], "B": []}, lambda groups: 1 if any(groups) else None)
        self.assertLess(sample["valid"], 10000)
        self.assertGreater(sample["valid"], 7000)
        self.assertEqual(sample["ci95"], ["1.0", "1.0"])
        self.assertTrue(sample["uncertain"])
        self.assertIsNone(bootstrap({"A": []}, lambda _: None)["ci95"])


if __name__ == "__main__":
    unittest.main()
