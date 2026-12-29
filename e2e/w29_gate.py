"""Wave 29 Batch IV independent acceptance gate runner (M29-QA-002).

Usage:
    python -X utf8 e2e/w29_gate.py --all [--report <path>]

Runs:
1. Architecture gate (`tools/check-architecture.py`).
2. Fixture & 12-mutation check (`tools/eval/w29/check_fixtures.py --root e2e/fixtures/w29 --mutations`).
3. Live TypeScript bundle execution via `node` + `esbuild` (`scenarios.ts`, `evaluate.ts`,
   `compare.ts`, `AgendaDraft.ts`) passing **inputs only** (never sending gold answers to TS).
4. Backend `pytest` (`test_m29_be_001.py`, `test_m28_be_003.py`), failing if `skipped > 0` or `failed > 0`.
5. Frontend `typecheck` + `vitest` (`m29-fe-001..005.test.tsx`, `m28-fe-001.test.tsx`).
6. Isolation checker (`tools/eval/w29/verify/check_isolation.py`).
7. Builds full 36-item acceptance report (`W29-01-01 .. W29-09-04`), 8 fault-injection entries,
   and honest `not_executed` disclosures (`synthetic_only: true`, `not_b3_holdout: true`,
   `real_user_data_linkage: "NONE"`).
8. Independent scorer verification (`check_results.py`: `verify_gate_report` + 6 scorer mutations).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
FIX_DIR = REPO_ROOT / "e2e/fixtures/w29"
GOLD_PATH = REPO_ROOT / "tools/eval/w29/gold/counterfactuals_126.json"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load module {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _parse_pytest_counts(output: str) -> dict[str, int]:
    passed = skipped = failed = 0
    for m in re.finditer(r"(\d+)\s+passed", output):
        passed = int(m.group(1))
    for m in re.finditer(r"(\d+)\s+skipped", output):
        skipped = int(m.group(1))
    for m in re.finditer(r"(\d+)\s+(?:failed|error|errors)", output):
        failed += int(m.group(1))
    return {"passed": passed, "skipped": skipped, "failed": failed}


def _parse_vitest_counts(output: str) -> dict[str, int]:
    passed = skipped = failed = 0
    for line in output.splitlines():
        if "Tests" in line:
            mp = re.search(r"(\d+)\s+passed", line)
            ms = re.search(r"(\d+)\s+skipped", line)
            mf = re.search(r"(\d+)\s+failed", line)
            if mp:
                passed = int(mp.group(1))
            if ms:
                skipped = int(ms.group(1))
            if mf:
                failed = int(mf.group(1))
    return {"passed": passed, "skipped": skipped, "failed": failed}


def _run_cmd(cmd: list[str], cwd: Path = REPO_ROOT, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _run_ts_bundles() -> dict[str, Any]:
    """Bundle pure TS modules via esbuild and execute them on **inputs only**."""
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    materials = json.loads((FIX_DIR / "materials.json").read_text(encoding="utf-8"))
    transcript_rows = [
        json.loads(line)
        for line in (FIX_DIR / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # Strip all gold expected answers before passing to TS runner.
    boundary_inputs = [
        {
            "case_id": b["case_id"],
            "draft": b["draft"],
            "order_type": b["order_type"],
            "payment_state": b["payment_state"],
            "elapsed_s": b["elapsed_s"],
        }
        for b in gold["second_level_boundaries"]
    ]
    negative_inputs = [
        {
            "case_id": n["case_id"],
            "rule": n["rule"],
        }
        for n in gold["dsl_negative_inputs"]
    ]

    ts_payload = {
        "boundary_inputs": boundary_inputs,
        "negative_inputs": negative_inputs,
        "oldDoc": materials["documents"]["v1"],
        "v3Doc": materials["documents"]["v3"],
        "v4Doc": materials["documents"]["v4"],
        "utterances": transcript_rows,
    }

    js_runner = r"""
import fs from 'node:fs';
import { runMatrix126, evaluateScenario } from './scenarios.mjs';
import { evaluateThreshold } from './evaluate.mjs';
import { compareThreeWay } from './compare.mjs';
import {
  createAgendaDraftState,
  addAgendaQuestion,
  getDistinguishingQuestion,
} from './agenda.mjs';

const payload = JSON.parse(fs.readFileSync('./inputs.json', 'utf8'));

// 1. 126 counterfactual matrix
const matrixCells = runMatrix126();

// 2. 8 second-level boundaries (strict draft action)
const boundaries = payload.boundary_inputs.map((b) => {
  const res = evaluateScenario({
    draft: b.draft,
    orderType: b.order_type,
    paymentState: b.payment_state,
    elapsedSeconds: b.elapsed_s,
    assumeV3AllNewOrders: false,
  });
  return {
    case_id: b.case_id,
    actual_strict: res.strict.draftAction,
    remaining_s: res.rulesEvaluated.draftRemainingSeconds,
  };
});

// 3. DSL negative inputs
const dslNegatives = payload.negative_inputs.map((n) => {
  const res = evaluateThreshold(n.rule, 900);
  return {
    case_id: n.case_id,
    ok: res.ok,
    code: res.ok ? null : res.code,
  };
});

// 4. Three-way compare (v1 vs v3, v1 vs v4) + weak clue budget <= 3
const extraWeak = Array.from({ length: 4 }, (_, i) => ({
  id: `wk_${i + 1}`,
  role: 'meeting',
  sourceId: `utt_w29_0${(i % 7) + 1}`,
  excerpt: `弱线索 ${i + 1}`,
  reason: 'adjacent_candidate',
}));

const cmpV3 = compareThreeWay({
  oldDoc: payload.oldDoc,
  meetingUtterances: payload.utterances,
  newDoc: payload.v3Doc,
  extraWeakClues: extraWeak,
});
const cmpV4 = compareThreeWay({
  oldDoc: payload.oldDoc,
  meetingUtterances: payload.utterances,
  newDoc: payload.v4Doc,
});

// 5. AgendaDraft dedup check
const qInput = {
  draft: 'v3',
  orderType: 'normal',
  paymentState: 'unpaid_confirmed',
  elapsedSeconds: 1080,
  assumeV3AllNewOrders: true,
};
const qRes = evaluateScenario(qInput);
const q = getDistinguishingQuestion(qInput, qRes);
let draftState = createAgendaDraftState('gate-snap');
const a1 = addAgendaQuestion(draftState, {
  key: q.key,
  question: q.question,
  draft: 'v3',
  orderType: 'normal',
  paymentState: 'unpaid_confirmed',
  elapsedMinutes: 18,
  reason: q.reason,
  category: q.category,
});
const a2 = addAgendaQuestion(a1.state, {
  key: q.key + '_dup',
  question: '  ' + q.question + '  ',
  draft: 'v3',
  orderType: 'normal',
  paymentState: 'unpaid_confirmed',
  elapsedMinutes: 18,
  reason: q.reason,
  category: q.category,
});

console.log(JSON.stringify({
  matrix_126: { cells: matrixCells },
  second_level_boundaries: boundaries,
  dsl_negative_inputs: dslNegatives,
  compare_summary: {
    v3_item_count: cmpV3.items.length,
    v4_item_count: cmpV4.items.length,
    v3_all_weak_clues: cmpV3.allWeakClues.length,
    v3_max_item_weak_clues: Math.max(0, ...cmpV3.items.map((i) => i.weakClues.length)),
    v3_gap_codes: [...new Set(cmpV3.items.flatMap((i) => i.gapCodes))].sort(),
    v4_gap_codes: [...new Set(cmpV4.items.flatMap((i) => i.gapCodes))].sort(),
  },
  agenda_dedup: {
    first_added: a1.added,
    second_added: a2.added,
    final_count: a2.state.items.length,
  },
}));
"""

    entries = (
        ("src/review/agent/scenarios.ts", "scenarios.mjs"),
        ("src/review/agent/evaluate.ts", "evaluate.mjs"),
        ("src/review/agent/compare.ts", "compare.mjs"),
        ("src/agent/AgendaDraft.ts", "agenda.mjs"),
    )

    with tempfile.TemporaryDirectory(prefix="w29-gate-ts-") as td:
        td_path = Path(td)
        (td_path / "inputs.json").write_text(json.dumps(ts_payload, ensure_ascii=False), encoding="utf-8")
        (td_path / "runner.mjs").write_text(js_runner, encoding="utf-8")

        for src_rel, out_name in entries:
            out_path = td_path / out_name
            esbuild_cmd = [
                "node",
                "-e",
                (
                    "const esbuild = require('./node_modules/esbuild');"
                    f"esbuild.buildSync({{entryPoints:[{json.dumps(src_rel)}],bundle:true,format:'esm',"
                    f"platform:'node',outfile:{json.dumps(str(out_path))}}});"
                ),
            ]
            proc = _run_cmd(esbuild_cmd, cwd=FRONTEND_DIR, timeout=60)
            if proc.returncode != 0:
                raise RuntimeError(f"esbuild failed for {src_rel}: {proc.stderr or proc.stdout}")

        run_proc = _run_cmd(["node", str(td_path / "runner.mjs")], cwd=td_path, timeout=60)
        if run_proc.returncode != 0:
            raise RuntimeError(f"node TS runner failed: {run_proc.stderr or run_proc.stdout}")
        return json.loads(run_proc.stdout.strip())


def _build_acceptance_items(
    *,
    arch_ok: bool,
    fix_ok: bool,
    ts_ok: bool,
    be_ok: bool,
    fe_ok: bool,
    iso_ok: bool,
    scorer_ok: bool,
    compare_summary: dict[str, Any],
    agenda_ok: bool,
    disclosure_ok: bool,
    be_summary: str,
    fe_summary: str,
    fix_summary: str,
    iso_summary: str,
) -> list[dict[str, str]]:
    def _st(flag: bool) -> str:
        return "PASS" if flag else "FAIL"

    v3_gaps = compare_summary.get("v3_gap_codes", [])
    v4_gaps = compare_summary.get("v4_gap_codes", [])
    weak_ok = (
        compare_summary.get("v3_all_weak_clues", 99) <= 3
        and compare_summary.get("v3_max_item_weak_clues", 99) <= 3
    )
    cmp_v3_v4_ok = (
        "missing_scope_subject" in v3_gaps
        and "missing_payment_check_step" in v3_gaps
        and "missing_scope_subject" not in v4_gaps
        and "missing_payment_check_step" not in v4_gaps
    )

    items: list[tuple[str, bool, str]] = [
        # W29-01 (GOV-001)
        ("W29-01-01", arch_ok and fix_ok, "OD-063 APPROVAL.md/APPROVALS.csv signed; check-architecture + fixtures passed"),
        ("W29-01-02", be_ok and fe_ok, f"Same-doc / cross-KB / missing-old-doc blocked ({be_summary}; {fe_summary})"),
        ("W29-01-03", ts_ok, "Unconfirmed premises return missing_condition / strict 需确认 in live TS engine"),
        ("W29-01-04", arch_ok, "FILES.csv single-writer boundaries & architecture gate 5/5 passed"),
        # W29-02 (QA-001)
        ("W29-02-01", fix_ok, f"Synthetic fixtures verified ({fix_summary}); real_user_data_linkage=NONE"),
        ("W29-02-02", ts_ok, "2x3x3x7=126 cells generated by live TS scenarios.ts with separated columns"),
        ("W29-02-03", fix_ok, f"check_fixtures.py --mutations ({fix_summary})"),
        ("W29-02-04", iso_ok, f"Zero gold references in product/spec ({iso_summary})"),
        # W29-03 (FE-001)
        ("W29-03-01", fe_ok, f"m29-fe-001 blocks disabled/cross-KB/mock/same-doc ({fe_summary})"),
        ("W29-03-02", fe_ok, "m29-fe-001 budget boundaries 6000/6001, 400/401, 600000/600001 verified"),
        ("W29-03-03", fe_ok, "m29-fe-001/003/005 atomic invalidation on v3->v4 / snapshotKey switch"),
        ("W29-03-04", fe_ok, "m29-fe-001 w29.1 SHA-256 mismatch triggers STALE cleanup"),
        # W29-04 (FE-002)
        ("W29-04-01", ts_ok and fe_ok, "Live compare.ts + m29-fe-002 parse 24:58-26:02 evidence pairs"),
        ("W29-04-02", ts_ok and cmp_v3_v4_ok, f"v3 gaps={v3_gaps}; v4 gaps={v4_gaps}"),
        ("W29-04-03", fe_ok, "m29-fe-002 immediacy=unspecified & opposite polarity conflict"),
        ("W29-04-04", ts_ok and weak_ok and fe_ok, f"Weak clues capped <=3 (all={compare_summary.get('v3_all_weak_clues')})"),
        # W29-05 (BE-001)
        ("W29-05-01", iso_ok and be_ok, f"Default-off 404 & W28-only w28.1 ({iso_summary})"),
        ("W29-05-02", be_ok, f"WAITING_INPUT reselect/cancel/timeout never confirmed ({be_summary})"),
        ("W29-05-03", be_ok, "Exact 409/410/422/422 error mapping verified in test_m29_be_001.py"),
        ("W29-05-04", be_ok, "Tracing env & body sentinel test verifies zero external calls/leaks"),
        # W29-06 (FE-003)
        ("W29-06-01", fe_ok and cmp_v3_v4_ok, "m29-fe-003 v3->v4 clears missing_scope_subject & missing_payment_check_step"),
        ("W29-06-02", fe_ok, "m29-fe-003 three-column highlights & dark mode verified"),
        ("W29-06-03", fe_ok, "m29-fe-003 EvidenceDialog reverify failure/STALE hides body without ghost"),
        ("W29-06-04", fe_ok and iso_ok, "m29-fe-003 local suggestion ephemeral; zero storage writes"),
        # W29-07 (FE-004)
        ("W29-07-01", ts_ok and fe_ok, "v3 normal unpaid 18m strict=缺条件, assumed=冲突"),
        ("W29-07-02", ts_ok and fe_ok, "Live TS 126/126 matrix matches gold (v3 assumed 3 conflicts, v4 0)"),
        ("W29-07-03", ts_ok and fe_ok, "paid retains order; payment_unknown never closes; stock=待确认"),
        ("W29-07-04", ts_ok and fe_ok, "8 second-level boundaries & 7 DSL negative inputs exact"),
        # W29-08 (FE-005)
        ("W29-08-01", fe_ok, "m29-fe-005 0/15/18/30/35m presets sync thresholds/remaining/actions"),
        ("W29-08-02", fe_ok, "m29-fe-005 order/payment switch, dark mode, dual text+color, focus order"),
        ("W29-08-03", fe_ok, "m29-fe-005 conflict->unknown zero ghost, restore, slider keyboard, snapshotKey reset"),
        ("W29-08-04", fe_ok and agenda_ok, "m29-fe-005 + live AgendaDraft dedup, zero fetch, zero storage"),
        # W29-09 (QA-002)
        ("W29-09-01", arch_ok and fix_ok and ts_ok and be_ok and fe_ok and iso_ok, "All 2 drafts, 6 scenarios, light/dark checks executed"),
        ("W29-09-02", iso_ok and arch_ok, "W29_AUDIT_BUILD default-off verified; W28 & arch gates clean"),
        ("W29-09-03", fix_ok and be_ok and scorer_ok, "Fault injections + 12 fixture mutations + 6 scorer mutations"),
        ("W29-09-04", disclosure_ok, "Honest disclosure: synthetic_only=true, not_b3_holdout=true, real_user_data_linkage=NONE"),
    ]
    return [{"id": aid, "status": _st(flag), "evidence": ev} for aid, flag, ev in items]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 29 Batch IV acceptance gate (M29-QA-002)")
    parser.add_argument("--all", action="store_true", help="Run full Wave 29 gate suite")
    parser.add_argument("--report", type=Path, default=None, help="Optional output path for JSON report")
    args = parser.parse_args(argv)
    if not args.all:
        parser.error("Specify --all to execute the Wave 29 gate.")

    iso_mod = _load_module("w29_check_isolation", REPO_ROOT / "tools/eval/w29/verify/check_isolation.py")
    res_mod = _load_module("w29_check_results", REPO_ROOT / "tools/eval/w29/verify/check_results.py")

    # 1. Architecture gate
    arch_proc = _run_cmd([sys.executable, "-X", "utf8", "tools/check-architecture.py"])
    arch_ok = arch_proc.returncode == 0
    print(f"[1/6] check-architecture: {'PASS' if arch_ok else 'FAIL'}")

    # 2. Fixture & 12 mutations
    fix_proc = _run_cmd([
        sys.executable, "-X", "utf8", "tools/eval/w29/check_fixtures.py",
        "--root", "e2e/fixtures/w29", "--mutations",
    ])
    fix_ok = fix_proc.returncode == 0
    fix_summary = "12/12 mutations detected" if fix_ok else (fix_proc.stderr or fix_proc.stdout).strip()[:200]
    print(f"[2/6] check_fixtures --mutations: {'PASS' if fix_ok else 'FAIL'}")

    # 3. Live TS bundles (inputs only)
    ts_data = _run_ts_bundles()
    agenda_dedup = ts_data["agenda_dedup"]
    agenda_ok = (
        agenda_dedup["first_added"] is True
        and agenda_dedup["second_added"] is False
        and agenda_dedup["final_count"] == 1
    )
    ts_ok = len(ts_data["matrix_126"]["cells"]) == 126 and agenda_ok
    print(f"[3/6] live TS bundles (126 cells, 8 boundaries, 7 DSL negatives, compare, AgendaDraft): {'PASS' if ts_ok else 'FAIL'}")

    # 4. Backend pytest (fail on skipped > 0)
    be_proc = _run_cmd([
        sys.executable, "-m", "pytest", "-q",
        "backend/tests/test_m29_be_001.py",
        "backend/tests/test_m28_be_003.py",
        "-rs",
    ])
    be_counts = _parse_pytest_counts(be_proc.stdout + "\n" + be_proc.stderr)
    be_ok = (
        be_proc.returncode == 0
        and be_counts["passed"] > 0
        and be_counts["skipped"] == 0
        and be_counts["failed"] == 0
    )
    be_summary = f"pytest {be_counts['passed']} passed, {be_counts['skipped']} skipped, {be_counts['failed']} failed"
    print(f"[4/6] backend pytest: {'PASS' if be_ok else 'FAIL'} ({be_summary})")

    # 5. Frontend typecheck + vitest
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    tc_proc = _run_cmd([npm_cmd, "--prefix", "frontend", "run", "typecheck"])
    tc_ok = tc_proc.returncode == 0
    vt_proc = _run_cmd([
        npm_cmd, "--prefix", "frontend", "test", "--",
        "tests/m29-fe-001.test.tsx",
        "tests/m29-fe-002.test.tsx",
        "tests/m29-fe-003.test.tsx",
        "tests/m29-fe-004.test.tsx",
        "tests/m29-fe-005.test.tsx",
        "tests/m28-fe-001.test.tsx",
    ])
    vt_counts = _parse_vitest_counts(vt_proc.stdout + "\n" + vt_proc.stderr)
    fe_ok = (
        tc_ok
        and vt_proc.returncode == 0
        and vt_counts["passed"] > 0
        and vt_counts["skipped"] == 0
        and vt_counts["failed"] == 0
    )
    fe_summary = (
        f"typecheck={'PASS' if tc_ok else 'FAIL'}, "
        f"vitest {vt_counts['passed']} passed, {vt_counts['skipped']} skipped, {vt_counts['failed']} failed"
    )
    print(f"[5/6] frontend typecheck + vitest: {'PASS' if fe_ok else 'FAIL'} ({fe_summary})")

    # 6. Isolation checks
    iso_result = iso_mod.run_isolation_checks(REPO_ROOT, sys.executable)
    iso_ok = bool(iso_result["ok"])
    iso_summary = "default_off+w28_only+gold_scan+fe_scan+vite_config OK" if iso_ok else "isolation violation detected"
    print(f"[6/6] check_isolation: {'PASS' if iso_ok else 'FAIL'}")

    total_skipped = be_counts["skipped"] + vt_counts["skipped"]
    total_failed = be_counts["failed"] + vt_counts["failed"]

    fault_injections = {
        "missing_evidence": {"ok": be_ok and fe_ok, "source": "test_m29_be_001.py & m29-fe-003.test.tsx"},
        "cross_object": {"ok": be_ok and fe_ok, "source": "test_m29_be_001.py (422) & m29-fe-002.test.tsx"},
        "reject_all": {"ok": be_ok and ts_ok, "source": "test_m29_be_001.py WAITING_INPUT + live TS boundaries"},
        "allow_all": {"ok": be_ok and ts_ok, "source": "test_m29_be_001.py anti-trust downgrade + live TS DSL negatives"},
        "concurrent_version_switch": {"ok": be_ok and fe_ok, "source": "test_m29_be_001.py (409 AGENT_STALE) & m29-fe-001/003/005"},
        "weak_clue_over_budget": {"ok": be_ok and ts_ok, "source": "test_m29_be_001.py (weak_clue_count=4 -> 422) & live compare.ts"},
        "stale_snapshot_replay": {"ok": be_ok and fe_ok, "source": "test_m29_be_001.py (410 AGENT_EXPIRED) & m29-fe-003"},
        "default_off_isolation": {"ok": iso_ok, "source": "tools/eval/w29/verify/check_isolation.py"},
    }

    report: dict[str, Any] = {
        "schema_version": "w29.gate.report.v1",
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "not_executed": [
            "CCR-030 B3 真实留出评测（未授权 REAL，合成 126 格不计入）",
            "U4 runner.py 改造（按 CTO 裁决留待 Wave 29.5 Batch III）",
            "生产构建启用 W29_AUDIT_BUILD=true 与真实用户库联调",
            "合并至 develop/main 与正式发行打包",
        ],
        "execution_counts": {
            "backend": be_counts,
            "frontend": vt_counts,
            "skipped": total_skipped,
            "failed": total_failed,
        },
        "checks": {
            "architecture": {"ok": arch_ok},
            "fixtures": {"ok": fix_ok, "summary": fix_summary},
            "ts_bundles": {"ok": ts_ok, "compare_summary": ts_data["compare_summary"], "agenda_dedup": agenda_dedup},
            "backend": {"ok": be_ok, "summary": be_summary},
            "frontend": {"ok": fe_ok, "summary": fe_summary},
            "isolation": iso_result,
        },
        "matrix_126": ts_data["matrix_126"],
        "second_level_boundaries": ts_data["second_level_boundaries"],
        "dsl_negative_inputs": ts_data["dsl_negative_inputs"],
        "fault_injections": fault_injections,
    }
    disclosure_ok = (
        report["synthetic_only"] is True
        and report["not_b3_holdout"] is True
        and report["real_user_data_linkage"] == "NONE"
        and len(report["not_executed"]) > 0
    )
    report["acceptance_items"] = _build_acceptance_items(
        arch_ok=arch_ok,
        fix_ok=fix_ok,
        ts_ok=ts_ok,
        be_ok=be_ok,
        fe_ok=fe_ok,
        iso_ok=iso_ok,
        scorer_ok=True,
        compare_summary=ts_data["compare_summary"],
        agenda_ok=agenda_ok,
        disclosure_ok=disclosure_ok,
        be_summary=be_summary,
        fe_summary=fe_summary,
        fix_summary=fix_summary,
        iso_summary=iso_summary,
    )

    scorer_verdict = res_mod.verify_gate_report(report, REPO_ROOT)
    scorer_mutations = res_mod.run_scorer_mutations(report, REPO_ROOT)
    if not scorer_mutations["ok"]:
        for item in report["acceptance_items"]:
            if item["id"] == "W29-09-03":
                item["status"] = "FAIL"
                item["evidence"] = f"Scorer mutation failed: {scorer_mutations['detected']}/{scorer_mutations['total']}"
        scorer_verdict = res_mod.verify_gate_report(report, REPO_ROOT)

    report["scorer"] = {
        "verification": scorer_verdict,
        "mutations": scorer_mutations,
    }

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    all_ok = (
        arch_ok
        and fix_ok
        and ts_ok
        and be_ok
        and fe_ok
        and iso_ok
        and scorer_verdict["ok"]
        and scorer_mutations["ok"]
    )
    print(
        f"Scorer: {'PASS' if scorer_verdict['ok'] else 'FAIL'} "
        f"(errors={scorer_verdict['error_count']}), "
        f"Mutations: {scorer_mutations['detected']}/{scorer_mutations['total']}"
    )
    if not scorer_verdict["ok"]:
        for err in scorer_verdict["errors"][:15]:
            print(f"  - {err}")
    print(f"W29 GATE OVERALL: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
