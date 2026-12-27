import unittest

from split import header, partition
from test_partition import plan, task
from timing import ratio_ci, timing


def observations(n=3):
    manifest = partition(plan(*(task(f"t{i}") for i in range(n))))
    def reading(reviewer, elapsed):
        return dict(reviewer=reviewer, status="correct", elapsed_ms=elapsed * 1000, wrong_attempts=0)
    tasks = [dict(id=t["id"], group=t["group"], cap_ms=300000, first=("baseline", "candidate")[i%2],
                  baseline=reading("XY"[i%2], [80, 100, 120][i%3]),
                  candidate=reading("YX"[i%2], [60, 70, 90][i%3]))
             for i, t in enumerate(manifest["tasks"])]
    return manifest, dict(**header(manifest), tasks=tasks, blind=True, same_conditions=True,
                          gold_roles=["A", "B", "C"], manifest_seal=manifest["seal"])


class TimingTests(unittest.TestCase):
    def test_threshold_and_cluster_interval(self):
        m, log = observations()
        result = timing(m, log)
        self.assertEqual((result["gain"], result["met"], result["support_gap"]), (.30, True, 27))
        self.assertEqual(result["interval"]["valid"], 10000)
        self.assertEqual(result, timing(m, log))
        self.assertTrue(result["interval"]["uncertain"])
        log["tasks"][1]["candidate"]["elapsed_ms"] = 71000
        self.assertEqual(timing(m, log)["gain"], .29)
        self.assertFalse(timing(m, log)["met"])
        interval = ratio_ci({"a":{"ratio":[8,10]}, "b":{"ratio":[1,1]}}, "ratio")
        self.assertEqual(interval["ci95"], [.8, 1.0])

    def test_incomplete_arms_are_never_a_speedup(self):
        for status in ("incorrect", "omitted", "timeout", "interrupted", "absent"):
            m, log = observations()
            row = log["tasks"][0]
            if status == "absent":
                row["candidate"] = None
            else:
                row["candidate"].update(status=status, elapsed_ms=1)
            result = timing(m, log)
            self.assertIsNone(result["met"])
            if status not in ("interrupted", "absent"):
                self.assertEqual(result["arms"]["candidate"]["quartiles_ms"][1], 90000)
        m, log = observations()
        for t in log["tasks"]:
            t["baseline"]["elapsed_ms"] = 0
        self.assertIsNone(timing(m, log)["met"])
        log["tasks"][0]["candidate"]["reviewer"] = "X"
        self.assertIn("exposed_group_replace", timing(m, log)["missing"])
        log["tasks"][0]["candidate"]["reviewer"] = "C"
        with self.assertRaises(ValueError):
            timing(m, log)

    def test_independent_support(self):
        for n in (29, 30):
            self.assertEqual(timing(*observations(n))["support_gap"], 30-n)
