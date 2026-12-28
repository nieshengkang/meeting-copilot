"""Independent result & tamper-detection scorer for Wave 28 Batch IV (M28-QA-002).

Usage:
    python -X utf8 tools/eval/w28/check_results.py --manifest <manifest.json> --results <results.json> [--mutations]

Recomputes percentiles and ratios from raw samples, verifies all required scenarios
`W28-13-01..06` are present, rejects synthetic/replay claims disguised as `real`,
and runs 3 negative tamper mutations when `--mutations` is supplied.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import statistics
import sys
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
FORBIDDEN_FAKE_REAL_MODES = frozenset({"real", "real_meeting", "production_live"})


def _pct(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(float(x) for x in samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def score_results(results: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if results.get("abi") != manifest.get("abi"):
        errors.append("ABI_MISMATCH")
    if results.get("target_sha") != manifest.get("target_sha"):
        errors.append("TARGET_SHA_MISMATCH")

    scenarios = results.get("scenarios")
    if not isinstance(scenarios, dict):
        return [*errors, "MISSING_SCENARIOS_DICT"]

    for sid in REQUIRED_SCENARIOS:
        if sid not in scenarios or not isinstance(scenarios[sid], dict):
            errors.append(f"MISSING_SCENARIO:{sid}")
            continue
        sc = scenarios[sid]
        mode = str(sc.get("evidence_mode", "")).strip().lower()
        if not mode:
            errors.append(f"MISSING_EVIDENCE_MODE:{sid}")
        elif mode in FORBIDDEN_FAKE_REAL_MODES:
            errors.append(f"DISGUISED_REAL_EVIDENCE:{sid}:{mode}")
        if sc.get("ok") is not True:
            errors.append(f"SCENARIO_FAILED:{sid}")

    # Independently recompute W28-13-01 percentiles
    s1 = scenarios.get("W28-13-01")
    if isinstance(s1, dict):
        rounds = s1.get("rounds", [])
        if len(rounds) != 3:
            errors.append("W28-13-01:ROUND_COUNT")
        for idx, r in enumerate(rounds):
            raw = r.get("samples_ms", [])
            if len(raw) != 1000 or r.get("denominator") != 1000:
                errors.append(f"W28-13-01:BAD_DENOM:{idx}")
                continue
            re_p50 = _pct(raw, 50.0)
            re_p95 = _pct(raw, 95.0)
            if abs(re_p50 - float(r.get("p50_ms", -1))) > 0.001 or abs(re_p95 - float(r.get("p95_ms", -1))) > 0.001:
                errors.append(f"W28-13-01:PCT_TAMPER:{idx}")
            if re_p95 > 500.0 or r.get("dup_refs") != 0 or r.get("missed_corrections") != 0:
                errors.append(f"W28-13-01:THRESHOLD_FAIL:{idx}")

    # Independently recompute W28-13-02 ratio
    s2 = scenarios.get("W28-13-02")
    if isinstance(s2, dict):
        off_p95 = _pct(s2.get("first_frame_off_samples_ms", []), 95.0)
        on_p95 = _pct(s2.get("first_frame_on_samples_ms", []), 95.0)
        ratio = round((on_p95 / off_p95) - 1.0, 4) if off_p95 > 0 else 999.0
        if abs(ratio - float(s2.get("p95_increase_ratio", -999))) > 0.002:
            errors.append("W28-13-02:RATIO_TAMPER")
        if ratio > 0.10 or s2.get("backlog_3_merged") or not s2.get("backlog_4_merged"):
            errors.append("W28-13-02:THRESHOLD_FAIL")

    # Independently recompute W28-13-03 cold-start & size delta
    s3 = scenarios.get("W28-13-03")
    if isinstance(s3, dict):
        ob = s3.get("ordinary_boot_ms", [])
        cb = s3.get("candidate_boot_ms", [])
        if len(ob) != 10 or len(cb) != 10:
            errors.append("W28-13-03:TRIAL_COUNT")
        else:
            om = statistics.median(ob)
            cm = statistics.median(cb)
            ratio = round((cm / om) - 1.0, 4) if om > 0 else 999.0
            if abs(ratio - float(s3.get("median_increase_ratio", -999))) > 0.002:
                errors.append("W28-13-03:RATIO_TAMPER")
            if ratio > 0.10:
                errors.append("W28-13-03:COLD_START_EXCEEDED")
        if int(s3.get("size_delta_bytes", 999_999_999)) > 50 * 1024 * 1024:
            errors.append("W28-13-03:SIZE_DELTA_EXCEEDED")

    # Verify W28-13-04 24 records
    s4 = scenarios.get("W28-13-04")
    if isinstance(s4, dict):
        recs = s4.get("records", [])
        if len(recs) != 24:
            errors.append("W28-13-04:RECORD_COUNT")
        for r in recs:
            if str(r.get("evidence_mode", "")).lower() in FORBIDDEN_FAKE_REAL_MODES:
                errors.append("W28-13-04:DISGUISED_REAL")

    # Verify W28-13-06 discloses unverified_real items
    s6 = scenarios.get("W28-13-06")
    if isinstance(s6, dict) and not s6.get("unverified_real"):
        errors.append("W28-13-06:MISSING_UNVERIFIED_REAL_DISCLOSURE")

    return errors


def _run_mutations(results: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    # Mutation 1: tamper expected vs actual percentile
    m1 = copy.deepcopy(results)
    m1["scenarios"]["W28-13-01"]["rounds"][0]["p95_ms"] = 0.01
    e1 = score_results(m1, manifest)
    out.append({"mutation": "tamper_p95", "detected": any("PCT_TAMPER" in e for e in e1), "errors": e1})

    # Mutation 2: delete required scenario
    m2 = copy.deepcopy(results)
    del m2["scenarios"]["W28-13-04"]
    e2 = score_results(m2, manifest)
    out.append({"mutation": "delete_scenario", "detected": "MISSING_SCENARIO:W28-13-04" in e2, "errors": e2})

    # Mutation 3: disguise synthetic/replay as real_meeting
    m3 = copy.deepcopy(results)
    m3["scenarios"]["W28-13-02"]["evidence_mode"] = "real_meeting"
    e3 = score_results(m3, manifest)
    out.append({"mutation": "disguise_real", "detected": any("DISGUISED_REAL_EVIDENCE" in e for e in e3), "errors": e3})

    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--mutations", action="store_true")
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    results = json.loads(args.results.read_text(encoding="utf-8"))
    errors = score_results(results, manifest)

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
