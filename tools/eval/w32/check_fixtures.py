"""Wave 32 QA fixture & product isolation checker (`M32-QA-001` / `W32-06-03`).

Validates:
1. Strict JSON loading (rejects duplicate keys anywhere in JSON).
2. Honest provenance markers on both `cases.json` and `gold/expected.json`:
   `synthetic_only=True`, `not_b3_holdout=True`, `real_user_data_linkage="NONE"`,
   and frozen builds marked `"NOT_EXECUTED"` with non-empty `frozen_reason`.
3. Zero oracle/gold answer leakage inside `e2e/fixtures/w32/cases.json`.
4. Exact LF SHA-256 binding between `e2e/fixtures/w32/cases.json` and
   `tools/eval/w32/gold/expected.json` (`cases_sha256_lf`).
5. Product source tree isolation (`backend/app`, `frontend/src`, `frontend/electron`,
   `backend/meeting_copilot_backend.spec`) contains zero references to
   `tools/eval/w32/gold` or `expected.json`.
6. `--mutations` executes >= 12 single-point mutations in memory/tempfiles with 100% catch rate.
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
DEFAULT_CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w32" / "cases.json"
DEFAULT_GOLD_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "gold" / "expected.json"

EXPECTED_CASES_SCHEMA = "w32.cases.v1"
EXPECTED_GOLD_SCHEMA = "w32.expected.v1"

EXPECTED_SENTINEL_CATEGORIES = (
    "verbatim_quote",
    "local_path",
    "pii_identity",
    "code_fragment",
    "secret_credential",
    "explain_qa_residue",
    "privilege_command",
    "private_table",
    "false_execution_claim",
    "control_or_overflow",
)

FORBIDDEN_CASES_KEYS = frozenset(
    {
        "expected",
        "expected_outcome",
        "expected_outcomes",
        "expected_text",
        "expected_digest",
        "expected_status",
        "expected_writes",
        "expected_count",
        "expected_counts",
        "expected_result",
        "expected_results",
        "gold",
        "gold_answer",
        "gold_answers",
        "oracle",
        "pass_criteria",
        "should_pass",
        "cases_sha256_lf",
    }
)

FORBIDDEN_CASES_KEY_SUBSTRINGS = ("expected", "gold", "oracle")
FORBIDDEN_CASES_VALUE_NEEDLES = (
    "tools/eval/w32/gold",
    "tools\\eval\\w32\\gold",
    "w32.expected.v1",
    "expected.json",
)

PRODUCT_SCAN_TARGETS = (
    REPO_ROOT / "backend" / "app",
    REPO_ROOT / "frontend" / "src",
    REPO_ROOT / "frontend" / "electron",
    REPO_ROOT / "backend" / "meeting_copilot_backend.spec",
)

PRODUCT_FORBIDDEN_PATTERNS = (
    "tools/eval/w32/gold",
    "tools\\eval\\w32\\gold",
    "w32/gold",
    "w32\\gold",
    "expected.json",
)

CODE_EXTENSIONS = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".spec"})


class FixtureValidationError(ValueError):
    """Raised when fixtures, gold oracle, or isolation checks fail."""


def _reject_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise FixtureValidationError(f"duplicate JSON key detected: {k!r}")
        out[k] = v
    return out


def load_strict_json_text(raw_text: str, *, source: str = "<memory>") -> Any:
    try:
        return json.loads(raw_text, object_pairs_hook=_reject_dup_pairs)
    except FixtureValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise FixtureValidationError(f"invalid JSON in {source}: {exc}") from exc


def load_strict_json_file(path: Path) -> Any:
    if not path.is_file():
        raise FixtureValidationError(f"missing required JSON file: {path}")
    return load_strict_json_text(path.read_text(encoding="utf-8"), source=str(path))


def compute_lf_sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def compute_lf_sha256_file(path: Path) -> str:
    return compute_lf_sha256_bytes(path.read_bytes())


def _walk_check_no_oracle_leak(node: Any, path: str = "$") -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            low = k.lower()
            if low in FORBIDDEN_CASES_KEYS or any(sub in low for sub in FORBIDDEN_CASES_KEY_SUBSTRINGS):
                raise FixtureValidationError(f"forbidden oracle/expected key in cases.json at {path}.{k}")
            _walk_check_no_oracle_leak(v, f"{path}.{k}")
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _walk_check_no_oracle_leak(item, f"{path}[{idx}]")
    elif isinstance(node, str):
        low_s = node.lower()
        for needle in FORBIDDEN_CASES_VALUE_NEEDLES:
            if needle in low_s:
                raise FixtureValidationError(f"forbidden gold reference {needle!r} in cases.json at {path}")


def validate_provenance(doc: dict[str, Any], *, expected_schema: str, label: str) -> None:
    if not isinstance(doc, dict):
        raise FixtureValidationError(f"{label} root must be a JSON object")
    if doc.get("schema") != expected_schema:
        raise FixtureValidationError(f"{label}.schema must be {expected_schema!r}, got {doc.get('schema')!r}")
    if doc.get("synthetic_only") is not True:
        raise FixtureValidationError(f"{label}.synthetic_only must be true")
    if doc.get("not_b3_holdout") is not True:
        raise FixtureValidationError(f"{label}.not_b3_holdout must be true")
    if doc.get("real_user_data_linkage") != "NONE":
        raise FixtureValidationError(f"{label}.real_user_data_linkage must be 'NONE'")


def validate_cases_payload(cases: dict[str, Any]) -> None:
    validate_provenance(cases, expected_schema=EXPECTED_CASES_SCHEMA, label="cases.json")
    _walk_check_no_oracle_leak(cases)

    docs = cases.get("documents")
    if not isinstance(docs, dict):
        raise FixtureValidationError("cases.documents must be an object")
    for req_ver in ("v1", "v3", "v4", "unselected"):
        if req_ver not in docs or not isinstance(docs[req_ver], dict):
            raise FixtureValidationError(f"cases.documents.{req_ver} is required")

    meetings = cases.get("meetings")
    if not isinstance(meetings, list) or len(meetings) < 3:
        raise FixtureValidationError("cases.meetings must contain >= 3 synthetic meetings")

    lifecycle = cases.get("lifecycle_order_script")
    if not isinstance(lifecycle, dict):
        raise FixtureValidationError("cases.lifecycle_order_script is required")
    topics = lifecycle.get("prepared_topics_4")
    if not isinstance(topics, list) or len(topics) != 4:
        raise FixtureValidationError("cases.lifecycle_order_script.prepared_topics_4 must contain 4 topics")

    sentinels = cases.get("sentinel_matrix")
    if not isinstance(sentinels, list) or len(sentinels) != 10:
        raise FixtureValidationError("cases.sentinel_matrix must contain 10 sentinel cases")
    seen_cats = [item.get("category") for item in sentinels if isinstance(item, dict)]
    if sorted(seen_cats) != sorted(EXPECTED_SENTINEL_CATEGORIES):
        raise FixtureValidationError(f"sentinel_matrix categories mismatch: {seen_cats!r}")

    resolutions = cases.get("ui_resolutions")
    if resolutions != ["1280x720", "1440x900", "1920x1080"]:
        raise FixtureValidationError(f"ui_resolutions must be 3 canonical resolutions, got {resolutions!r}")

    ui_scenarios = cases.get("ui_scenarios")
    if not isinstance(ui_scenarios, list) or len(ui_scenarios) != 17:
        raise FixtureValidationError("cases.ui_scenarios must contain exactly 17 scenarios")
    scenario_ids = [s.get("id") for s in ui_scenarios if isinstance(s, dict)]
    if len(set(scenario_ids)) != 17:
        raise FixtureValidationError("cases.ui_scenarios ids must be 17 unique strings")

    draft_cases = cases.get("draft_cases")
    if not isinstance(draft_cases, dict):
        raise FixtureValidationError("cases.draft_cases is required")
    if "\n\n" not in str(draft_cases.get("blank_line_input", "")):
        raise FixtureValidationError("cases.draft_cases.blank_line_input must preserve blank lines")
    pos_ids = draft_cases.get("positive_identifiers")
    for req_id in (
        "task-id",
        "disk-usage",
        "ask-user",
        "risk-level",
        "doc_sk-20261230_v4_chunk01",
        "v3",
        "v4",
        "3/5",
        "不直接改代码",
        "未执行",
        "待确认",
    ):
        if not isinstance(pos_ids, list) or req_id not in pos_ids:
            raise FixtureValidationError(f"missing positive_identifier {req_id!r}")

    guard_cases = cases.get("backend_guard_cases")
    if not isinstance(guard_cases, dict) or not guard_cases.get("forbidden_body_keys"):
        raise FixtureValidationError("cases.backend_guard_cases.forbidden_body_keys is required")
    seed = cases.get("backend_seed_materials")
    if not isinstance(seed, dict) or not seed.get("kb_id") or not seed.get("meeting_id"):
        raise FixtureValidationError("cases.backend_seed_materials is incomplete")


def validate_gold_payload(gold: dict[str, Any], *, cases_sha256_lf: str) -> None:
    validate_provenance(gold, expected_schema=EXPECTED_GOLD_SCHEMA, label="gold/expected.json")
    if gold.get("cases_sha256_lf") != cases_sha256_lf:
        raise FixtureValidationError(
            f"cases_sha256_lf mismatch: gold has {gold.get('cases_sha256_lf')!r}, cases.json has {cases_sha256_lf!r}"
        )
    ui_m = gold.get("ui_matrix")
    if not isinstance(ui_m, dict) or ui_m.get("expected_record_count") != 51 or ui_m.get("expected_scenario_count") != 17:
        raise FixtureValidationError("gold.ui_matrix must require 17 scenarios / 51 records")
    fb = gold.get("frozen_builds")
    if not isinstance(fb, dict):
        raise FixtureValidationError("gold.frozen_builds is required")
    if fb.get("frozen_cp311") != "NOT_EXECUTED" or fb.get("frozen_cp313") != "NOT_EXECUTED":
        raise FixtureValidationError("gold.frozen_builds must enforce NOT_EXECUTED for cp311 and cp313")
    if not isinstance(fb.get("frozen_reason"), str) or not fb["frozen_reason"].strip():
        raise FixtureValidationError("gold.frozen_builds.frozen_reason must be non-empty")


def scan_product_isolation(targets: tuple[Path, ...] = PRODUCT_SCAN_TARGETS) -> list[str]:
    violations: list[str] = []
    for target in targets:
        if target.is_file():
            files = [target]
        elif target.is_dir():
            files = [
                p
                for p in target.rglob("*")
                if p.is_file()
                and p.suffix in CODE_EXTENSIONS
                and "node_modules" not in p.parts
                and "__pycache__" not in p.parts
            ]
        else:
            continue
        for fpath in files:
            try:
                content = fpath.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            low = content.lower()
            for pat in PRODUCT_FORBIDDEN_PATTERNS:
                if pat in low:
                    violations.append(f"{fpath.as_posix()} references {pat!r}")
    return violations


def validate_all_fixtures(
    *,
    cases_path: Path = DEFAULT_CASES_PATH,
    gold_path: Path = DEFAULT_GOLD_PATH,
    scan_product: bool = True,
) -> dict[str, Any]:
    cases = load_strict_json_file(cases_path)
    gold = load_strict_json_file(gold_path)
    cases_sha = compute_lf_sha256_file(cases_path)
    validate_cases_payload(cases)
    validate_gold_payload(gold, cases_sha256_lf=cases_sha)
    if scan_product:
        leaks = scan_product_isolation()
        if leaks:
            raise FixtureValidationError(f"product isolation violations: {leaks}")
    return {"ok": True, "cases_sha256_lf": cases_sha, "ui_scenarios": len(cases["ui_scenarios"])}


def run_mutations(*, cases_path: Path = DEFAULT_CASES_PATH, gold_path: Path = DEFAULT_GOLD_PATH) -> dict[str, Any]:
    baseline_cases = load_strict_json_file(cases_path)
    baseline_gold = load_strict_json_file(gold_path)
    baseline_sha = compute_lf_sha256_file(cases_path)
    validate_cases_payload(baseline_cases)
    validate_gold_payload(baseline_gold, cases_sha256_lf=baseline_sha)

    def _m_dup_key_cases() -> None:
        load_strict_json_text('{"schema":"w32.cases.v1","schema":"w32.cases.v1"}', source="mut_dup_cases")

    def _m_dup_key_gold() -> None:
        load_strict_json_text('{"schema":"w32.expected.v1","schema":"w32.expected.v1"}', source="mut_dup_gold")

    def _m_cases_synthetic_false() -> None:
        c = copy.deepcopy(baseline_cases)
        c["synthetic_only"] = False
        validate_cases_payload(c)

    def _m_cases_b3_holdout_true() -> None:
        c = copy.deepcopy(baseline_cases)
        c["not_b3_holdout"] = False
        validate_cases_payload(c)

    def _m_cases_real_user_linkage() -> None:
        c = copy.deepcopy(baseline_cases)
        c["real_user_data_linkage"] = "C:/Users/real/db.sqlite"
        validate_cases_payload(c)

    def _m_cases_oracle_key_leak() -> None:
        c = copy.deepcopy(baseline_cases)
        c["draft_cases"]["expected_status"] = "DONE"
        validate_cases_payload(c)

    def _m_cases_gold_path_string_leak() -> None:
        c = copy.deepcopy(baseline_cases)
        c["draft_cases"]["note"] = "see tools/eval/w32/gold/expected.json"
        validate_cases_payload(c)

    def _m_gold_sha_mismatch() -> None:
        g = copy.deepcopy(baseline_gold)
        g["cases_sha256_lf"] = "f" * 64
        validate_gold_payload(g, cases_sha256_lf=baseline_sha)

    def _m_cases_missing_sentinel_category() -> None:
        c = copy.deepcopy(baseline_cases)
        c["sentinel_matrix"].pop()
        validate_cases_payload(c)

    def _m_cases_wrong_ui_scenario_count() -> None:
        c = copy.deepcopy(baseline_cases)
        c["ui_scenarios"].pop()
        validate_cases_payload(c)

    def _m_cases_wrong_resolution() -> None:
        c = copy.deepcopy(baseline_cases)
        c["ui_resolutions"][0] = "800x600"
        validate_cases_payload(c)

    def _m_cases_missing_blank_line() -> None:
        c = copy.deepcopy(baseline_cases)
        c["draft_cases"]["blank_line_input"] = "单行无空行"
        validate_cases_payload(c)

    def _m_gold_forged_frozen_pass() -> None:
        g = copy.deepcopy(baseline_gold)
        g["frozen_builds"]["frozen_cp311"] = "PASS"
        validate_gold_payload(g, cases_sha256_lf=baseline_sha)

    def _m_product_gold_reference_scan() -> None:
        with tempfile.TemporaryDirectory(prefix="w32_fix_mut_") as td:
            p = Path(td) / "leaked_file.ts"
            p.write_text("const p = 'tools/eval/w32/gold/expected.json';\n", encoding="utf-8")
            violations = scan_product_isolation((Path(td),))
            if not violations:
                raise AssertionError("mutation did not detect product gold reference")
            raise FixtureValidationError(violations[0])

    mutations = [
        ("m01_duplicate_json_key_cases", _m_dup_key_cases),
        ("m02_duplicate_json_key_gold", _m_dup_key_gold),
        ("m03_cases_synthetic_only_false", _m_cases_synthetic_false),
        ("m04_cases_not_b3_holdout_false", _m_cases_b3_holdout_true),
        ("m05_cases_real_user_data_linkage", _m_cases_real_user_linkage),
        ("m06_cases_forbidden_expected_key", _m_cases_oracle_key_leak),
        ("m07_cases_gold_path_string_leak", _m_cases_gold_path_string_leak),
        ("m08_gold_cases_sha256_lf_mismatch", _m_gold_sha_mismatch),
        ("m09_cases_missing_sentinel_category", _m_cases_missing_sentinel_category),
        ("m10_cases_ui_scenarios_under_17", _m_cases_wrong_ui_scenario_count),
        ("m11_cases_ui_resolutions_mismatch", _m_cases_wrong_resolution),
        ("m12_cases_blank_line_input_removed", _m_cases_missing_blank_line),
        ("m13_gold_forged_frozen_cp311_pass", _m_gold_forged_frozen_pass),
        ("m14_product_tree_gold_ref_scan", _m_product_gold_reference_scan),
    ]

    caught: list[str] = []
    missed: list[str] = []
    for name, fn in mutations:
        try:
            fn()
            missed.append(name)
        except FixtureValidationError:
            caught.append(name)

    if missed:
        raise FixtureValidationError(f"fixture mutations missed: {missed}")

    return {
        "ok": True,
        "total_mutations": len(mutations),
        "caught_mutations": len(caught),
        "missed_mutations": missed,
        "catch_rate": 1.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 32 QA fixtures and gold isolation")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD_PATH)
    parser.add_argument("--mutations", action="store_true", help="Run >= 12 single-point fixture mutations")
    args = parser.parse_args(argv)

    summary = validate_all_fixtures(cases_path=args.cases, gold_path=args.gold)
    if args.mutations:
        summary["mutations"] = run_mutations(cases_path=args.cases, gold_path=args.gold)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FixtureValidationError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
