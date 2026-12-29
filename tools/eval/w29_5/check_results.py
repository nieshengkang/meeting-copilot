"""Independent strict results scorer & mutation harness for Wave 29.5 Batch IV (M29-QA-502, Round 2).

Usage:
    python -X utf8 tools/eval/w29_5/check_results.py --manifest <manifest.json> --results <results.json>
        [--expected-gate-sha <sha40>] [--expected-base-sha <sha40>] [--expected-target-sha <sha40>]
        [--mutations]

Security & tamper-resistance guarantees:
- Strict JSON parsing rejecting duplicate keys (`object_pairs_hook`).
- Exact dotted-path leak allowlist (NEVER skips allowlisted key names at arbitrary nesting),
  scans BOTH dict keys and values, detects case-insensitive hex32 and unallowlisted hex64.
- Recomputes cold-start medians, ratios, size deltas, and watch p95 from raw samples.
- Reconciles all 35 contract cases (`W295-C01..C35`) incl. `cache_control`.
- Enforces exact whitelisted `evidence_mode` on ALL 4 scenarios.
- Verifies 26 independent single-fault mutations when `--mutations` is enabled.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
CASES_REL = "e2e/fixtures/w29_5/cases.json"
EXPECTED_REL = "tools/eval/w29_5/gold/expected.json"

REQUIRED_SCENARIOS = (
    "W29-57-01",
    "W29-57-02",
    "W29-57-03",
    "W29-57-04",
)
REQUIRED_VARIANTS = (
    "ordinary",
    "w28_only",
    "w29_candidate",
    "missing_dep",
    "probe",
    "j4_isolated",
)
REQUIRED_MANIFEST_ARTIFACTS = (
    "ordinary",
    "w28_only",
    "w29_candidate",
    "missing_dep",
    "probe",
)
SIZE_DELTA_LIMIT_BYTES = 50 * 1024 * 1024
COLD_START_MEDIAN_INCREASE_LIMIT = 0.10

EXACT_EVIDENCE_MODES = {
    "W29-57-01": "real_create_app_real_client_real_langgraph_synthetic_db",
    "W29-57-02": "frozen_onedir_dual_abi_matrix",
    "W29-57-03": "real_runner_silent_eviction_and_isolated_fault_subprocess",
    "W29-57-04": "same_run_overlapping_real_realtime_stop_explain_service_and_watch_reducer_mock_llm",
}

_ALLOWLIST_EXACT_PATHS = frozenset(
    {
        "$.base_sha",
        "$.target_sha",
        "$.gate_code_sha",
        "$.cases_sha256",
        "$.expected_sha256",
        *(f"$.scenarios.W29-57-02.variants.{v}.exe_sha256" for v in REQUIRED_MANIFEST_ARTIFACTS),
    }
)

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_RAW_HEX32_RE = re.compile(r"\b[0-9a-fA-F]{32}\b")
_RAW_HEX64_RE = re.compile(r"\b[0-9a-fA-F]{64}\b")


def load_json_strict(path: Path) -> Any:
    """Parse JSON while strictly rejecting any duplicate object key."""

    def _no_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"DUPLICATE_JSON_KEY:{k}")
            out[k] = v
        return out

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_dups)


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _pct(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(float(x) for x in samples)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 4)


def _scan_leaks(obj: Any, sentinels: list[str], path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            for s in sentinels:
                if s and s in ks:
                    hits.append(f"SENTINEL_KEY_LEAK:{path}.{ks}")
            if _RAW_HEX32_RE.search(ks) or _RAW_HEX64_RE.search(ks):
                hits.append(f"HEX_KEY_LEAK:{path}.{ks}")
            child_path = f"{path}.{ks}"
            hits.extend(_scan_leaks(v, sentinels, child_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_leaks(item, sentinels, f"{path}[{idx}]"))
    elif isinstance(obj, str):
        for s in sentinels:
            if s and s in obj:
                hits.append(f"SENTINEL_LEAK:{path}")
        if path not in _ALLOWLIST_EXACT_PATHS:
            if _RAW_HEX64_RE.search(obj):
                hits.append(f"RAW_HEX64_LEAK:{path}")
            elif _RAW_HEX32_RE.search(obj):
                hits.append(f"RAW_HEX32_LEAK:{path}")
    return hits


def validate_manifest(manifest: dict[str, Any], *, repo_root: Path | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["MANIFEST_INVALID_TYPE"]
    for key in ("run_id", "abi", "base_sha", "target_sha", "isolation_root", "cases_sha256", "expected_sha256", "artifacts"):
        if not manifest.get(key):
            errors.append(f"MANIFEST_MISSING:{key}")
    if manifest.get("abi") not in ("cp311", "cp313"):
        errors.append("MANIFEST_INVALID_ABI")
    for k in ("base_sha", "target_sha"):
        v = manifest.get(k)
        if not isinstance(v, str) or not _HEX40_RE.match(v):
            errors.append(f"MANIFEST_BAD_SHA:{k}")
    for k in ("cases_sha256", "expected_sha256"):
        v = manifest.get(k)
        if not isinstance(v, str) or not _HEX64_RE.match(v):
            errors.append(f"MANIFEST_BAD_HASH:{k}")
    raw_iso = str(manifest.get("isolation_root", ""))
    iso = raw_iso.lower().replace("\\", "/")
    if "appdata" in iso or "/meeting-copilot/data" in iso:
        errors.append("MANIFEST_FORBIDDEN_USER_DIR")
    if repo_root is not None and raw_iso:
        try:
            iso_res = Path(raw_iso).resolve()
            root_res = repo_root.resolve()
            if iso_res == root_res or root_res in iso_res.parents:
                errors.append("MANIFEST_ISOLATION_INSIDE_REPO")
        except Exception:
            pass
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        errors.append("MANIFEST_MISSING_ARTIFACTS")
    else:
        seen_shas: dict[str, str] = {}
        for var in REQUIRED_MANIFEST_ARTIFACTS:
            entry = artifacts.get(var)
            if not isinstance(entry, dict) or not entry.get("exe_path") or not entry.get("exe_sha256"):
                errors.append(f"MANIFEST_MISSING_ARTIFACT:{var}")
                continue
            sha = str(entry["exe_sha256"])
            if not _HEX64_RE.match(sha):
                errors.append(f"MANIFEST_BAD_ARTIFACT_SHA:{var}")
            elif sha in seen_shas:
                errors.append(f"MANIFEST_DUPLICATE_ARTIFACT_SHA:{var}:{seen_shas[sha]}")
            else:
                seen_shas[sha] = var
    return errors


def _reconcile_cases(cases_observed: Any, expected_doc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(cases_observed, dict):
        return ["MISSING_CASES_OBSERVED"]
    exp_map = expected_doc.get("expected_by_case") or {}
    if sorted(cases_observed.keys()) != sorted(exp_map.keys()):
        missing = sorted(set(exp_map.keys()) - set(cases_observed.keys()))
        extra = sorted(set(cases_observed.keys()) - set(exp_map.keys()))
        errors.append(f"CASES_OBSERVED_KEYS_MISMATCH:missing={missing},extra={extra}")
        return errors

    for cid, exp in exp_map.items():
        obs = cases_observed.get(cid)
        if not isinstance(obs, dict):
            errors.append(f"CASE_BAD_TYPE:{cid}")
            continue
        for field_name in (
            "status",
            "error_code",
            "state",
            "version",
            "audit",
            "startup_error",
            "action",
            "slots",
            "selected_slots",
            "pending_slots",
            "confirmed",
            "ticket_renewed",
            "reverify_source",
            "released",
            "has_ticket",
            "has_result",
            "cache_control",
            "session_index_evicted_after_retention",
            "old_ticket_resumable",
        ):
            if field_name in exp:
                if obs.get(field_name) != exp.get(field_name):
                    errors.append(
                        f"CASE_MISMATCH:{cid}:{field_name}:expected={exp.get(field_name)!r}:got={obs.get(field_name)!r}"
                    )
        if "required_fields" in exp:
            obs_fields = obs.get("required_fields")
            if not isinstance(obs_fields, list) or sorted(obs_fields) != sorted(exp["required_fields"]):
                errors.append(f"CASE_FIELDS_MISMATCH:{cid}")
    return errors


def score_results(
    results: dict[str, Any],
    manifest: dict[str, Any],
    *,
    cases_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    cases_sha256: str,
    expected_sha256: str,
    expected_gate_sha: str | None = None,
    expected_base_sha: str | None = None,
    expected_target_sha: str | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    errors = validate_manifest(manifest, repo_root=repo_root)
    if not isinstance(results, dict):
        return errors + ["INVALID_RESULTS_TYPE"]

    # 1. Bindings & honest disclosures
    if results.get("schema_version") != "w29_5.results.v1":
        errors.append("BAD_SCHEMA_VERSION")
    if results.get("run_id") != manifest.get("run_id"):
        errors.append("RUN_ID_MISMATCH")
    if results.get("abi") != manifest.get("abi"):
        errors.append("ABI_MISMATCH")
    if results.get("base_sha") != manifest.get("base_sha"):
        errors.append("BASE_SHA_MISMATCH")
    if results.get("target_sha") != manifest.get("target_sha"):
        errors.append("TARGET_SHA_MISMATCH")
    gate_sha = results.get("gate_code_sha")
    if not isinstance(gate_sha, str) or not _HEX40_RE.match(gate_sha):
        errors.append("INVALID_GATE_CODE_SHA")
    if expected_gate_sha and gate_sha != expected_gate_sha:
        errors.append("EXPECTED_GATE_SHA_MISMATCH")
    if expected_base_sha and results.get("base_sha") != expected_base_sha:
        errors.append("EXPECTED_BASE_SHA_MISMATCH")
    if expected_target_sha and results.get("target_sha") != expected_target_sha:
        errors.append("EXPECTED_TARGET_SHA_MISMATCH")
    if results.get("cases_sha256") != cases_sha256 or manifest.get("cases_sha256") != cases_sha256:
        errors.append("CASES_SHA256_MISMATCH")
    if results.get("expected_sha256") != expected_sha256 or manifest.get("expected_sha256") != expected_sha256:
        errors.append("EXPECTED_SHA256_MISMATCH")
    if results.get("synthetic_only") is not True:
        errors.append("DISCLOSURE:synthetic_only_must_be_true")
    if results.get("not_b3_holdout") is not True:
        errors.append("DISCLOSURE:not_b3_holdout_must_be_true")
    if results.get("real_user_data_linkage") != "NONE":
        errors.append("DISCLOSURE:real_user_data_linkage_must_be_NONE")
    if results.get("audio_devices_permission") != "option_a_readonly_enum":
        errors.append("DISCLOSURE:audio_devices_permission_mismatch")

    # 2. Strict leak scan (keys + values + exact-path allowlist)
    sentinels = list((cases_doc.get("synthetic_sentinels") or {}).values())
    raw_hex_samples = list((cases_doc.get("sample_raw_hex") or {}).values())
    errors.extend(_scan_leaks(results, sentinels + raw_hex_samples))

    # 3. Reconcile all 35 cases (incl. cache_control)
    errors.extend(_reconcile_cases(results.get("cases_observed"), expected_doc))

    # 4. Scenarios presence, ok flags, and exact whitelisted evidence_mode
    scenarios = results.get("scenarios")
    if not isinstance(scenarios, dict):
        return errors + ["MISSING_SCENARIOS"]

    all_ok = True
    for sid in REQUIRED_SCENARIOS:
        sc = scenarios.get(sid)
        if not isinstance(sc, dict):
            errors.append(f"MISSING_SCENARIO:{sid}")
            all_ok = False
            continue
        if sc.get("ok") is not True:
            errors.append(f"SCENARIO_FAILED:{sid}")
            all_ok = False
        if sc.get("evidence_mode") != EXACT_EVIDENCE_MODES[sid]:
            errors.append(f"BAD_EVIDENCE_MODE:{sid}:{sc.get('evidence_mode')!r}")

    if not isinstance(results.get("ok"), bool) or results.get("ok") is not all_ok:
        errors.append("TOP_LEVEL_OK_MISMATCH")

    # 5. W29-57-01
    s1 = scenarios.get("W29-57-01")
    if isinstance(s1, dict):
        if s1.get("client_bundled_from") != "frontend/src/services/apiClient.ts":
            errors.append("W29-57-01:CLIENT_SOURCE_MISMATCH")
        if s1.get("prepare_roundtrip_ops") != 7 or s1.get("audit_roundtrip_ops") != 7:
            errors.append("W29-57-01:OP_COUNT_MISMATCH")
        if s1.get("audit_7_pending_slots") != [7]:
            errors.append("W29-57-01:MISSING_SLOT_7")
        if s1.get("audit_120_pending_slots") != [120]:
            errors.append("W29-57-01:MISSING_SLOT_120")
        if s1.get("audit_121_status") != 422:
            errors.append("W29-57-01:BAD_121_STATUS")
        if s1.get("audit_weak4_status") != 422 or s1.get("audit_empty_status") != 422:
            errors.append("W29-57-01:BAD_AUDIT_VALIDATION")
        if s1.get("payload_65537_status") != 413:
            errors.append("W29-57-01:BAD_413")
        if s1.get("reselect_source_rereads") != 0 or s1.get("cancel_source_rereads") != 0:
            errors.append("W29-57-01:UNEXPECTED_REREAD_ON_CANCEL")
        if s1.get("release_invalidates_old_ticket_status") != 404 or s1.get("release_invalidates_old_ticket_code") != "NOT_FOUND":
            errors.append("W29-57-01:RELEASE_DID_NOT_INVALIDATE")
        if s1.get("v3_v4_race_isolated") is not True:
            errors.append("W29-57-01:V3_V4_RACE_NOT_ISOLATED")
        neg = s1.get("controlled_clock_negatives")
        if not isinstance(neg, dict):
            errors.append("W29-57-01:MISSING_NEGATIVES")
        else:
            if neg.get("evidence_mode") != "controlled_clock_negative":
                errors.append("W29-57-01:BAD_NEGATIVE_MODE")
            if neg.get("expired_410_status") != 410 or neg.get("expired_410_code") != "AGENT_EXPIRED" or neg.get("expired_ticket_renewed") is not False:
                errors.append("W29-57-01:BAD_410")
            if neg.get("timeout_504_status") != 504 or neg.get("timeout_504_code") != "AGENT_TIMEOUT":
                errors.append("W29-57-01:BAD_504")
            if neg.get("internal_500_status") != 500 or neg.get("internal_500_code") != "INTERNAL_ERROR":
                errors.append("W29-57-01:BAD_500")
            if neg.get("unavailable_503_status") != 503 or neg.get("unavailable_503_code") != "AGENT_UNAVAILABLE":
                errors.append("W29-57-01:BAD_503")
            if (
                neg.get("capacity_429_status") != 429
                or neg.get("capacity_429_ticket_preserved") is not True
                or neg.get("capacity_429_ticket_renewed") is not False
            ):
                errors.append("W29-57-01:BAD_429_TICKET_BEHAVIOR")
            if (
                neg.get("terminal_get_200_expired") is not True
                or neg.get("terminal_get_has_ticket") is not False
                or neg.get("terminal_get_has_result") is not False
            ):
                errors.append("W29-57-01:BAD_TERMINAL_EXPIRED_GET")

    # 6. W29-57-02
    s2 = scenarios.get("W29-57-02")
    if isinstance(s2, dict):
        variants = s2.get("variants")
        artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), dict) else {}
        if not isinstance(variants, dict):
            errors.append("W29-57-02:MISSING_VARIANTS")
        else:
            for v in REQUIRED_VARIANTS:
                vd = variants.get(v)
                if not isinstance(vd, dict):
                    errors.append(f"W29-57-02:MISSING_VARIANT:{v}")
                    continue
                if v in REQUIRED_MANIFEST_ARTIFACTS:
                    art_sha = (artifacts.get(v) or {}).get("exe_sha256")
                    if vd.get("exe_sha256") != art_sha:
                        errors.append(f"W29-57-02:ARTIFACT_SHA_MISMATCH:{v}")
            vo = variants.get("ordinary")
            if not isinstance(vo, dict):
                errors.append("W29-57-02:MISSING_ORDINARY")
                vo = {}
            elif (
                vo.get("agent_status") != 404
                or vo.get("health_status") != 200
                or not isinstance(vo.get("pyz_toc_count"), int)
                or vo["pyz_toc_count"] <= 0
                or vo.get("pyz_has_agent") is not False
                or vo.get("pyz_has_langgraph") is not False
            ):
                errors.append("W29-57-02:ORDINARY_CONTRACT_FAIL")
            vw28 = variants.get("w28_only")
            if not isinstance(vw28, dict):
                errors.append("W29-57-02:MISSING_W28_ONLY")
                vw28 = {}
            elif (
                vw28.get("caps_status") != 200
                or vw28.get("caps_version") != "w28.1"
                or sorted(vw28.get("caps_keys") or []) != ["max_topics", "prepare", "version", "watch"]
                or vw28.get("audit_create_status") != 404
                or vw28.get("prepare_ok") is not True
                or vw28.get("prepare_empty_ok") is not True
                or not isinstance(vw28.get("pyz_toc_count"), int)
                or vw28["pyz_toc_count"] <= 0
                or vw28.get("pyz_has_audit") is not False
            ):
                errors.append("W29-57-02:W28_ONLY_CONTRACT_FAIL")
            vw29 = variants.get("w29_candidate")
            if not isinstance(vw29, dict):
                errors.append("W29-57-02:MISSING_W29_CANDIDATE")
                vw29 = {}
            elif (
                vw29.get("caps_status") != 200
                or vw29.get("caps_version") != "w29.1"
                or sorted(vw29.get("caps_keys") or [])
                != ["audit", "audit_max_clauses", "audit_max_weak_clues", "max_topics", "prepare", "version", "watch"]
                or vw29.get("prepare_ok") is not True
                or vw29.get("audit_7_pending_slots") != [7]
                or vw29.get("audit_120_pending_slots") != [120]
                or vw29.get("audit_121_status") != 422
                or vw29.get("health_status") != 200
            ):
                errors.append("W29-57-02:W29_CANDIDATE_CONTRACT_FAIL")
            vmd = variants.get("missing_dep")
            if not isinstance(vmd, dict) or vmd.get("health_status") != 200 or vmd.get("agent_status") != 503 or vmd.get("agent_code") != "AGENT_UNAVAILABLE":
                errors.append("W29-57-02:MISSING_DEP_FAIL")
            vp = variants.get("probe")
            if not isinstance(vp, dict) or vp.get("probe_ok") is not True:
                errors.append("W29-57-02:PROBE_FAIL")
            vj4 = variants.get("j4_isolated")
            if not isinstance(vj4, dict) or vj4.get("w28_combo_error") != "ConfigError" or vj4.get("w29_combo_error") != "ConfigError" or vj4.get("standalone_j4_agent_status") != 404:
                errors.append("W29-57-02:J4_ISOLATION_FAIL")

            cs = s2.get("cold_start")
            if not isinstance(cs, dict) or cs.get("trials") != 10:
                errors.append("W29-57-02:BAD_COLD_START_TRIALS")
            else:
                ord_s = cs.get("ordinary_ms") or []
                w28_s = cs.get("w28_only_ms") or []
                w29_s = cs.get("w29_candidate_ms") or []
                if not all(isinstance(arr, list) and len(arr) == 10 and all(_is_num(x) and float(x) > 0 for x in arr) for arr in (ord_s, w28_s, w29_s)):
                    errors.append("W29-57-02:BAD_COLD_START_SAMPLES")
                else:
                    ord_med = round(statistics.median(float(x) for x in ord_s), 2)
                    w28_med = round(statistics.median(float(x) for x in w28_s), 2)
                    w29_med = round(statistics.median(float(x) for x in w29_s), 2)
                    for key, expected_val in (
                        ("ordinary_median_ms", ord_med),
                        ("w28_only_median_ms", w28_med),
                        ("w29_candidate_median_ms", w29_med),
                    ):
                        if not _is_num(cs.get(key)) or abs(float(cs[key]) - expected_val) > 0.05:
                            errors.append(f"W29-57-02:MEDIAN_TAMPER:{key}")
                    w28_ratio = (w28_med - ord_med) / ord_med
                    w29_ratio = (w29_med - ord_med) / ord_med
                    if not _is_num(cs.get("w28_median_increase_ratio")) or abs(float(cs["w28_median_increase_ratio"]) - w28_ratio) > 0.001:
                        errors.append("W29-57-02:W28_RATIO_TAMPER")
                    if not _is_num(cs.get("w29_median_increase_ratio")) or abs(float(cs["w29_median_increase_ratio"]) - w29_ratio) > 0.001:
                        errors.append("W29-57-02:W29_RATIO_TAMPER")
                    if w28_ratio > COLD_START_MEDIAN_INCREASE_LIMIT or w29_ratio > COLD_START_MEDIAN_INCREASE_LIMIT:
                        errors.append("W29-57-02:COLD_START_EXCEEDS_10PCT")
                ord_sz = vo.get("size_bytes")
                w28_sz = vw28.get("size_bytes")
                w29_sz = vw29.get("size_bytes")
                if all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in (ord_sz, w28_sz, w29_sz)):
                    if cs.get("w28_size_delta_bytes") != (w28_sz - ord_sz):
                        errors.append("W29-57-02:W28_SIZE_DELTA_TAMPER")
                    if cs.get("w29_size_delta_bytes") != (w29_sz - ord_sz):
                        errors.append("W29-57-02:W29_SIZE_DELTA_TAMPER")
                    if (w28_sz - ord_sz) > SIZE_DELTA_LIMIT_BYTES or (w29_sz - ord_sz) > SIZE_DELTA_LIMIT_BYTES:
                        errors.append("W29-57-02:SIZE_DELTA_EXCEEDS_50MIB")
                else:
                    errors.append("W29-57-02:BAD_ARTIFACT_SIZES")

        if s2.get("missing_variant_negative_rejected") is not True:
            errors.append("W29-57-02:MISSING_VARIANT_NEG_NOT_REJECTED")

    # 7. W29-57-03
    s3 = scenarios.get("W29-57-03")
    if isinstance(s3, dict):
        if s3.get("sessions_rotated") != 100 or not isinstance(s3.get("group_max_size"), int) or not (1 <= s3["group_max_size"] <= 50):
            errors.append("W29-57-03:BAD_ROTATION_PARAMS")
        pe = s3.get("post_eviction")
        if not isinstance(pe, dict):
            errors.append("W29-57-03:MISSING_POST_EVICTION")
        elif (
            any(pe.get(k) != 0 for k in ("active_count", "retained_count", "dedup_count", "session_index_count", "active_timer_count"))
            or pe.get("old_ticket_status") != 404
            or pe.get("old_delete_status") != 404
        ):
            errors.append("W29-57-03:EVICTION_NOT_CLEAN")
        c65 = s3.get("capacity_65")
        if not isinstance(c65, dict):
            errors.append("W29-57-03:MISSING_CAPACITY_65")
        elif c65.get("retained_at_64") != 64 or c65.get("create_65_status") != 429 or c65.get("create_65_code") != "AGENT_CAPACITY" or c65.get("post_ttl_create_status") != 201:
            errors.append("W29-57-03:CAPACITY_65_FAIL")
        cf = s3.get("cleanup_fault_subprocess")
        if not isinstance(cf, dict):
            errors.append("W29-57-03:MISSING_CLEANUP_FAULT")
        elif (
            cf.get("separate_subprocesses") is not True
            or cf.get("aclose_false_status") != 503
            or cf.get("aclose_false_get_state") != "FAILED"
            or cf.get("aclose_false_disabled") is not True
            or cf.get("aclose_false_active_count") != 1
            or cf.get("aclose_false_subsequent_create_status") != 503
            or cf.get("aclose_exc_status") != 503
            or cf.get("aclose_exc_get_state") != "FAILED"
            or cf.get("aclose_exc_disabled") is not True
            or cf.get("aclose_exc_active_count") != 1
            or cf.get("aclose_exc_subsequent_create_status") != 503
            or cf.get("sentinel_leaked") is not False
        ):
            errors.append("W29-57-03:CLEANUP_FAULT_FAIL")
        if s3.get("tracing_outbound_hits") != 0 or s3.get("llm_outbound_hits") != 0:
            errors.append("W29-57-03:OUTBOUND_TRAP_HIT")
        if s3.get("agent_db_writes") != 0 or s3.get("schema_version") != 8:
            errors.append("W29-57-03:DB_INVARIANT_FAIL")

    # 8. W29-57-04
    s4 = scenarios.get("W29-57-04")
    if isinstance(s4, dict):
        if s4.get("run_id") != results.get("run_id"):
            errors.append("W29-57-04:CROSS_RUN_SPLICING")
        if not isinstance(s4.get("process_pid"), int) or s4["process_pid"] <= 0:
            errors.append("W29-57-04:BAD_PID")
        if s4.get("stop_recording_final_state") != "idle":
            errors.append("W29-57-04:STOP_NOT_IDLE")
        tl = s4.get("timeline_ms")
        tl_keys = ("graph_block_start_ms", "explain_backlog_start_ms", "stop_recording_start_ms", "stop_recording_done_ms", "graph_block_end_ms")
        if not isinstance(tl, dict) or not all(_is_num(tl.get(k)) for k in tl_keys):
            errors.append("W29-57-04:MISSING_TIMELINE")
        else:
            t0, t1, t2, t3, t4 = (float(tl[k]) for k in tl_keys)
            if not (t0 < t1 < t2 < t3 < t4):
                errors.append("W29-57-04:NO_OVERLAP_STOP_BEFORE_UNBLOCK")
        bp = s4.get("explain_backpressure")
        if not isinstance(bp, dict) or (
            bp.get("max_active_streams") not in (1, 2)
            or bp.get("backlog_3_merged") is not False
            or bp.get("backlog_4_merged") is not True
            or bp.get("merge_label") != "合并解释"
        ):
            errors.append("W29-57-04:BACKPRESSURE_FAIL")
        wv = s4.get("watch_visibility")
        if not isinstance(wv, dict):
            errors.append("W29-57-04:MISSING_WATCH_VISIBILITY")
        else:
            samples = wv.get("samples_ms") or []
            if (
                wv.get("denominator") != 1000
                or not isinstance(samples, list)
                or len(samples) != 1000
                or not all(_is_num(x) and float(x) >= 0.0 for x in samples)
            ):
                errors.append("W29-57-04:BAD_WATCH_SAMPLES")
            else:
                re_p95 = _pct([float(x) for x in samples], 95.0)
                if not _is_num(wv.get("p95_ms")) or abs(float(wv["p95_ms"]) - re_p95) > 0.05:
                    errors.append("W29-57-04:WATCH_P95_TAMPER")
                if re_p95 > 500.0 or wv.get("dup_refs") != 0 or wv.get("missed_corrections") != 0:
                    errors.append("W29-57-04:WATCH_THRESHOLD_FAIL")

    return errors


def _apply_mutations(
    valid_results: dict[str, Any],
    manifest: dict[str, Any],
    *,
    cases_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    cases_sha256: str,
    expected_sha256: str,
) -> tuple[int, int, list[str]]:
    mutations: list[tuple[str, Any]] = [
        ("drop_variant", lambda r: r["scenarios"]["W29-57-02"]["variants"].pop("w28_only")),
        ("wrong_abi", lambda r: r.__setitem__("abi", "cp311" if r["abi"] == "cp313" else "cp313")),
        ("wrong_sha", lambda r: r.__setitem__("target_sha", "0" * 40)),
        ("non_blacklisted_bad_mode_s1", lambda r: r["scenarios"]["W29-57-01"].__setitem__("evidence_mode", "custom_unapproved_mode")),
        ("non_blacklisted_bad_mode_s3", lambda r: r["scenarios"]["W29-57-03"].__setitem__("evidence_mode", "custom_unapproved_mode")),
        ("drop_slot_7", lambda r: r["scenarios"]["W29-57-01"].__setitem__("audit_7_pending_slots", [])),
        ("drop_slot_120", lambda r: r["scenarios"]["W29-57-02"]["variants"]["w29_candidate"].__setitem__("audit_120_pending_slots", [])),
        ("promote_pending", lambda r: r["cases_observed"]["W295-C21"].__setitem__("confirmed", True)),
        ("renew_ticket_c09", lambda r: r["cases_observed"]["W295-C09"].__setitem__("ticket_renewed", True)),
        ("renew_ticket_429", lambda r: r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("capacity_429_ticket_renewed", True)),
        ("dup_resume", lambda r: (r["cases_observed"]["W295-C11"].__setitem__("status", 200), r["cases_observed"]["W295-C11"].__setitem__("error_code", None))),
        ("fake_cleanup", lambda r: r["scenarios"]["W29-57-03"]["cleanup_fault_subprocess"].__setitem__("aclose_false_get_state", "DONE")),
        ("result_after_cancel", lambda r: r["cases_observed"]["W295-C22"].__setitem__("pending_slots", [7])),
        ("cross_run_splice", lambda r: r["scenarios"]["W29-57-04"].__setitem__("run_id", "other-run-id")),
        ("stop_after_unblock", lambda r: r["scenarios"]["W29-57-04"]["timeline_ms"].__setitem__("stop_recording_done_ms", float(r["scenarios"]["W29-57-04"]["timeline_ms"]["graph_block_end_ms"]) + 5.0)),
        ("swap_410_504", lambda r: (r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("expired_410_status", 504), r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("timeout_504_status", 410))),
        ("swap_500_503", lambda r: (r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("internal_500_status", 503), r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("unavailable_503_status", 500))),
        ("terminal_get_ticket", lambda r: r["scenarios"]["W29-57-01"]["controlled_clock_negatives"].__setitem__("terminal_get_has_ticket", True)),
        ("sentinel_leak", lambda r: r["scenarios"]["W29-57-01"].__setitem__("debug_note", next(iter(cases_doc["synthetic_sentinels"].values())))),
        ("allowlist_key_bypass_leak", lambda r: r["scenarios"]["W29-57-01"].__setitem__("fixture_sha256", "DEADBEEF" * 8)),
        ("uppercase_hex32_leak", lambda r: r["scenarios"]["W29-57-01"].__setitem__("debug_hex", "ABCDEF01" * 4)),
        ("tamper_watch_p95", lambda r: r["scenarios"]["W29-57-04"]["watch_visibility"].__setitem__("p95_ms", 999.0)),
        ("empty_watch_denom", lambda r: (r["scenarios"]["W29-57-04"]["watch_visibility"].__setitem__("denominator", 0), r["scenarios"]["W29-57-04"]["watch_visibility"].__setitem__("samples_ms", []))),
        ("size_delta_tamper", lambda r: r["scenarios"]["W29-57-02"]["cold_start"].__setitem__("w29_size_delta_bytes", 0)),
        ("ordinary_median_tamper", lambda r: r["scenarios"]["W29-57-02"]["cold_start"].__setitem__("ordinary_median_ms", 1.0)),
        ("eviction_dirty", lambda r: r["scenarios"]["W29-57-03"]["post_eviction"].__setitem__("session_index_count", 1)),
        ("ok_true_masks_fail", lambda r: r["scenarios"]["W29-57-03"].__setitem__("ok", False)),
        ("missing_required_field", lambda r: r["cases_observed"]["W295-C09"].__setitem__("required_fields", ["generation", "state"])),
        ("cache_control_mismatch", lambda r: r["cases_observed"]["W295-C03"].__setitem__("cache_control", "max-age=60")),
        ("pyz_toc_empty", lambda r: r["scenarios"]["W29-57-02"]["variants"]["ordinary"].__setitem__("pyz_toc_count", 0)),
    ]
    detected = 0
    missed: list[str] = []
    for name, fn in mutations:
        mutated = copy.deepcopy(valid_results)
        fn(mutated)
        errs = score_results(
            mutated,
            manifest,
            cases_doc=cases_doc,
            expected_doc=expected_doc,
            cases_sha256=cases_sha256,
            expected_sha256=expected_sha256,
        )
        if errs:
            detected += 1
        else:
            missed.append(name)
    return detected, len(mutations), missed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score Wave 29.5 Batch IV gate results.")
    parser.add_argument("--manifest", required=True, help="Path to run manifest JSON.")
    parser.add_argument("--results", required=True, help="Path to gate report JSON.")
    parser.add_argument("--expected-gate-sha", default=None, help="Optional pinned gate_code_sha (40-hex).")
    parser.add_argument("--expected-base-sha", default=None, help="Optional pinned base_sha (40-hex).")
    parser.add_argument("--expected-target-sha", default=None, help="Optional pinned target_sha (40-hex).")
    parser.add_argument("--mutations", action="store_true", help="Run 30 single-fault mutation checks.")
    parser.add_argument("--repo-root", default=str(DEFAULT_REPO_ROOT), help="Repository root containing fixtures/gold.")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve()
    cases_path = root / CASES_REL
    expected_path = root / EXPECTED_REL
    try:
        manifest = load_json_strict(Path(args.manifest))
        results = load_json_strict(Path(args.results))
        cases_doc = load_json_strict(cases_path)
        expected_doc = load_json_strict(expected_path)
    except ValueError as exc:
        print(f"w29_5 check_results: FAIL ({exc})")
        return 1

    cases_sha = _sha256_lf(cases_path)
    expected_sha = _sha256_lf(expected_path)

    errors = score_results(
        results,
        manifest,
        cases_doc=cases_doc,
        expected_doc=expected_doc,
        cases_sha256=cases_sha,
        expected_sha256=expected_sha,
        expected_gate_sha=args.expected_gate_sha,
        expected_base_sha=args.expected_base_sha,
        expected_target_sha=args.expected_target_sha,
        repo_root=root,
    )
    if errors:
        print(f"w29_5 check_results: FAIL (errors={len(errors)})")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("w29_5 check_results: PASS (errors=0)")

    if args.mutations:
        det, total, missed = _apply_mutations(
            results,
            manifest,
            cases_doc=cases_doc,
            expected_doc=expected_doc,
            cases_sha256=cases_sha,
            expected_sha256=expected_sha,
        )
        if missed:
            print(f"w29_5 result mutations: FAIL ({det}/{total} detected, missed={missed})")
            return 1
        print(f"w29_5 result mutations: {det}/{total} detected (PASS)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
