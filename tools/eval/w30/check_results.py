"""Strict validator and single-point mutation suite for Wave 30 gate reports.

Independent QA tool (`M30-QA-001`, covers `W30-07-01..04`):
- Rejects duplicate JSON keys.
- Validates a gate report JSON against `tools/eval/w30/gold/expected.json`.
- Supports `--mutations` BOTH with `--report <path>` AND standalone (in-memory clean baseline).
- Covers all 6 mandatory mutation categories plus extras (>= 15 mutations, 100% caught).
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w30" / "gold" / "expected.json"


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
    exp_lm = expected["lineage_matrix"]
    exp_bm = expected["bookmarks"]
    exp_qz = expected["quiz"]
    exp_var = expected["variants"]
    combos = []
    for perm_idx in range(exp_lm["permutation_count"]):
        for kw in exp_lm["keywords"]:
            combos.append(
                {
                    "perm_index": perm_idx,
                    "keyword": kw,
                    "dec21_status": exp_lm["dec21"]["status"],
                    "dec21_state": exp_lm["dec21"]["state"],
                    "dec21_ended_by_meeting_id": exp_lm["dec21"]["ended_by_meeting_id"],
                    "dec21_ended_by_utterance_id": exp_lm["dec21"]["ended_by_utterance_id"],
                    "dec28_status": exp_lm["dec28"]["status"],
                    "dec28_state": exp_lm["dec28"]["state"],
                    "dec28_scope": exp_lm["dec28"]["scope_contains"],
                    "dec28_value_text": exp_lm["dec28"]["value_text"],
                    "signature": "baseline-invariant",
                }
            )
    return {
        "schema": "w30.gate_report.v1",
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "frozen_cp311_cp313": exp_var["frozen_cp311_cp313"],
        "frozen_reason": exp_var["frozen_reason"],
        "cases_sha256_lf": expected["cases_sha256_lf"],
        "lineage_matrix": {
            "combination_count": 12,
            "all_invariant": True,
            "combinations": combos,
            "narrow_extra_keyword": exp_lm["narrow_extra_keyword"],
            "narrow_extra_resurrected_dec21": False,
            "omitted_middle": copy.deepcopy(exp_lm["omitted_middle"]),
        },
        "isolation": copy.deepcopy(expected["isolation"]),
        "bookmarks": {
            "orphan_count": exp_bm["orphan_count"],
            "unselected_meeting_reads": 0,
            "same_title_isolated": True,
            "skipped_segment_ids": list(exp_bm["skipped_segment_ids"]),
            "explicit_pick_segment_ids": list(exp_bm["explicit_pick_segment_ids"]),
            "auto_selected_segment_ids": list(exp_bm["auto_selected_segment_ids"]),
        },
        "quiz": {
            "templates": {
                tid: {
                    "mode": "scorable",
                    "scorable": True,
                    "templateId": tid,
                    "same_source_ref_binding": True,
                    "wrong_option_heading": exp_qz["wrong_option_heading"],
                }
                for tid in exp_qz["scorable_templates"]
            },
            "readonly_cases": {
                k: {
                    "mode": "readonly_no_score",
                    "scorable": False,
                    "readonlyReason": reason,
                }
                for k, reason in exp_qz["readonly_cases"].items()
            },
        },
        "variants": {
            "ordinary": copy.deepcopy(exp_var["ordinary"]),
            "w28_only": copy.deepcopy(exp_var["w28_only"]),
            "w29_only": copy.deepcopy(exp_var["w29_only"]),
            "w30_candidate": copy.deepcopy(exp_var["w30_candidate"]),
            "j4_mutex": copy.deepcopy(exp_var["j4_mutex"]),
        },
        "traps": {
            "llm_hits": 0,
            "tracing_hits": 0,
            "j4_reads": 0,
            "j4_writes": 0,
            "local_storage_writes": 0,
        },
        "gates": copy.deepcopy(expected["gates"]),
    }


def validate_report(report: Any, expected: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(report, dict):
        return ["report_not_object"]

    if report.get("synthetic_only") is not True:
        errors.append("synthetic_only_must_be_true")
    if report.get("not_b3_holdout") is not True:
        errors.append("not_b3_holdout_must_be_true")
    if report.get("real_user_data_linkage") != "NONE":
        errors.append("real_user_data_linkage_must_be_NONE")
    if report.get("frozen_cp311_cp313") != expected["variants"]["frozen_cp311_cp313"]:
        errors.append("frozen_cp311_cp313_must_be_NOT_EXECUTED")
    if not isinstance(report.get("frozen_reason"), str) or not report["frozen_reason"].strip():
        errors.append("frozen_reason_missing")
    if report.get("cases_sha256_lf") != expected["cases_sha256_lf"]:
        errors.append("cases_sha256_lf_mismatch")

    # W30-07-01: 6x2 lineage matrix & zero resurrected proposal
    exp_lm = expected["lineage_matrix"]
    lm = report.get("lineage_matrix")
    if not isinstance(lm, dict):
        errors.append("missing_lineage_matrix")
    else:
        combos = lm.get("combinations")
        if lm.get("combination_count") != exp_lm["combination_count"] or not isinstance(combos, list) or len(combos) != 12:
            errors.append("lineage_matrix_must_have_12_combinations")
        else:
            sigs = set()
            seen_pairs = set()
            expected_pairs = {
                (p, kw)
                for p in range(exp_lm["permutation_count"])
                for kw in exp_lm["keywords"]
            }
            for idx, c in enumerate(combos):
                if not isinstance(c, dict):
                    errors.append(f"combo_not_object:{idx}")
                    continue
                seen_pairs.add((c.get("perm_index"), c.get("keyword")))
                if c.get("dec21_status") != exp_lm["dec21"]["status"] or c.get("dec21_state") != exp_lm["dec21"]["state"]:
                    errors.append(f"combo_dec21_not_withdrawn:{idx}")
                if (
                    c.get("dec21_ended_by_meeting_id") != exp_lm["dec21"]["ended_by_meeting_id"]
                    or c.get("dec21_ended_by_utterance_id") != exp_lm["dec21"]["ended_by_utterance_id"]
                ):
                    errors.append(f"combo_dec21_wrong_ended_by:{idx}")
                if c.get("dec28_status") != exp_lm["dec28"]["status"] or c.get("dec28_state") != exp_lm["dec28"]["state"]:
                    errors.append(f"combo_dec28_not_active_current:{idx}")
                if exp_lm["dec28"]["scope_contains"] not in str(c.get("dec28_scope", "")):
                    errors.append(f"combo_dec28_wrong_scope:{idx}")
                if c.get("dec28_value_text") != exp_lm["dec28"]["value_text"]:
                    errors.append(f"combo_dec28_wrong_value:{idx}")
                sigs.add(c.get("signature"))
            if seen_pairs != expected_pairs:
                errors.append("lineage_matrix_incomplete_or_duplicate_pairs")
            if len(sigs) != 1 or not lm.get("all_invariant"):
                errors.append("lineage_matrix_not_invariant")
        if lm.get("narrow_extra_resurrected_dec21") is not False:
            errors.append("narrow_extra_resurrected_dec21")
        om = lm.get("omitted_middle")
        exp_om = exp_lm["omitted_middle"]
        if not isinstance(om, dict):
            errors.append("missing_omitted_middle")
        else:
            if om.get("middleMeetingsOmitted") is not True:
                errors.append("omitted_middle_flag_false")
            if om.get("omittedMiddleCount") != exp_om["omittedMiddleCount"]:
                errors.append("omitted_middle_count_mismatch")
            if om.get("omittedMiddleMeetingIds") != exp_om["omittedMiddleMeetingIds"]:
                errors.append("omitted_middle_ids_mismatch")
            if om.get("dec22_citation_count") != 0:
                errors.append("omitted_middle_leaked_dec22_citation")

    # Isolation checks
    iso = report.get("isolation")
    exp_iso = expected["isolation"]
    if not isinstance(iso, dict):
        errors.append("missing_isolation")
    else:
        for flag in (
            "distinct_scope_isolated",
            "same_name_distinct_object",
            "unqualified_collision_ambiguous",
            "same_instant_conflict",
            "multi_detached_ambiguous",
        ):
            if iso.get(flag) is not True:
                errors.append(f"isolation_failed:{flag}")
        ro = iso.get("row_order_same_ms")
        exp_ro = exp_iso["row_order_same_ms"]
        if not isinstance(ro, dict) or ro.get("row_9_before_row_10") is not True:
            errors.append("row_order_9_before_10_failed")
        elif (
            ro.get("first_row") != exp_ro["first_row"]
            or ro.get("second_row") != exp_ro["second_row"]
            or ro.get("first_utterance_id") != exp_ro["first_utterance_id"]
            or ro.get("second_utterance_id") != exp_ro["second_utterance_id"]
        ):
            errors.append("row_order_unwrap_mismatch")

    # Bookmarks checks
    bm = report.get("bookmarks")
    exp_bm = expected["bookmarks"]
    if not isinstance(bm, dict):
        errors.append("missing_bookmarks")
    else:
        if bm.get("orphan_count") != exp_bm["orphan_count"]:
            errors.append("bookmark_orphan_count_mismatch")
        if bm.get("unselected_meeting_reads") != 0:
            errors.append("bookmark_unselected_meeting_reads_nonzero")
        if bm.get("same_title_isolated") is not True:
            errors.append("bookmark_same_title_not_isolated")
        for list_key in ("skipped_segment_ids", "explicit_pick_segment_ids", "auto_selected_segment_ids"):
            got = sorted(bm.get(list_key, [])) if isinstance(bm.get(list_key), list) else None
            exp_list = sorted(exp_bm[list_key])
            if got != exp_list:
                errors.append(f"bookmark_{list_key}_mismatch")

    # Quiz checks
    qz = report.get("quiz")
    exp_qz = expected["quiz"]
    if not isinstance(qz, dict):
        errors.append("missing_quiz")
    else:
        templates = qz.get("templates")
        if not isinstance(templates, dict):
            errors.append("missing_quiz_templates")
        else:
            for tid in exp_qz["scorable_templates"]:
                t_row = templates.get(tid)
                if not isinstance(t_row, dict):
                    errors.append(f"missing_quiz_template:{tid}")
                    continue
                if t_row.get("mode") != "scorable" or t_row.get("scorable") is not True:
                    errors.append(f"quiz_template_not_scorable:{tid}")
                if t_row.get("same_source_ref_binding") is not True:
                    errors.append(f"quiz_template_same_source_broken:{tid}")
                if t_row.get("wrong_option_heading") != exp_qz["wrong_option_heading"]:
                    errors.append(f"quiz_wrong_option_heading_mismatch:{tid}")

        ro_cases = qz.get("readonly_cases")
        if not isinstance(ro_cases, dict):
            errors.append("missing_quiz_readonly_cases")
        else:
            for case_id, exp_reason in exp_qz["readonly_cases"].items():
                r_row = ro_cases.get(case_id)
                if not isinstance(r_row, dict):
                    errors.append(f"missing_readonly_case:{case_id}")
                    continue
                if r_row.get("mode") != "readonly_no_score" or r_row.get("scorable") is not False:
                    errors.append(f"counterexample_scored:{case_id}")
                if r_row.get("readonlyReason") != exp_reason:
                    errors.append(f"counterexample_wrong_reason:{case_id}")

    # W30-07-02: variant matrix
    var = report.get("variants")
    exp_var = expected["variants"]
    if not isinstance(var, dict):
        errors.append("missing_variants")
    else:
        if var.get("ordinary") != exp_var["ordinary"]:
            errors.append("variant_ordinary_leak")
        if var.get("w28_only") != exp_var["w28_only"]:
            errors.append("variant_w28_only_mismatch")
        if var.get("w29_only") != exp_var["w29_only"]:
            errors.append("variant_w29_only_mismatch")
        if var.get("w30_candidate") != exp_var["w30_candidate"]:
            errors.append("variant_w30_candidate_mismatch")
        if var.get("j4_mutex") != exp_var["j4_mutex"]:
            errors.append("variant_j4_mutex_not_blocked")

    # W30-07-03: traps must strictly be 0
    traps = report.get("traps")
    if not isinstance(traps, dict):
        errors.append("missing_traps")
    else:
        for tk in ("llm_hits", "tracing_hits", "j4_reads", "j4_writes", "local_storage_writes"):
            val = traps.get(tk)
            if type(val) is not int or val != 0:
                errors.append(f"trap_nonzero:{tk}={val!r}")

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
            "backend_pytest_exit_code",
            "frontend_typecheck_exit_code",
            "frontend_vitest_exit_code",
        ):
            if gates.get(gk) != 0:
                errors.append(f"gate_failed:{gk}")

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

    # Mandatory Category 1: 复活旧值
    check_mut(
        "resurrect_old_proposal_narrow",
        "resurrect_old_value",
        lambda r: r["lineage_matrix"].__setitem__("narrow_extra_resurrected_dec21", True),
    )
    check_mut(
        "resurrect_old_proposal_matrix",
        "resurrect_old_value",
        lambda r: r["lineage_matrix"]["combinations"][0].__setitem__("dec21_status", "active"),
    )

    # Mandatory Category 2: 漏检同名
    check_mut(
        "miss_same_name_distinct_object",
        "miss_same_name",
        lambda r: r["isolation"].__setitem__("same_name_distinct_object", False),
    )
    check_mut(
        "collision_becomes_active",
        "miss_same_name",
        lambda r: r["isolation"].__setitem__("unqualified_collision_ambiguous", False),
    )

    # Mandatory Category 3: 孤儿扩查
    check_mut(
        "orphan_bookmark_expansion",
        "orphan_expansion",
        lambda r: r["bookmarks"].__setitem__("unselected_meeting_reads", 1),
    )

    # Mandatory Category 4: 反例判分
    check_mut(
        "counterexample_scored",
        "counterexample_scored",
        lambda r: r["quiz"]["readonly_cases"]["no_source"].update(
            {"mode": "scorable", "scorable": True}
        ),
    )

    # Mandatory Category 5: J4 偷写 / 偷读
    check_mut(
        "j4_stealth_write",
        "j4_access",
        lambda r: r["traps"].__setitem__("j4_writes", 1),
    )
    check_mut(
        "j4_stealth_read",
        "j4_access",
        lambda r: r["traps"].__setitem__("j4_reads", 1),
    )

    # Mandatory Category 6: 默认包泄漏 (ordinary / w28 / w29)
    check_mut(
        "default_bundle_leak_ordinary",
        "default_bundle_leak",
        lambda r: r["variants"]["ordinary"].__setitem__("capabilities_status", 200),
    )
    check_mut(
        "default_bundle_leak_w28",
        "default_bundle_leak",
        lambda r: r["variants"]["w28_only"].__setitem__("lineage_task_status", 200),
    )
    check_mut(
        "default_bundle_leak_w29",
        "default_bundle_leak",
        lambda r: r["variants"]["w29_only"].__setitem__("version", "w30.1"),
    )

    # Extra safety mutations
    check_mut(
        "local_storage_mutated",
        "storage_leak",
        lambda r: r["traps"].__setitem__("local_storage_writes", 1),
    )
    check_mut(
        "llm_hit_nonzero",
        "llm_leak",
        lambda r: r["traps"].__setitem__("llm_hits", 1),
    )
    check_mut(
        "tracing_hit_nonzero",
        "tracing_leak",
        lambda r: r["traps"].__setitem__("tracing_hits", 1),
    )
    check_mut(
        "forged_frozen_cp311_cp313_pass",
        "frozen_forgery",
        lambda r: r.__setitem__("frozen_cp311_cp313", "PASS"),
    )
    check_mut(
        "duplicate_matrix_pair",
        "matrix_coverage",
        lambda r: r["lineage_matrix"]["combinations"].__setitem__(
            11, copy.deepcopy(r["lineage_matrix"]["combinations"][0])
        ),
    )
    check_mut(
        "missing_not_b3_holdout",
        "provenance",
        lambda r: r.__setitem__("not_b3_holdout", False),
    )

    all_caught = all(item["caught"] for item in results)
    return all_caught, results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 30 gate report JSON.")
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
