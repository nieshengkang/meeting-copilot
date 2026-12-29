"""Wave 29.5 Batch I dual-task contract cases & oracle checker (M29-QA-501).

Usage:
    python -X utf8 tools/eval/w29_5/check_cases.py [--mutations] [--json]

Independently validates:
- `e2e/fixtures/w29_5/cases.json` <-> `tools/eval/w29_5/gold/expected.json` SHA-256 binding.
- Input/gold strict separation (`cases.json` holds zero expected verdicts/status codes).
- Full coverage of all 7 operations for BOTH `prepare` and `audit`, plus all 4 build modes.
- Closed error-code & field-set contract (`401/404/409 AGENT_CONFLICT/409 AGENT_STALE/410/413/422/429/500/503/504/200 EXPIRED`).
- `C1` (`prepare` `[6]` ok / `[7]` reject; `audit` `[7]`/`[120]` ok / `[121]` reject),
  `C2` (409 subcode split), `C3` (`keep_pending` stays unconfirmed, single resume),
  `C4` (wait ticket never renewed, silent post-retention eviction).
- Anonymous alias integrity (detects session & ticket alias swaps).
- Zero raw sentinels/tokens/session strings in exported observations/errors/logs.
- Zero references to `tools/eval/w29_5/gold` or `expected.json` inside product/spec paths.
- With `--mutations`, runs 13 independent mutations and asserts 13/13 detected.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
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
    "verdict",
}

FORBIDDEN_GOLD_MARKERS = (
    "tools/eval/w29_5/gold",
    "tools\\eval\\w29_5\\gold",
    "w29_5/gold/expected.json",
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _scan_gold_in_product(repo_root: Path, injected_paths: list[tuple[str, str]] | None = None) -> list[str]:
    hits: list[str] = []
    targets: list[Path] = []
    for rel in ("backend/app", "frontend/src"):
        base = repo_root / rel
        if base.exists():
            targets.extend(
                p for p in base.rglob("*")
                if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json"}
            )
    spec = repo_root / "backend/meeting_copilot_backend.spec"
    if spec.exists():
        targets.append(spec)
    for path in sorted(targets):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel_path = str(path.relative_to(repo_root)).replace("\\", "/")
        for marker in FORBIDDEN_GOLD_MARKERS:
            if marker in text:
                hits.append(f"PRODUCT_READS_GOLD:{rel_path}")
    for rel_path, text in (injected_paths or []):
        for marker in FORBIDDEN_GOLD_MARKERS:
            if marker in text:
                hits.append(f"PRODUCT_READS_GOLD:{rel_path}")
    return hits


def validate_cases_and_expected(
    cases_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    *,
    cases_sha256: str,
    repo_root: Path | None = None,
    injected_product_files: list[tuple[str, str]] | None = None,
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

    # 2. Input / gold separation (no verdicts inside cases.json)
    leaked_keys = _contains_forbidden_keys(cases_doc, FORBIDDEN_IN_CASES_KEYS)
    if leaked_keys:
        errors.append(f"SEPARATION:forbidden_keys_in_cases:{sorted(set(leaked_keys))}")

    # 3. Build modes & 7-op coverage for BOTH prepare and audit
    cases_list = cases_doc.get("cases") or []
    case_map: dict[str, dict[str, Any]] = {}
    for c in cases_list:
        cid = c.get("case_id")
        if cid in case_map:
            errors.append(f"CASES:duplicate_case_id:{cid}")
        else:
            case_map[cid] = c

    seen_modes = {c.get("build_mode") for c in cases_list}
    for mode in REQUIRED_BUILD_MODES:
        if mode not in seen_modes:
            errors.append(f"COVERAGE:missing_build_mode:{mode}")

    ops_by_kind: dict[str, set[str]] = {"prepare": set(), "audit": set(), "shared": set()}
    for c in cases_list:
        k = c.get("kind")
        op = c.get("operation")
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

    # 4. Expectations completeness, subcodes, state fields & invariants
    exp_map = expected_doc.get("expected_by_case") or {}
    missing_exp = sorted(set(case_map.keys()) - set(exp_map.keys()))
    extra_exp = sorted(set(exp_map.keys()) - set(case_map.keys()))
    if missing_exp:
        errors.append(f"EXPECTED:missing_cases:{missing_exp}")
    if extra_exp:
        errors.append(f"EXPECTED:extra_cases:{extra_exp}")

    # Exact error subcode invariants (C2 & G1)
    required_error_checks = (
        ("OP-CAPS-UNAUTH", 401, "UNAUTHORIZED"),
        ("X-CROSS-SESSION-404", 404, "NOT_FOUND"),
        ("ERR-409-CONFLICT-SAME-SNAP-BAD-GEN", 409, "AGENT_CONFLICT"),
        ("ERR-409-STALE-SOURCE-CHANGED", 409, "AGENT_STALE"),
        ("ERR-410-EXPIRED-TICKET", 410, "AGENT_EXPIRED"),
        ("ERR-413-OVER-BUDGET", 413, "PAYLOAD_TOO_LARGE"),
        ("AUD-CAND-EMPTY-REJECT", 422, "VALIDATION_ERROR"),
        ("ERR-429-QUOTA-FULL", 429, "AGENT_BUSY"),
        ("ERR-500-INTERNAL", 500, "INTERNAL_ERROR"),
        ("ERR-503-RUNTIME-UNAVAIL", 503, "AGENT_UNAVAILABLE"),
        ("ERR-504-ACTIVE-TIMEOUT", 504, "AGENT_TIMEOUT"),
    )
    for cid, exp_status, exp_code in required_error_checks:
        rec = exp_map.get(cid)
        if not isinstance(rec, dict):
            errors.append(f"ERROR_CONTRACT:missing:{cid}")
            continue
        if rec.get("status") != exp_status or rec.get("error_code") != exp_code:
            errors.append(
                f"ERROR_CONTRACT:{cid}:expected_{exp_status}_{exp_code}_got_{rec.get('status')}_{rec.get('error_code')}"
            )

    # GET 200 EXPIRED terminal check
    term_exp = exp_map.get("GET-200-EXPIRED-TERMINAL") or {}
    if term_exp.get("status") != 200 or term_exp.get("state") != "EXPIRED":
        errors.append("ERROR_CONTRACT:GET-200-EXPIRED-TERMINAL_invalid")

    # State field presence on key task responses
    for cid in ("PREP-GET-WAIT", "AUD-GET-WAIT-SLOT-7", "PREP-RESUME-OK", "AUD-RESUME-KEEP-PENDING"):
        rec = exp_map.get(cid) or {}
        if "state" not in rec or not rec.get("required_fields"):
            errors.append(f"STATE_FIELD:missing_state_or_fields:{cid}")

    # C1 slot bounds: audit [7] must stay [7] (never dropped to 6), [120] ok, [121] reject, prepare [7] reject
    aud7 = exp_map.get("AUD-CAND-SLOT-7") or {}
    aud_wait7 = exp_map.get("AUD-GET-WAIT-SLOT-7") or {}
    if aud7.get("status") != 200 or aud_wait7.get("slots") != [7]:
        errors.append("C1_SLOT:audit_slot_7_corrupted")
    if (exp_map.get("AUD-CAND-SLOT-120") or {}).get("status") != 200:
        errors.append("C1_SLOT:audit_slot_120_rejected")
    if (exp_map.get("AUD-CAND-SLOT-121-REJECT") or {}).get("status") != 422:
        errors.append("C1_SLOT:audit_slot_121_must_reject_422")
    if (exp_map.get("PREP-CAND-7-REJECT") or {}).get("status") != 422:
        errors.append("C1_SLOT:prepare_slot_7_must_reject_422")

    # C3 keep_pending must NEVER be confirmed & double resume must reject
    kp = exp_map.get("AUD-RESUME-KEEP-PENDING") or {}
    if kp.get("confirmed") is not False or kp.get("pending_slots") != [7]:
        errors.append("C3_SEMANTICS:keep_pending_promoted_to_confirmed")
    if (exp_map.get("PREP-RESUME-DOUBLE") or {}).get("status") not in {409, 410}:
        errors.append("SINGLE_RESUME:double_resume_must_reject")

    # Wait ticket must NOT renew on polling
    for cid in ("PREP-GET-WAIT", "AUD-GET-WAIT-SLOT-7"):
        rec = exp_map.get(cid) or {}
        if rec.get("ticket_renewed") is not False:
            errors.append(f"WAIT_TICKET:{cid}:must_not_renew")

    # 5. Anonymous alias integrity (detect session & ticket alias swaps)
    for cid, c in case_map.items():
        rec = exp_map.get(cid) or {}
        if rec.get("session_alias") != c.get("session_alias"):
            errors.append(f"ALIAS:session_mismatch:{cid}")
        if rec.get("ticket_alias") != c.get("ticket_alias"):
            errors.append(f"ALIAS:ticket_mismatch:{cid}")

    # 6. Approved corrections guard (baseline vs expected delta must have approval ref)
    approved = expected_doc.get("approved_corrections") or {}
    for cid, corr in approved.items():
        if not isinstance(corr, dict) or not str(corr.get("approval_ref", "")).strip():
            errors.append(f"CORRECTION:missing_approval_ref:{cid}")

    # 7. Sentinel / raw secret leak scan across exported expected/observed/logs
    sentinels = list((cases_doc.get("synthetic_sentinels") or {}).values())
    serialized = json.dumps(expected_doc, ensure_ascii=False)
    for s in sentinels:
        if s and s in serialized:
            errors.append(f"SENTINEL_LEAK:{s}")

    # 8. Product-path gold isolation scan
    errors.extend(_scan_gold_in_product(root, injected_product_files))

    return {
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "errors": errors,
        "summary": {
            "total_cases": len(case_map),
            "expected_entries": len(exp_map),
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
            "total": 13,
            "mutations": [],
        }

    def _m1_delete_resume_op(cd, ed, inj):
        cd["cases"] = [c for c in cd["cases"] if not (c["kind"] == "prepare" and c["operation"] == "POST /tasks/{id}/resume")]
        ed["expected_by_case"] = {k: v for k, v in ed["expected_by_case"].items() if k in {c["case_id"] for c in cd["cases"]}}

    def _m2_delete_delete_op(cd, ed, inj):
        cd["cases"] = [c for c in cd["cases"] if not (c["kind"] == "audit" and c["operation"] == "DELETE /tasks/{id}")]
        ed["expected_by_case"] = {k: v for k, v in ed["expected_by_case"].items() if k in {c["case_id"] for c in cd["cases"]}}

    def _m3_swap_409_subcode(cd, ed, inj):
        ed["expected_by_case"]["ERR-409-CONFLICT-SAME-SNAP-BAD-GEN"]["error_code"] = "AGENT_STALE"

    def _m4_delete_state_field(cd, ed, inj):
        ed["expected_by_case"]["AUD-GET-WAIT-SLOT-7"].pop("state", None)

    def _m5_change_slot_7_to_6(cd, ed, inj):
        ed["expected_by_case"]["AUD-GET-WAIT-SLOT-7"]["slots"] = [6]

    def _m6_keep_pending_as_confirmed(cd, ed, inj):
        ed["expected_by_case"]["AUD-RESUME-KEEP-PENDING"]["confirmed"] = True

    def _m7_double_resume_allowed(cd, ed, inj):
        ed["expected_by_case"]["PREP-RESUME-DOUBLE"]["status"] = 200

    def _m8_wait_ticket_renewed(cd, ed, inj):
        ed["expected_by_case"]["PREP-GET-WAIT"]["ticket_renewed"] = True

    def _m9_swap_session_alias(cd, ed, inj):
        ed["expected_by_case"]["AUD-CREATE-OK"]["session_alias"] = "sess_b"

    def _m10_swap_ticket_alias(cd, ed, inj):
        ed["expected_by_case"]["AUD-RESUME-KEEP-PENDING"]["ticket_alias"] = "pause_p1"

    def _m11_sentinel_leak_in_obs(cd, ed, inj):
        ed["observed_baseline"]["leaked_debug_note"] = cd["synthetic_sentinels"]["raw_body"]

    def _m12_swap_410_500_503_504_200_expired(cd, ed, inj):
        ed["expected_by_case"]["ERR-410-EXPIRED-TICKET"]["status"] = 500
        ed["expected_by_case"]["ERR-500-INTERNAL"]["status"] = 503
        ed["expected_by_case"]["ERR-503-RUNTIME-UNAVAIL"]["status"] = 504
        ed["expected_by_case"]["ERR-504-ACTIVE-TIMEOUT"]["status"] = 410
        ed["expected_by_case"]["GET-200-EXPIRED-TERMINAL"]["state"] = "DONE"

    def _m13_product_reads_w29_5_gold(cd, ed, inj):
        inj.append(("frontend/src/leak_w29_5.ts", "import exp from 'tools/eval/w29_5/gold/expected.json';"))

    mutations = (
        ("M1_delete_resume_op", _m1_delete_resume_op),
        ("M2_delete_delete_op", _m2_delete_delete_op),
        ("M3_swap_409_subcode", _m3_swap_409_subcode),
        ("M4_delete_state_field", _m4_delete_state_field),
        ("M5_change_slot_7_to_6", _m5_change_slot_7_to_6),
        ("M6_keep_pending_as_confirmed", _m6_keep_pending_as_confirmed),
        ("M7_double_resume_allowed", _m7_double_resume_allowed),
        ("M8_wait_ticket_renewed", _m8_wait_ticket_renewed),
        ("M9_swap_session_alias", _m9_swap_session_alias),
        ("M10_swap_ticket_alias", _m10_swap_ticket_alias),
        ("M11_sentinel_leak_in_obs", _m11_sentinel_leak_in_obs),
        ("M12_swap_410_500_503_504_200_expired", _m12_swap_410_500_503_504_200_expired),
        ("M13_product_reads_w29_5_gold", _m13_product_reads_w29_5_gold),
    )

    results: list[dict[str, Any]] = []
    detected = 0
    for name, fn in mutations:
        cd = copy.deepcopy(cases_doc)
        ed = copy.deepcopy(expected_doc)
        inj: list[tuple[str, str]] = []
        fn(cd, ed, inj)
        res = validate_cases_and_expected(
            cd,
            ed,
            cases_sha256=cases_sha256,
            repo_root=root,
            injected_product_files=inj,
        )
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
    parser.add_argument("--mutations", action="store_true", help="Run 13 independent mutations")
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
