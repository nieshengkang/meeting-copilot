"""Unit tests for `tools/eval/w29_5/check_results.py` (M29-QA-502, Round 2)."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER_PATH = REPO_ROOT / "tools" / "eval" / "w29_5" / "check_results.py"
CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w29_5" / "cases.json"
EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w29_5" / "gold" / "expected.json"


def _load_checker():
    spec = importlib.util.spec_from_file_location("w29_5_check_results_r2", str(CHECKER_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["w29_5_check_results_r2"] = mod
    spec.loader.exec_module(mod)
    return mod


def _build_valid_fixture(mod):
    cases_doc = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    expected_doc = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    cases_sha = mod._sha256_lf(CASES_PATH)
    expected_sha = mod._sha256_lf(EXPECTED_PATH)
    target_sha = "1" * 40
    base_sha = "2" * 40
    gate_sha = "3" * 40
    art_shas = {
        "ordinary": "a" * 64,
        "w28_only": "b" * 64,
        "w29_candidate": "c" * 64,
        "missing_dep": "d" * 64,
        "probe": "e" * 64,
    }
    iso_root = (REPO_ROOT.parent / ".w29-5-unit-scratch").resolve()
    manifest = {
        "run_id": "w295-unit-run-001",
        "abi": "cp313",
        "base_sha": base_sha,
        "target_sha": target_sha,
        "isolation_root": str(iso_root),
        "cases_sha256": cases_sha,
        "expected_sha256": expected_sha,
        "artifacts": {
            k: {"exe_path": str(iso_root / f"{k}.exe"), "exe_sha256": v}
            for k, v in art_shas.items()
        },
    }
    results = {
        "schema_version": "w29_5.results.v1",
        "run_id": "w295-unit-run-001",
        "abi": "cp313",
        "base_sha": base_sha,
        "target_sha": target_sha,
        "gate_code_sha": gate_sha,
        "cases_sha256": cases_sha,
        "expected_sha256": expected_sha,
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "desktop_gui_cold_start": "NOT_EXECUTED",
        "audio_devices_permission": "option_a_readonly_enum",
        "audio_devices_enum_count": 2,
        "ok": True,
        "cases_observed": copy.deepcopy(expected_doc["expected_by_case"]),
        "scenarios": {
            "W29-57-01": {
                "ok": True,
                "evidence_mode": mod.EXACT_EVIDENCE_MODES["W29-57-01"],
                "client_bundled_from": "frontend/src/services/apiClient.ts",
                "prepare_roundtrip_ops": 7,
                "audit_roundtrip_ops": 7,
                "audit_7_pending_slots": [7],
                "audit_120_pending_slots": [120],
                "audit_121_status": 422,
                "audit_weak4_status": 422,
                "audit_empty_status": 422,
                "payload_65537_status": 413,
                "reselect_source_rereads": 0,
                "cancel_source_rereads": 0,
                "release_invalidates_old_ticket_status": 404,
                "release_invalidates_old_ticket_code": "NOT_FOUND",
                "v3_v4_race_isolated": True,
                "controlled_clock_negatives": {
                    "evidence_mode": "controlled_clock_negative",
                    "expired_410_status": 410,
                    "expired_410_code": "AGENT_EXPIRED",
                    "expired_ticket_renewed": False,
                    "timeout_504_status": 504,
                    "timeout_504_code": "AGENT_TIMEOUT",
                    "internal_500_status": 500,
                    "internal_500_code": "INTERNAL_ERROR",
                    "unavailable_503_status": 503,
                    "unavailable_503_code": "AGENT_UNAVAILABLE",
                    "capacity_429_status": 429,
                    "capacity_429_ticket_preserved": True,
                    "capacity_429_ticket_renewed": False,
                    "terminal_get_200_expired": True,
                    "terminal_get_has_ticket": False,
                    "terminal_get_has_result": False,
                },
            },
            "W29-57-02": {
                "ok": True,
                "evidence_mode": mod.EXACT_EVIDENCE_MODES["W29-57-02"],
                "variants": {
                    "ordinary": {
                        "exe_sha256": art_shas["ordinary"],
                        "size_bytes": 100_000_000,
                        "agent_status": 404,
                        "health_status": 200,
                        "pyz_toc_count": 500,
                        "pyz_has_agent": False,
                        "pyz_has_langgraph": False,
                    },
                    "w28_only": {
                        "exe_sha256": art_shas["w28_only"],
                        "size_bytes": 110_000_000,
                        "caps_status": 200,
                        "caps_version": "w28.1",
                        "caps_keys": ["max_topics", "prepare", "version", "watch"],
                        "audit_create_status": 404,
                        "prepare_ok": True,
                        "prepare_empty_ok": True,
                        "pyz_toc_count": 600,
                        "pyz_has_audit": False,
                    },
                    "w29_candidate": {
                        "exe_sha256": art_shas["w29_candidate"],
                        "size_bytes": 112_000_000,
                        "caps_status": 200,
                        "caps_version": "w29.1",
                        "caps_keys": ["audit", "audit_max_clauses", "audit_max_weak_clues", "max_topics", "prepare", "version", "watch"],
                        "prepare_ok": True,
                        "audit_7_pending_slots": [7],
                        "audit_120_pending_slots": [120],
                        "audit_121_status": 422,
                        "health_status": 200,
                    },
                    "missing_dep": {
                        "exe_sha256": art_shas["missing_dep"],
                        "size_bytes": 109_000_000,
                        "health_status": 200,
                        "agent_status": 503,
                        "agent_code": "AGENT_UNAVAILABLE",
                    },
                    "probe": {
                        "exe_sha256": art_shas["probe"],
                        "size_bytes": 30_000_000,
                        "probe_ok": True,
                    },
                    "j4_isolated": {
                        "w28_combo_error": "ConfigError",
                        "w29_combo_error": "ConfigError",
                        "standalone_j4_agent_status": 404,
                    },
                },
                "missing_variant_negative_rejected": True,
                "cold_start": {
                    "trials": 10,
                    "ordinary_ms": [1000.0] * 10,
                    "w28_only_ms": [1040.0] * 10,
                    "w29_candidate_ms": [1060.0] * 10,
                    "ordinary_median_ms": 1000.0,
                    "w28_only_median_ms": 1040.0,
                    "w29_candidate_median_ms": 1060.0,
                    "w28_size_delta_bytes": 10_000_000,
                    "w29_size_delta_bytes": 12_000_000,
                    "w28_median_increase_ratio": 0.04,
                    "w29_median_increase_ratio": 0.06,
                },
            },
            "W29-57-03": {
                "ok": True,
                "evidence_mode": mod.EXACT_EVIDENCE_MODES["W29-57-03"],
                "sessions_rotated": 100,
                "group_max_size": 50,
                "post_eviction": {
                    "active_count": 0,
                    "retained_count": 0,
                    "dedup_count": 0,
                    "session_index_count": 0,
                    "active_timer_count": 0,
                    "old_ticket_status": 404,
                    "old_delete_status": 404,
                },
                "capacity_65": {
                    "retained_at_64": 64,
                    "create_65_status": 429,
                    "create_65_code": "AGENT_CAPACITY",
                    "post_ttl_create_status": 201,
                },
                "cleanup_fault_subprocess": {
                    "separate_subprocesses": True,
                    "aclose_false_status": 503,
                    "aclose_false_get_state": "FAILED",
                    "aclose_false_disabled": True,
                    "aclose_false_active_count": 1,
                    "aclose_false_subsequent_create_status": 503,
                    "aclose_exc_status": 503,
                    "aclose_exc_get_state": "FAILED",
                    "aclose_exc_disabled": True,
                    "aclose_exc_active_count": 1,
                    "aclose_exc_subsequent_create_status": 503,
                    "sentinel_leaked": False,
                },
                "tracing_outbound_hits": 0,
                "llm_outbound_hits": 0,
                "agent_db_writes": 0,
                "schema_version": 8,
            },
            "W29-57-04": {
                "ok": True,
                "evidence_mode": mod.EXACT_EVIDENCE_MODES["W29-57-04"],
                "run_id": "w295-unit-run-001",
                "process_pid": 12345,
                "timeline_ms": {
                    "graph_block_start_ms": 10.0,
                    "explain_backlog_start_ms": 20.0,
                    "stop_recording_start_ms": 30.0,
                    "stop_recording_done_ms": 40.0,
                    "graph_block_end_ms": 50.0,
                },
                "stop_recording_final_state": "idle",
                "explain_backpressure": {
                    "max_active_streams": 2,
                    "backlog_3_merged": False,
                    "backlog_4_merged": True,
                    "merge_label": "合并解释",
                },
                "watch_visibility": {
                    "denominator": 1000,
                    "dup_refs": 0,
                    "missed_corrections": 0,
                    "samples_ms": [0.5] * 1000,
                    "p95_ms": 0.5,
                },
                "legacy_cold_start_ms": 120.0,
                "desktop_gui_cold_start": "NOT_EXECUTED",
            },
        },
    }
    return manifest, results, cases_doc, expected_doc, cases_sha, expected_sha


class TestW295CheckResults(unittest.TestCase):
    def test_valid_results_pass(self) -> None:
        mod = _load_checker()
        manifest, results, cases_doc, expected_doc, cases_sha, expected_sha = _build_valid_fixture(mod)
        assert mod.score_results(
            results,
            manifest,
            cases_doc=cases_doc,
            expected_doc=expected_doc,
            cases_sha256=cases_sha,
            expected_sha256=expected_sha,
            expected_gate_sha=results["gate_code_sha"],
            expected_base_sha=results["base_sha"],
            expected_target_sha=results["target_sha"],
            repo_root=REPO_ROOT,
        ) == []

    def test_all_30_mutations_detected(self) -> None:
        mod = _load_checker()
        manifest, results, cases_doc, expected_doc, cases_sha, expected_sha = _build_valid_fixture(mod)
        det, total, missed = mod._apply_mutations(
            results,
            manifest,
            cases_doc=cases_doc,
            expected_doc=expected_doc,
            cases_sha256=cases_sha,
            expected_sha256=expected_sha,
        )
        assert total == 30
        assert det == 30
        assert missed == []

    def test_duplicate_json_key_rejected(self) -> None:
        mod = _load_checker()
        with tempfile.TemporaryDirectory() as td:
            dup_path = Path(td) / "dup.json"
            dup_path.write_text('{"a": 1, "a": 2}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "DUPLICATE_JSON_KEY:a"):
                mod.load_json_strict(dup_path)

    def test_binding_sha_and_leak_scanners(self) -> None:
        mod = _load_checker()
        manifest, results, cases_doc, expected_doc, cases_sha, expected_sha = _build_valid_fixture(mod)
        # Wrong expected_gate_sha
        assert "EXPECTED_GATE_SHA_MISMATCH" in mod.score_results(
            results, manifest, cases_doc=cases_doc, expected_doc=expected_doc,
            cases_sha256=cases_sha, expected_sha256=expected_sha, expected_gate_sha="f" * 40,
        )
        # Wrong cases_sha256
        assert "CASES_SHA256_MISMATCH" in mod.score_results(
            results, manifest, cases_doc=cases_doc, expected_doc=expected_doc,
            cases_sha256="f" * 64, expected_sha256=expected_sha,
        )
        # Hex key leak
        bad = copy.deepcopy(results)
        bad["scenarios"]["W29-57-01"]["ABCDEF01" * 4] = "x"
        assert any("HEX_KEY_LEAK" in e for e in mod.score_results(
            bad, manifest, cases_doc=cases_doc, expected_doc=expected_doc,
            cases_sha256=cases_sha, expected_sha256=expected_sha,
        ))

    def test_missing_manifest_variant_and_duplicate_sha_rejected(self) -> None:
        mod = _load_checker()
        manifest, results, cases_doc, expected_doc, cases_sha, expected_sha = _build_valid_fixture(mod)
        m_miss = copy.deepcopy(manifest)
        del m_miss["artifacts"]["probe"]
        assert any("MANIFEST_MISSING_ARTIFACT:probe" in e for e in mod.validate_manifest(m_miss, repo_root=REPO_ROOT))

        m_dup = copy.deepcopy(manifest)
        m_dup["artifacts"]["w28_only"]["exe_sha256"] = m_dup["artifacts"]["ordinary"]["exe_sha256"]
        assert any("MANIFEST_DUPLICATE_ARTIFACT_SHA" in e for e in mod.validate_manifest(m_dup, repo_root=REPO_ROOT))

    def test_cli_mutations_and_pinned_sha_exit_zero(self) -> None:
        mod = _load_checker()
        manifest, results, *_ = _build_valid_fixture(mod)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mpath = tmp / "manifest.json"
            rpath = tmp / "results.json"
            mpath.write_text(json.dumps(manifest), encoding="utf-8")
            rpath.write_text(json.dumps(results), encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(CHECKER_PATH),
                    "--manifest",
                    str(mpath),
                    "--results",
                    str(rpath),
                    "--expected-gate-sha",
                    results["gate_code_sha"],
                    "--expected-base-sha",
                    results["base_sha"],
                    "--expected-target-sha",
                    results["target_sha"],
                    "--mutations",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
            assert "30/30 detected (PASS)" in proc.stdout


if __name__ == "__main__":
    unittest.main()
