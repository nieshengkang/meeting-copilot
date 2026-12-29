"""Wave 29 Batch IV isolation checker (M29-QA-002).

Usage:
    python -X utf8 tools/eval/w29/verify/check_isolation.py [--json]

Verifies:
1. Default-off `create_app`: `/api/v1/agent/capabilities` returns 404, `kind=audit` returns 404,
   and neither `app.agent.audit` nor `app.agent.tasks.audit` is imported in `sys.modules`.
2. W28-only `create_app`: capabilities returns `w28.1` without `audit`, `kind=audit` returns 404,
   and neither `app.agent.audit` nor `app.agent.tasks.audit` is imported.
3. Static scan across `backend/app`, `frontend/src`, and `backend/meeting_copilot_backend.spec`:
   zero references to `tools/eval/w29/gold` or `counterfactuals_126.json`.
4. Static scan across Wave 29 frontend modules: zero `eval(`, `new Function`, `localStorage`,
   `sessionStorage`, `indexedDB`, or `meetingStore`.
5. `frontend/vite.config.ts`: defines `__W29_AUDIT_BUILD__` default-off and enforces J4 mutual exclusion.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[4]

WAVE29_FE_MODULES = (
    "frontend/src/agent/MaterialPicker.tsx",
    "frontend/src/agent/snapshot.ts",
    "frontend/src/agent/AuditView.tsx",
    "frontend/src/agent/EvidenceDialog.tsx",
    "frontend/src/agent/AuditFlow.ts",
    "frontend/src/agent/CounterExample.tsx",
    "frontend/src/agent/AgendaDraft.ts",
    "frontend/src/review/agent/clauses.ts",
    "frontend/src/review/agent/compare.ts",
    "frontend/src/review/agent/evaluate.ts",
    "frontend/src/review/agent/scenarios.ts",
)

FORBIDDEN_GOLD_MARKERS = (
    "tools/eval/w29/gold",
    "tools\\eval\\w29\\gold",
    "counterfactuals_126.json",
)

FORBIDDEN_FE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("eval(", re.compile(r"\beval\s*\(")),
    ("new Function", re.compile(r"\bnew\s+Function\b")),
    ("localStorage", re.compile(r"\blocalStorage\b")),
    ("sessionStorage", re.compile(r"\bsessionStorage\b")),
    ("indexedDB", re.compile(r"\bindexedDB\b")),
    ("meetingStore", re.compile(r"\bmeetingStore\b")),
)


def _strip_comments(source: str) -> str:
    """State-machine JS/TS comment stripper.

    Tracks single/double-quoted strings, template literals (including nested `${...}`
    expressions), escape sequences, `//` line comments (full-line and trailing), and
    `/* ... */` block comments so comment tokens inside strings never swallow live code.
    """
    out: list[str] = []
    n = len(source)
    i = 0
    # Stack tracks template literal `${ ... }` brace nesting depths; None = normal code.
    template_brace_stack: list[int] = []
    mode = "code"  # "code" | "single" | "double" | "template" | "line_comment" | "block_comment"

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if mode == "line_comment":
            if ch == "\n":
                out.append("\n")
                mode = "code"
            i += 1
            continue

        if mode == "block_comment":
            if ch == "*" and nxt == "/":
                out.append(" ")
                i += 2
                mode = "code"
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue

        if mode == "single":
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "'":
                mode = "code"
            i += 1
            continue

        if mode == "double":
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                mode = "code"
            i += 1
            continue

        if mode == "template":
            if ch == "\\" and i + 1 < n:
                out.append(ch)
                out.append(nxt)
                i += 2
                continue
            if ch == "$" and nxt == "{":
                out.append("${")
                template_brace_stack.append(1)
                mode = "code"
                i += 2
                continue
            out.append(ch)
            if ch == "`":
                mode = "code"
            i += 1
            continue

        # mode == "code"
        if ch == "/" and nxt == "/":
            mode = "line_comment"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            mode = "block_comment"
            i += 2
            continue
        if ch == "'":
            out.append(ch)
            mode = "single"
            i += 1
            continue
        if ch == '"':
            out.append(ch)
            mode = "double"
            i += 1
            continue
        if ch == "`":
            out.append(ch)
            mode = "template"
            i += 1
            continue
        if template_brace_stack:
            if ch == "{":
                template_brace_stack[-1] += 1
            elif ch == "}":
                template_brace_stack[-1] -= 1
                out.append(ch)
                i += 1
                if template_brace_stack[-1] == 0:
                    template_brace_stack.pop()
                    mode = "template"
                continue
        out.append(ch)
        i += 1

    return "".join(out)


def run_comment_stripper_selftest() -> dict[str, Any]:
    eval_pat = dict(FORBIDDEN_FE_PATTERNS)["eval("]
    storage_pat = dict(FORBIDDEN_FE_PATTERNS)["localStorage"]

    samples = (
        ("string_block_comment_around_eval", 'const a = "/*"; eval("1"); const b = "*/";', eval_pat, True),
        ("template_interpolation_eval", 'const s = `/* ${eval("1")} */`;', eval_pat, True),
        ("trailing_line_comment_ignored", "const x = 1; // localStorage", storage_pat, False),
    )
    cases: list[dict[str, Any]] = []
    for name, src, pat, expect_hit in samples:
        stripped = _strip_comments(src)
        matched = bool(pat.search(stripped))
        cases.append({
            "case": name,
            "expected_hit": expect_hit,
            "actual_hit": matched,
            "ok": matched == expect_hit,
        })
    return {
        "ok": all(c["ok"] for c in cases),
        "cases": cases,
    }


def _run_subprocess_mode_check(repo_root: Path, python_exe: str, mode: str) -> dict[str, Any]:
    if mode == "default_off":
        app_args = ""
        expect_caps_status = 404
    elif mode == "w28_only":
        app_args = ", w28_agent_enabled=True, w29_audit_enabled=False"
        expect_caps_status = 200
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    snippet = f"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, 'backend')
from fastapi.testclient import TestClient
from app.core.config import RuntimeConfig
from app.main import create_app

token = 'iso-check-token'
with tempfile.TemporaryDirectory(prefix='w29-iso-') as tmp_dir:
    data_dir = Path(tmp_dir)
    cfg = RuntimeConfig(
        host='127.0.0.1',
        port=0,
        auth_token=token,
        data_dir=data_dir,
        runtime_profile='development',
        log_file_enabled=False,
    )
    app = create_app(cfg{app_args})
    imported_audit = 'app.agent.audit' in sys.modules
    imported_tasks_audit = 'app.agent.tasks.audit' in sys.modules

    with TestClient(app) as client:
        headers = {{'X-MC-Token': token, 'X-MC-Agent-Session': '0123456789abcdef0123456789abcdef'}}
        caps = client.get('/api/v1/agent/capabilities', headers=headers)
        caps_json = None
        try:
            caps_json = caps.json()
        except Exception:
            pass
        create_resp = client.post(
            '/api/v1/agent/tasks',
            headers=headers,
            json={{
                'request_id': '0123456789abcdef0123456789abcdef',
                'kind': 'audit',
                'generation': 1,
                'scope': {{
                    'kb_id': 'kb_iso',
                    'old_doc': {{'doc_id': 'd1', 'version': 'v1'}},
                    'meeting': {{'meeting_id': 'm1', 'offset': 0}},
                    'new_doc': {{'doc_id': 'd2', 'version': 'v3'}},
                }},
                'snapshot': '0' * 64,
            }},
        )

print(json.dumps({{
    'mode': {json.dumps(mode)},
    'imported_audit': imported_audit,
    'imported_tasks_audit': imported_tasks_audit,
    'caps_status': caps.status_code,
    'caps_body': caps_json,
    'audit_create_status': create_resp.status_code,
}}, ensure_ascii=False))
"""
    proc = subprocess.run(
        [python_exe, "-X", "utf8", "-c", snippet],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0:
        return {
            "mode": mode,
            "ok": False,
            "error": (proc.stderr or proc.stdout).strip()[-1000:],
        }
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    payload = json.loads(lines[-1])
    violations: list[str] = []
    if payload["imported_audit"] or payload["imported_tasks_audit"]:
        violations.append("audit_module_imported")
    if payload["caps_status"] != expect_caps_status:
        violations.append(f"unexpected_caps_status:{payload['caps_status']}")
    if mode == "w28_only":
        body = payload.get("caps_body") or {}
        if body.get("version") != "w28.1":
            violations.append(f"unexpected_version:{body.get('version')}")
        kinds = body.get("kinds") or []
        if "audit" in kinds:
            violations.append("audit_exposed_in_w28_only_kinds")
        if body.get("audit") is True:
            violations.append("audit_flag_true_in_w28_only")
    if payload["audit_create_status"] != 404:
        violations.append(f"unexpected_audit_create_status:{payload['audit_create_status']}")
    payload["ok"] = len(violations) == 0
    payload["violations"] = violations
    return payload


def _scan_gold_references(repo_root: Path) -> dict[str, Any]:
    hits: list[dict[str, Any]] = []
    targets: list[Path] = []
    for rel in ("backend/app", "frontend/src"):
        base = repo_root / rel
        if base.exists():
            targets.extend(
                p for p in base.rglob("*")
                if p.is_file() and p.suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json"}
            )
    spec_path = repo_root / "backend/meeting_copilot_backend.spec"
    if spec_path.exists():
        targets.append(spec_path)

    for path in sorted(targets):
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel_path = str(path.relative_to(repo_root)).replace("\\", "/")
        for marker in FORBIDDEN_GOLD_MARKERS:
            if marker in text:
                hits.append({"file": rel_path, "marker": marker})
    return {
        "ok": len(hits) == 0,
        "scanned_files": len(targets),
        "hits": hits,
    }


def _scan_wave29_fe_modules(repo_root: Path) -> dict[str, Any]:
    hits: list[dict[str, Any]] = []
    missing: list[str] = []
    scanned = 0
    for rel in WAVE29_FE_MODULES:
        path = repo_root / rel
        if not path.exists():
            missing.append(rel)
            continue
        scanned += 1
        code = _strip_comments(path.read_text(encoding="utf-8", errors="ignore"))
        for label, pattern in FORBIDDEN_FE_PATTERNS:
            if pattern.search(code):
                hits.append({"file": rel, "pattern": label})
    return {
        "ok": len(hits) == 0 and len(missing) == 0,
        "scanned_modules": scanned,
        "missing_modules": missing,
        "hits": hits,
    }


def _check_vite_config(repo_root: Path) -> dict[str, Any]:
    vite_path = repo_root / "frontend/vite.config.ts"
    if not vite_path.exists():
        return {"ok": False, "error": "frontend/vite.config.ts not found"}
    text = vite_path.read_text(encoding="utf-8")
    checks = {
        "defines_w29_flag": "__W29_AUDIT_BUILD__" in text,
        "default_locked_off": "!isLockedMode && (mode === 'w29' || (mode === 'w28' && process.env.W29_AUDIT_BUILD === 'true'))" in text,
        "j4_mutual_exclusion": "if (auditRequested && isJ4Mode)" in text and "mutually exclusive with J4 build" in text,
    }
    return {
        "ok": all(checks.values()),
        "checks": checks,
    }


def run_isolation_checks(repo_root: Path | None = None, python_exe: str | None = None) -> dict[str, Any]:
    root = (repo_root or DEFAULT_REPO_ROOT).resolve()
    py = python_exe or sys.executable
    default_off = _run_subprocess_mode_check(root, py, "default_off")
    w28_only = _run_subprocess_mode_check(root, py, "w28_only")
    gold_scan = _scan_gold_references(root)
    fe_scan = _scan_wave29_fe_modules(root)
    vite_cfg = _check_vite_config(root)
    comment_selftest = run_comment_stripper_selftest()

    all_ok = all(
        item["ok"]
        for item in (default_off, w28_only, gold_scan, fe_scan, vite_cfg, comment_selftest)
    )
    return {
        "ok": all_ok,
        "default_off": default_off,
        "w28_only": w28_only,
        "gold_reference_scan": gold_scan,
        "wave29_fe_forbidden_scan": fe_scan,
        "vite_config": vite_cfg,
        "comment_stripper_selftest": comment_selftest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 29 isolation verifier (M29-QA-002)")
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    parser.add_argument("--python", dest="python_exe", default=sys.executable)
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    result = run_isolation_checks(args.repo_root, args.python_exe)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"w29 check_isolation: {'PASS' if result['ok'] else 'FAIL'}")
        for key in (
            "default_off",
            "w28_only",
            "gold_reference_scan",
            "wave29_fe_forbidden_scan",
            "vite_config",
            "comment_stripper_selftest",
        ):
            print(f"  - {key}: {'PASS' if result[key]['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
