"""Offline integration of Wave registration, local progress and receipt validation."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import ledger_review as ledger, sync_canvas as sync, wave_catalog, refresh_canvas
from scripts.test_wave_catalog import RAW, TASK, TASKS, APP, APPROVALS, ACC, ACCEPTANCE, PROOF, rows


class SyncTests(unittest.TestCase):
    def test_acceptance_csv_marks_only_named_unexecuted_task(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / ACC).parent.mkdir(parents=True)
            (root / ACC).write_text(ACCEPTANCE.replace("PASS", "NOT_EXECUTED", 1), encoding="utf8")
            tasks = [dict(id=i, ev=[]) for i in ["M30-BE-501", "M30-QA-502"]]
            records = [dict(issue_id=t["id"], pr_or_evidence=ACC) for t in tasks]
            refresh_canvas.audit_snapshot(root, {}, tasks, {ACC: 1}, records)
            self.assertTrue(tasks[0]["notExecuted"])
            self.assertNotIn("notExecuted", tasks[1])

    def test_local_activity_is_separate_and_never_marks_done(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name, value in [(ledger.CATALOG, RAW), (TASK, TASKS), (APP, APPROVALS),
                                (ACC, ACCEPTANCE.replace("PASS", "NOT_EXECUTED"))]:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(value.encode())
            info = dict(tasks=["M30-BE-501", "M30-QA-502", "M30-QA-001"])
            trees = [(info, root, [], [])]
            def statuses():
                return [r["status"] for r in rows(sync.current_ledger(wave_catalog, root, trees, []))]
            self.assertEqual(statuses(), ["DONE", "IN_PROGRESS", "IN_PROGRESS"])
            (root / APP).unlink()
            self.assertEqual(statuses(), ["DONE", "BLOCKED", "BLOCKED"])
            self.assertEqual((root / ledger.CATALOG).read_bytes(), RAW.encode())

    def test_worktree_activity_ignores_clean_merged_and_unrelated_names(self):
        renderer = Mock()
        renderer.run_git.return_value = ""
        path = str(Path.cwd())
        entries = "\0\0".join(f"worktree {path}\0HEAD {h}\0branch refs/heads/feat/{h}"
                               for h in ["merged", "active"])
        changes = ["planning/progress/2027-01-01/wave30-5/M30-QA-502/REVIEW.md",
                   "planning/progress/2027-01-01/wave30-5/M30-BE-501/notes.md"]
        def compare(root, mirror, base, head):
            return (0, []) if head == "merged" else (1, changes)
        with patch.object(sync, "git", return_value=entries), patch.object(sync, "unmerged", compare):
            trees = sync.worktree_activity(None, None, "base", renderer, {})
        self.assertEqual(len(trees), 1)
        self.assertEqual(trees[0][0]["tasks"], ["M30-QA-502"])
        self.assertEqual(trees[0][0]["waves"], ["30.5"])

    @patch.object(sync.time, "sleep")
    def test_only_transient_reads_are_retried(self, sleep):
        eof = subprocess.CalledProcessError(1, "gh", stderr=b"unexpected EOF")
        self.assertEqual(sync.retry_read(Mock(side_effect=[eof, 7])), 7)
        denied = Mock(side_effect=subprocess.CalledProcessError(1, "gh", stderr=b"403 Forbidden"))
        with self.assertRaises(subprocess.CalledProcessError):
            sync.retry_read(denied)
        denied.assert_called_once()


class RegistrationTests(unittest.TestCase):
    def test_registration_uses_same_tree_and_never_extends_main(self):
        files = {ledger.CATALOG: RAW, TASK: TASKS, APP: APPROVALS, ACC: ACCEPTANCE, PROOF: "review"}
        sha = "1" * 40
        def read(*args, repo):
            if args[0] == "ls-tree":
                self.assertIn(sha, args)
                return "\0".join(files)
            self.assertTrue(args[1].startswith(sha + ":"))
            return files[args[1].split(":", 1)[1]]
        with patch.object(ledger, "git", read):
            self.assertEqual(ledger.registration("main", sha, None), (RAW, {}))
            updated, registered = ledger.registration("develop", sha, None)
            self.assertEqual(registered, {"M30-BE-501": "REVIEW", "M30-QA-502": "REVIEW"})
            files[ledger.CATALOG] = updated
            self.assertEqual(ledger.registration("develop", sha, None), (updated, {}))

    def test_cannot_override_calculated_registrations(self):
        sha = "a" * 40
        state = dict(sha=sha, ci="success", run=1, pr=2)
        with patch.object(ledger, "current", return_value={"develop": state}), \
                patch.object(ledger, "git", return_value=sha) as git, \
                patch.object(ledger, "registration", return_value=(RAW, {"M30-BE-501": "BLOCKED"})):
            with self.assertRaisesRegex(ValueError, "confirm pending"):
                ledger.apply(dict(branch="develop", sha=sha, pr=2, registered={"M30-BE-501": "DONE"}))
            git.assert_called_once()

    def test_receipt_recomputes_registered_status_before_publication(self):
        sha, tip = "a" * 40, "b" * 40
        state = dict(sha=sha, run=123, pr=27, recent=[["2027-01-01"]])
        report = ledger.receipt_path(state)
        new = wave_catalog.augment_files(RAW, [TASK], lambda p: TASKS)
        recorded = {r["issue_id"]: r["status"] for r in rows(new)[1:]}
        record = dict(branch="develop", sha=sha, pr=27, ci=123, done={},
                      held=dict.fromkeys(recorded, "blocked"), registered=dict(recorded))
        def read(*args):
            if args[0] == "show":
                if args[1] == "-s":
                    return sha
                if args[1].endswith(report):
                    return json.dumps(record, ensure_ascii=False, indent=2) + "\n"
                return RAW if args[1].startswith(sha) else new
            if args[0] == "ls-tree":
                return "100644 blob x\n100644 blob y"
            if args[1] == "--no-renames":
                return "A\t" + report + "\nM\t" + ledger.CATALOG
            return ""
        with patch.object(ledger, "git", read), patch.object(ledger, "registration", return_value=(new, recorded)):
            self.assertEqual(ledger.validate_commit(sha, tip, state)[2:], (3, 1))
            record["registered"]["M30-BE-501"] = "DONE"
            with self.assertRaisesRegex(ValueError, "unverified"):
                ledger.validate_commit(sha, tip, state)


if __name__ == "__main__":
    unittest.main()
