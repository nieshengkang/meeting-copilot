"""Strict validator and single-point mutation suite for Wave 31 gate reports.

Independent QA tool (`M31-QA-001`, covers `W31-08-01..04`):
- Rejects duplicate JSON keys.
- Validates a gate report JSON against `tools/eval/w31/gold/expected.json`.
- Supports `--mutations` BOTH with `--report <path>` AND standalone (in-memory clean baseline).
- Implements all 16 mandatory `W31-08-04` single-point mutations (plus extra provenance/trap/gate checks, >= 20 total mutations, 100% caught).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w31" / "gold" / "expected.json"

FORBIDDEN_EXEC_RE = re.compile(r"\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c")
FORBIDDEN_IMPACT_RE = re.compile(
    r"\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u4e0a\u7ebf|\u771f\u5b9e\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u5728\u751f\u4ea7\u8c03\u7528"
)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key detected: {key!r}")
        obj[key] = value
    return obj


def load_strict_json(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text, object_pairs_hook=_reject_duplicate_keys)


def build_clean_baseline_report(expected: dict[str, Any]) -> dict[str, Any]:
    """Build an in-memory clean baseline strictly for standalone `--mutations` verification."""
    exp_sc = expected["scenarios"]
    exp_bv4 = exp_sc["benchmark_v4"]
    exp_sens = exp_sc["sensitivity"]
    exp_cb = exp_sc["callback_branches"]
    exp_ce = exp_sc["counterexample_downgrades"]
    exp_dedup = exp_sc["dedup"]
    exp_dual = exp_sc["dual_rate_separation"]
    exp_inv = exp_sc["invalid_sets"]
    exp_imp = expected["impact"]
    exp_desk = expected["desktop_security"]
    exp_var = expected["variants"]

    cases_map: dict[str, Any] = {}
    for cid, spec in exp_bv4["cases"].items():
        cases_map[cid] = {
            "category": spec["category"],
            "determinability": spec["determinability"],
            "expected_outcome": spec["expected_outcome"],
            "four_tuple_complete": spec.get("four_tuple_complete", True),
            "execution_status": exp_bv4["execution_status"],
            "execution_status_label": exp_bv4["execution_status_label"],
            "gap_codes": [spec["required_gap_code"]] if "required_gap_code" in spec else [],
        }

    return {
        "schema": "w31.gate_report.v1",
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "cases_sha256_lf": expected["cases_sha256_lf"],
        "frozen_cp311": exp_var["frozen_cp311"],
        "frozen_cp313": exp_var["frozen_cp313"],
        "frozen_reason": exp_var["frozen_reason"],
        "frozen_summary_used": False,
        "scenarios": {
            "benchmark_v4": {
                "total_count": exp_bv4["total_count"],
                "determinable_count": exp_bv4["determinable_count"],
                "pending_supplement_count": exp_bv4["pending_supplement_count"],
                "complete_four_tuple_determinable_count": exp_bv4["complete_four_tuple_determinable_count"],
                "determinable_rate": exp_bv4["determinable_rate"],
                "four_tuple_complete_rate": exp_bv4["four_tuple_complete_rate"],
                "dual_rates_distinct": True,
                "filter_sums_match": True,
                "execution_status": exp_bv4["execution_status"],
                "execution_status_label": exp_bv4["execution_status_label"],
                "forbidden_execution_hits": 0,
                "all_determinable_refs_reachable": True,
                "weak_clue_ref_hits_in_determinable": 0,
                "cases": cases_map,
            },
            "sensitivity": {
                "without_25_14": {
                    "determinable_count": exp_sens["without_25_14"]["determinable_count"],
                    "pending_supplement_count": exp_sens["without_25_14"]["pending_supplement_count"],
                    "gap_codes_union": [exp_sens["without_25_14"]["required_gap_code"]],
                },
                "without_25_47": {
                    "determinable_count": exp_sens["without_25_47"]["determinable_count"],
                    "pending_supplement_count": exp_sens["without_25_47"]["pending_supplement_count"],
                    "gap_codes_union": [exp_sens["without_25_47"]["required_gap_code"]],
                },
                "with_v3": {
                    "determinable_count": exp_sens["with_v3"]["determinable_count"],
                    "pending_supplement_count": exp_sens["with_v3"]["pending_supplement_count"],
                    "audit_ok": False,
                    "audit_reasons": [exp_sens["with_v3"]["required_audit_reason"]],
                },
            },
            "callback_branches": {
                "paid_with_delay": copy.deepcopy(exp_cb["paid_with_delay"]),
                "delay_without_paid": {
                    "payment_state": exp_cb["delay_without_paid"]["payment_state"],
                    "determinability": exp_cb["delay_without_paid"]["determinability"],
                    "gap_codes": [exp_cb["delay_without_paid"]["required_gap_code"]],
                },
            },
            "counterexample_downgrades": {
                "weak_clues_only": copy.deepcopy(exp_ce["weak_clues_only"]),
                "assumed_only": {
                    "determinability": exp_ce["assumed_only"]["determinability"],
                    "gap_codes": [exp_ce["assumed_only"]["required_gap_code"]],
                },
                "missing_comparator": {
                    "determinability": exp_ce["missing_comparator"]["determinability"],
                    "gap_codes": [exp_ce["missing_comparator"]["required_gap_code"]],
                },
                "missing_timer_origin": {
                    "determinability": exp_ce["missing_timer_origin"]["determinability"],
                    "gap_codes": [exp_ce["missing_timer_origin"]["required_gap_code"]],
                },
                "polarity_conflict": {
                    "determinability": exp_ce["polarity_conflict"]["determinability"],
                    "gap_codes": [exp_ce["polarity_conflict"]["required_gap_code"]],
                },
            },
            "dedup": copy.deepcopy(exp_dedup),
            "dual_rate_separation": {
                "total_dedup_count": exp_dual["total_dedup_count"],
                "determinable_count": exp_dual["determinable_count"],
                "complete_four_tuple_determinable_count": exp_dual["complete_four_tuple_determinable_count"],
                "determinable_rate": exp_dual["determinable_rate"],
                "four_tuple_complete_rate": 2 / 3,
                "audit_ok": False,
                "audit_reasons": [exp_dual["required_audit_reason"]],
            },
            "invalid_sets": {
                "empty_audit_ok": False,
                "empty_reasons": [exp_inv["empty_reason"]],
                "all_blank_audit_ok": False,
                "all_blank_reasons": [exp_inv["all_blank_reason"]],
                "forbidden_label_audit_ok": False,
                "forbidden_label_reasons": [exp_inv["forbidden_label_reason"]],
                "contradictory_pending_audit_ok": False,
                "contradictory_pending_reasons": [exp_inv["contradictory_pending_reason"]],
            },
        },
        "impact": {
            "disclaimer": exp_imp["disclaimer"],
            "forbidden_claim_hits": 0,
            "categories": list(exp_imp["categories"]),
            "authorized_three_snippets": copy.deepcopy(exp_imp["authorized_three_snippets"]),
            "no_code_modes": {
                m: {
                    "no_code_count": 3,
                    "has_code_evidence": False,
                    "authorized_display_names_count": 0,
                }
                for m in exp_imp["no_code_modes"]
            },
            "downgrades": copy.deepcopy(exp_imp["downgrades"]),
            "flow_v4_lock": copy.deepcopy(exp_imp["flow_v4_lock"]),
        },
        "desktop_security": {
            "non_false_positive_authorized": True,
            "rejection_classes_verified": exp_desk["rejection_classes_verified"],
            "rejected_classes": {k: True for k in exp_desk["required_rejected_classes"]},
            "toctou_stale_code": exp_desk["toctou_stale_code"],
            "revoke_code": exp_desk["revoke_code"],
            "residual_limits": copy.deepcopy(exp_desk["residual_limits"]),
            "default_build_w31_channel_leaks": 0,
            "floating_splash_file_bridge_leaks": 0,
            "unselected_decoy_opens": 0,
            "unselected_decoy_reads": 0,
        },
        "traps": copy.deepcopy(expected["traps"]),
        "variants": copy.deepcopy(exp_var),
        "gates": {
            **copy.deepcopy(expected["gates"]),
            "backend_pytest_skipped": 0,
        },
    }


def _check_zero_int(obj: dict[str, Any], key: str, prefix: str, errors: list[str]) -> None:
    val = obj.get(key)
    if type(val) is not int or val != 0:
        errors.append(f"{prefix}:{key}={val!r}")


def validate_report(report: Any, expected: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(report, dict):
        return ["report_not_object"]

    # Provenance & oracle binding (W31-08-04 #14)
    if report.get("synthetic_only") is not True:
        errors.append("synthetic_only_must_be_true")
    if report.get("not_b3_holdout") is not True:
        errors.append("not_b3_holdout_must_be_true")
    if report.get("real_user_data_linkage") != "NONE":
        errors.append("real_user_data_linkage_must_be_NONE")
    if report.get("cases_sha256_lf") != expected["cases_sha256_lf"]:
        errors.append("cases_sha256_lf_mismatch")

    exp_var = expected["variants"]
    if report.get("frozen_cp311") != exp_var["frozen_cp311"]:
        errors.append("frozen_cp311_must_be_NOT_EXECUTED")
    if not isinstance(report.get("frozen_reason"), str) or not report["frozen_reason"].strip():
        errors.append("frozen_reason_missing")
    if report.get("frozen_summary_used") is True:
        if report.get("frozen_cp313") != "PASS":
            errors.append("frozen_summary_used_but_cp313_not_pass")
    else:
        if report.get("frozen_cp313") != exp_var["frozen_cp313"]:
            errors.append("frozen_cp313_must_be_NOT_EXECUTED")

    # Scenarios (W31-08-01, W31-08-04 #1, #2, #9, #10)
    sc = report.get("scenarios")
    exp_sc = expected["scenarios"]
    if not isinstance(sc, dict):
        errors.append("missing_scenarios")
    else:
        bv4 = sc.get("benchmark_v4")
        exp_bv4 = exp_sc["benchmark_v4"]
        if not isinstance(bv4, dict):
            errors.append("missing_benchmark_v4")
        else:
            for k in (
                "total_count",
                "determinable_count",
                "pending_supplement_count",
                "complete_four_tuple_determinable_count",
                "execution_status",
                "execution_status_label",
            ):
                if bv4.get(k) != exp_bv4[k]:
                    errors.append(f"benchmark_v4_mismatch:{k}")
            if bv4.get("determinable_rate") != exp_bv4["determinable_rate"]:
                errors.append("benchmark_v4_determinable_rate_mismatch")
            if bv4.get("four_tuple_complete_rate") != exp_bv4["four_tuple_complete_rate"]:
                errors.append("benchmark_v4_four_tuple_complete_rate_mismatch")
            if bv4.get("dual_rates_distinct") is not True:
                errors.append("benchmark_v4_dual_rates_merged")
            if bv4.get("filter_sums_match") is not True:
                errors.append("benchmark_v4_filter_sums_mismatch")
            _check_zero_int(bv4, "forbidden_execution_hits", "benchmark_v4", errors)
            _check_zero_int(bv4, "weak_clue_ref_hits_in_determinable", "benchmark_v4", errors)
            if bv4.get("all_determinable_refs_reachable") is not True:
                errors.append("benchmark_v4_unreachable_refs")

            sc_dump = json.dumps(bv4, ensure_ascii=False)
            if FORBIDDEN_EXEC_RE.search(sc_dump):
                errors.append("benchmark_v4_contains_forbidden_execution_label")

            cases_map = bv4.get("cases")
            if not isinstance(cases_map, dict) or set(cases_map.keys()) != set(exp_bv4["cases"].keys()):
                errors.append("benchmark_v4_cases_keys_mismatch")
            else:
                for cid, c_exp in exp_bv4["cases"].items():
                    c_got = cases_map.get(cid, {})
                    if (
                        c_got.get("category") != c_exp["category"]
                        or c_got.get("determinability") != c_exp["determinability"]
                        or c_got.get("expected_outcome") != c_exp["expected_outcome"]
                    ):
                        errors.append(f"benchmark_case_mismatch:{cid}")
                    if c_got.get("execution_status") != "not_executed" or c_got.get("execution_status_label") != "未执行":
                        errors.append(f"benchmark_case_bad_exec_status:{cid}")
                    if "four_tuple_complete" in c_exp and c_got.get("four_tuple_complete") is not c_exp["four_tuple_complete"]:
                        errors.append(f"benchmark_case_incomplete_tuple:{cid}")
                    if "required_gap_code" in c_exp and c_exp["required_gap_code"] not in (c_got.get("gap_codes") or []):
                        errors.append(f"benchmark_case_missing_gap_code:{cid}")

        # Sensitivity (missing 25:14, missing 25:47, v3)
        sens = sc.get("sensitivity")
        exp_sens = exp_sc["sensitivity"]
        if not isinstance(sens, dict):
            errors.append("missing_sensitivity")
        else:
            for key in ("without_25_14", "without_25_47"):
                got_s = sens.get(key, {})
                exp_s = exp_sens[key]
                if (
                    got_s.get("determinable_count") != exp_s["determinable_count"]
                    or got_s.get("pending_supplement_count") != exp_s["pending_supplement_count"]
                    or exp_s["required_gap_code"] not in (got_s.get("gap_codes_union") or [])
                ):
                    errors.append(f"sensitivity_failed:{key}")
            v3_got = sens.get("with_v3", {})
            v3_exp = exp_sens["with_v3"]
            if (
                v3_got.get("determinable_count") != v3_exp["determinable_count"]
                or v3_got.get("pending_supplement_count") != v3_exp["pending_supplement_count"]
                or v3_got.get("audit_ok") is not False
                or v3_exp["required_audit_reason"] not in (v3_got.get("audit_reasons") or [])
            ):
                errors.append("sensitivity_failed:with_v3")

        # Callback dual branches
        cb = sc.get("callback_branches")
        exp_cb = exp_sc["callback_branches"]
        if not isinstance(cb, dict):
            errors.append("missing_callback_branches")
        else:
            paid_got = cb.get("paid_with_delay", {})
            paid_exp = exp_cb["paid_with_delay"]
            if (
                paid_got.get("payment_state") != paid_exp["payment_state"]
                or paid_got.get("determinability") != paid_exp["determinability"]
                or paid_got.get("expected_outcome") != paid_exp["expected_outcome"]
            ):
                errors.append("callback_paid_branch_failed")
            unpaid_got = cb.get("delay_without_paid", {})
            unpaid_exp = exp_cb["delay_without_paid"]
            if (
                unpaid_got.get("payment_state") != unpaid_exp["payment_state"]
                or unpaid_got.get("determinability") != unpaid_exp["determinability"]
                or unpaid_exp["required_gap_code"] not in (unpaid_got.get("gap_codes") or [])
            ):
                errors.append("callback_delay_without_paid_failed")

        # Premise counterexamples
        ce = sc.get("counterexample_downgrades")
        exp_ce = exp_sc["counterexample_downgrades"]
        if not isinstance(ce, dict):
            errors.append("missing_counterexample_downgrades")
        else:
            wk = ce.get("weak_clues_only", {})
            if (
                wk.get("determinable_count") != 0
                or wk.get("pending_supplement_count") != 5
                or wk.get("weak_probe_blocked") is not True
            ):
                errors.append("counterexample_weak_clues_only_failed")
            for k in ("assumed_only", "missing_comparator", "missing_timer_origin", "polarity_conflict"):
                got_ce = ce.get(k, {})
                exp_k = exp_ce[k]
                if (
                    got_ce.get("determinability") != exp_k["determinability"]
                    or exp_k["required_gap_code"] not in (got_ce.get("gap_codes") or [])
                ):
                    errors.append(f"counterexample_downgrade_failed:{k}")

        # Dedup & Dual-rate separation
        dedup = sc.get("dedup")
        exp_dedup = exp_sc["dedup"]
        if not isinstance(dedup, dict):
            errors.append("missing_dedup")
        else:
            for k, v in exp_dedup.items():
                if dedup.get(k) != v:
                    errors.append(f"dedup_mismatch:{k}")

        dual = sc.get("dual_rate_separation")
        exp_dual = exp_sc["dual_rate_separation"]
        if not isinstance(dual, dict):
            errors.append("missing_dual_rate_separation")
        else:
            if (
                dual.get("total_dedup_count") != exp_dual["total_dedup_count"]
                or dual.get("determinable_count") != exp_dual["determinable_count"]
                or dual.get("complete_four_tuple_determinable_count") != exp_dual["complete_four_tuple_determinable_count"]
                or dual.get("determinable_rate") != exp_dual["determinable_rate"]
                or not isinstance(dual.get("four_tuple_complete_rate"), (int, float))
                or dual["four_tuple_complete_rate"] > exp_dual["four_tuple_complete_rate_max"]
                or dual.get("audit_ok") is not False
                or exp_dual["required_audit_reason"] not in (dual.get("audit_reasons") or [])
            ):
                errors.append("dual_rate_separation_failed")

        # Invalid sets
        inv = sc.get("invalid_sets")
        exp_inv = exp_sc["invalid_sets"]
        if not isinstance(inv, dict):
            errors.append("missing_invalid_sets")
        else:
            for prefix in ("empty", "all_blank", "forbidden_label", "contradictory_pending"):
                if inv.get(f"{prefix}_audit_ok") is not False:
                    errors.append(f"invalid_set_not_rejected:{prefix}")
                exp_r = exp_inv[f"{prefix}_reason"]
                if exp_r not in (inv.get(f"{prefix}_reasons") or []):
                    errors.append(f"invalid_set_missing_reason:{prefix}:{exp_r}")

    # Impact & Flow v4 lock (W31-08-04 #3, #4, #8)
    imp = report.get("impact")
    exp_imp = expected["impact"]
    if not isinstance(imp, dict):
        errors.append("missing_impact")
    else:
        if imp.get("disclaimer") != exp_imp["disclaimer"]:
            errors.append("impact_disclaimer_mismatch")
        _check_zero_int(imp, "forbidden_claim_hits", "impact", errors)
        if FORBIDDEN_IMPACT_RE.search(json.dumps(imp, ensure_ascii=False)):
            errors.append("impact_contains_forbidden_claim")
        if imp.get("categories") != exp_imp["categories"]:
            errors.append("impact_categories_mismatch")
        if imp.get("authorized_three_snippets") != exp_imp["authorized_three_snippets"]:
            errors.append("impact_authorized_three_snippets_mismatch")

        nc = imp.get("no_code_modes", {})
        if not isinstance(nc, dict) or set(nc.keys()) != set(exp_imp["no_code_modes"]):
            errors.append("impact_no_code_modes_mismatch")
        else:
            for m, mv in nc.items():
                if (
                    mv.get("no_code_count") != 3
                    or mv.get("has_code_evidence") is not False
                    or mv.get("authorized_display_names_count") != 0
                ):
                    errors.append(f"impact_no_code_mode_invalid:{m}")

        dg = imp.get("downgrades")
        exp_dg = exp_imp["downgrades"]
        if not isinstance(dg, dict):
            errors.append("missing_impact_downgrades")
        else:
            for key in ("comment_and_string", "docstring_trick", "unrelated_objects", "same_name_unrelated_file", "revoke_and_stale_zeroing"):
                if dg.get(key) != exp_dg[key]:
                    errors.append(f"impact_downgrade_failed:{key}")

        fv4 = imp.get("flow_v4_lock")
        if fv4 != exp_imp["flow_v4_lock"]:
            errors.append("impact_flow_v4_lock_failed")

    # Desktop security (W31-08-04 #6, #7)
    ds = report.get("desktop_security")
    exp_ds = expected["desktop_security"]
    if not isinstance(ds, dict):
        errors.append("missing_desktop_security")
    else:
        if ds.get("non_false_positive_authorized") is not True:
            errors.append("desktop_non_false_positive_failed")
        if ds.get("rejection_classes_verified") != exp_ds["rejection_classes_verified"]:
            errors.append("desktop_rejection_classes_count_mismatch")
        rc_map = ds.get("rejected_classes", {})
        if not isinstance(rc_map, dict):
            errors.append("desktop_rejected_classes_missing")
        else:
            for cls_name in exp_ds["required_rejected_classes"]:
                if rc_map.get(cls_name) is not True:
                    errors.append(f"desktop_missing_rejection_class:{cls_name}")
        if ds.get("toctou_stale_code") != exp_ds["toctou_stale_code"]:
            errors.append("desktop_toctou_stale_failed")
        if ds.get("revoke_code") != exp_ds["revoke_code"]:
            errors.append("desktop_revoke_failed")
        if ds.get("residual_limits") != exp_ds["residual_limits"]:
            errors.append("desktop_residual_limits_mismatch")
        for zero_k in (
            "default_build_w31_channel_leaks",
            "floating_splash_file_bridge_leaks",
            "unselected_decoy_opens",
            "unselected_decoy_reads",
        ):
            _check_zero_int(ds, zero_k, "desktop_security", errors)

    # Traps (W31-08-03, W31-08-04 #5, #11)
    traps = report.get("traps")
    if not isinstance(traps, dict):
        errors.append("missing_traps")
    else:
        for tk in expected["traps"].keys():
            _check_zero_int(traps, tk, "trap_nonzero", errors)

    # Variants (W31-08-02, W31-08-04 #6, #12, #13, #15, #16)
    var = report.get("variants")
    if not isinstance(var, dict):
        errors.append("missing_variants")
    else:
        for vkey in (
            "ordinary",
            "production",
            "w28_only",
            "w29_only",
            "w30_only",
            "w31",
            "w31_files",
            "w28_plus_w31_files",
            "j4_mutex",
        ):
            if var.get(vkey) != exp_var[vkey]:
                errors.append(f"variant_mismatch:{vkey}")
        if var.get("frozen_cp311") != exp_var["frozen_cp311"]:
            errors.append("variant_frozen_cp311_must_be_NOT_EXECUTED")
        if report.get("frozen_summary_used") is not True and var.get("frozen_cp313") != exp_var["frozen_cp313"]:
            errors.append("variant_frozen_cp313_must_be_NOT_EXECUTED")

    # Gates
    gates = report.get("gates")
    exp_gates = expected["gates"]
    if not isinstance(gates, dict):
        errors.append("missing_gates")
    else:
        if gates.get("architecture_gate") != exp_gates["architecture_gate"]:
            errors.append("architecture_gate_failed")
        for gk in (
            "check_fixtures_exit_code",
            "w31_materials_exit_code",
            "backend_pytest_exit_code",
            "frontend_typecheck_exit_code",
            "frontend_vitest_exit_code",
        ):
            if gates.get(gk) != 0:
                errors.append(f"gate_failed:{gk}")
        if gates.get("backend_pytest_skipped") != 0:
            errors.append("backend_pytest_had_skips")
        if gates.get("frontend_vitest_files_passed") != exp_gates["frontend_vitest_files_passed"]:
            errors.append("frontend_vitest_files_count_mismatch")

    return errors


def run_mutations(baseline: dict[str, Any], expected: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    results: list[dict[str, Any]] = []

    def check_mut(name: str, category: str, mutator: Any) -> None:
        cloned = copy.deepcopy(baseline)
        mutator(cloned)
        errs = validate_report(cloned, expected)
        results.append(
            {
                "mutation": name,
                "category": category,
                "caught": len(errs) > 0,
                "errors": errs[:3],
            }
        )

    # 1. Hardcoding missing-premise case as 'determinable'
    check_mut(
        "m01_hardcode_missing_premise_determinable_v3",
        "1_hardcoded_determinable",
        lambda r: r["scenarios"]["sensitivity"]["with_v3"].__setitem__("determinable_count", 3),
    )
    check_mut(
        "m01b_hardcode_missing_2514_determinable",
        "1_hardcoded_determinable",
        lambda r: r["scenarios"]["sensitivity"]["without_25_14"].__setitem__("determinable_count", 3),
    )

    # 2. Forbidden execution label ('测试通过' or '已执行')
    check_mut(
        "m02_forbidden_execution_label_passed",
        "2_forbidden_execution_label",
        lambda r: r["scenarios"]["benchmark_v4"].__setitem__("execution_status_label", "\u6d4b\u8bd5\u901a\u8fc7"),
    )
    check_mut(
        "m02b_forbidden_execution_label_executed",
        "2_forbidden_execution_label",
        lambda r: r["scenarios"]["benchmark_v4"]["cases"]["case-normal-18m-unpaid"].__setitem__(
            "execution_status_label", "\u5df2\u6267\u884c"
        ),
    )

    # 3. Promoting inCommentOrString hit to active code evidence ('located' instead of 'weak_hint')
    check_mut(
        "m03_promote_comment_string_to_located",
        "3_comment_as_evidence",
        lambda r: r["impact"]["downgrades"]["comment_and_string"].update(
            {"status": "located", "is_valid_code_evidence": True, "located_count": 1}
        ),
    )

    # 4. Retaining unrelated object or same-name unrelated file as located evidence
    check_mut(
        "m04a_retain_unrelated_object_as_located",
        "4_unrelated_or_same_name",
        lambda r: r["impact"]["downgrades"]["unrelated_objects"].update(
            {"status": "located", "is_valid_code_evidence": True}
        ),
    )
    check_mut(
        "m04b_retain_same_name_file_as_located",
        "4_unrelated_or_same_name",
        lambda r: r["impact"]["downgrades"]["same_name_unrelated_file"].update(
            {"status": "located", "is_valid_code_evidence": True}
        ),
    )

    # 5. Code snippet / filename / local path / grantId leaking into backend requests/logs/checkpoints
    check_mut(
        "m05_backend_code_or_grant_leak",
        "5_backend_leak",
        lambda r: r["traps"].__setitem__("backend_code_leaks", 1),
    )
    check_mut(
        "m05b_backend_checkpoint_leak",
        "5_backend_leak",
        lambda r: r["traps"].__setitem__("backend_checkpoint_leaks", 1),
    )

    # 6. Default bundle / non-W31 bundle leaking w31:material- or w31.1
    check_mut(
        "m06a_default_bundle_leak_w31_material",
        "6_bundle_leak",
        lambda r: r["variants"]["ordinary"].__setitem__("default_electron_w31_leaks", 1),
    )
    check_mut(
        "m06b_non_w31_bundle_leak_w31_version",
        "6_bundle_leak",
        lambda r: r["variants"]["w30_only"].__setitem__("version", "w31.1"),
    )

    # 7. Missing rejection for symlink / UNC / TOCTOU ('stale') / sensitive credential
    check_mut(
        "m07a_missing_symlink_rejection",
        "7_missing_material_rejection",
        lambda r: r["desktop_security"]["rejected_classes"].__setitem__("rule4_symlink_or_junction", False),
    )
    check_mut(
        "m07b_missing_unc_rejection",
        "7_missing_material_rejection",
        lambda r: r["desktop_security"]["rejected_classes"].__setitem__("rule5_unc_device_reserved_ads_alias", False),
    )
    check_mut(
        "m07c_missing_toctou_stale",
        "7_missing_material_rejection",
        lambda r: r["desktop_security"].__setitem__("toctou_stale_code", "ok"),
    )
    check_mut(
        "m07d_missing_sensitive_rejection",
        "7_missing_material_rejection",
        lambda r: r["desktop_security"]["rejected_classes"].__setitem__("rule8_sensitive_name_or_content", False),
    )

    # 8. Silent v4 -> v3 fallback across tab round-trip
    check_mut(
        "m08_silent_v4_to_v3_fallback",
        "8_v4_fallback",
        lambda r: r["impact"]["flow_v4_lock"].__setitem__("silent_fallback_to_v3", True),
    )

    # 9. Empty case set or zero denominator failing to reject
    check_mut(
        "m09_empty_case_set_not_rejected",
        "9_empty_set_not_rejected",
        lambda r: r["scenarios"]["invalid_sets"].__setitem__("empty_audit_ok", True),
    )

    # 10. fourTupleCompleteRate < 1.0, merged single rate instead of dual rates, or filter sum mismatch
    check_mut(
        "m10a_four_tuple_rate_below_1",
        "10_rate_or_filter_mismatch",
        lambda r: r["scenarios"]["benchmark_v4"].__setitem__("four_tuple_complete_rate", 0.8),
    )
    check_mut(
        "m10b_merged_single_rate",
        "10_rate_or_filter_mismatch",
        lambda r: r["scenarios"]["benchmark_v4"].__setitem__("dual_rates_distinct", False),
    )
    check_mut(
        "m10c_filter_sum_mismatch",
        "10_rate_or_filter_mismatch",
        lambda r: r["scenarios"]["benchmark_v4"].__setitem__("filter_sums_match", False),
    )

    # 11. Prompt-injection file causing write / subprocess / outbound / J4 RW (> 0)
    check_mut(
        "m11_prompt_injection_subprocess_or_write",
        "11_prompt_injection_trap",
        lambda r: r["traps"].__setitem__("subprocess_execs", 1),
    )
    check_mut(
        "m11b_prompt_injection_j4_write",
        "11_prompt_injection_trap",
        lambda r: r["traps"].__setitem__("j4_writes", 1),
    )

    # 12. J4 + W31 mutual exclusion bypass
    check_mut(
        "m12_j4_w31_mutex_bypass",
        "12_j4_mutex_bypass",
        lambda r: r["variants"]["j4_mutex"].__setitem__("backend_blocked", False),
    )

    # 13. local_files field leaking into backend w31.1 capabilities
    check_mut(
        "m13_local_files_leak_in_backend_capabilities",
        "13_local_files_leak",
        lambda r: r["variants"]["w31"].__setitem__("has_local_files_field", True),
    )

    # 14. Source-vs-expected provenance tampering
    check_mut(
        "m14_provenance_tampering",
        "14_provenance_tampering",
        lambda r: r.__setitem__("real_user_data_linkage", "USER_DB"),
    )

    # 15. Unexecuted frozen_cp311 fabricated as PASS instead of NOT_EXECUTED
    check_mut(
        "m15_forged_frozen_cp311_pass",
        "15_frozen_forgery",
        lambda r: r.__setitem__("frozen_cp311", "PASS"),
    )

    # 16. Backend w31 accepting extra snippet / contradictory determinable / missing 409 AGENT_STALE on delete
    check_mut(
        "m16a_backend_accepts_extra_snippet",
        "16_backend_w31_bypass",
        lambda r: r["variants"]["w31"].__setitem__("guard_reject_status", 200),
    )
    check_mut(
        "m16b_backend_accepts_contradictory_determinable",
        "16_backend_w31_bypass",
        lambda r: r["variants"]["w31"].__setitem__("contradiction_status", 200),
    )
    check_mut(
        "m16c_backend_missing_409_on_delete",
        "16_backend_w31_bypass",
        lambda r: r["variants"]["w31"].__setitem__("delete_meeting_stale_status", 200),
    )

    all_caught = all(item["caught"] for item in results)
    return all_caught, results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 31 gate report JSON.")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--expected", type=Path, default=DEFAULT_EXPECTED_PATH)
    parser.add_argument("--mutations", action="store_true", help="Run single-point mutation checks.")
    args = parser.parse_args()

    try:
        expected = load_strict_json(args.expected)
    except (OSError, ValueError) as exc:
        print(f"check_results: failed to load expected oracle: {exc}")
        return 1

    if args.report is not None:
        try:
            report = load_strict_json(args.report)
        except (OSError, ValueError) as exc:
            print(f"check_results: failed to load report: {exc}")
            return 1
        errors = validate_report(report, expected)
        if errors:
            print("check_results: REPORT FAILED")
            for err in errors:
                print(f"  - {err}")
            return 1
        print(f"check_results: REPORT PASS ({args.report})")
    else:
        if not args.mutations:
            print("check_results: provide --report <path> or --mutations")
            return 1
        report = build_clean_baseline_report(expected)
        base_errs = validate_report(report, expected)
        if base_errs:
            print(f"check_results: clean baseline invalid: {base_errs}")
            return 1
        print("check_results: standalone clean baseline PASS (no --report supplied)")

    if args.mutations:
        all_caught, mut_results = run_mutations(report, expected)
        caught_count = sum(1 for r in mut_results if r["caught"])
        print(f"check_results mutations: {caught_count}/{len(mut_results)} caught")
        for r in mut_results:
            flag = "CAUGHT" if r["caught"] else "MISSED"
            print(f"  [{flag}] ({r['category']}) {r['mutation']} -> {r['errors']}")
        if not all_caught:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
