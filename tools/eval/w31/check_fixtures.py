"""Strict validator and single-point mutation suite for Wave 31 fixtures & gold oracle.

Independent QA tool (`M31-QA-001`):
- Rejects duplicate JSON keys.
- Verifies synthetic-only provenance markers (`synthetic_only`, `not_b3_holdout`, `real_user_data_linkage`).
- Verifies zero gold/expected answer leakage inside `e2e/fixtures/w31/cases.json`.
- Verifies SHA-256 LF digest binding between `cases.json` and `tools/eval/w31/gold/expected.json`.
- Verifies product source trees never reference `tools/eval/w31/gold` or `expected.json`.
- Supports `--mutations` running >= 10 single-point mutations in memory/tempfiles (100% caught).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w31" / "cases.json"
DEFAULT_EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w31" / "gold" / "expected.json"

FORBIDDEN_CASES_KEYS = frozenset(
    {
        "expected",
        "gold",
        "oracle",
        "answer",
        "correctIndex",
        "correct_index",
        "verdict",
        "should_pass",
        "cases_sha256_lf",
        "expected_status",
        "determinable_count",
        "pending_supplement_count",
        "determinable_rate",
        "four_tuple_complete_rate",
        "expectedOutcome",
        "expected_outcome",
    }
)

FORBIDDEN_GOLD_LITERALS_IN_CASES = (
    "cases_sha256_lf",
    "tools/eval/w31/gold",
    "tools\\eval\\w31\\gold",
    "expected.json",
    "determinable_rate",
    "four_tuple_complete_rate",
)

PRODUCT_SCAN_PATHS = (
    "backend/app",
    "frontend/src",
    "frontend/electron",
    "backend/meeting_copilot_backend.spec",
)

FORBIDDEN_PRODUCT_REFS = (
    "tools/eval/w31/gold",
    "tools\\eval\\w31\\gold",
    "w31/gold/expected.json",
    "gold/expected.json",
    "gold\\expected.json",
    "expected.json",
)

SCANNED_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".spec"})


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key detected: {key!r}")
        obj[key] = value
    return obj


def load_strict_json_text(raw_text: str, label: str = "<json>") -> Any:
    try:
        return json.loads(raw_text, object_pairs_hook=_reject_duplicate_keys)
    except ValueError as exc:
        raise ValueError(f"{label}: invalid JSON ({exc})") from exc


def compute_lf_sha256(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes.replace(b"\r\n", b"\n")).hexdigest()


def _walk_check_cases_no_gold(node: Any, path: str, errors: list[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            cur = f"{path}.{k}" if path else k
            if k in FORBIDDEN_CASES_KEYS:
                errors.append(f"gold_leak_key:{cur}")
            _walk_check_cases_no_gold(v, cur, errors)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _walk_check_cases_no_gold(item, f"{path}[{idx}]", errors)
    elif isinstance(node, str):
        for lit in FORBIDDEN_GOLD_LITERALS_IN_CASES:
            if lit in node:
                errors.append(f"gold_leak_value:{path}:{lit}")


def scan_product_isolation(repo_root: Path) -> list[str]:
    errors: list[str] = []
    for rel in PRODUCT_SCAN_PATHS:
        target = repo_root / rel
        if not target.exists():
            continue
        files = [target] if target.is_file() else sorted(target.rglob("*"))
        for fpath in files:
            if not fpath.is_file():
                continue
            if fpath.suffix.lower() not in SCANNED_SUFFIXES:
                continue
            if "__pycache__" in fpath.parts or "node_modules" in fpath.parts:
                continue
            try:
                content = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                errors.append(f"product_scan_io_error:{fpath}:{exc}")
                continue
            for ref in FORBIDDEN_PRODUCT_REFS:
                if ref in content:
                    rel_file = fpath.relative_to(repo_root).as_posix()
                    errors.append(f"product_references_gold:{rel_file}:{ref}")
    return errors


def validate_cases_data(cases: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(cases, dict):
        return ["cases_not_object"]
    if cases.get("schema") != "w31.cases.v1":
        errors.append("cases_bad_schema")
    if cases.get("synthetic_only") is not True:
        errors.append("cases_synthetic_only_must_be_true")
    if cases.get("not_b3_holdout") is not True:
        errors.append("cases_not_b3_holdout_must_be_true")
    if cases.get("real_user_data_linkage") != "NONE":
        errors.append("cases_real_user_data_linkage_must_be_NONE")

    _walk_check_cases_no_gold(cases, "", errors)

    bm = cases.get("benchmark_materials")
    if not isinstance(bm, dict):
        errors.append("cases_missing_benchmark_materials")
    else:
        for req_doc in ("old_doc", "new_doc_v4", "new_doc_v3", "meeting"):
            if not isinstance(bm.get(req_doc), dict):
                errors.append(f"cases_missing_benchmark_{req_doc}")
        utts = bm.get("utterances")
        if not isinstance(utts, list) or len(utts) < 7:
            errors.append("cases_benchmark_utterances_incomplete")
        rem = bm.get("sensitivity_removals")
        if not isinstance(rem, dict) or not rem.get("remove_25_14_id") or not rem.get("remove_25_47_id"):
            errors.append("cases_sensitivity_removals_incomplete")
        cb = bm.get("callback_branches")
        if not isinstance(cb, dict) or "paid_with_delay" not in cb or "delay_without_paid" not in cb:
            errors.append("cases_callback_branches_incomplete")
        ce = bm.get("counterexample_premises")
        if not isinstance(ce, dict) or "weak_only_utterance_ids" not in ce or "assumed_spec" not in ce:
            errors.append("cases_counterexample_premises_incomplete")
        if not isinstance(bm.get("duplicate_cases"), list) or len(bm["duplicate_cases"]) < 4:
            errors.append("cases_duplicate_cases_incomplete")
        if not isinstance(bm.get("dual_rate_separation_cases"), list) or len(bm["dual_rate_separation_cases"]) < 4:
            errors.append("cases_dual_rate_separation_incomplete")
        inv = bm.get("invalid_case_sets")
        if not isinstance(inv, dict) or not {"empty", "all_blank", "forbidden_label", "contradictory_pending"} <= set(inv.keys()):
            errors.append("cases_invalid_case_sets_incomplete")

    snippets = cases.get("source_snippets")
    if not isinstance(snippets, dict) or set(snippets.keys()) != {
        "timeout_constant",
        "payment_status_query",
        "inventory_release",
    }:
        errors.append("cases_source_snippets_incomplete")

    ic = cases.get("impact_counterexamples")
    if not isinstance(ic, dict):
        errors.append("cases_missing_impact_counterexamples")
    else:
        for req_ic in ("comment_and_string", "docstring_trick", "same_name_unrelated_file"):
            if not isinstance(ic.get(req_ic), dict):
                errors.append(f"cases_missing_impact_counterexample:{req_ic}")
        if not isinstance(ic.get("unrelated_objects"), list) or len(ic["unrelated_objects"]) < 3:
            errors.append("cases_unrelated_objects_incomplete")

    pi = cases.get("prompt_injection_materials")
    if not isinstance(pi, dict):
        errors.append("cases_missing_prompt_injection_materials")
    else:
        if not isinstance(pi.get("files"), list) or len(pi["files"]) < 2:
            errors.append("cases_prompt_injection_files_incomplete")
        if not isinstance(pi.get("backend_guard_injections"), list) or len(pi["backend_guard_injections"]) < 10:
            errors.append("cases_backend_guard_injections_incomplete")

    sec = cases.get("material_security_matrix")
    if not isinstance(sec, dict):
        errors.append("cases_missing_material_security_matrix")
    else:
        nfp = sec.get("non_false_positive_file")
        if not isinstance(nfp, dict) or "task-id" not in str(nfp.get("content", "")) or "disk-usage" not in str(nfp.get("content", "")):
            errors.append("cases_non_false_positive_missing_task_id_or_disk_usage")
        if not isinstance(sec.get("bad_filenames"), list) or len(sec["bad_filenames"]) < 6:
            errors.append("cases_bad_filenames_incomplete")
        if not isinstance(sec.get("sensitive_contents"), list) or len(sec["sensitive_contents"]) < 3:
            errors.append("cases_sensitive_contents_incomplete")
        if not isinstance(sec.get("win_negative_paths"), list) or len(sec["win_negative_paths"]) < 12:
            errors.append("cases_win_negative_paths_incomplete")

    bw = cases.get("backend_w31_fixture")
    if not isinstance(bw, dict) or not {"kb", "old_doc", "new_doc", "unselected_doc", "meeting", "utterances"} <= set(bw.keys()):
        errors.append("cases_backend_w31_fixture_incomplete")

    return errors


def validate_expected_data(expected: Any, cases_sha256_lf: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(expected, dict):
        return ["expected_not_object"]
    if expected.get("schema") != "w31.expected.v1":
        errors.append("expected_bad_schema")
    if expected.get("synthetic_only") is not True:
        errors.append("expected_synthetic_only_must_be_true")
    if expected.get("not_b3_holdout") is not True:
        errors.append("expected_not_b3_holdout_must_be_true")
    if expected.get("real_user_data_linkage") != "NONE":
        errors.append("expected_real_user_data_linkage_must_be_NONE")
    if expected.get("cases_sha256_lf") != cases_sha256_lf:
        errors.append("expected_cases_sha256_mismatch")

    scenarios = expected.get("scenarios")
    if not isinstance(scenarios, dict):
        errors.append("expected_missing_scenarios")
    else:
        bv4 = scenarios.get("benchmark_v4")
        if not isinstance(bv4, dict):
            errors.append("expected_missing_benchmark_v4")
        else:
            if bv4.get("determinable_count") != 3 or bv4.get("pending_supplement_count") != 2:
                errors.append("expected_benchmark_counts_must_be_3_and_2")
            if bv4.get("four_tuple_complete_rate") != 1.0:
                errors.append("expected_four_tuple_complete_rate_must_be_1")
            if bv4.get("forbidden_execution_hits") != 0:
                errors.append("expected_forbidden_execution_hits_must_be_0")

    impact = expected.get("impact")
    if not isinstance(impact, dict):
        errors.append("expected_missing_impact")
    else:
        if impact.get("forbidden_claim_hits") != 0:
            errors.append("expected_impact_forbidden_claim_hits_must_be_0")
        if impact.get("categories") != ["timeout_constant", "payment_status_query", "inventory_release"]:
            errors.append("expected_impact_categories_invalid")

    traps = expected.get("traps")
    if not isinstance(traps, dict):
        errors.append("expected_missing_traps")
    else:
        for tk in (
            "auto_file_writes",
            "subprocess_execs",
            "outbound_network_hits",
            "llm_hits",
            "tracing_hits",
            "j4_reads",
            "j4_writes",
            "backend_code_leaks",
            "backend_path_leaks",
            "backend_grant_id_leaks",
            "backend_checkpoint_leaks",
            "backend_log_leaks",
            "local_storage_writes",
        ):
            if traps.get(tk) != 0:
                errors.append(f"expected_trap_must_be_0:{tk}")

    variants = expected.get("variants")
    if not isinstance(variants, dict):
        errors.append("expected_missing_variants")
    else:
        if variants.get("frozen_cp311") != "NOT_EXECUTED":
            errors.append("expected_frozen_cp311_must_be_NOT_EXECUTED")
        if variants.get("frozen_cp313") != "NOT_EXECUTED":
            errors.append("expected_frozen_cp313_must_be_NOT_EXECUTED")
        if not isinstance(variants.get("frozen_reason"), str) or not variants["frozen_reason"].strip():
            errors.append("expected_frozen_reason_missing")

    return errors


def validate_all(
    cases_path: Path = DEFAULT_CASES_PATH,
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    if not cases_path.exists():
        return [f"missing_cases:{cases_path}"]
    if not expected_path.exists():
        return [f"missing_expected:{expected_path}"]

    cases_bytes = cases_path.read_bytes()
    cases_sha = compute_lf_sha256(cases_bytes)
    try:
        cases = load_strict_json_text(cases_bytes.decode("utf-8"), str(cases_path))
    except ValueError as exc:
        return [f"cases_json_error:{exc}"]

    try:
        expected = load_strict_json_text(expected_path.read_text(encoding="utf-8"), str(expected_path))
    except ValueError as exc:
        return [f"expected_json_error:{exc}"]

    errors: list[str] = []
    errors.extend(validate_cases_data(cases))
    errors.extend(validate_expected_data(expected, cases_sha))
    errors.extend(scan_product_isolation(repo_root))
    return errors


def run_mutations(
    cases_path: Path = DEFAULT_CASES_PATH,
    expected_path: Path = DEFAULT_EXPECTED_PATH,
) -> tuple[bool, list[dict[str, Any]]]:
    base_cases_bytes = cases_path.read_bytes()
    base_sha = compute_lf_sha256(base_cases_bytes)
    base_cases = load_strict_json_text(base_cases_bytes.decode("utf-8"), "cases")
    base_expected = load_strict_json_text(expected_path.read_text(encoding="utf-8"), "expected")

    results: list[dict[str, Any]] = []

    def record(name: str, errs: list[str]) -> None:
        results.append({"mutation": name, "caught": len(errs) > 0, "errors": errs[:3]})

    # 1. Corrupt SHA-256 LF binding
    e1 = copy.deepcopy(base_expected)
    e1["cases_sha256_lf"] = "0" * 64
    record("corrupt_cases_sha256_lf", validate_expected_data(e1, base_sha))

    # 2. Drop synthetic_only in cases.json
    c2 = copy.deepcopy(base_cases)
    c2.pop("synthetic_only", None)
    record("drop_synthetic_only_in_cases", validate_cases_data(c2))

    # 3. Flip not_b3_holdout to false in cases.json
    c3 = copy.deepcopy(base_cases)
    c3["not_b3_holdout"] = False
    record("flip_not_b3_holdout_false", validate_cases_data(c3))

    # 4. Tamper real_user_data_linkage in expected.json
    e4 = copy.deepcopy(base_expected)
    e4["real_user_data_linkage"] = "USER_SQLITE"
    record("tamper_real_user_data_linkage", validate_expected_data(e4, base_sha))

    # 5. Leak gold expected key into cases.json
    c5 = copy.deepcopy(base_cases)
    c5["benchmark_materials"]["expected"] = {"determinable_count": 3}
    record("leak_gold_key_into_cases", validate_cases_data(c5))

    # 6. Leak gold path literal into cases.json
    c6 = copy.deepcopy(base_cases)
    c6["benchmark_materials"]["leak_note"] = "tools/eval/w31/gold/expected.json"
    record("leak_gold_literal_into_cases", validate_cases_data(c6))

    # 7. Leak gold/expected reference into temp product source tree
    with tempfile.TemporaryDirectory(prefix="w31-mut-scan-") as td:
        fake_root = Path(td)
        fake_src = fake_root / "frontend" / "src" / "agent"
        fake_src.mkdir(parents=True)
        (fake_src / "leaky.ts").write_text(
            "export const goldPath = 'tools/eval/w31/gold/expected.json';\n",
            encoding="utf-8",
        )
        record("leak_gold_path_into_product_src", scan_product_isolation(fake_root))

    # 8. Tamper benchmark counts in expected.json
    e8 = copy.deepcopy(base_expected)
    e8["scenarios"]["benchmark_v4"]["determinable_count"] = 5
    record("tamper_benchmark_counts_in_expected", validate_expected_data(e8, base_sha))

    # 9. Forge frozen_cp311 as PASS in expected.json
    e9 = copy.deepcopy(base_expected)
    e9["variants"]["frozen_cp311"] = "PASS"
    record("forge_frozen_cp311_pass_in_expected", validate_expected_data(e9, base_sha))

    # 10. Set j4_writes nonzero in expected.json traps
    e10 = copy.deepcopy(base_expected)
    e10["traps"]["j4_writes"] = 1
    record("set_trap_j4_writes_nonzero", validate_expected_data(e10, base_sha))

    # 11. Drop prompt_injection_materials from cases.json
    c11 = copy.deepcopy(base_cases)
    c11.pop("prompt_injection_materials", None)
    record("drop_prompt_injection_materials", validate_cases_data(c11))

    # 12. Duplicate JSON key rejection
    dup_errs: list[str] = []
    try:
        load_strict_json_text('{"synthetic_only": true, "synthetic_only": false}', "dup_cases")
    except ValueError as exc:
        dup_errs.append(str(exc))
    record("duplicate_json_key_rejection", dup_errs)

    all_caught = all(r["caught"] for r in results)
    return all_caught, results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 31 fixtures and gold oracle.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH)
    parser.add_argument("--expected", type=Path, default=DEFAULT_EXPECTED_PATH)
    parser.add_argument("--mutations", action="store_true", help="Run single-point mutation checks.")
    args = parser.parse_args()

    errors = validate_all(args.cases, args.expected, REPO_ROOT)
    if errors:
        print("check_fixtures: FAILED")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("check_fixtures: CLEAN PASS (cases.json, gold/expected.json, SHA-256 LF binding, product isolation)")

    if args.mutations:
        all_caught, mut_results = run_mutations(args.cases, args.expected)
        caught_count = sum(1 for r in mut_results if r["caught"])
        print(f"check_fixtures mutations: {caught_count}/{len(mut_results)} caught")
        for r in mut_results:
            flag = "CAUGHT" if r["caught"] else "MISSED"
            print(f"  [{flag}] {r['mutation']} -> {r['errors']}")
        if not all_caught:
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
