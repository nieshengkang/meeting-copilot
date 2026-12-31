"""Unit tests for Wave 32 QA evaluators (`check_fixtures.py` & `check_results.py`).

CRITICAL CI CONSTRAINT:
Uses Python stdlib + `unittest.TestCase` ONLY (ZERO `pytest` or third-party imports)
so clean Python 3.11 CI `unittest discover` runs without extra dependencies.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECK_FIXTURES_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "check_fixtures.py"
CHECK_RESULTS_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "check_results.py"
CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w32" / "cases.json"
GOLD_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "gold" / "expected.json"


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load module spec from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


check_fixtures = _load_module("w32_check_fixtures_mod", CHECK_FIXTURES_PATH)
check_results = _load_module("w32_check_results_mod", CHECK_RESULTS_PATH)


class TestWave32Evaluators(unittest.TestCase):
    """Verify fixture checks, oracle SHA binding, result validation, and mutation traps."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.gold = check_results.load_strict_json_file(GOLD_PATH)
        cls.cases = check_fixtures.load_strict_json_file(CASES_PATH)
        cls.baseline = check_results.build_clean_baseline_report(cls.gold)

    def test_fixtures_and_isolation_pass_with_mutations(self) -> None:
        summary = check_fixtures.validate_all_fixtures(cases_path=CASES_PATH, gold_path=GOLD_PATH, scan_product=True)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["ui_scenarios"], 17)
        mut = check_fixtures.run_mutations(cases_path=CASES_PATH, gold_path=GOLD_PATH)
        self.assertTrue(mut["ok"])
        self.assertGreaterEqual(mut["total_mutations"], 12)
        self.assertEqual(mut["caught_mutations"], mut["total_mutations"])
        self.assertEqual(mut["missed_mutations"], [])

    def test_baseline_report_passes_and_all_mutations_caught(self) -> None:
        res = check_results.validate_report(self.baseline, self.gold)
        self.assertTrue(res["ok"])
        self.assertEqual(res["ui_records_checked"], 51)
        self.assertEqual(res["frozen_cp311"], "NOT_EXECUTED")
        self.assertEqual(res["frozen_cp313"], "NOT_EXECUTED")

        mut = check_results.run_mutations(self.baseline, self.gold)
        self.assertTrue(mut["ok"])
        self.assertGreaterEqual(mut["total_mutations"], 20)
        self.assertEqual(mut["caught_mutations"], mut["total_mutations"])
        self.assertEqual(mut["missed_mutations"], [])

    def test_rejects_duplicate_json_keys_everywhere(self) -> None:
        with self.assertRaises(check_fixtures.FixtureValidationError):
            check_fixtures.load_strict_json_text('{"a": 1, "a": 2}')
        with self.assertRaises(check_results.ResultValidationError):
            check_results.load_strict_json_text('{"nested": {"k": 1, "k": 2}}')

    def test_rejects_cases_sha256_tampering(self) -> None:
        tampered = copy.deepcopy(self.baseline)
        tampered["cases_sha256_lf"] = "a" * 64
        with self.assertRaises(check_results.ResultValidationError):
            check_results.validate_report(tampered, self.gold)

    def test_rejects_missing_resolution_or_under_51_ui_records(self) -> None:
        missing_tier = copy.deepcopy(self.baseline)
        for rec in missing_tier["ui_matrix"]["records"]:
            if rec["resolution"] == "1280x720":
                rec["resolution"] = "1440x900"
                break
        with self.assertRaises(check_results.ResultValidationError):
            check_results.validate_report(missing_tier, self.gold)

        short_list = copy.deepcopy(self.baseline)
        short_list["ui_matrix"]["records"].pop()
        short_list["ui_matrix"]["record_count"] = 50
        short_list["ui_matrix"]["ok_count"] = 50
        with self.assertRaises(check_results.ResultValidationError):
            check_results.validate_report(short_list, self.gold)

    def test_rejects_forged_frozen_pass(self) -> None:
        for key in ("frozen_cp311", "frozen_cp313"):
            forged = copy.deepcopy(self.baseline)
            forged["frozen_builds"][key] = "PASS"
            with self.assertRaises(check_results.ResultValidationError):
                check_results.validate_report(forged, self.gold)

        empty_reason = copy.deepcopy(self.baseline)
        empty_reason["frozen_builds"]["frozen_reason"] = "   "
        with self.assertRaises(check_results.ResultValidationError):
            check_results.validate_report(empty_reason, self.gold)

    def test_cli_standalone_and_report_modes(self) -> None:
        proc_mut = subprocess.run(
            [sys.executable, "-X", "utf8", str(CHECK_RESULTS_PATH), "--mutations"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc_mut.returncode, 0, proc_mut.stderr)
        mut_json = json.loads(proc_mut.stdout)
        self.assertTrue(mut_json["ok"])
        self.assertGreaterEqual(mut_json["mutations"]["caught_mutations"], 20)

        with tempfile.TemporaryDirectory(prefix="w32_test_rep_") as td:
            rep_path = Path(td) / "report.json"
            rep_path.write_text(json.dumps(self.baseline, ensure_ascii=False, indent=2), encoding="utf-8")
            proc_rep = subprocess.run(
                [sys.executable, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(rep_path), "--mutations"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc_rep.returncode, 0, proc_rep.stderr)
            rep_json = json.loads(proc_rep.stdout)
            self.assertTrue(rep_json["report_validation"]["ok"])
            self.assertTrue(rep_json["mutations"]["ok"])

            bad = copy.deepcopy(self.baseline)
            bad["copy_guard"]["double_click_writes"] = 2
            rep_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
            proc_bad = subprocess.run(
                [sys.executable, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(rep_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertNotEqual(proc_bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
