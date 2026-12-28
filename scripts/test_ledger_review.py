import unittest
from unittest.mock import patch

from scripts import ledger_review as ledger
from scripts.sync_canvas import ledger_refs


REPORT = "planning/progress/2026-12-28/test/summary.md"
HEADER = "issue_id,title,status,dependencies,source,pr_or_evidence,notes\n"
ROW = "M99-FE-001,功能,REVIEW,,planning/card.md," + REPORT + ",离线\n"
ID = "M99-FE-001"
DECISION = dict(scope="offline", criteria="PASS", tests="PASS", review="PASS", evidence=REPORT)
SHA = "a" * 40


class LedgerTests(unittest.TestCase):
    def revise(self, row=ROW, text=ID+" PASS", decision=DECISION):
        return ledger.revised("\ufeff"+HEADER+row, {ID:decision}, lambda p:text)

    def test_single_status_only(self):
        self.assertEqual(self.revise(), "\ufeff"+HEADER+ROW.replace("REVIEW", "DONE"))

    def test_manual_or_blocked(self):
        for row in (ROW.replace("REVIEW","BLOCKED"), ROW.replace("功能","真机验收")):
            with self.assertRaises(ValueError):
                self.revise(row)

    def test_missing_other_or_conflicting(self):
        for s in ("", ID+"2 PASS", ID+" NOT_EXECUTED", ID+" PASS\n"+ID+" FAIL"):
            with self.assertRaises(ValueError):
                self.revise(text=s)

    def test_criteria_and_dependencies(self):
        for field in ("criteria","review","tests","scope","evidence"):
            with self.assertRaises(ValueError):
                self.revise(decision={**DECISION, field:"missing"})
        for dep in (ID,"M99-QA-001"):
            with self.assertRaises(ValueError):
                self.revise(ROW.replace(",,", ","+dep+","))

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            self.revise(ROW+ROW)

    def test_no_write_on_wrong_head_ci_or_pr(self):
        state = dict(sha=SHA, ci="success", run=5, pr=42)
        for bad in (dict(sha="b"*40), dict(ci="failure"), dict(pr=None), dict(run=None)):
            with patch.object(ledger,"current",return_value={"develop":{**state,**bad}}), patch.object(ledger,"git") as git:
                with self.assertRaises(ValueError):
                    ledger.apply(dict(branch="develop",sha=SHA,pr=42))
                git.assert_not_called()

    def test_review_not_reused_on_another_commit(self):
        commit = "b"*40
        remote = {"develop":dict(sha=SHA, ci="success", pr=42)}
        with patch("scripts.sync_canvas.git",return_value=ledger.REF+SHA+" "+commit+" "+SHA):
            self.assertEqual(ledger_refs(None,remote), {"develop":commit})
            remote["develop"]["sha"]="c"*40
            self.assertEqual(ledger_refs(None,remote), {})


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.commit = "b"*40
        self.state = dict(sha=SHA, ci="success", run=7, pr=8, recent=[["2026-12-28"]])
        for name in ("current", "github", "git", "validate_commit"):
            obj = patch.object(ledger, name)
            setattr(self, name, obj.start())
            self.addCleanup(obj.stop)
        self.current.return_value={"develop":self.state}
        self.git.return_value=self.commit
        runner = patch.object(ledger.subprocess, "run")
        self.run_git = runner.start()
        self.addCleanup(runner.stop)

    def test_no_change_does_not_push(self):
        self.github.return_value=[]
        self.validate_commit.return_value=None
        ledger.publish()
        self.run_git.assert_not_called()

    def test_existing_pr_does_not_push(self):
        for state in ("open","closed"):
            self.github.return_value=[dict(head=dict(sha=self.commit),state=state,html_url="example")]
            ledger.publish()
        self.run_git.assert_not_called()

    def test_bad_ci_does_not_push(self):
        self.state["ci"]="failure"
        with self.assertRaises(ValueError):
            ledger.publish()
        self.run_git.assert_not_called()

    def test_advanced_base_does_not_push(self):
        self.validate_commit.return_value=({}, "report", 5, 3)
        self.github.side_effect=[[],dict(merged=True, merge_commit_sha=SHA,base=dict(ref="develop")),
            dict(head_sha=SHA,head_branch="develop",event="push",name="CI",conclusion="success"),
            dict(commit=dict(sha="c"*40))]
        with self.assertRaisesRegex(ValueError,"refresh develop"):
            ledger.publish()
        self.run_git.assert_not_called()

    def test_only_dedicated_ref_and_develop_pr(self):
        self.validate_commit.return_value=({"done":{ID:{}}, "held":{}}, "report", 5, 3)
        head=dict(commit=dict(sha=SHA))
        self.github.side_effect=[[],dict(merged=True,merge_commit_sha=SHA,base=dict(ref="develop")),
            dict(head_sha=SHA,head_branch="develop",event="push",name="CI",conclusion="success"),
            head, [], head,dict(head=dict(sha=self.commit),base=dict(ref="develop"),html_url="example")]
        ledger.publish()
        self.assertEqual(self.run_git.call_args.args[0][-1],self.commit+":"+ledger.REF+SHA)
        body=self.github.call_args.args[1]
        self.assertEqual(body["base"],"develop")
        self.assertEqual(body["head"],"docs/ledger-auto/"+SHA)
