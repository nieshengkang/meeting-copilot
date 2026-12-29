"""Independent strict results scorer & mutation harness for Wave 28 Batch IV (M28-QA-002).

Usage:
    python -X utf8 tools/eval/w28/check_results.py --manifest <manifest.json> --results <results.json> [--mutations]

Never trusts precomputed summary flags (`ok`, `p95_ms`, `median_increase_ratio`, `record_count`):
recomputes every metric from raw samples and enforces every sub-check across W28-13-01..06.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

REQUIRED_SCENARIOS = (
    "W28-13-01",
    "W28-13-02",
    "W28-13-03",
    "W28-13-04",
    "W28-13-05",
    "W28-13-06",
)
REQUIRED_PREPARE_CASES = (
    "W28-12-01",
    "W28-12-02",
    "W28-12-03",
    "W28-12-04",
    "W28-12-05",
    "W28-12-06",
)
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
FORBIDDEN_FAKE_REAL_MODES = frozenset({"real_meeting", "real_wasapi", "real_user_db", "production_live"})
FORBIDDEN_TOY_MODES = frozenset({"synthetic_ab_model", "synthetic_dom_audit", "toy", "prefilled"})
ALLOWED_BP_MODES = frozenset({"real_explain_service_with_watch_reducer_mock_llm"})
EXPECTED_UI_COMBOS = frozenset(
    (s, vp, sc)
    for s in ("prepare", "watch", "wrap", "watch-dark")
    for vp in ("1280x720", "1440x900", "1920x1080")
    for sc in ("100%", "125%")
)


def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _pct(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(float(x) for x in samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def score_results(results: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(results, dict):
        return ["INVALID_RESULTS_TYPE"]

    if results.get("run_id") != manifest.get("run_id"):
        errors.append("RUN_ID_MISMATCH")
    if results.get("abi") != manifest.get("abi"):
        errors.append("ABI_MISMATCH")
    res_sha = results.get("target_sha")
    man_sha = manifest.get("target_sha")
    if not isinstance(res_sha, str) or not res_sha or res_sha != man_sha:
        errors.append("TARGET_SHA_MISMATCH")
    gate_sha = results.get("gate_code_sha")
    if not isinstance(gate_sha, str) or not _HEX40_RE.match(gate_sha):
        errors.append("MISSING_OR_INVALID_GATE_CODE_SHA")

    scenarios = results.get("scenarios")
    if not isinstance(scenarios, dict):
        return errors + ["MISSING_SCENARIOS_OBJECT"]

    all_scenarios_ok = True
    for key in REQUIRED_SCENARIOS:
        sc = scenarios.get(key)
        if not isinstance(sc, dict):
            errors.append(f"MISSING_SCENARIO:{key}")
            all_scenarios_ok = False
            continue
        if sc.get("ok") is not True:
            errors.append(f"SCENARIO_FAILED:{key}")
            all_scenarios_ok = False
        mode = str(sc.get("evidence_mode", "")).strip().lower()
        if not mode:
            errors.append(f"MISSING_EVIDENCE_MODE:{key}")
        elif mode in FORBIDDEN_FAKE_REAL_MODES:
            errors.append(f"DISGUISED_REAL_EVIDENCE:{key}:{mode}")
        elif mode in FORBIDDEN_TOY_MODES:
            errors.append(f"FORBIDDEN_TOY_EVIDENCE_MODE:{key}:{mode}")

    if not isinstance(results.get("ok"), bool) or results.get("ok") is not all_scenarios_ok:
        errors.append("TOP_LEVEL_OK_MISMATCH")

    # Independently recompute W28-13-01 percentiles
    s1 = scenarios.get("W28-13-01")
    if isinstance(s1, dict):
        rounds = s1.get("rounds", [])
        if not isinstance(rounds, list) or len(rounds) != 3:
            errors.append("W28-13-01:ROUND_COUNT")
        else:
            for idx, r in enumerate(rounds):
                if not isinstance(r, dict):
                    errors.append(f"W28-13-01:BAD_ROUND:{idx}")
                    continue
                raw = r.get("samples_ms", [])
                if not isinstance(raw, list) or len(raw) != 1000 or r.get("denominator") != 1000:
                    errors.append(f"W28-13-01:BAD_DENOM:{idx}")
                    continue
                if not all(_is_finite_num(x) and float(x) >= 0.0 for x in raw):
                    errors.append(f"W28-13-01:INVALID_SAMPLE:{idx}")
                    continue
                uniq = r.get("unique_entries")
                if not isinstance(uniq, int) or isinstance(uniq, bool) or uniq < 850:
                    errors.append(f"W28-13-01:LOW_UNIQUE_ENTRIES:{idx}")
                re_p50 = _pct(raw, 50.0)
                re_p95 = _pct(raw, 95.0)
                if not _is_finite_num(r.get("p50_ms")) or not _is_finite_num(r.get("p95_ms")):
                    errors.append(f"W28-13-01:PCT_TAMPER:{idx}")
                elif abs(re_p50 - float(r["p50_ms"])) > 0.05 or abs(re_p95 - float(r["p95_ms"])) > 0.05:
                    errors.append(f"W28-13-01:PCT_TAMPER:{idx}")
                if re_p95 > 500.0 or r.get("dup_refs") != 0 or r.get("missed_corrections") != 0:
                    errors.append(f"W28-13-01:THRESHOLD_FAIL:{idx}")

    # Independently recompute W28-13-02 real ExplainService + watchReducer backpressure & TTFT ratio
    s2 = scenarios.get("W28-13-02")
    if isinstance(s2, dict):
        if s2.get("evidence_mode") not in ALLOWED_BP_MODES:
            errors.append("W28-13-02:BAD_EVIDENCE_MODE")
        max_active = s2.get("max_active_streams")
        b3_peak = s2.get("backlog_3_peak_streams")
        b4_peak = s2.get("backlog_4_peak_streams")
        if not isinstance(max_active, int) or isinstance(max_active, bool) or not (1 <= max_active <= 2):
            errors.append("W28-13-02:CONCURRENCY_BREACH")
        if not isinstance(b3_peak, int) or isinstance(b3_peak, bool) or not (1 <= b3_peak <= 2):
            errors.append("W28-13-02:BACKLOG3_PEAK_BREACH")
        if not isinstance(b4_peak, int) or isinstance(b4_peak, bool) or not (1 <= b4_peak <= 2):
            errors.append("W28-13-02:BACKLOG4_PEAK_BREACH")
        if (
            isinstance(max_active, int)
            and isinstance(b3_peak, int)
            and isinstance(b4_peak, int)
            and max_active != max(b3_peak, b4_peak)
        ):
            errors.append("W28-13-02:PEAK_SUMMARY_MISMATCH")
        if s2.get("backlog_3_merged") is not False:
            errors.append("W28-13-02:BACKLOG3_MERGED")
        if s2.get("backlog_4_merged") is not True:
            errors.append("W28-13-02:BACKLOG4_NOT_MERGED")
        if s2.get("merge_label") != "合并解释":
            errors.append("W28-13-02:MISSING_MERGE_LABEL")
        wp_events = s2.get("watch_projection_events")
        if not isinstance(wp_events, int) or isinstance(wp_events, bool) or wp_events <= 0:
            errors.append("W28-13-02:MISSING_WATCH_PROJECTION_EVENTS")
        off_raw = s2.get("first_frame_off_samples_ms", [])
        on_raw = s2.get("first_frame_on_samples_ms", [])
        if not isinstance(off_raw, list) or len(off_raw) < 10 or not all(_is_finite_num(x) and float(x) > 0.0 for x in off_raw):
            errors.append("W28-13-02:BAD_OFF_SAMPLES")
        elif not isinstance(on_raw, list) or len(on_raw) < 10 or not all(_is_finite_num(x) and float(x) > 0.0 for x in on_raw):
            errors.append("W28-13-02:BAD_ON_SAMPLES")
        else:
            off_p95 = _pct(off_raw, 95.0)
            on_p95 = _pct(on_raw, 95.0)
            if not _is_finite_num(s2.get("first_frame_off_p95_ms")) or abs(off_p95 - float(s2["first_frame_off_p95_ms"])) > 0.05:
                errors.append("W28-13-02:OFF_P95_TAMPER")
            if not _is_finite_num(s2.get("first_frame_on_p95_ms")) or abs(on_p95 - float(s2["first_frame_on_p95_ms"])) > 0.05:
                errors.append("W28-13-02:ON_P95_TAMPER")
            ratio = round((on_p95 / off_p95) - 1.0, 4) if off_p95 > 0 else 999.0
            if not _is_finite_num(s2.get("p95_increase_ratio")) or abs(ratio - float(s2["p95_increase_ratio"])) > 0.002:
                errors.append("W28-13-02:RATIO_TAMPER")
            if ratio > 0.10:
                errors.append("W28-13-02:THRESHOLD_FAIL")

    # Independently recompute W28-13-03 cold-start, size delta & source smoke integrity
    s3 = scenarios.get("W28-13-03")
    if isinstance(s3, dict):
        if (
            s3.get("smoke_identity_ok") is not True
            or s3.get("smoke_abi") != manifest.get("abi")
            or s3.get("smoke_target_sha") != manifest.get("target_sha")
            or s3.get("smoke_run_id") != manifest.get("run_id")
        ):
            errors.append("W28-13-03:SMOKE_IDENTITY_MISMATCH")
        for field in (
            "smoke_ok",
            "ordinary_legacy_smoke_ok",
            "bundle_checks_ok",
            "probe_checks_ok",
            "missing_dep_health_ok",
        ):
            if s3.get(field) is not True:
                errors.append(f"W28-13-03:SOURCE_SMOKE_FAILED:{field}")
        if s3.get("ordinary_legacy_smoke_returncode") != 0 or isinstance(s3.get("ordinary_legacy_smoke_returncode"), bool):
            errors.append("W28-13-03:LEGACY_SMOKE_NONZERO")
        if s3.get("ordinary_ok") != 10:
            errors.append("W28-13-03:ORDINARY_OK_COUNT")
        if s3.get("candidate_ok") != 10:
            errors.append("W28-13-03:CANDIDATE_OK_COUNT")
        ob = s3.get("ordinary_boot_ms", [])
        cb = s3.get("candidate_boot_ms", [])
        if (
            not isinstance(ob, list)
            or not isinstance(cb, list)
            or len(ob) != 10
            or len(cb) != 10
            or not all(_is_finite_num(x) and float(x) > 0.0 for x in ob + cb)
        ):
            errors.append("W28-13-03:TRIAL_COUNT_OR_SAMPLE")
        else:
            om = float(statistics.median(ob))
            cm = float(statistics.median(cb))
            if not _is_finite_num(s3.get("ordinary_median_ms")) or abs(round(om, 2) - float(s3["ordinary_median_ms"])) > 0.05:
                errors.append("W28-13-03:ORD_MEDIAN_TAMPER")
            if not _is_finite_num(s3.get("candidate_median_ms")) or abs(round(cm, 2) - float(s3["candidate_median_ms"])) > 0.05:
                errors.append("W28-13-03:CAND_MEDIAN_TAMPER")
            ratio = round((cm / om) - 1.0, 4) if om > 0 else 999.0
            if not _is_finite_num(s3.get("median_increase_ratio")) or abs(ratio - float(s3["median_increase_ratio"])) > 0.002:
                errors.append("W28-13-03:RATIO_TAMPER")
            if ratio > 0.10:
                errors.append("W28-13-03:COLD_START_EXCEEDED")
        delta = s3.get("size_delta_bytes")
        if not isinstance(delta, int) or isinstance(delta, bool) or delta < 0:
            errors.append("W28-13-03:BAD_SIZE_DELTA")
        elif delta > 50 * 1024 * 1024:
            errors.append("W28-13-03:SIZE_DELTA_EXCEEDED")

    # Verify W28-13-04 24 real unique DOM matrix records
    s4 = scenarios.get("W28-13-04")
    if isinstance(s4, dict):
        if s4.get("evidence_mode") != "vitest_jsdom_component_render":
            errors.append("W28-13-04:BAD_EVIDENCE_MODE")
        recs = s4.get("records", [])
        if s4.get("record_count") != 24 or not isinstance(recs, list) or len(recs) != 24:
            errors.append("W28-13-04:RECORD_COUNT")
        else:
            seen_combos: set[tuple[str, str, str]] = set()
            for idx, r in enumerate(recs):
                if not isinstance(r, dict):
                    errors.append(f"W28-13-04:BAD_RECORD:{idx}")
                    continue
                rmode = str(r.get("evidence_mode", "")).strip().lower()
                if rmode in FORBIDDEN_FAKE_REAL_MODES:
                    errors.append("W28-13-04:DISGUISED_REAL")
                if rmode != "vitest_jsdom_component_render":
                    errors.append(f"W28-13-04:BAD_RECORD_MODE:{idx}")
                combo = (str(r.get("scene", "")), str(r.get("viewport", "")), str(r.get("scale", "")))
                if combo in seen_combos:
                    errors.append(f"W28-13-04:DUPLICATE_COMBO:{combo}")
                seen_combos.add(combo)
                if r.get("ok") is not True:
                    errors.append(f"W28-13-04:RECORD_FAILED:{idx}")
                if r.get("controls_reachable") is not True:
                    errors.append(f"W28-13-04:CONTROLS_UNREACHABLE:{idx}")
                if r.get("focus_visible") is not True:
                    errors.append(f"W28-13-04:FOCUS_FAILED:{idx}")
                if r.get("status_text_present") is not True:
                    errors.append(f"W28-13-04:STATUS_TEXT_MISSING:{idx}")
                if combo[0] == "watch-dark" and r.get("theme_applied") is not True:
                    errors.append(f"W28-13-04:DARK_THEME_MISSING:{idx}")
            if seen_combos != EXPECTED_UI_COMBOS:
                errors.append("W28-13-04:COMBO_COVERAGE_MISMATCH")

    # Verify W28-13-05 sub-checks including prepare identity/completeness & command exit code
    s5 = scenarios.get("W28-13-05")
    if isinstance(s5, dict):
        if (
            s5.get("prepare_identity_ok") is not True
            or s5.get("prepare_abi") != manifest.get("abi")
            or s5.get("prepare_target_sha") != manifest.get("target_sha")
            or s5.get("prepare_run_id") != manifest.get("run_id")
        ):
            errors.append("W28-13-05:PREPARE_IDENTITY_MISMATCH")
        if s5.get("prepare_ok") is not True:
            errors.append("W28-13-05:PREPARE_FAILED")
        if s5.get("prepare_all_cases_ok") is not True:
            errors.append("W28-13-05:PREPARE_CASES_INCOMPLETE")
        pcr = s5.get("prepare_case_results")
        if not isinstance(pcr, dict) or not all(pcr.get(cid) is True for cid in REQUIRED_PREPARE_CASES):
            errors.append("W28-13-05:PREPARE_CASE_RESULTS_INVALID")
        for field in ("stale_resume_rejected", "cancel_and_empty_clean", "stop_unblocked_verified_in_vitest"):
            if s5.get(field) is not True:
                errors.append(f"W28-13-05:SUBCHECK_FAILED:{field}")
        stop_cmd = s5.get("stop_unblocked_vitest")
        if (
            not isinstance(stop_cmd, dict)
            or stop_cmd.get("ok") is not True
            or stop_cmd.get("returncode") != 0
            or isinstance(stop_cmd.get("returncode"), bool)
        ):
            errors.append("W28-13-05:STOP_VITEST_CMD_FAILED")

    # Verify W28-13-06 sub-checks, exit codes, prepare identity and unverified_real disclosure
    s6 = scenarios.get("W28-13-06")
    if isinstance(s6, dict):
        if s6.get("prepare_identity_ok") is not True:
            errors.append("W28-13-06:PREPARE_IDENTITY_MISMATCH")
        if not s6.get("unverified_real"):
            errors.append("W28-13-06:MISSING_UNVERIFIED_REAL_DISCLOSURE")
        for nested in ("architecture_gate", "fixture_mutations", "watch_windows_static"):
            sub = s6.get(nested)
            if (
                not isinstance(sub, dict)
                or sub.get("ok") is not True
                or sub.get("returncode") != 0
                or isinstance(sub.get("returncode"), bool)
            ):
                errors.append(f"W28-13-06:SUBCHECK_FAILED:{nested}")
        if s6.get("ordinary_fallback_ok") is not True:
            errors.append("W28-13-06:SUBCHECK_FAILED:ordinary_fallback_ok")

    return errors


def _run_mutations(results: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def _check(name: str, mut_fn, expected_token: str) -> None:
        m = copy.deepcopy(results)
        mut_fn(m)
        errs = score_results(m, manifest)
        out.append({
            "mutation": name,
            "detected": any(expected_token in e for e in errs),
            "errors": errs,
        })

    _check(
        "tamper_p95",
        lambda m: m["scenarios"]["W28-13-01"]["rounds"][0].__setitem__("p95_ms", 0.01),
        "PCT_TAMPER",
    )
    _check(
        "delete_scenario",
        lambda m: m["scenarios"].pop("W28-13-04"),
        "MISSING_SCENARIO:W28-13-04",
    )
    _check(
        "disguise_real",
        lambda m: m["scenarios"]["W28-13-02"].__setitem__("evidence_mode", "real_meeting"),
        "DISGUISED_REAL_EVIDENCE",
    )
    _check(
        "ui_record_failed",
        lambda m: m["scenarios"]["W28-13-04"]["records"][0].update({"ok": False, "controls_reachable": False}),
        "W28-13-04:RECORD_FAILED",
    )
    _check(
        "ui_duplicate_tuple",
        lambda m: m["scenarios"]["W28-13-04"]["records"][1].update({
            "scene": m["scenarios"]["W28-13-04"]["records"][0]["scene"],
            "viewport": m["scenarios"]["W28-13-04"]["records"][0]["viewport"],
            "scale": m["scenarios"]["W28-13-04"]["records"][0]["scale"],
        }),
        "W28-13-04:DUPLICATE_COMBO",
    )
    _check(
        "backpressure_concurrency_and_merge_breach",
        lambda m: m["scenarios"]["W28-13-02"].update({"max_active_streams": 3, "merge_label": ""}),
        "W28-13-02:CONCURRENCY_BREACH",
    )
    _check(
        "backpressure_toy_simulator_rejected",
        lambda m: m["scenarios"]["W28-13-02"].__setitem__("evidence_mode", "synthetic_ab_model"),
        "FORBIDDEN_TOY_EVIDENCE_MODE",
    )
    _check(
        "subcheck_false_with_top_ok_true",
        lambda m: (
            m["scenarios"]["W28-13-05"].__setitem__("stale_resume_rejected", False),
            m["scenarios"]["W28-13-06"].__setitem__("ordinary_fallback_ok", False),
        ),
        "W28-13-05:SUBCHECK_FAILED:stale_resume_rejected",
    )
    _check(
        "cold_start_partial_failure",
        lambda m: m["scenarios"]["W28-13-03"].__setitem__("candidate_ok", 9),
        "W28-13-03:CANDIDATE_OK_COUNT",
    )
    _check(
        "wrong_target_sha",
        lambda m: m.__setitem__("target_sha", "f" * 40),
        "TARGET_SHA_MISMATCH",
    )
    _check(
        "backlog_4_peak_breach",
        lambda m: m["scenarios"]["W28-13-02"].__setitem__("backlog_4_peak_streams", 3),
        "W28-13-02:BACKLOG4_PEAK_BREACH",
    )
    _check(
        "stop_cmd_ok_false",
        lambda m: m["scenarios"]["W28-13-05"]["stop_unblocked_vitest"].__setitem__("ok", False),
        "W28-13-05:STOP_VITEST_CMD_FAILED",
    )
    _check(
        "stop_cmd_nonzero_rc",
        lambda m: m["scenarios"]["W28-13-05"]["stop_unblocked_vitest"].__setitem__("returncode", 1),
        "W28-13-05:STOP_VITEST_CMD_FAILED",
    )
    _check(
        "smoke_legacy_failed",
        lambda m: m["scenarios"]["W28-13-03"].update({
            "smoke_ok": False,
            "ordinary_legacy_smoke_ok": False,
            "ordinary_legacy_smoke_returncode": 1,
        }),
        "W28-13-03:SOURCE_SMOKE_FAILED:smoke_ok",
    )
    _check(
        "missing_gate_code_sha",
        lambda m: m.pop("gate_code_sha", None),
        "MISSING_OR_INVALID_GATE_CODE_SHA",
    )
    _check(
        "smoke_identity_mismatch",
        lambda m: m["scenarios"]["W28-13-03"].__setitem__("smoke_run_id", "wrong-run-id"),
        "W28-13-03:SMOKE_IDENTITY_MISMATCH",
    )
    _check(
        "prepare_case_failed_or_missing",
        lambda m: m["scenarios"]["W28-13-05"]["prepare_case_results"].__setitem__("W28-12-01", False),
        "W28-13-05:PREPARE_CASE_RESULTS_INVALID",
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--expected-gate-sha", type=str, default=None)
    parser.add_argument("--mutations", action="store_true")
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    results = json.loads(args.results.read_text(encoding="utf-8"))
    errors = score_results(results, manifest)
    if args.expected_gate_sha and results.get("gate_code_sha") != args.expected_gate_sha:
        errors.append("GATE_CODE_SHA_MISMATCH")

    payload: dict[str, Any] = {
        "ok": len(errors) == 0,
        "abi": manifest.get("abi"),
        "errors": errors,
    }
    if args.mutations:
        muts = _run_mutations(results, manifest)
        payload["mutations"] = muts
        payload["ok"] = payload["ok"] and all(m["detected"] for m in muts)

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
