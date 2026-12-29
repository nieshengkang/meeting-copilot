"""Unit tests for Wave 28 independent scorer `tools/eval/w28/check_results.py`."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent / "eval" / "w28" / "check_results.py"
_SPEC = importlib.util.spec_from_file_location("w28_check_results", _SCRIPT)
assert _SPEC and _SPEC.loader
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["w28_check_results"] = _MOD
_SPEC.loader.exec_module(_MOD)


def _valid_fixture() -> tuple[dict, dict]:
    sha = "a" * 40
    manifest = {"abi": "cp313", "run_id": "w28-unit-001", "target_sha": sha}
    samples_1000 = [0.5] * 1000
    off_samples = [85.0 + (i * 0.1) for i in range(30)]
    on_samples = [85.5 + (i * 0.1) for i in range(30)]
    off_p95 = _MOD._pct(off_samples, 95.0)
    on_p95 = _MOD._pct(on_samples, 95.0)
    bp_ratio = round((on_p95 / off_p95) - 1.0, 4)
    ord_boot = [2800.0 + i * 10 for i in range(10)]
    cand_boot = [2850.0 + i * 10 for i in range(10)]
    ui_records = [
        {
            "scene": s,
            "viewport": vp,
            "scale": sc,
            "ok": True,
            "controls_reachable": True,
            "focus_visible": True,
            "status_text_present": True,
            "theme_applied": True,
            "evidence_mode": "vitest_jsdom_component_render",
        }
        for s in ("prepare", "watch", "wrap", "watch-dark")
        for vp in ("1280x720", "1440x900", "1920x1080")
        for sc in ("100%", "125%")
    ]
    results = {
        "abi": "cp313",
        "run_id": "w28-unit-001",
        "target_sha": sha,
        "gate_code_sha": sha,
        "ok": True,
        "scenarios": {
            "W28-13-01": {
                "ok": True,
                "evidence_mode": "synthetic_perf_node",
                "rounds": [
                    {
                        "denominator": 1000,
                        "unique_entries": 900,
                        "dup_refs": 0,
                        "missed_corrections": 0,
                        "p50_ms": 0.5,
                        "p95_ms": 0.5,
                        "samples_ms": samples_1000,
                    }
                    for _ in range(3)
                ],
            },
            "W28-13-02": {
                "ok": True,
                "evidence_mode": "real_explain_service_with_watch_reducer_mock_llm",
                "max_active_streams": 2,
                "backlog_3_peak_streams": 2,
                "backlog_4_peak_streams": 2,
                "backlog_3_merged": False,
                "backlog_4_merged": True,
                "merge_label": "合并解释",
                "watch_projection_events": 120,
                "duplicate_events_filtered": 60,
                "first_frame_off_samples_ms": off_samples,
                "first_frame_on_samples_ms": on_samples,
                "first_frame_off_p95_ms": off_p95,
                "first_frame_on_p95_ms": on_p95,
                "p95_increase_ratio": bp_ratio,
            },
            "W28-13-03": {
                "ok": True,
                "evidence_mode": "frozen_windows_onedir",
                "smoke_identity_ok": True,
                "smoke_abi": "cp313",
                "smoke_target_sha": sha,
                "smoke_run_id": "w28-unit-001",
                "smoke_ok": True,
                "ordinary_legacy_smoke_ok": True,
                "ordinary_legacy_smoke_returncode": 0,
                "bundle_checks_ok": True,
                "probe_checks_ok": True,
                "missing_dep_health_ok": True,
                "ordinary_ok": 10,
                "candidate_ok": 10,
                "ordinary_boot_ms": ord_boot,
                "candidate_boot_ms": cand_boot,
                "ordinary_median_ms": 2845.0,
                "candidate_median_ms": 2895.0,
                "median_increase_ratio": round((2895.0 / 2845.0) - 1.0, 4),
                "size_delta_bytes": 11 * 1024 * 1024,
            },
            "W28-13-04": {
                "ok": True,
                "evidence_mode": "vitest_jsdom_component_render",
                "record_count": 24,
                "records": ui_records,
            },
            "W28-13-05": {
                "ok": True,
                "evidence_mode": "frozen_fault_injection_and_vitest",
                "prepare_identity_ok": True,
                "prepare_abi": "cp313",
                "prepare_target_sha": sha,
                "prepare_run_id": "w28-unit-001",
                "prepare_ok": True,
                "prepare_all_cases_ok": True,
                "prepare_case_results": {f"W28-12-0{i}": True for i in range(1, 7)},
                "stale_resume_rejected": True,
                "cancel_and_empty_clean": True,
                "stop_unblocked_verified_in_vitest": True,
                "stop_unblocked_vitest": {"ok": True, "returncode": 0},
            },
            "W28-13-06": {
                "ok": True,
                "evidence_mode": "offline_gate_and_frozen_fallback",
                "architecture_gate": {"ok": True, "returncode": 0},
                "fixture_mutations": {"ok": True, "returncode": 0},
                "watch_windows_static": {"ok": True, "returncode": 0},
                "prepare_identity_ok": True,
                "ordinary_fallback_ok": True,
                "unverified_real": ["live_wasapi_asr_streaming"],
            },
        },
    }
    return results, manifest


class TestW28CheckResults(unittest.TestCase):
    def test_valid_fixture_and_all_mutations_detected(self) -> None:
        results, manifest = _valid_fixture()
        self.assertEqual(_MOD.score_results(results, manifest), [])
        muts = _MOD._run_mutations(results, manifest)
        self.assertGreaterEqual(len(muts), 17)
        for m in muts:
            with self.subTest(mutation=m["mutation"]):
                self.assertTrue(m["detected"], f"Mutation {m['mutation']} missed: {m['errors']}")

    def test_rejects_run_id_target_sha_and_top_level_ok_mismatch(self) -> None:
        results, manifest = _valid_fixture()
        results["run_id"] = "wrong-run"
        results["target_sha"] = "b" * 40
        results["scenarios"]["W28-13-06"]["ok"] = False
        errs = _MOD.score_results(results, manifest)
        self.assertIn("RUN_ID_MISMATCH", errs)
        self.assertIn("TARGET_SHA_MISMATCH", errs)
        self.assertIn("TOP_LEVEL_OK_MISMATCH", errs)


if __name__ == "__main__":
    unittest.main()
