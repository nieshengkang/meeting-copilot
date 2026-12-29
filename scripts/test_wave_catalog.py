"""Offline regressions for the contract-to-ledger projection."""
import csv
import io
import tempfile
import unittest
from pathlib import Path

from scripts import wave_catalog as waves

RAW = ("\ufeff" + ",".join(waves.FIELDS) + "\r\n"
       'M30-QA-001,"原始,卡片\r\n含换行",qa,30,P0,DONE,,source,proof,"不重写"\r\n')
BASE = "planning/progress/2027-01-01/wave30-5-contract/"
TASK = BASE + "TASKS.csv"
APP = BASE + "APPROVALS.csv"
ACC = BASE + "ACCEPTANCE.csv"
PROOF = BASE + "REVIEW.md"
TASKS = ("候选 ID,批次,任务,角色,P,硬依赖,用例数,文件范围,禁止,命令及门禁\n"
         "M30-QA-502,I,复核,QA,P0,M30-BE-501,1,tests,前端,pytest\n"
         "M30-BE-501,I,实现,Backend,P0,M30-QA-001,1,app,前端,pytest\n")
APPROVALS = ("项目,内容,状态,签审人,日期,授权原文或依据,范围指纹,前置门槛\n"
             "BASE,develop,已批准,CTO,2027-01-01,签审记录,abc,\n"
             "DEV-I,M30-BE-501 M30-QA-502,已批准,CTO,2027-01-01,签审记录,abc,BASE\n")
ACCEPTANCE = ("验收ID,任务,批次,状态,输入与操作,预期及否决条件,复核人,证据目录\n"
              f"A1,M30-BE-501,I,PASS,提交,成功,QA,{PROOF}\n"
              f"A2,M30-QA-502,I,PASS,回放,成功,QA,{PROOF}\n")


def project(files, raw=RAW):
    return waves.augment_files(raw, files, files.__getitem__)


def rows(raw):
    return list(csv.DictReader(io.StringIO(raw.lstrip("\ufeff"))))


def states(raw):
    return [row["status"] for row in rows(raw)[1:]]


class WaveCatalogTests(unittest.TestCase):
    def setUp(self):
        self.files = {TASK: TASKS, APP: APPROVALS, ACC: ACCEPTANCE, PROOF: "独立复核"}

    def test_missing_or_unrelated_planning_files(self):
        self.assertEqual(waves.augment_files(RAW, ["../" + TASK, BASE + "../TASKS.csv"], self.fail), RAW)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(waves.augment(Path(tmp), RAW), RAW)

    def test_snapshot_readers_match_with_bom_and_quoted_header(self):
        raw = RAW.replace("issue_id", '"issue_id"').rstrip()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / BASE).mkdir(parents=True)
            for path, content in self.files.items():
                (root / path).write_text(content, encoding="utf-8-sig")
            self.assertEqual(waves.augment(root, raw), project(self.files, raw))
            self.assertEqual(states(waves.augment(root, raw)), ["REVIEW", "REVIEW"])

    def test_subwave_spellings_and_source_of_truth(self):
        for spelling, expected in [("30", "30"), ("30-5", "30.5"), ("30.5", "30.5"), ("30_5", "30.5")]:
            with self.subTest(spelling=spelling):
                result = project({TASK.replace("30-5", spelling): TASKS})
                self.assertEqual([r["wave"] for r in rows(result)[1:]], [expected] * 2)
                self.assertEqual(states(result), ["BLOCKED", "BLOCKED"])

    def test_discovery_and_late_approval_do_not_close_tasks(self):
        blocked = project({TASK: TASKS})
        ready = project({**self.files, ACC: ACCEPTANCE.replace("PASS", "NOT_EXECUTED")}, blocked)
        self.assertEqual(states(ready), ["READY", "BACKLOG"])
        review = project(self.files, ready)
        self.assertEqual(states(review), ["REVIEW", "REVIEW"])
        self.assertTrue(review.startswith(RAW))
        self.assertEqual(project(self.files, review), review)
        self.assertEqual(rows(review)[-1]["pr_or_evidence"], ACC)
        self.assertEqual(states(project({TASK: TASKS}, review)), ["BLOCKED", "BLOCKED"])

    def test_baseline_grant_scope_and_named_signature_required(self):
        for original, replacement in [("develop,已批准", "develop,待审"),
                                      ("DEV-I,", "DEV-II,"), ("已批准", "已选 A"),
                                      (",CTO,", ",,"), ("abc,BASE", "abc,APP")]:
            result = project({**self.files, APP: APPROVALS.replace(original, replacement)})
            self.assertEqual(states(result), ["BLOCKED", "BLOCKED"])
        wrong = APPROVALS.replace("M30-BE-501 ", "M30-BE-5012 ")
        self.assertEqual(states(project({**self.files, APP: wrong})), ["BLOCKED", "BACKLOG"])

    def test_missing_or_partial_evidence_cannot_trigger_review(self):
        for edit in [{ACC: ACCEPTANCE.replace("PASS", "FAIL", 1)},
                     {ACC: ACCEPTANCE.replace(",QA,", ",,")},
                     {ACC: ACCEPTANCE.replace(PROOF, "../" + PROOF)},
                     {ACC: ACCEPTANCE.replace(PROOF, ACC)}]:
            self.assertEqual(states(project({**self.files, **edit})), ["READY", "BACKLOG"])
        self.assertEqual(states(project({TASK: TASKS, APP: APPROVALS, ACC: ACCEPTANCE})), ["READY", "BACKLOG"])
        self.assertEqual(states(project({**self.files, TASK: TASKS.replace(",1,", ",2,")})),
                         ["BACKLOG", "BACKLOG"])

    def test_manual_changes_and_done_are_preserved(self):
        review = project(self.files)
        for old, new in [("REVIEW,", "DONE,"), ("REVIEW,", "IN_PROGRESS,"),
                         ("按批次同步", "人工保持"), ("实现", "人工命名"), (ACC, "")]:
            manual = review.replace(old, new)
            result = project({TASK: TASKS}, manual)
            self.assertEqual(rows(result)[1], rows(manual)[1])

    def test_duplicate_conflicting_or_cyclic_records_fail_closed(self):
        cases = [{TASK: TASKS + TASKS.splitlines(keepends=True)[-1]},
                 {ACC: ACCEPTANCE + ACCEPTANCE.splitlines(keepends=True)[-1]},
                 {APP: APPROVALS + APPROVALS.splitlines(keepends=True)[-1]},
                 {TASK.replace("01-01", "01-02"): TASKS},
                 {ACC: ACCEPTANCE.replace("M30-BE-501", "M30-BE-503")},
                 {TASK: TASKS.replace("M30-QA-001", "M30-QA-502")}]
        for edit in cases:
            with self.assertRaises(ValueError):
                project({**self.files, **edit})
        with self.assertRaises(ValueError):
            project(self.files, project(self.files).replace(",30.5,", ",31,"))

    def test_historical_snapshot_and_later_changes(self):
        root = Path(__file__).resolve().parents[1]
        actual = waves.augment(root, (root / "planning/ISSUE_CATALOG.csv").read_text("utf8"))
        existing = {r["issue_id"]: r for r in rows(actual)}
        for wave, suffix in [("29", ""), ("29.5", "-5")]:
            tasks = root / f"planning/progress/2026-12-29/wave29{suffix}-contract/TASKS.csv"
            for task in rows(tasks.read_text("utf8")):
                row = existing[task["候选 ID"]]
                self.assertEqual(row["wave"], wave)
                if wave == "29":
                    self.assertEqual(row["status"], "DONE")
        folder = root / waves.W29
        files = {p.relative_to(root).as_posix(): p.read_text("utf8") for p in folder.iterdir() if p.is_file()}
        files["planning/WAVE_29_PLAN.md"] = "plan"
        raw = RAW.replace("M30-QA-001", "M28-QA-002").replace(",30,", ",28,")
        files[waves.W29 + "/BATCH4_REVIEW.md"] += "\nchanged"
        self.assertNotIn("DONE", states(project(files, raw)))
        self.assertEqual(project(files, actual), actual)


if __name__ == "__main__":
    unittest.main()
