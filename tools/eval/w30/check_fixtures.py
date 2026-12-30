"""Strict validator and single-point mutation suite for Wave 30 fixtures & gold oracle.

Independent QA tool (`M30-QA-001`):
- Rejects duplicate JSON keys.
- Verifies synthetic-only provenance markers (`synthetic_only`, `not_b3_holdout`, `real_user_data_linkage`).
- Verifies zero gold/expected answer leakage inside `e2e/fixtures/w30/cases.json`.
- Verifies SHA-256 LF digest binding between `cases.json` and `tools/eval/w30/gold/expected.json`.
- Verifies product source trees never reference `tools/eval/w30/gold` or `expected.json`.
- Supports `--mutations` running >= 10 single-point mutations on copies (100% caught required).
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
DEFAULT_CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w30" / "cases.json"
DEFAULT_EXPECTED_PATH = REPO_ROOT / "tools" / "eval" / "w30" / "gold" / "expected.json"

FORBIDDEN_CASES_KEYS = frozenset(
    {
        "expected",
        "gold",
        "oracle",
        "answer",
        "correctIndex",
        "correct_index",
        "readonly_no_score",
        "scorable",
        "verdict",
        "should_pass",
        "cases_sha256_lf",
        "expected_status",
        "orphan_count",
        "ended_by_meeting_id",
        "ended_by_utterance_id",
    }
)

FORBIDDEN_GOLD_LITERALS_IN_CASES = (
    "readonly_no_score",
    "cases_sha256_lf",
    "tools/eval/w30/gold",
    "expected.json",
)

PRODUCT_SCAN_PATHS = (
    "backend/app",
    "frontend/src",
    "frontend/electron",
    "backend/meeting_copilot_backend.spec",
)

FORBIDDEN_PRODUCT_REFS = (
    "tools/eval/w30/gold",
    "tools\\eval\\w30\\gold",
    "w30/gold/expected.json",
    "gold/expected.json",
    "gold\\expected.json",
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
    if cases.get("schema") != "w30.cases.v1":
        errors.append("cases_bad_schema")
    if cases.get("synthetic_only") is not True:
        errors.append("cases_synthetic_only_must_be_true")
    if cases.get("not_b3_holdout") is not True:
        errors.append("cases_not_b3_holdout_must_be_true")
    if cases.get("real_user_data_linkage") != "NONE":
        errors.append("cases_real_user_data_linkage_must_be_NONE")

    _walk_check_cases_no_gold(cases, "", errors)

    chain = cases.get("lineage_chain")
    if not isinstance(chain, dict):
        errors.append("cases_missing_lineage_chain")
    else:
        perms = chain.get("permutations")
        if not isinstance(perms, list) or len(perms) != 6:
            errors.append("cases_permutations_must_be_6")
        else:
            unique_perms = {tuple(p) for p in perms if isinstance(p, list)}
            if len(unique_perms) != 6:
                errors.append("cases_permutations_must_be_unique")
        keywords = chain.get("keywords")
        if not isinstance(keywords, list) or len(keywords) != 2:
            errors.append("cases_keywords_must_be_2")
        meetings = chain.get("meetings")
        if not isinstance(meetings, list) or len(meetings) != 3:
            errors.append("cases_lineage_meetings_must_be_3")
        catalog = chain.get("catalog_meetings")
        if not isinstance(catalog, list) or len(catalog) < 3:
            errors.append("cases_catalog_meetings_missing")
        subset = chain.get("omitted_middle_subset")
        if subset != ["m-20261221", "m-20261228"]:
            errors.append("cases_omitted_middle_subset_invalid")

    iso = cases.get("same_name_distinct_object")
    if not isinstance(iso, dict):
        errors.append("cases_missing_same_name_distinct_object")
    else:
        if not isinstance(iso.get("distinct_scopes"), list) or len(iso["distinct_scopes"]) != 2:
            errors.append("cases_distinct_scopes_must_be_2")
        if not isinstance(iso.get("unqualified_collision"), list) or len(iso["unqualified_collision"]) < 1:
            errors.append("cases_unqualified_collision_missing")

    if not isinstance(cases.get("same_instant_conflict"), dict):
        errors.append("cases_missing_same_instant_conflict")
    if not isinstance(cases.get("multi_detached"), dict):
        errors.append("cases_missing_multi_detached")
    ro = cases.get("row_order_same_ms")
    if not isinstance(ro, dict) or len(ro.get("utterances", [])) < 11:
        errors.append("cases_row_order_same_ms_incomplete")

    bm = cases.get("bookmarks")
    if not isinstance(bm, dict):
        errors.append("cases_missing_bookmarks")
    else:
        bmap = bm.get("bookmarked_segment_ids")
        if not isinstance(bmap, dict):
            errors.append("cases_bookmarks_map_invalid")
        else:
            orphans = [k for k, v in bmap.items() if k.startswith("seg-orphan-") and v is True]
            if len(orphans) != 10:
                errors.append(f"cases_orphan_bookmarks_must_be_10_got_{len(orphans)}")
        selected = bm.get("selected_meetings")
        if not isinstance(selected, list) or len(selected) != 2:
            errors.append("cases_bookmarks_selected_must_be_2")
        else:
            titles = [m.get("meeting", {}).get("title") for m in selected]
            ids = [m.get("meeting", {}).get("id") for m in selected]
            if titles[0] != titles[1] or ids[0] == ids[1]:
                errors.append("cases_bookmarks_must_have_same_title_distinct_ids")
        segs_a = bm.get("segments_by_meeting", {}).get("m-bm-a", [])
        seg_ids_a = {s.get("segment_id") for s in segs_a if isinstance(s, dict)}
        for req_seg in ("seg-valid-single", "seg-empty-utts", "seg-nonfinal", "seg-merged", "seg-multi-utt"):
            if req_seg not in seg_ids_a:
                errors.append(f"cases_missing_segment:{req_seg}")

    quiz = cases.get("quiz")
    if not isinstance(quiz, dict):
        errors.append("cases_missing_quiz")
    else:
        t_ids = quiz.get("topic_utterance_ids")
        if not isinstance(t_ids, dict) or set(t_ids.keys()) != {
            "payment_callback",
            "inventory_lock",
            "scope_applicability",
        }:
            errors.append("cases_quiz_templates_incomplete")
        c_inputs = quiz.get("counterexample_inputs")
        if not isinstance(c_inputs, dict) or set(c_inputs.keys()) != {
            "no_source",
            "multiple_answers",
            "source_withdrawn",
            "question_only",
            "uncertain_or_caution",
        }:
            errors.append("cases_quiz_counterexamples_incomplete")

    return errors


def validate_expected_data(expected: Any, cases_sha256_lf: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(expected, dict):
        return ["expected_not_object"]
    if expected.get("schema") != "w30.expected.v1":
        errors.append("expected_bad_schema")
    if expected.get("synthetic_only") is not True:
        errors.append("expected_synthetic_only_must_be_true")
    if expected.get("not_b3_holdout") is not True:
        errors.append("expected_not_b3_holdout_must_be_true")
    if expected.get("real_user_data_linkage") != "NONE":
        errors.append("expected_real_user_data_linkage_must_be_NONE")
    if expected.get("cases_sha256_lf") != cases_sha256_lf:
        errors.append("expected_cases_sha256_mismatch")

    lm = expected.get("lineage_matrix")
    if not isinstance(lm, dict):
        errors.append("expected_missing_lineage_matrix")
    else:
        if lm.get("permutation_count") != 6 or lm.get("keyword_count") != 2 or lm.get("combination_count") != 12:
            errors.append("expected_matrix_dimensions_invalid")
        if lm.get("dec21", {}).get("status") != "withdrawn" or lm.get("dec21", {}).get("state") != "withdrawn":
            errors.append("expected_dec21_must_be_withdrawn")
        if lm.get("dec28", {}).get("status") != "active" or lm.get("dec28", {}).get("state") != "current":
            errors.append("expected_dec28_must_be_active_current")
        if lm.get("narrow_extra_resurrected_dec21") is not False:
            errors.append("expected_narrow_resurrection_must_be_false")
        om = lm.get("omitted_middle", {})
        if om.get("middleMeetingsOmitted") is not True or om.get("omittedMiddleCount") != 1 or om.get("dec22_citation_count") != 0:
            errors.append("expected_omitted_middle_invalid")

    bm = expected.get("bookmarks")
    if not isinstance(bm, dict):
        errors.append("expected_missing_bookmarks")
    else:
        if bm.get("orphan_count") != 10:
            errors.append("expected_orphan_count_must_be_10")
        if bm.get("unselected_meeting_reads") != 0:
            errors.append("expected_unselected_reads_must_be_0")

    quiz = expected.get("quiz")
    if not isinstance(quiz, dict):
        errors.append("expected_missing_quiz")
    else:
        ro_cases = quiz.get("readonly_cases")
        req_ro = {"no_source", "multiple_answers", "source_withdrawn", "question_only", "uncertain_or_caution"}
        if not isinstance(ro_cases, dict) or set(ro_cases.keys()) != req_ro:
            errors.append("expected_readonly_cases_incomplete")

    variants = expected.get("variants")
    if not isinstance(variants, dict):
        errors.append("expected_missing_variants")
    else:
        if variants.get("frozen_cp311_cp313") != "NOT_EXECUTED":
            errors.append("expected_frozen_must_be_NOT_EXECUTED")
        if not isinstance(variants.get("frozen_reason"), str) or not variants["frozen_reason"].strip():
            errors.append("expected_frozen_reason_missing")

    traps = expected.get("traps")
    if not isinstance(traps, dict):
        errors.append("expected_missing_traps")
    else:
        for tk in ("llm_hits", "tracing_hits", "j4_reads", "j4_writes", "local_storage_writes"):
            if traps.get(tk) != 0:
                errors.append(f"expected_trap_must_be_0:{tk}")

    return errors


def validate_all(
    cases_path: Path = DEFAULT_CASES_PATH,
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    errors: list[str] = []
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

    errors.extend(validate_cases_data(cases))
    errors.extend(validate_expected_data(expected, cases_sha))
    errors.extend(scan_product_isolation(repo_root))
    return errors


def run_mutations(
    cases_path: Path = DEFAULT_CASES_PATH,
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    repo_root: Path = REPO_ROOT,
) -> tuple[bool, list[dict[str, Any]]]:
    base_cases_bytes = cases_path.read_bytes()
    base_sha = compute_lf_sha256(base_cases_bytes)
    base_cases = load_strict_json_text(base_cases_bytes.decode("utf-8"), "cases")
    base_expected = load_strict_json_text(expected_path.read_text(encoding="utf-8"), "expected")

    results: list[dict[str, Any]] = []

    def record(name: str, errs: list[str]) -> None:
        caught = len(errs) > 0
        results.append({"mutation": name, "caught": caught, "errors": errs[:3]})

    # 1. Corrupt SHA-256 binding
    e1 = copy.deepcopy(base_expected)
    e1["cases_sha256_lf"] = "0" * 64
    record("corrupt_sha256", validate_expected_data(e1, base_sha))

    # 2. Drop synthetic_only in cases.json
    c2 = copy.deepcopy(base_cases)
    c2.pop("synthetic_only", None)
    record("drop_synthetic_only", validate_cases_data(c2))

    # 3. Leak gold answer key into cases.json
    c3 = copy.deepcopy(base_cases)
    c3["lineage_chain"]["expected"] = {"dec21": "withdrawn"}
    record("leak_gold_into_cases", validate_cases_data(c3))

    # 4. Leak tools/eval/w30/gold reference into product source scan (temp repo copy)
    with tempfile.TemporaryDirectory(prefix="w30-mut-scan-") as td:
        fake_root = Path(td)
        fake_src = fake_root / "frontend" / "src" / "agent"
        fake_src.mkdir(parents=True)
        (fake_src / "leaky.ts").write_text(
            "export const p = 'tools/eval/w30/gold/expected.json';\n", encoding="utf-8"
        )
        record("leak_gold_path_into_product_src", scan_product_isolation(fake_root))

    # 5. Break orphan bookmark count expectation
    e5 = copy.deepcopy(base_expected)
    e5["bookmarks"]["orphan_count"] = 9
    record("break_orphan_count", validate_expected_data(e5, base_sha))

    # 6. Flip withdrawn Dec 21 expected status to active
    e6 = copy.deepcopy(base_expected)
    e6["lineage_matrix"]["dec21"]["status"] = "active"
    record("flip_withdrawn_expected_to_active", validate_expected_data(e6, base_sha))

    # 7. Drop no_source counterexample from expected.json
    e7 = copy.deepcopy(base_expected)
    e7["quiz"]["readonly_cases"].pop("no_source", None)
    record("drop_no_source_counterexample", validate_expected_data(e7, base_sha))

    # 8. Remove j4_writes == 0 expectation
    e8 = copy.deepcopy(base_expected)
    e8["traps"]["j4_writes"] = 1
    record("remove_j4_writes_zero_expectation", validate_expected_data(e8, base_sha))

    # 9. Forge frozen_cp311_cp313 status in expected.json
    e9 = copy.deepcopy(base_expected)
    e9["variants"]["frozen_cp311_cp313"] = "PASS"
    record("forged_frozen_status_in_expected", validate_expected_data(e9, base_sha))

    # 10. Duplicate JSON key in cases text
    dup_errs: list[str] = []
    try:
        load_strict_json_text('{"synthetic_only": true, "synthetic_only": false}', "dup_cases")
    except ValueError as exc:
        dup_errs.append(str(exc))
    record("duplicate_json_key_in_cases", dup_errs)

    all_caught = all(r["caught"] for r in results)
    return all_caught, results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 30 fixtures and gold oracle.")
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
        all_caught, mut_results = run_mutations(args.cases, args.expected, REPO_ROOT)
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
