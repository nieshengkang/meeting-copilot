"""Exercise product analyze and the Worker entry without any answer material."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


def sample(name, lines, topic=""):
    return dict(id=name, group="g" + name, topic=topic, documents=[], meetings=[{
        "id": "m", "startedAt": "2026-01-01T00:00:00Z",
        "rows": [dict(id=f"u{i}", startMs=i * 1000, text=text) for i, text in enumerate(lines)],
    }])


class AdapterTests(unittest.TestCase):
    def invoke(self, *tasks, valid=True, duplicate=False):
        data = dict(schema="ccr030/1", mode="synthetic", run_id="trial", task_count=len(tasks), tasks=tasks)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "synthetic.json")
            encoded = json.dumps(data)
            if duplicate:
                encoded = encoded.replace('"mode":', '"mo\\u0064e":"forbidden","mode":')
            path.write_text(encoded, "utf8")
            run = subprocess.run(["node", Path(__file__).with_name("run-review.cjs"), path],
                                 capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0 if valid else 2, run.stderr[:200])
        for stream in (run.stderr, run.stdout):
            for phrase in ("退款", "待确认", "sensitiveTest"):
                self.assertNotIn(phrase.encode(), stream)
        if valid:
            return json.loads(run.stdout)["tasks"]

    def test_product_worker_order_and_limits(self):
        document = sample("d", ["退款期限改为14天。"], "退款期限")
        document["documents"] = [dict(id="doc", version="V1",
                                      chunks=[dict(id="lead", heading="退款规定", text="退款期限明确规定为7天。")])]
        a, b, c, d, e = self.invoke(
            sample("a", ["决定退款上限为100元。", "撤回退款上限。"], "退款 100元"),
            sample("b", ["会员是否支持退款？", "确认会员支持退款。", "发票何时开具？", "待确认，发票是否支持下载？"]),
            sample("c", ["决定会员提交101元退款时显示超限。"]), document,
            sample("e", ["退款" * 120001]))
        self.assertTrue(all(t["parity"] and t["state"] == "ok" for t in (a, b, c, d)))
        self.assertEqual([v["state"] for v in a["timeline"]], ["withdrawn", "withdrawn"])
        self.assertEqual([b[k][0]["refs"] for k in ("high", "ordinary", "answered")],
                         [["u3"], ["u2"], ["u0", "u1"]])
        self.assertEqual(sum(case["testable"] for case in c["cases"]), 1)
        self.assertEqual(d["visible"], [dict(query=["u0"], kind="weak", positions=[dict(id="lead", version="V1", index=0)])])
        self.assertEqual((e["state"],e["reason"]), ("error","limit"))
        overflow, = self.invoke(sample("f", ["退款上限" + "、".join(f"{i}元" for i in range(66))]))
        self.assertEqual((overflow["state"], overflow["parity"]), ("error", True))

    def test_reject_answer_fields(self):
        self.invoke(sample("a", ["sensitiveTest"]), valid=False, duplicate=True)
        bad = sample("b", ["sensitiveTest"])
        bad["meetings"][0]["startedAt"] = "2026-02-31T00:00:00Z"
        self.invoke(bad, valid=False)
        for key in ("gold", "output", "ballot", "score"):
            self.invoke(dict(sample("a", ["sensitiveTest"]), **{key: "sensitiveTest"}), valid=False)

    def test_two_questions_one_turn(self):
        row, = self.invoke(sample("a", ["待确认，会员是否支持退款？发票何时开具？"]))
        self.assertEqual(row["high"][0]["matches"], [dict(id="u0", start=0, end=13)])
        self.assertEqual(row["ordinary"][0]["matches"][0]["start"], 13)
