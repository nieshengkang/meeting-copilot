"""Independent strict results scorer & mutation harness for Wave 29.5 Batch IV (M29-QA-502).

Usage:
    python -X utf8 tools/eval/w29_5/check_results.py --manifest <manifest.json> --results <results.json> [--mutations]

Never trusts precomputed summary flags (`ok`, `p95_ms`, `median_increase_ratio`, `size_delta_bytes`):
recomputes every metric from raw samples, reconciles all 35 cases (`W295-C01..C35`) against
`tools/eval/w29_5/gold/expected.json`, scans for secret/sentinel/raw-hex leaks, and verifies
>=18 independent single-fault mutations when `--mutations` is specified.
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

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_RAW_HEX_TOKEN_RE = re.compile(r"\b[0-9a-f]{32}\b")
_FORBIDDEN_REAL_MODES = frozenset({"real_meeting", "real_wasapi", "real_user_db", "production_live"})
_FORBIDDEN_FAKE_MODES = frozenset({"fake_graph", "toy", "prefilled", "mock_runner", "unit_only"})
_EXPECTED_HASH_ALLOWLIST_KEYS = frozenset(
    {
        "base_sha",
        "target_sha",
        "gate_code_sha",
        "cases_sha256",
        "expected_sha256",
        "exe_sha256",
        "fixture_sha256",
    }
)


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
            if k in _EXPECTED_HASH_ALLOWLIST_KEYS:
                continue
            hits.extend(_scan_leaks(v, sentinels, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_leaks(item, sentinels, f"{path}[{idx}]"))
    elif isinstance(obj, str):
        for s in sentinels:
            if s and s in obj:
                hits.append(f"SENTINEL_LEAK:{path}")
        if _RAW_HEX_TOKEN_RE.search(obj):
            hits.append(f"RAW_HEX32_LEAK:{path}")
    return hits


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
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
    iso = str(manifest.get("isolation_root", "")).lower().replace("\\", "/")
    if "appdata" in iso or "/meeting-copilot/data" in iso:
        errors.append("MANIFEST_FORBIDDEN_USER_DIR")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        errors.append("MANIFEST_MISSING_ARTIFACTS")
    else:
        for var in REQUIRED_MANIFEST_ARTIFACTS:
            entry = artifacts.get(var)
            if not isinstance(entry, dict) or not entry.get("exe_path") or not entry.get("exe_sha256"):
                errors.append(f"MANIFEST_MISSING_ARTIFACT:{var}")
            elif not _HEX64_RE.match(str(entry["exe_sha256"])):
                errors.append(f"MANIFEST_BAD_ARTIFACT_SHA:{var}")
    return errors


def _reconcile_cases(
    cases_observed: Any,
    expected_doc: dict[str, Any],
) -> list[str]:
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
) -> list[str]:
    errors = validate_manifest(manifest)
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

    # 2. Sentinel & raw hex32 leak scan
    sentinels = list((cases_doc.get("synthetic_sentinels") or {}).values())
    raw_hex_samples = list((cases_doc.get("sample_raw_hex") or {}).values())
    errors.extend(_scan_leaks(results, sentinels + raw_hex_samples))

    # 3. Reconcile all 35 contract cases
    errors.extend(_reconcile_cases(results.get("cases_observed"), expected_doc))

    # 4. Scenarios presence, ok flags, and honest evidence_mode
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
        mode = str(sc.get("evidence_mode", "")).strip().lower()
        if not mode:
            errors.append(f"MISSING_EVIDENCE_MODE:{sid}")
        elif mode in _FORBIDDEN_REAL_MODES:
            errors.append(f"DISGUISED_REAL_EVIDENCE:{sid}:{mode}")
        elif any(tok in mode for tok in _FORBIDDEN_FAKE_MODES):
            errors.append(f"FORBIDDEN_FAKE_EVIDENCE:{sid}:{mode}")

    if not isinstance(results.get("ok"), bool) or results.get("ok") is not all_ok:
        errors.append("TOP_LEVEL_OK_MISMATCH")

    # 5. W29-57-01 checks
    s1 = scenarios.get("W29-57-01")
    if isinstance(s1, dict):
        if s1.get("evidence_mode") != "real_create_app_real_client_real_langgraph_synthetic_db":
            errors.append("W29-57-01:BAD_EVIDENCE_MODE")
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
        if s1.get("release_invalidates_old_ticket_status") != 404:
            errors.append("W29-57-01:RELEASE_DID_NOT_INVALIDATE")
        if s1.get("v3_v4_race_isolated") is not True:
            errors.append("W29-57-01:V3_V4_RACE_NOT_ISOLATED")
        neg = s1.get("controlled_clock_negatives") or {}
        if not isinstance(neg, dict):
            errors.append("W29-57-01:MISSING_NEGATIVES")
        else:
            if neg.get("evidence_mode") != "controlled_clock_negative":
                errors.append("W29-57-01:BAD_NEGATIVE_MODE")
            if neg.get("expired_410_status") != 410 or neg.get("expired_410_code") != "AGENT_EXPIRED":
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

    # 6. W29-57-02 frozen matrix & cold-start recomputation
    s2 = scenarios.get("W29-57-02")
    if isinstance(s2, dict):
        if s2.get("evidence_mode") != "frozen_onedir_dual_abi_matrix":
            errors.append("W29-57-02:BAD_EVIDENCE_MODE")
        variants = s2.get("variants")
        artifacts = manifest.get("artifacts") or {}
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
            vo = variants.get("ordinary") or {}
            if vo.get("agent_status") != 404 or vo.get("health_status") != 200 or vo.get("pyz_has_agent") is not False or vo.get("pyz_has_langgraph") is not False:
                errors.append("W29-57-02:ORDINARY_CONTRACT_FAIL")
            vw28 = variants.get("w28_only") or {}
            if (
                vw28.get("caps_status") != 200
                or vw28.get("caps_version") != "w28.1"
                or sorted(vw28.get("caps_keys") or []) != ["max_topics", "prepare", "version", "watch"]
                or vw28.get("audit_create_status") != 404
                or vw28.get("prepare_ok") is not True
                or vw28.get("prepare_empty_ok") is not True
                or vw28.get("pyz_has_audit") is not False
            ):
                errors.append("W29-57-02:W28_ONLY_CONTRACT_FAIL")
            vw29 = variants.get("w29_candidate") or {}
            if (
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
            vmd = variants.get("missing_dep") or {}
            if vmd.get("health_status") != 200 or vmd.get("agent_status") != 503 or vmd.get("agent_code") != "AGENT_UNAVAILABLE":
                errors.append("W29-57-02:MISSING_DEP_FAIL")
            vp = variants.get("probe") or {}
            if vp.get("probe_ok") is not True:
                errors.append("W29-57-02:PROBE_FAIL")
            vj4 = variants.get("j4_isolated") or {}
            if vj4.get("w28_combo_error") != "ConfigError" or vj4.get("w29_combo_error") != "ConfigError" or vj4.get("standalone_j4_agent_status") != 404:
                errors.append("W29-57-02:J4_ISOLATION_FAIL")

            # Recompute cold-start medians and size deltas from raw samples
            cs = s2.get("cold_start") or {}
            if not isinstance(cs, dict) or cs.get("trials") != 10:
                errors.append("W29-57-02:BAD_COLD_START_TRIALS")
            else:
                ord_s = cs.get("ordinary_ms") or []
                w28_s = cs.get("w28_only_ms") or []
                w29_s = cs.get("w29_candidate_ms") or []
                if not all(isinstance(arr, list) and len(arr) == 10 and all(_is_num(x) and float(x) > 0 for x in arr) for arr in (ord_s, w28_s, w29_s)):
                    errors.append("W29-57-02:BAD_COLD_START_SAMPLES")
                else:
                    ord_med = statistics.median(float(x) for x in ord_s)
                    w28_med = statistics.median(float(x) for x in w28_s)
                    w29_med = statistics.median(float(x) for x in w29_s)
                    w28_ratio = (w28_med - ord_med) / ord_med
                    w29_ratio = (w29_med - ord_med) / ord_med
                    if not _is_num(cs.get("w28_median_increase_ratio")) or abs(float(cs["w28_median_increase_ratio"]) - w28_ratio) > 0.01:
                        errors.append("W29-57-02:W28_RATIO_TAMPER")
                    if not _is_num(cs.get("w29_median_increase_ratio")) or abs(float(cs["w29_median_increase_ratio"]) - w29_ratio) > 0.01:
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

    # 7. W29-57-03 silent eviction, 65th cap, cleanup-fault subprocess, zero writes/outbound
    s3 = scenarios.get("W29-57-03")
    if isinstance(s3, dict):
        if s3.get("sessions_rotated") != 100 or not isinstance(s3.get("group_max_size"), int) or not (1 <= s3["group_max_size"] <= 50):
            errors.append("W29-57-03:BAD_ROTATION_PARAMS")
        pe = s3.get("post_eviction") or {}
        if any(pe.get(k) != 0 for k in ("active_count", "retained_count", "dedup_count", "session_index_count", "active_timer_count")) or pe.get("old_ticket_status") != 404:
            errors.append("W29-57-03:EVICTION_NOT_CLEAN")
        c65 = s3.get("capacity_65") or {}
        if c65.get("retained_at_64") != 64 or c65.get("create_65_status") != 429 or c65.get("create_65_code") != "AGENT_CAPACITY" or c65.get("post_ttl_create_status") != 201:
            errors.append("W29-57-03:CAPACITY_65_FAIL")
        cf = s3.get("cleanup_fault_subprocess") or {}
        if (
            cf.get("aclose_false_status") != 503
            or cf.get("aclose_false_get_state") != "FAILED"
            or cf.get("aclose_false_disabled") is not True
            or cf.get("aclose_false_active_count") != 1
            or cf.get("aclose_exc_status") != 503
            or cf.get("aclose_exc_get_state") != "FAILED"
            or cf.get("aclose_exc_disabled") is not True
            or cf.get("aclose_exc_active_count") != 1
            or cf.get("sentinel_leaked") is not False
        ):
            errors.append("W29-57-03:CLEANUP_FAULT_FAIL")
        if s3.get("tracing_outbound_hits") != 0 or s3.get("llm_outbound_hits") != 0:
            errors.append("W29-57-03:OUTBOUND_TRAP_HIT")
        if s3.get("agent_db_writes") != 0 or s3.get("schema_version") != 8:
            errors.append("W29-57-03:DB_INVARIANT_FAIL")

    # 8. W29-57-04 same-run overlap & watch visibility
    s4 = scenarios.get("W29-57-04")
    if isinstance(s4, dict):
        if s4.get("run_id") != results.get("run_id"):
            errors.append("W29-57-04:CROSS_RUN_SPLICING")
        if not isinstance(s4.get("process_pid"), int) or s4["process_pid"] <= 0:
            errors.append("W29-57-04:BAD_PID")
        tl = s4.get("timeline_ms") or {}
        tl_keys = ("graph_block_start_ms", "explain_backlog_start_ms", "stop_recording_start_ms", "stop_recording_done_ms", "graph_block_end_ms")
        if not all(_is_num(tl.get(k)) for k in tl_keys):
            errors.append("W29-57-04:MISSING_TIMELINE")
        else:
            t0, t1, t2, t3, t4 = (float(tl[k]) for k in tl_keys)
            if not (t0 < t1 < t2 < t3 < t4):
                errors.append("W29-57-04:NO_OVERLAP_STOP_BEFORE_UNBLOCK")
        bp = s4.get("explain_backpressure") or {}
        if (
            bp.get("max_active_streams") not in (1, 2)
            or bp.get("backlog_3_merged") is not False
            or bp.get("backlog_4_merged") is not True
            or bp.get("merge_label") != "合并解释"
        ):
            errors.append("W29-57-04:BACKPRESSURE_FAIL")
        wv = s4.get("watch_visibility") or {}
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
    def _mut_drop_variant(r: dict[str, Any]) -> None:
        del r["scenarios"]["W29-57-02"]["variants"]["w28_only"]

    def _mut_wrong_abi(r: dict[str, Any]) -> None:
        r["abi"] = "cp311" if r["abi"] == "cp313" else "cp313"

    def _mut_wrong_sha(r: dict[str, Any]) -> None:
        r["target_sha"] = "0" * 40

    def _mut_fake_graph_real(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-01"]["evidence_mode"] = "fake_graph_labeled_real"

    def _mut_drop_slot_7(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-01"]["audit_7_pending_slots"] = []

    def _mut_drop_slot_120(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-02"]["variants"]["w29_candidate"]["audit_120_pending_slots"] = []

    def _mut_promote_pending(r: dict[str, Any]) -> None:
        r["cases_observed"]["W295-C21"]["confirmed"] = True

    def _mut_renew_ticket(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-01"]["controlled_clock_negatives"]["capacity_429_ticket_renewed"] = True

    def _mut_dup_resume(r: dict[str, Any]) -> None:
        r["cases_observed"]["W295-C11"]["status"] = 200
        r["cases_observed"]["W295-C11"]["error_code"] = None

    def _mut_fake_cleanup(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-03"]["cleanup_fault_subprocess"]["aclose_false_get_state"] = "DONE"

    def _mut_result_after_cancel(r: dict[str, Any]) -> None:
        r["cases_observed"]["W295-C22"]["pending_slots"] = [7]

    def _mut_cross_run_splice(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-04"]["run_id"] = "other-run-id"

    def _mut_stop_after_unblock(r: dict[str, Any]) -> None:
        tl = r["scenarios"]["W29-57-04"]["timeline_ms"]
        tl["stop_recording_done_ms"] = float(tl["graph_block_end_ms"]) + 5.0

    def _mut_swap_410_504(r: dict[str, Any]) -> None:
        neg = r["scenarios"]["W29-57-01"]["controlled_clock_negatives"]
        neg["expired_410_status"] = 504
        neg["timeout_504_status"] = 410

    def _mut_swap_500_503(r: dict[str, Any]) -> None:
        neg = r["scenarios"]["W29-57-01"]["controlled_clock_negatives"]
        neg["internal_500_status"] = 503
        neg["unavailable_503_status"] = 500

    def _mut_terminal_get_ticket(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-01"]["controlled_clock_negatives"]["terminal_get_has_ticket"] = True

    def _mut_sentinel_leak(r: dict[str, Any]) -> None:
        sentinels = list((cases_doc.get("synthetic_sentinels") or {}).values())
        r["scenarios"]["W29-57-01"]["debug_note"] = sentinels[0]

    def _mut_tamper_watch_p95(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-04"]["watch_visibility"]["p95_ms"] = 999.0

    def _mut_size_delta_tamper(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-02"]["cold_start"]["w29_size_delta_bytes"] = 0

    def _mut_eviction_dirty(r: dict[str, Any]) -> None:
        r["scenarios"]["W29-57-03"]["post_eviction"]["session_index_count"] = 1

    mutations = [
        ("drop_variant", _mut_drop_variant),
        ("wrong_abi", _mut_wrong_abi),
        ("wrong_sha", _mut_wrong_sha),
        ("fake_graph_real", _mut_fake_graph_real),
        ("drop_slot_7", _mut_drop_slot_7),
        ("drop_slot_120", _mut_drop_slot_120),
        ("promote_pending", _mut_promote_pending),
        ("renew_ticket", _mut_renew_ticket),
        ("dup_resume", _mut_dup_resume),
        ("fake_cleanup", _mut_fake_cleanup),
        ("result_after_cancel", _mut_result_after_cancel),
        ("cross_run_splice", _mut_cross_run_splice),
        ("stop_after_unblock", _mut_stop_after_unblock),
        ("swap_410_504", _mut_swap_410_504),
        ("swap_500_503", _mut_swap_500_503),
        ("terminal_get_ticket", _mut_terminal_get_ticket),
        ("sentinel_leak", _mut_sentinel_leak),
        ("tamper_watch_p95", _mut_tamper_watch_p95),
        ("size_delta_tamper", _mut_size_delta_tamper),
        ("eviction_dirty", _mut_eviction_dirty),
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
    parser.add_argument("--mutations", action="store_true", help="Run 20 single-fault mutation checks.")
    parser.add_argument("--repo-root", default=str(DEFAULT_REPO_ROOT), help="Repository root containing fixtures/gold.")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve()
    cases_path = root / CASES_REL
    expected_path = root / EXPECTED_REL
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    cases_doc = json.loads(cases_path.read_text(encoding="utf-8"))
    expected_doc = json.loads(expected_path.read_text(encoding="utf-8"))
    cases_sha = _sha256_lf(cases_path)
    expected_sha = _sha256_lf(expected_path)

    errors = score_results(
        results,
        manifest,
        cases_doc=cases_doc,
        expected_doc=expected_doc,
        cases_sha256=cases_sha,
        expected_sha256=expected_sha,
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
