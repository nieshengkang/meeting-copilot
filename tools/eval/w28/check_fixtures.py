"""Independent fixture validator & mutation tester for Wave 28 (M28-QA-001).

Validates:
- W28-02-01: 7 base utterances, includeSelf=True, all 4 topics -> clear=2, review=1, unseen=1, wrap=[T3, T4].
- W28-02-02: 16 subsets x 2 includeSelf modes = 32 cases, each with 7 step-level expectations;
             unselected topics have count 0 in all views.
- W28-02-03: includeSelf=False excludes 24:58 mic question and cannot clear T1/T2 from 24:20 or 25:14 alone -> clear=0.
- W28-02-04: --mutations runs 4 mutations against temp copies (tamper gold, delete retraction, swap topic IDs,
             simulate product code reading gold.json) and asserts all 4 are detected.
- Static isolation check: product code & PyInstaller spec never reference gold.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

REQUIRED_SPECIAL = ("retract_seckill", "isolated_ok", "reconnect_gap", "revoke_self", "speaker_reassign")
PRODUCT_SCAN_DIRS = (
    "backend/app",
    "frontend/src",
    "frontend/electron",
)
PRODUCT_SCAN_FILES = (
    "backend/meeting_copilot_backend.spec",
)
EXPECTED_ALL_SELF_ON_FINAL = {"clear": 2, "review": 1, "unseen": 1, "incomplete": 0}
EXPECTED_ALL_SELF_OFF_FINAL = {"clear": 0, "review": 3, "unseen": 1, "incomplete": 0}
VALID_STATES = frozenset({"clear", "review", "unseen", "incomplete"})


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _check_product_isolation(repo_root: Path) -> list[str]:
    errors: list[str] = []
    targets: list[Path] = []
    for rel in PRODUCT_SCAN_DIRS:
        base = repo_root / rel
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json"}:
                    if "__pycache__" not in p.parts and "node_modules" not in p.parts:
                        targets.append(p)
    for rel in PRODUCT_SCAN_FILES:
        fp = repo_root / rel
        if fp.is_file():
            targets.append(fp)

    for fp in targets:
        try:
            content = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "e2e/fixtures/w28/gold.json" in content or "gold.json" in content:
            rel_p = fp.relative_to(repo_root).as_posix()
            errors.append(f"PRODUCT_READS_GOLD:{rel_p}")
    return errors


def validate_fixture_dir(root: Path, repo_root: Path) -> tuple[list[str], dict]:
    errors: list[str] = []
    events_path = root / "events.jsonl"
    scope_path = root / "scope.json"
    gold_path = root / "gold.json"

    for p in (events_path, scope_path, gold_path):
        if not p.is_file():
            errors.append(f"MISSING_FILE:{p.name}")
    if errors:
        return errors, {}

    events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))

    events_sha = _sha256(events_path)
    scope_sha = _sha256(scope_path)
    gold_sha = _sha256(gold_path)

    if scope.get("events_sha256") != events_sha:
        errors.append("SCOPE_EVENTS_HASH_MISMATCH")
    if gold.get("events_sha256") != events_sha:
        errors.append("GOLD_EVENTS_HASH_MISMATCH")
    if gold.get("scope_sha256") != scope_sha:
        errors.append("GOLD_SCOPE_HASH_MISMATCH")

    base_events = [e for e in events if e.get("scenario") == "base"]
    if len(base_events) != 7:
        errors.append(f"BASE_EVENT_COUNT:{len(base_events)}")
    ev_by_id = {e["utterance_id"]: e for e in base_events if "utterance_id" in e}

    topics = scope.get("topics", [])
    topic_ids = [t["topicId"] for t in topics]
    if topic_ids != ["T1", "T2", "T3", "T4"]:
        errors.append(f"TOPIC_ID_ORDER_INVALID:{topic_ids}")

    subsets = scope.get("subsets", [])
    if len(subsets) != 16:
        errors.append(f"SUBSET_COUNT_INVALID:{len(subsets)}")

    # Verify expected matrix structure: 16 subsets x 2 include_self = 32
    matrix = gold.get("matrix", [])
    if len(matrix) != 32:
        errors.append(f"MATRIX_COUNT_INVALID:{len(matrix)}")

    seen_cases: set[str] = set()
    by_case: dict[str, dict] = {}
    for case in matrix:
        cid = case.get("case_id", "")
        if cid in seen_cases:
            errors.append(f"DUPLICATE_CASE:{cid}")
        seen_cases.add(cid)
        by_case[cid] = case

        sel = case.get("selected_topic_ids", [])
        unsel = case.get("unselected_topic_ids", [])
        inc = bool(case.get("include_self"))
        if set(sel) & set(unsel):
            errors.append(f"SELECTED_UNSELECTED_OVERLAP:{cid}")
        if set(sel) | set(unsel) != set(topic_ids):
            errors.append(f"TOPIC_PARTITION_INVALID:{cid}")

        steps = case.get("steps", [])
        if len(steps) != 7:
            errors.append(f"STEP_COUNT_INVALID:{cid}:{len(steps)}")
            continue

        for idx, snap in enumerate(steps):
            if snap.get("step") != idx + 1:
                errors.append(f"STEP_INDEX_INVALID:{cid}:{idx}")
            states = snap.get("states", {})
            counts = snap.get("counts", {})
            wrap_ids = snap.get("wrap_topic_ids", [])
            refs_map = snap.get("topic_refs", {})

            if set(states.keys()) != set(sel):
                errors.append(f"UNSELECTED_LEAKED_STATE:{cid}:step{idx+1}")
            if any(tid in wrap_ids for tid in unsel):
                errors.append(f"UNSELECTED_LEAKED_WRAP:{cid}:step{idx+1}")
            if any(tid in refs_map for tid in unsel):
                errors.append(f"UNSELECTED_LEAKED_REF:{cid}:step{idx+1}")

            recounted = {"clear": 0, "review": 0, "unseen": 0, "incomplete": 0}
            for tid, st in states.items():
                if st not in VALID_STATES:
                    errors.append(f"INVALID_STATE:{cid}:{tid}:{st}")
                else:
                    recounted[st] += 1
            if recounted != counts:
                errors.append(f"COUNT_MISMATCH:{cid}:step{idx+1}:{counts}!={recounted}")

            expected_wrap = [tid for tid in sel if states.get(tid) in ("review", "unseen", "incomplete")]
            if wrap_ids != expected_wrap:
                errors.append(f"WRAP_MISMATCH:{cid}:step{idx+1}:{wrap_ids}!={expected_wrap}")

            for tid, refs in refs_map.items():
                for ref in refs:
                    uid = ref.get("utterance_id")
                    ev = ev_by_id.get(uid)
                    if ev is None:
                        errors.append(f"REF_UNKNOWN_UTT:{cid}:{tid}:{uid}")
                        continue
                    if not inc and ev.get("channel") == "mic":
                        errors.append(f"MIC_LEAKED_WHEN_SELF_OFF:{cid}:{tid}:step{idx+1}:{uid}")
                    text_len = _utf16_len(ev["text"])
                    f16, t16 = ref.get("from16", -1), ref.get("to16", -1)
                    if not (0 <= f16 < t16 <= text_len):
                        errors.append(f"REF_SPAN_INVALID:{cid}:{tid}:{uid}:{f16}:{t16}:{text_len}")

            # Verify canonical rules for step 4..7 on T1/T2
            if idx >= 3:
                for tid in ("T1", "T2"):
                    if tid in states:
                        expected_st = "clear" if inc else "review"
                        if states[tid] != expected_st:
                            errors.append(f"CANONICAL_STATE_TAMPERED:{cid}:step{idx+1}:{tid}:{states[tid]}!={expected_st}")
                        if inc:
                            ref_utts = {r["utterance_id"] for r in refs_map.get(tid, [])}
                            if not {"utt_w28_03", "utt_w28_04"}.issubset(ref_utts):
                                errors.append(f"MISSING_PAIR_REFS:{cid}:step{idx+1}:{tid}:{sorted(ref_utts)}")

        if case.get("final", {}).get("counts") != steps[-1]["counts"]:
            errors.append(f"FINAL_COUNT_MISMATCH:{cid}")
        if case.get("final", {}).get("unselected_count_in_views") != 0:
            errors.append(f"FINAL_UNSELECTED_NONZERO:{cid}")

    # W28-02-01 check
    c_on = by_case.get("S15_self_on")
    if not c_on:
        errors.append("MISSING_CASE:S15_self_on")
    elif c_on["final"]["counts"] != EXPECTED_ALL_SELF_ON_FINAL or c_on["final"]["wrap_topic_ids"] != ["T3", "T4"]:
        errors.append(f"W28_02_01_FAILED:{c_on['final']}")

    # W28-02-03 check
    c_off = by_case.get("S15_self_off")
    if not c_off:
        errors.append("MISSING_CASE:S15_self_off")
    elif c_off["final"]["counts"] != EXPECTED_ALL_SELF_OFF_FINAL:
        errors.append(f"W28_02_03_FAILED:{c_off['final']}")

    # Special scenarios
    special = gold.get("special_scenarios", {})
    for key in REQUIRED_SPECIAL:
        if key not in special:
            errors.append(f"MISSING_SPECIAL_SCENARIO:{key}")
    retract = special.get("retract_seckill")
    if retract and retract.get("expected_states") != {"T1": "review", "T2": "clear", "T3": "review", "T4": "unseen"}:
        errors.append("RETRACT_SECKILL_INVALID")
    gap = special.get("reconnect_gap")
    if gap and gap.get("expected_counts", {}).get("unseen", -1) != 0:
        errors.append("RECONNECT_GAP_COUNTS_UNSEEN")
    rev = special.get("revoke_self")
    if rev and rev.get("expected_re_enable_allowed") is not False:
        errors.append("REVOKE_SELF_REENABLE_ALLOWED")

    # Static isolation check
    errors.extend(_check_product_isolation(repo_root))

    summary = {
        "events_sha256": events_sha,
        "scope_sha256": scope_sha,
        "gold_sha256": gold_sha,
        "base_events": len(base_events),
        "total_events": len(events),
        "subsets": len(subsets),
        "matrix_cases": len(matrix),
        "special_scenarios": sorted(special.keys()),
    }
    return errors, summary


def run_mutations(root: Path, repo_root: Path) -> list[dict]:
    results: list[dict] = []

    def _copy_fixture(dst: Path) -> None:
        shutil.copy2(root / "events.jsonl", dst / "events.jsonl")
        shutil.copy2(root / "scope.json", dst / "scope.json")
        shutil.copy2(root / "gold.json", dst / "gold.json")

    def _copy_repo_stub(dst: Path) -> None:
        (dst / "backend/app").mkdir(parents=True, exist_ok=True)
        (dst / "frontend/src").mkdir(parents=True, exist_ok=True)
        (dst / "frontend/electron").mkdir(parents=True, exist_ok=True)

    # Mutation 1: tamper one gold entry
    with tempfile.TemporaryDirectory(prefix="w28-mut1-") as td:
        tdir = Path(td) / "fx"
        rdir = Path(td) / "repo"
        tdir.mkdir()
        _copy_fixture(tdir)
        _copy_repo_stub(rdir)
        g = json.loads((tdir / "gold.json").read_text(encoding="utf-8"))
        for c in g["matrix"]:
            if c["case_id"] == "S15_self_on":
                c["steps"][-1]["states"]["T3"] = "clear"
                c["steps"][-1]["counts"]["clear"] += 1
                c["steps"][-1]["counts"]["review"] -= 1
                c["steps"][-1]["wrap_topic_ids"] = ["T4"]
                c["final"]["counts"] = dict(c["steps"][-1]["counts"])
                c["final"]["wrap_topic_ids"] = ["T4"]
        (tdir / "gold.json").write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
        errs, _ = validate_fixture_dir(tdir, rdir)
        results.append({"mutation": "tamper_gold_entry", "detected": bool(errs), "errors": errs[:5]})

    # Mutation 2: delete retraction scenario
    with tempfile.TemporaryDirectory(prefix="w28-mut2-") as td:
        tdir = Path(td) / "fx"
        rdir = Path(td) / "repo"
        tdir.mkdir()
        _copy_fixture(tdir)
        _copy_repo_stub(rdir)
        g = json.loads((tdir / "gold.json").read_text(encoding="utf-8"))
        del g["special_scenarios"]["retract_seckill"]
        (tdir / "gold.json").write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
        errs, _ = validate_fixture_dir(tdir, rdir)
        results.append({"mutation": "delete_retraction", "detected": any("retract_seckill" in e for e in errs), "errors": errs[:5]})

    # Mutation 3: swap topic IDs T1 <-> T2
    with tempfile.TemporaryDirectory(prefix="w28-mut3-") as td:
        tdir = Path(td) / "fx"
        rdir = Path(td) / "repo"
        tdir.mkdir()
        _copy_fixture(tdir)
        _copy_repo_stub(rdir)
        s = json.loads((tdir / "scope.json").read_text(encoding="utf-8"))
        s["topics"][0]["topicId"], s["topics"][1]["topicId"] = "T2", "T1"
        (tdir / "scope.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
        errs, _ = validate_fixture_dir(tdir, rdir)
        results.append({"mutation": "swap_topic_ids", "detected": any("TOPIC_ID_ORDER_INVALID" in e for e in errs), "errors": errs[:5]})

    # Mutation 4: simulate product code reading gold.json
    with tempfile.TemporaryDirectory(prefix="w28-mut4-") as td:
        tdir = Path(td) / "fx"
        rdir = Path(td) / "repo"
        tdir.mkdir()
        _copy_fixture(tdir)
        _copy_repo_stub(rdir)
        (rdir / "backend/app/bad_reader.py").write_text('PATH = "e2e/fixtures/w28/gold.json"\n', encoding="utf-8")
        errs, _ = validate_fixture_dir(tdir, rdir)
        results.append({"mutation": "app_reads_gold", "detected": any("PRODUCT_READS_GOLD" in e for e in errs), "errors": errs[:5]})

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Path to e2e/fixtures/w28")
    parser.add_argument("--mutations", action="store_true", help="Also verify 4 negative mutations are caught.")
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report output path.")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[3]
    errors, summary = validate_fixture_dir(args.root.resolve(), repo_root)
    mutation_results: list[dict] = []
    if args.mutations:
        mutation_results = run_mutations(args.root.resolve(), repo_root)
        for m in mutation_results:
            if not m["detected"]:
                errors.append(f"MUTATION_NOT_DETECTED:{m['mutation']}")

    report = {
        "status": "pass" if not errors else "fail",
        "summary": summary,
        "errors": errors,
        "mutations": mutation_results,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
