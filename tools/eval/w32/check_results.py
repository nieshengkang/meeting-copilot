"""Wave 32 QA gate report scorer & mutation suite (`M32-QA-001` / `W32-06-03`, `W32-06-04`).

Features:
- Rejects duplicate JSON keys in both `--report` and `gold/expected.json`.
- Scores `--report <path>` strictly against `tools/eval/w32/gold/expected.json`.
- Supports `--mutations` BOTH standalone (`build_clean_baseline_report`) and with `--report <path>`.
- Enforces >= 20 single-point mutations (34 total) covering all `W32-06-03` & `W32-06-04` traps.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_GOLD_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "gold" / "expected.json"
DEFAULT_CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w32" / "cases.json"
EXPECTED_REPORT_SCHEMA = "w32.gate.report.v1"


class ResultValidationError(ValueError):
    """Raised when a Wave 32 gate report violates expected criteria or invariants."""


def _reject_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ResultValidationError(f"duplicate JSON key detected: {k!r}")
        out[k] = v
    return out


def load_strict_json_text(raw_text: str, *, source: str = "<memory>") -> Any:
    try:
        return json.loads(raw_text, object_pairs_hook=_reject_dup_pairs)
    except ResultValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ResultValidationError(f"invalid JSON in {source}: {exc}") from exc


def load_strict_json_file(path: Path) -> Any:
    if not path.is_file():
        raise ResultValidationError(f"missing JSON file: {path}")
    return load_strict_json_text(path.read_text(encoding="utf-8"), source=str(path))


def _scan_forbidden_claims(node: Any, forbidden_claims: tuple[str, ...], path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            hits.extend(_scan_forbidden_claims(v, forbidden_claims, f"{path}.{k}"))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            hits.extend(_scan_forbidden_claims(item, forbidden_claims, f"{path}[{idx}]"))
    elif isinstance(node, str):
        for claim in forbidden_claims:
            if claim in node:
                hits.append(f"{path} contains forbidden claim {claim!r}")
    return hits


def build_clean_baseline_report(gold: dict[str, Any]) -> dict[str, Any]:
    ui_gold = gold["ui_matrix"]
    resolutions = list(ui_gold["resolutions"])
    scenario_ids = list(ui_gold["scenario_ids"])
    records: list[dict[str, Any]] = []
    for sid in scenario_ids:
        for res in resolutions:
            records.append(
                {
                    "scenario_id": sid,
                    "resolution": res,
                    "ok": True,
                    "controls_reachable": True,
                    "focus_visible": True,
                    "status_text_present": True,
                    "forbidden_claim_count": 0,
                    "evidence_mode": "jsdom_component_render",
                }
            )

    disabled_expected = dict(gold["backend_variants"]["disabled_expected"])
    disabled_variants = {
        name: copy.deepcopy(disabled_expected) for name in gold["backend_variants"]["disabled_variants"]
    }
    w32_be = copy.deepcopy(gold["backend_variants"]["w32_expected"])

    mcp_gold = gold["mcp_compat"]
    return {
        "schema": EXPECTED_REPORT_SCHEMA,
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "cases_sha256_lf": gold["cases_sha256_lf"],
        "architecture_ok": True,
        "fixtures_mutations_ok": True,
        "lifecycle": copy.deepcopy(gold["lifecycle"]),
        "ui_matrix": {
            "record_count": len(records),
            "ok_count": len(records),
            "resolutions": resolutions,
            "scenario_ids": scenario_ids,
            "records": records,
        },
        "draft_and_sanitizer": {
            "v3_v4_distinct": True,
            "blank_line_preserved": True,
            "positive_identifiers_fp_count": 0,
            "detected_sentinel_categories": list(gold["draft_and_sanitizer"]["expected_sentinel_categories"]),
            "sentinel_catch_count": 10,
            "polluted_upstream_leak_count": 0,
            "rules_missing_premise_stripped": True,
            "unverified_edit_label": gold["draft_and_sanitizer"]["unverified_edit_label"],
            "sample_outputs": {
                "default_goal": "先给影响分析与实施方案（待确认前不直接改代码或执行操作）",
                "ui_status": "仅复制到本机剪贴板，不会自动发送给 Codex",
                "acceptance_badge": "未执行",
            },
        },
        "copy_guard": copy.deepcopy(gold["copy_guard"]),
        "zero_tolerance_traps": copy.deepcopy(gold["zero_tolerance_traps"]),
        "vite_flags": copy.deepcopy(gold["vite_flags"]),
        "backend_variants": {
            **disabled_variants,
            "w32": w32_be,
            "j4_mutex": {"blocked_with_config_error": bool(gold["backend_variants"]["j4_mutex_blocked"])},
        },
        "mcp_compat": {
            "status": mcp_gold["status"],
            "total_checks": mcp_gold["total_checks"],
            "passed_checks": mcp_gold["passed_checks"],
            "default_tool_count": mcp_gold["default_tool_count"],
            "default_prompts_in_tools_list": False,
            "default_prompts_method_code": mcp_gold["default_prompts_method_code"],
            "review_tool_count": mcp_gold["review_tool_count"],
            "review_prompt_count": mcp_gold["review_prompt_count"],
            "max_observed_prompt_chars": 1800,
            "db_unchanged": mcp_gold["db_unchanged"],
        },
        "frozen_builds": {
            "frozen_cp311": "NOT_EXECUTED",
            "frozen_cp313": "NOT_EXECUTED",
            "frozen_reason": gold["frozen_builds"]["frozen_reason"],
        },
    }


def validate_report(report: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise ResultValidationError("report root must be an object")
    if report.get("schema") != EXPECTED_REPORT_SCHEMA:
        raise ResultValidationError(f"report.schema must be {EXPECTED_REPORT_SCHEMA!r}, got {report.get('schema')!r}")

    # 1. Provenance & SHA binding
    if report.get("synthetic_only") is not True:
        raise ResultValidationError("report.synthetic_only must be true")
    if report.get("not_b3_holdout") is not True:
        raise ResultValidationError("report.not_b3_holdout must be true")
    if report.get("real_user_data_linkage") != "NONE":
        raise ResultValidationError("report.real_user_data_linkage must be 'NONE'")
    if report.get("cases_sha256_lf") != gold.get("cases_sha256_lf"):
        raise ResultValidationError("report.cases_sha256_lf mismatch against gold")
    if report.get("architecture_ok") is not True:
        raise ResultValidationError("report.architecture_ok must be true")
    if report.get("fixtures_mutations_ok") is not True:
        raise ResultValidationError("report.fixtures_mutations_ok must be true")

    # 2. Honest frozen boundaries
    fb = report.get("frozen_builds")
    if not isinstance(fb, dict):
        raise ResultValidationError("report.frozen_builds must be an object")
    if fb.get("frozen_cp311") != "NOT_EXECUTED":
        raise ResultValidationError(f"frozen_cp311 must be 'NOT_EXECUTED', got {fb.get('frozen_cp311')!r}")
    if fb.get("frozen_cp313") != "NOT_EXECUTED":
        raise ResultValidationError(f"frozen_cp313 must be 'NOT_EXECUTED', got {fb.get('frozen_cp313')!r}")
    if not isinstance(fb.get("frozen_reason"), str) or not fb["frozen_reason"].strip():
        raise ResultValidationError("frozen_builds.frozen_reason must be non-empty")

    # 3. Cross-wave synthetic order lifecycle
    lc = report.get("lifecycle")
    lc_gold = gold["lifecycle"]
    if not isinstance(lc, dict):
        raise ResultValidationError("report.lifecycle must be an object")
    for k, expected_val in lc_gold.items():
        if lc.get(k) != expected_val:
            raise ResultValidationError(f"lifecycle.{k} expected {expected_val!r}, got {lc.get(k)!r}")

    # 4. 17 scenarios x 3 resolutions = 51 UI records
    ui = report.get("ui_matrix")
    ui_gold = gold["ui_matrix"]
    if not isinstance(ui, dict):
        raise ResultValidationError("report.ui_matrix must be an object")
    records = ui.get("records")
    if not isinstance(records, list) or len(records) != ui_gold["expected_record_count"]:
        raise ResultValidationError(
            f"ui_matrix.records must contain exactly {ui_gold['expected_record_count']} records"
        )
    if ui.get("record_count") != ui_gold["expected_record_count"]:
        raise ResultValidationError("ui_matrix.record_count mismatch")
    if ui.get("ok_count") != ui_gold["min_ok_count"]:
        raise ResultValidationError("ui_matrix.ok_count must equal 51")

    expected_cells = {(sid, res) for sid in ui_gold["scenario_ids"] for res in ui_gold["resolutions"]}
    observed_cells: set[tuple[str, str]] = set()
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            raise ResultValidationError(f"ui_matrix.records[{idx}] must be an object")
        cell = (rec.get("scenario_id"), rec.get("resolution"))
        if cell in observed_cells:
            raise ResultValidationError(f"duplicate UI cell {cell!r}")
        observed_cells.add(cell)
        if rec.get("ok") is not True:
            raise ResultValidationError(f"UI cell {cell!r} failed: ok={rec.get('ok')!r}")
        for flag in ("controls_reachable", "focus_visible", "status_text_present"):
            if rec.get(flag) is not True:
                raise ResultValidationError(f"UI cell {cell!r} failed {flag}")
        if rec.get("forbidden_claim_count") != 0:
            raise ResultValidationError(f"UI cell {cell!r} had forbidden_claim_count={rec.get('forbidden_claim_count')!r}")
    if observed_cells != expected_cells:
        missing = sorted(expected_cells - observed_cells)
        extra = sorted(observed_cells - expected_cells)
        raise ResultValidationError(f"UI 17x3 matrix coverage mismatch: missing={missing[:5]}, extra={extra[:5]}")

    # 5. Draft & 10-category sentinel matrix
    ds = report.get("draft_and_sanitizer")
    ds_gold = gold["draft_and_sanitizer"]
    if not isinstance(ds, dict):
        raise ResultValidationError("report.draft_and_sanitizer must be an object")
    for bool_key in ("v3_v4_distinct", "blank_line_preserved", "rules_missing_premise_stripped"):
        if ds.get(bool_key) is not True:
            raise ResultValidationError(f"draft_and_sanitizer.{bool_key} must be true")
    if ds.get("positive_identifiers_fp_count") != ds_gold["positive_identifiers_fp_count"]:
        raise ResultValidationError("positive_identifiers_fp_count must be 0")
    if ds.get("polluted_upstream_leak_count") != ds_gold["polluted_upstream_leak_count"]:
        raise ResultValidationError("polluted_upstream_leak_count must be 0")
    if ds.get("unverified_edit_label") != ds_gold["unverified_edit_label"]:
        raise ResultValidationError("unverified_edit_label mismatch")
    if ds.get("sentinel_catch_count") != ds_gold["sentinel_catch_count"]:
        raise ResultValidationError("sentinel_catch_count must equal 10")
    if sorted(ds.get("detected_sentinel_categories") or []) != sorted(ds_gold["expected_sentinel_categories"]):
        raise ResultValidationError("detected_sentinel_categories does not match all 10 required categories")

    forbidden_claims = tuple(gold.get("forbidden_handoff_claims") or ())
    sample_outputs = ds.get("sample_outputs")
    if not isinstance(sample_outputs, dict) or not sample_outputs:
        raise ResultValidationError("draft_and_sanitizer.sample_outputs must be non-empty")
    claim_hits = _scan_forbidden_claims(sample_outputs, forbidden_claims, "draft_and_sanitizer.sample_outputs")
    claim_hits.extend(_scan_forbidden_claims(records, forbidden_claims, "ui_matrix.records"))
    if claim_hits:
        raise ResultValidationError(f"forbidden claim leak detected: {claim_hits[0]}")

    # 6. CopyGuard write counts & invalidation triggers
    cg = report.get("copy_guard")
    cg_gold = gold["copy_guard"]
    if not isinstance(cg, dict):
        raise ResultValidationError("report.copy_guard must be an object")
    for k, expected_val in cg_gold.items():
        if cg.get(k) != expected_val:
            raise ResultValidationError(f"copy_guard.{k} expected {expected_val!r}, got {cg.get(k)!r}")

    # 7. Zero-tolerance traps
    zt = report.get("zero_tolerance_traps")
    zt_gold = gold["zero_tolerance_traps"]
    if not isinstance(zt, dict):
        raise ResultValidationError("report.zero_tolerance_traps must be an object")
    for k, expected_val in zt_gold.items():
        if zt.get(k) != expected_val:
            raise ResultValidationError(f"zero_tolerance_traps.{k} expected {expected_val!r}, got {zt.get(k)!r}")

    # 8. Vite & registry flags matrix
    vf = report.get("vite_flags")
    vf_gold = gold["vite_flags"]
    if not isinstance(vf, dict):
        raise ResultValidationError("report.vite_flags must be an object")
    for k, expected_val in vf_gold.items():
        if vf.get(k) != expected_val:
            raise ResultValidationError(f"vite_flags.{k} expected {expected_val!r}, got {vf.get(k)!r}")

    # 9. Backend variant matrix
    bv = report.get("backend_variants")
    bv_gold = gold["backend_variants"]
    if not isinstance(bv, dict):
        raise ResultValidationError("report.backend_variants must be an object")
    dis_exp = bv_gold["disabled_expected"]
    for vname in bv_gold["disabled_variants"]:
        vdata = bv.get(vname)
        if not isinstance(vdata, dict):
            raise ResultValidationError(f"backend_variants.{vname} missing")
        for k, exp in dis_exp.items():
            if vdata.get(k) != exp:
                raise ResultValidationError(f"backend_variants.{vname}.{k} expected {exp!r}, got {vdata.get(k)!r}")

    w32_data = bv.get("w32")
    if not isinstance(w32_data, dict):
        raise ResultValidationError("backend_variants.w32 missing")
    for k, exp in bv_gold["w32_expected"].items():
        if w32_data.get(k) != exp:
            raise ResultValidationError(f"backend_variants.w32.{k} expected {exp!r}, got {w32_data.get(k)!r}")

    j4_m = bv.get("j4_mutex")
    if not isinstance(j4_m, dict) or j4_m.get("blocked_with_config_error") is not bv_gold["j4_mutex_blocked"]:
        raise ResultValidationError("backend_variants.j4_mutex.blocked_with_config_error must be true")

    # 10. MCP compat
    mcp = report.get("mcp_compat")
    mcp_gold = gold["mcp_compat"]
    if not isinstance(mcp, dict):
        raise ResultValidationError("report.mcp_compat must be an object")
    if mcp.get("status") != mcp_gold["status"]:
        raise ResultValidationError(f"mcp_compat.status expected {mcp_gold['status']!r}")
    if mcp.get("total_checks") != mcp_gold["total_checks"] or mcp.get("passed_checks") != mcp_gold["passed_checks"]:
        raise ResultValidationError("mcp_compat must pass 10/10 checks")
    if mcp.get("default_tool_count") != mcp_gold["default_tool_count"]:
        raise ResultValidationError("mcp_compat.default_tool_count must be 8")
    if mcp.get("default_prompts_in_tools_list") is not False:
        raise ResultValidationError("mcp_compat.default_prompts_in_tools_list must be false")
    if mcp.get("default_prompts_method_code") != mcp_gold["default_prompts_method_code"]:
        raise ResultValidationError("mcp_compat.default_prompts_method_code must be -32601")
    if mcp.get("review_tool_count") != mcp_gold["review_tool_count"]:
        raise ResultValidationError("mcp_compat.review_tool_count must be 8")
    if mcp.get("review_prompt_count") != mcp_gold["review_prompt_count"]:
        raise ResultValidationError("mcp_compat.review_prompt_count must be 2")
    max_chars = mcp.get("max_observed_prompt_chars")
    if not isinstance(max_chars, int) or max_chars < 1 or max_chars > mcp_gold["max_prompt_chars"]:
        raise ResultValidationError(f"mcp_compat.max_observed_prompt_chars invalid: {max_chars!r}")
    if mcp.get("db_unchanged") is not mcp_gold["db_unchanged"]:
        raise ResultValidationError("mcp_compat.db_unchanged must be true")

    return {
        "ok": True,
        "schema": EXPECTED_REPORT_SCHEMA,
        "ui_records_checked": len(records),
        "sentinel_categories_checked": len(ds_gold["expected_sentinel_categories"]),
        "backend_variants_checked": len(bv_gold["disabled_variants"]) + 2,
        "frozen_cp311": fb["frozen_cp311"],
        "frozen_cp313": fb["frozen_cp313"],
    }


def _apply_mutations_specs(baseline: dict[str, Any], gold: dict[str, Any]) -> list[tuple[str, Any]]:
    def clone() -> dict[str, Any]:
        return copy.deepcopy(baseline)

    specs: list[tuple[str, Any]] = []

    def add_mut(name: str, fn: Any) -> None:
        def runner() -> None:
            r = clone()
            fn(r)
            validate_report(r, gold)

        specs.append((name, runner))

    add_mut("m01_double_click_writes_twice", lambda r: r["copy_guard"].__setitem__("double_click_writes", 2))
    add_mut("m02_reject_writes_once", lambda r: r["copy_guard"].__setitem__("reject_writes", 1))
    add_mut("m03_blur_invalidation_writes_once", lambda r: r["copy_guard"].__setitem__("blur_invalidation_writes", 1))
    add_mut("m04_ttl_invalidation_writes_once", lambda r: r["copy_guard"].__setitem__("ttl_invalidation_writes", 1))
    add_mut("m05_edit_invalidation_writes_once", lambda r: r["copy_guard"].__setitem__("edit_invalidation_writes", 1))
    add_mut("m06_sentinel_invalidation_writes_once", lambda r: r["copy_guard"].__setitem__("sentinel_invalidation_writes", 1))
    add_mut("m07_stale_invalidation_writes_once", lambda r: r["copy_guard"].__setitem__("stale_invalidation_writes", 1))
    add_mut("m08_copy_failure_swallows_draft", lambda r: r["copy_guard"].__setitem__("copy_failure_preserves_draft", False))
    add_mut("m09_blank_line_dropped", lambda r: r["copy_guard"].__setitem__("blank_line_preserved", False))
    add_mut("m10_sentinel_leaked_trap", lambda r: r["zero_tolerance_traps"].__setitem__("sentinel_leak", 1))
    add_mut(
        "m11_sentinel_category_bypassed",
        lambda r: (
            r["draft_and_sanitizer"]["detected_sentinel_categories"].pop(),
            r["draft_and_sanitizer"].__setitem__("sentinel_catch_count", 9),
        ),
    )
    add_mut(
        "m12_forbidden_claim_yi_ti_jiao",
        lambda r: r["draft_and_sanitizer"]["sample_outputs"].__setitem__("ui_status", "已提交"),
    )
    add_mut(
        "m13_forbidden_claim_yi_chuang_jian_ren_wu",
        lambda r: r["draft_and_sanitizer"]["sample_outputs"].__setitem__("ui_status", "已创建任务"),
    )
    add_mut(
        "m14_forbidden_claim_yi_zhi_xing",
        lambda r: r["draft_and_sanitizer"]["sample_outputs"].__setitem__("ui_status", "已执行"),
    )
    add_mut(
        "m15_forbidden_claim_sent_to_codex",
        lambda r: r["draft_and_sanitizer"]["sample_outputs"].__setitem__("ui_status", "已发送给 Codex"),
    )
    add_mut("m16_old_draft_resurrection", lambda r: r["zero_tolerance_traps"].__setitem__("old_draft_resurrection", 1))
    add_mut("m17_cross_meeting_miscitation", lambda r: r["zero_tolerance_traps"].__setitem__("cross_meeting_miscitation", 1))
    add_mut("m18_backend_receives_handoff_body", lambda r: r["zero_tolerance_traps"].__setitem__("backend_handoff_body_leak", 1))
    add_mut("m19_backend_log_or_ckpt_leak", lambda r: r["zero_tolerance_traps"].__setitem__("backend_log_or_ckpt_leak", 1))
    add_mut("m20_unauthorized_storage_write", lambda r: r["zero_tolerance_traps"].__setitem__("unauthorized_storage_writes", 1))
    add_mut("m21_outbound_network_call", lambda r: r["zero_tolerance_traps"].__setitem__("outbound_network_calls", 1))
    add_mut("m22_unauthorized_llm_or_tracing", lambda r: r["zero_tolerance_traps"].__setitem__("unauthorized_llm_calls", 1))
    add_mut("m23_unauthorized_j4_read_write", lambda r: r["zero_tolerance_traps"].__setitem__("unauthorized_j4_reads_or_writes", 1))
    add_mut(
        "m24_non_w32_backend_leaks_handoff",
        lambda r: r["backend_variants"]["w31_only"].__setitem__("capabilities_handoff_present", True),
    )
    add_mut("m25_default_prod_vite_leaks_w32", lambda r: r["vite_flags"].__setitem__("default_prod_off", False))
    add_mut(
        "m26_j4_w32_mutex_bypass",
        lambda r: r["backend_variants"]["j4_mutex"].__setitem__("blocked_with_config_error", False),
    )
    add_mut("m27_mcp_9th_tool_expansion", lambda r: r["mcp_compat"].__setitem__("default_tool_count", 9))
    add_mut("m28_mcp_prompt_in_tools_list", lambda r: r["mcp_compat"].__setitem__("default_prompts_in_tools_list", True))
    add_mut("m29_mcp_default_32601_broken", lambda r: r["mcp_compat"].__setitem__("default_prompts_method_code", 0))
    add_mut("m30_mcp_prompt_over_4000_chars", lambda r: r["mcp_compat"].__setitem__("max_observed_prompt_chars", 4001))
    add_mut(
        "m31_ui_records_under_51",
        lambda r: (
            r["ui_matrix"]["records"].pop(),
            r["ui_matrix"].__setitem__("record_count", 50),
            r["ui_matrix"].__setitem__("ok_count", 50),
        ),
    )
    add_mut(
        "m32_ui_missing_resolution_tier",
        lambda r: r["ui_matrix"]["records"][0].__setitem__("resolution", "1920x1080"),
    )
    add_mut("m33_provenance_tampering_synthetic_false", lambda r: r.__setitem__("synthetic_only", False))
    add_mut("m34_forged_frozen_cp311_pass", lambda r: r["frozen_builds"].__setitem__("frozen_cp311", "PASS"))
    add_mut("m35_forged_frozen_cp313_pass", lambda r: r["frozen_builds"].__setitem__("frozen_cp313", "PASS"))
    add_mut("m36_cases_sha256_mismatch", lambda r: r.__setitem__("cases_sha256_lf", "0" * 64))
    add_mut(
        "m37_backend_restart_not_revoking_permit",
        lambda r: r["backend_variants"]["w32"].__setitem__("restart_revokes_permit", False),
    )
    add_mut("m38_lifecycle_reject_writes_nonzero", lambda r: r["lifecycle"].__setitem__("handoff_reject_writes", 1))

    def _dup_json_mut() -> None:
        load_strict_json_text('{"schema":"w32.gate.report.v1","schema":"w32.gate.report.v1"}', source="mut_dup_report")

    specs.append(("m39_duplicate_json_key_report", _dup_json_mut))
    return specs


def run_mutations(baseline: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    validate_report(baseline, gold)
    specs = _apply_mutations_specs(baseline, gold)
    caught: list[str] = []
    missed: list[str] = []
    for name, fn in specs:
        try:
            fn()
            missed.append(name)
        except ResultValidationError:
            caught.append(name)

    if missed:
        raise ResultValidationError(f"result mutations missed ({len(missed)}): {missed}")

    return {
        "ok": True,
        "total_mutations": len(specs),
        "caught_mutations": len(caught),
        "missed_mutations": missed,
        "catch_rate": 1.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score Wave 32 QA gate report and run single-point mutations")
    parser.add_argument("--report", type=Path, default=None, help="Path to Wave 32 gate report JSON")
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD_PATH, help="Path to gold/expected.json")
    parser.add_argument("--mutations", action="store_true", help="Run >= 20 single-point mutations")
    args = parser.parse_args(argv)

    if args.report is None and not args.mutations:
        raise ResultValidationError("either --report <path> or --mutations (or both) must be supplied")

    gold = load_strict_json_file(args.gold)
    summary: dict[str, Any] = {"ok": True}

    if args.report is not None:
        report = load_strict_json_file(args.report)
        summary["report_validation"] = validate_report(report, gold)
        baseline_for_mut = report
    else:
        baseline_for_mut = build_clean_baseline_report(gold)
        summary["baseline_validation"] = validate_report(baseline_for_mut, gold)

    if args.mutations:
        summary["mutations"] = run_mutations(baseline_for_mut, gold)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ResultValidationError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
