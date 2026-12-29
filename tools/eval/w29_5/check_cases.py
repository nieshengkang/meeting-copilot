"""Wave 29.5 Batch I dual-task contract cases & oracle checker (M29-QA-501).

Usage:
    python -X utf8 tools/eval/w29_5/check_cases.py [--mutations] [--json]

Independently validates:
- `e2e/fixtures/w29_5/cases.json` <-> `tools/eval/w29_5/gold/expected.json` SHA-256 binding.
- Input/gold strict separation (`cases.json` holds zero expected verdict/status/code keys,
  neutral IDs `W295-C01..C35`, all declared sentinels actually injected into case inputs).
- Full coverage of all 7 operations for BOTH `prepare` and `audit`, plus all 4 build modes.
- Exact frozen contract error codes & DTO shapes (`07/08`, `HTTP.md`, `state.py`):
  `AGENT_TOO_LARGE` (413), `AGENT_CAPACITY` (429), `POST /tasks -> RUNNING`,
  `SubmittedResult` without `slots`, `StatusResult` with `remaining_ms`,
  strict `409 AGENT_CONFLICT` on double resume, `GET 200 EXPIRED`, `U4` post-retention `DELETE -> 404`.
- Real `observed_by_case` vs `expected_by_case` reconciliation: every diff must be covered by
  `approved_corrections[cid]` referencing an existing approved file in the repo.
- Anonymous alias integrity & leak scanning (sentinels, raw hex32/hex64 values, hex32/64 regexes).
- Expanded product-path gold isolation scan (`backend/app`, `backend/entry_packaged.py`,
  `backend/meeting_copilot_backend.spec`, `frontend/src`, `frontend/electron`, `scripts/`).
- With `--mutations`, runs 21 independent single-fault mutations and asserts 21/21 detected.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
CASES_REL = "e2e/fixtures/w29_5/cases.json"
EXPECTED_REL = "tools/eval/w29_5/gold/expected.json"

REQUIRED_OPERATIONS: tuple[str, ...] = (
    "GET /capabilities",
    "POST /tasks",
    "POST /tasks/{id}/candidates",
    "GET /tasks/{id}",
    "POST /tasks/{id}/resume",
    "POST /tasks/{id}/cancel",
    "DELETE /tasks/{id}",
)

REQUIRED_BUILD_MODES: tuple[str, ...] = (
    "ordinary",
    "w28_only",
    "w29_candidate",
    "j4_isolated",
)

FORBIDDEN_IN_CASES_KEYS = {
    "expected",
    "expected_status",
    "expected_code",
    "expected_state",
    "observed_baseline",
    "observed_by_case",
    "approved_corrections",
    "verdict",
    "error_code",
    "status",
    "confirmed",
    "ticket_renewed",
    "released",
    "required_fields",
    "startup_error",
}

OUTCOME_ID_HINTS = ("REJECT", "BLOCK", "STALE", "EXPIRED", "CONFLICT", "404", "409", "410", "413", "422", "429", "500", "503", "504")
HEX_LEAK_RE = re.compile(r"\b[0-9a-f]{32}\b|\b[0-9a-f]{64}\b")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _contains_forbidden_keys(obj: Any, forbidden: set[str]) -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in forbidden:
                hits.append(k)
            hits.extend(_contains_forbidden_keys(v, forbidden))
    elif isinstance(obj, list):
        for item in obj:
            hits.extend(_contains_forbidden_keys(item, forbidden))
    return hits


def _scan_text_for_gold(text: str) -> bool:
    if "w29_5/gold" in text or "w29_5\\gold" in text:
        return True
    if "w29_5" in text and "expected.json" in text:
        return True
    return False


def _scan_gold_in_product(repo_root: Path) -> list[str]:
    hits: list[str] = []
    targets: list[Path] = []
    for rel_dir in ("backend/app", "frontend/src", "frontend/electron", "scripts"):
        base = repo_root / rel_dir
        if base.exists():
            targets.extend(
                p for p in base.rglob("*")
                if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json"}
            )
    for rel_file in ("backend/entry_packaged.py", "backend/meeting_copilot_backend.spec"):
        p = repo_root / rel_file
        if p.exists():
            targets.append(p)
    for path in sorted(set(targets)):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel_path = str(path.relative_to(repo_root)).replace("\\", "/")
        if _scan_text_for_gold(text):
            hits.append(f"PRODUCT_READS_GOLD:{rel_path}")
    return hits


def validate_cases_and_expected(
    cases_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    *,
    cases_sha256: str,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    root = (repo_root or DEFAULT_REPO_ROOT).resolve()
    errors: list[str] = []

    # 1. Honest disclosures & SHA binding
    if expected_doc.get("synthetic_only") is not True:
        errors.append("DISCLOSURE:synthetic_only_must_be_true")
    if expected_doc.get("not_b3_holdout") is not True:
        errors.append("DISCLOSURE:not_b3_holdout_must_be_true")
    if expected_doc.get("real_user_data_linkage") != "NONE":
        errors.append("DISCLOSURE:real_user_data_linkage_must_be_NONE")
    if expected_doc.get("cases_sha256") != cases_sha256:
        errors.append("BINDING:cases_sha256_mismatch")

    # 2. Input / gold separation & neutral IDs
    leaked_keys = _contains_forbidden_keys(cases_doc, FORBIDDEN_IN_CASES_KEYS)
    if leaked_keys:
        errors.append(f"SEPARATION:forbidden_keys_in_cases:{sorted(set(leaked_keys))}")

    cases_list = cases_doc.get("cases") or []
    case_map: dict[str, dict[str, Any]] = {}
    for idx, c in enumerate(cases_list):
        cid = c.get("case_id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"CASES:empty_case_id_at_{idx}")
            continue
        if any(tok in cid.upper() for tok in OUTCOME_ID_HINTS):
            errors.append(f"SEPARATION:outcome_hint_in_case_id:{cid}")
        if cid in case_map:
            errors.append(f"CASES:duplicate_case_id:{cid}")
        else:
            case_map[cid] = c

    # Metadata consistency
    declared_ops = list(cases_doc.get("operations") or [])
    declared_modes = list(cases_doc.get("build_modes") or [])
    if set(declared_ops) != set(REQUIRED_OPERATIONS):
        errors.append("METADATA:operations_mismatch")
    if set(declared_modes) != set(REQUIRED_BUILD_MODES):
        errors.append("METADATA:build_modes_mismatch")

    seen_modes = {c.get("build_mode") for c in cases_list}
    for mode in REQUIRED_BUILD_MODES:
        if mode not in seen_modes:
            errors.append(f"COVERAGE:missing_build_mode:{mode}")
    if seen_modes - set(declared_modes):
        errors.append("METADATA:undeclared_build_mode_in_cases")

    ops_by_kind: dict[str, set[str]] = {"prepare": set(), "audit": set(), "shared": set()}
    for c in cases_list:
        k = c.get("kind")
        op = c.get("operation")
        if op and op not in declared_ops:
            errors.append(f"METADATA:undeclared_op_in_case:{c.get('case_id')}:{op}")
        if k in ops_by_kind and op:
            ops_by_kind[k].add(op)
    for op in REQUIRED_OPERATIONS:
        if op == "GET /capabilities":
            if op not in ops_by_kind["shared"]:
                errors.append(f"COVERAGE:missing_shared_op:{op}")
            continue
        for kind in ("prepare", "audit"):
            if op not in ops_by_kind[kind]:
                errors.append(f"COVERAGE:missing_{kind}_op:{op}")

    # Verify all declared sentinels are actually injected into at least one case input
    sentinels = list((cases_doc.get("synthetic_sentinels") or {}).values())
    all_inputs_json = json.dumps([c.get("input") for c in cases_list], ensure_ascii=False)
    for s in sentinels:
        if not s or s not in all_inputs_json:
            errors.append(f"SENTINEL_SETUP:not_injected_in_cases:{s}")

    # 3. Expectations & observations completeness
    exp_map = expected_doc.get("expected_by_case") or {}
    obs_map = expected_doc.get("observed_by_case") or {}
    if sorted(exp_map.keys()) != sorted(case_map.keys()):
        errors.append(f"EXPECTED:keys_mismatch:missing={sorted(set(case_map)-set(exp_map))},extra={sorted(set(exp_map)-set(case_map))}")
    if sorted(obs_map.keys()) != sorted(case_map.keys()):
        errors.append(f"OBSERVED:keys_mismatch:missing={sorted(set(case_map)-set(obs_map))},extra={sorted(set(obs_map)-set(case_map))}")

    # 4. Exact frozen contract error codes & DTO invariants (07/08, HTTP.md, state.py)
    required_error_checks = (
        ("W295-C01", 404, "NOT_FOUND"),
        ("W295-C05", 401, "UNAUTHORIZED"),
        ("W295-C08", 422, "VALIDATION_ERROR"),
        ("W295-C11", 409, "AGENT_CONFLICT"),  # strict double resume
        ("W295-C14", 404, "NOT_FOUND"),
        ("W295-C18", 422, "VALIDATION_ERROR"),
        ("W295-C19", 422, "VALIDATION_ERROR"),
        ("W295-C25", 404, "NOT_FOUND"),
        ("W295-C26", 409, "AGENT_CONFLICT"),
        ("W295-C27", 409, "AGENT_STALE"),
        ("W295-C28", 410, "AGENT_EXPIRED"),
        ("W295-C29", 413, "AGENT_TOO_LARGE"),
        ("W295-C30", 429, "AGENT_CAPACITY"),
        ("W295-C31", 500, "INTERNAL_ERROR"),
        ("W295-C32", 503, "AGENT_UNAVAILABLE"),
        ("W295-C33", 504, "AGENT_TIMEOUT"),
        ("W295-C35", 404, "NOT_FOUND"),  # DELETE after retention expiry
    )
    for cid, exp_status, exp_code in required_error_checks:
        rec = exp_map.get(cid)
        if not isinstance(rec, dict):
            errors.append(f"ERROR_CONTRACT:missing:{cid}")
            continue
        if rec.get("status") != exp_status or rec.get("error_code") != exp_code:
            errors.append(f"ERROR_CONTRACT:{cid}:expected_{exp_status}_{exp_code}_got_{rec.get('status')}_{rec.get('error_code')}")

    # Capabilities fields
    if (exp_map.get("W295-C02") or {}).get("required_fields") != ["max_topics", "prepare", "version", "watch"]:
        errors.append("DTO_CAPS:w28_fields_mismatch")
    if (exp_map.get("W295-C03") or {}).get("required_fields") != ["audit", "audit_max_clauses", "audit_max_weak_clues", "max_topics", "prepare", "version", "watch"]:
        errors.append("DTO_CAPS:w29_fields_mismatch")

    # POST /tasks returns RUNNING (never CREATED)
    for cid in ("W295-C06", "W295-C15"):
        rec = exp_map.get(cid) or {}
        if rec.get("status") != 201 or rec.get("state") != "RUNNING":
            errors.append(f"DTO_CREATE:{cid}:must_be_201_RUNNING")
        if rec.get("required_fields") != sorted(["task_id", "generation", "state", "snapshot"]):
            errors.append(f"DTO_CREATE:{cid}:required_fields_mismatch")

    # SubmittedResult has NO slots field
    for cid in ("W295-C07", "W295-C16", "W295-C17"):
        rec = exp_map.get(cid) or {}
        if rec.get("status") != 200 or rec.get("state") != "WAITING_INPUT":
            errors.append(f"DTO_SUBMIT:{cid}:must_be_200_WAITING_INPUT")
        if rec.get("required_fields") != sorted(["task_id", "generation", "state"]) or "slots" in rec:
            errors.append(f"DTO_SUBMIT:{cid}:must_not_include_slots")

    # StatusResult WAITING_INPUT uses remaining_ms (never expires_in_s) & does not renew ticket
    for cid, exp_slots in (("W295-C09", [1, 2, 3, 4, 5, 6]), ("W295-C20", [7])):
        rec = exp_map.get(cid) or {}
        if rec.get("state") != "WAITING_INPUT":
            errors.append(f"DTO_STATUS:{cid}:state_must_be_WAITING_INPUT")
        if rec.get("required_fields") != sorted(["task_id", "generation", "state", "pause_id", "remaining_ms", "slots"]):
            errors.append(f"DTO_STATUS:{cid}:required_fields_mismatch")
        if rec.get("slots") != exp_slots:
            errors.append(f"C1_SLOT:{cid}:slots_mismatch:{rec.get('slots')}")
        if rec.get("ticket_renewed") is not False:
            errors.append(f"WAIT_TICKET:{cid}:must_not_renew")

    # C3 keep_pending & reselect
    kp = exp_map.get("W295-C21") or {}
    if kp.get("state") != "DONE" or kp.get("confirmed") is not False or kp.get("pending_slots") != [7]:
        errors.append("C3_SEMANTICS:keep_pending_invalid")
    rs = exp_map.get("W295-C22") or {}
    if rs.get("state") != "CANCELLED" or rs.get("pending_slots") != [] or rs.get("reverify_source") is not False:
        errors.append("C3_SEMANTICS:reselect_invalid")

    # GET 200 EXPIRED terminal
    term = exp_map.get("W295-C34") or {}
    if term.get("status") != 200 or term.get("state") != "EXPIRED" or term.get("has_ticket") is not False or term.get("has_result") is not False:
        errors.append("DTO_TERMINAL:W295-C34_invalid")

    # U4 post-retention DELETE
    u4_del = exp_map.get("W295-C35") or {}
    if u4_del.get("session_index_evicted_after_retention") is not True or u4_del.get("old_ticket_resumable") is not False:
        errors.append("C4_EVICTION:W295-C35_invalid")

    # 5. Anonymous alias integrity
    for cid, c in case_map.items():
        rec = exp_map.get(cid) or {}
        if rec.get("session_alias") != c.get("session_alias"):
            errors.append(f"ALIAS:session_mismatch:{cid}")
        if rec.get("ticket_alias") != c.get("ticket_alias"):
            errors.append(f"ALIAS:ticket_mismatch:{cid}")

    # 6. Real observed_by_case vs expected_by_case reconciliation via approved_corrections
    approved = expected_doc.get("approved_corrections") or {}
    for cid, corr in approved.items():
        if cid not in case_map:
            errors.append(f"CORRECTION:unknown_case_id:{cid}")
            continue
        if not isinstance(corr, dict) or not str(corr.get("approval_ref", "")).strip():
            errors.append(f"CORRECTION:missing_approval_ref:{cid}")
        app_file = corr.get("approval_file") if isinstance(corr, dict) else None
        if not isinstance(app_file, str) or not app_file.strip():
            errors.append(f"CORRECTION:missing_approval_file:{cid}")
        else:
            p = root / app_file
            if not p.exists():
                errors.append(f"CORRECTION:approval_file_not_found:{cid}:{app_file}")
            elif "已批准" not in p.read_text(encoding="utf-8"):
                errors.append(f"CORRECTION:approval_file_not_approved:{cid}:{app_file}")

    for cid in sorted(set(exp_map.keys()) & set(obs_map.keys())):
        if exp_map[cid] != obs_map[cid]:
            if cid not in approved:
                errors.append(f"UNAPPROVED_BASELINE_DIFF:{cid}")

    # 7. Sentinel & raw hex32/hex64 leak scan across exported expected/observed
    scan_sections = {
        "expected_by_case": exp_map,
        "observed_by_case": obs_map,
        "observed_baseline": expected_doc.get("observed_baseline") or {},
    }
    raw_hex_values = list((cases_doc.get("sample_raw_hex") or {}).values())
    for sec_name, sec_obj in scan_sections.items():
        blob = json.dumps(sec_obj, ensure_ascii=False)
        for s in sentinels:
            if s and s in blob:
                errors.append(f"SENTINEL_LEAK:{sec_name}:{s}")
        for hx in raw_hex_values:
            if hx and hx in blob:
                errors.append(f"RAW_HEX_LEAK:{sec_name}:{hx[:8]}")
        if sec_name in ("expected_by_case", "observed_by_case") and HEX_LEAK_RE.search(blob):
            errors.append(f"HEX_PATTERN_LEAK:{sec_name}")

    # 8. Expanded product-path gold isolation scan
    errors.extend(_scan_gold_in_product(root))

    return {
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "errors": errors,
        "summary": {
            "total_cases": len(case_map),
            "expected_entries": len(exp_map),
            "observed_entries": len(obs_map),
            "build_modes": sorted(seen_modes),
            "prepare_ops": len(ops_by_kind["prepare"]),
            "audit_ops": len(ops_by_kind["audit"]),
            "approved_corrections": len(approved),
        },
    }


def run_mutations(
    cases_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    *,
    cases_sha256: str,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    root = (repo_root or DEFAULT_REPO_ROOT).resolve()
    baseline = validate_cases_and_expected(cases_doc, expected_doc, cases_sha256=cases_sha256, repo_root=root)
    if not baseline["ok"]:
        return {
            "ok": False,
            "error": "baseline validation failed before mutations",
            "baseline_errors": baseline["errors"],
            "detected": 0,
            "total": 21,
            "mutations": [],
        }

    def _drop_case(cd, ed, pred):
        keep_ids = {c["case_id"] for c in cd["cases"] if not pred(c)}
        cd["cases"] = [c for c in cd["cases"] if c["case_id"] in keep_ids]
        ed["expected_by_case"] = {k: v for k, v in ed["expected_by_case"].items() if k in keep_ids}
        ed["observed_by_case"] = {k: v for k, v in ed["observed_by_case"].items() if k in keep_ids}

    mutations = (
        ("M01_delete_resume_op", lambda cd, ed: _drop_case(cd, ed, lambda c: c["kind"] == "prepare" and c["operation"] == "POST /tasks/{id}/resume")),
        ("M02_delete_delete_op", lambda cd, ed: _drop_case(cd, ed, lambda c: c["kind"] == "audit" and c["operation"] == "DELETE /tasks/{id}")),
        ("M03_swap_409_subcode", lambda cd, ed: ed["expected_by_case"]["W295-C26"].__setitem__("error_code", "AGENT_STALE")),
        ("M04_delete_remaining_ms_field", lambda cd, ed: ed["expected_by_case"]["W295-C20"].__setitem__("required_fields", ["task_id", "generation", "state", "pause_id", "slots"])),
        ("M05_change_slot_7_to_6", lambda cd, ed: ed["expected_by_case"]["W295-C20"].__setitem__("slots", [6])),
        ("M06_keep_pending_as_confirmed", lambda cd, ed: ed["expected_by_case"]["W295-C21"].__setitem__("confirmed", True)),
        ("M07_double_resume_allowed", lambda cd, ed: ed["expected_by_case"]["W295-C11"].__setitem__("status", 200)),
        ("M08_wait_ticket_renewed", lambda cd, ed: ed["expected_by_case"]["W295-C09"].__setitem__("ticket_renewed", True)),
        ("M09_swap_session_alias", lambda cd, ed: ed["expected_by_case"]["W295-C15"].__setitem__("session_alias", "sess_b")),
        ("M10_swap_ticket_alias", lambda cd, ed: ed["expected_by_case"]["W295-C21"].__setitem__("ticket_alias", "pause_p1")),
        ("M11_sentinel_leak_in_obs", lambda cd, ed: ed["observed_baseline"].__setitem__("leaked_note", cd["synthetic_sentinels"]["raw_body"])),
        ("M12_wrong_410_status", lambda cd, ed: ed["expected_by_case"]["W295-C28"].__setitem__("status", 500)),
        ("M13_wrong_500_status", lambda cd, ed: ed["expected_by_case"]["W295-C31"].__setitem__("status", 503)),
        ("M14_wrong_503_status", lambda cd, ed: ed["expected_by_case"]["W295-C32"].__setitem__("status", 504)),
        ("M15_wrong_504_status", lambda cd, ed: ed["expected_by_case"]["W295-C33"].__setitem__("status", 410)),
        ("M16_wrong_get_200_expired_state", lambda cd, ed: ed["expected_by_case"]["W295-C34"].__setitem__("state", "DONE")),
        ("M17_unknown_approved_correction_key", lambda cd, ed: ed["approved_corrections"].__setitem__("W295-C999", {"approval_ref": "OD-064", "approval_file": "planning/progress/2026-12-29/wave29-5-contract/APPROVALS.csv"})),
        ("M18_unapproved_observed_diff", lambda cd, ed: ed["observed_by_case"]["W295-C06"].__setitem__("state", "CREATED")),
        ("M19_cases_sha256_mismatch", lambda cd, ed: ed.__setitem__("cases_sha256", "0" * 64)),
        ("M20_raw_hex32_leak_in_observed", lambda cd, ed: ed["observed_by_case"]["W295-C06"].__setitem__("debug_session", cd["sample_raw_hex"]["raw_session_hex32"])),
        ("M21_missing_approval_file", lambda cd, ed: ed["approved_corrections"]["W295-C33"].__setitem__("approval_file", "planning/missing.csv")),
    )

    results: list[dict[str, Any]] = []
    detected = 0
    for name, fn in mutations:
        cd = copy.deepcopy(cases_doc)
        ed = copy.deepcopy(expected_doc)
        fn(cd, ed)
        res = validate_cases_and_expected(cd, ed, cases_sha256=cases_sha256, repo_root=root)
        caught = not res["ok"]
        if caught:
            detected += 1
        results.append({
            "mutation": name,
            "detected": caught,
            "first_error": res["errors"][0] if res["errors"] else None,
        })

    return {
        "ok": detected == len(mutations),
        "detected": detected,
        "total": len(mutations),
        "mutations": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 29.5 contract cases & oracle checker (M29-QA-501)")
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    parser.add_argument("--mutations", action="store_true", help="Run 21 independent mutations")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    root = args.repo_root.resolve()
    cases_path = root / CASES_REL
    expected_path = root / EXPECTED_REL
    cases_sha = _sha256_file(cases_path)
    cases_doc = json.loads(cases_path.read_text(encoding="utf-8"))
    expected_doc = json.loads(expected_path.read_text(encoding="utf-8"))

    verdict = validate_cases_and_expected(cases_doc, expected_doc, cases_sha256=cases_sha, repo_root=root)
    payload: dict[str, Any] = {"validation": verdict}
    ok = verdict["ok"]
    if args.mutations:
        muts = run_mutations(cases_doc, expected_doc, cases_sha256=cases_sha, repo_root=root)
        payload["mutations"] = muts
        ok = ok and muts["ok"]

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"w29_5 check_cases: {'PASS' if verdict['ok'] else 'FAIL'} (errors={verdict['error_count']})")
        if not verdict["ok"]:
            for err in verdict["errors"][:20]:
                print(f"  - {err}")
        if args.mutations:
            m = payload["mutations"]
            print(f"w29_5 mutations: {m['detected']}/{m['total']} detected ({'PASS' if m['ok'] else 'FAIL'})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
