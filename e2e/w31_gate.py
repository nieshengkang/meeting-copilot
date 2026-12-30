"""End-to-end Wave 31 independent acceptance gate (`M31-QA-001`, `W31-08-01..04`).

Strictly read-only against product source trees and real user data:
- Never modifies repository files or writes reports inside the git worktree.
- Never runs PyInstaller frozen builds (`frozen_cp311: "NOT_EXECUTED"`,
  `frozen_cp313: "NOT_EXECUTED"` unless `--frozen-summary <path>` is supplied).
- Executes:
  1. Governance & architecture checks (`tools/check-architecture.py`, `check_fixtures.py --mutations`);
  2. Live bundled TS & Electron execution via `esbuild` + `node` (inputs ONLY from
     `e2e/fixtures/w31/cases.json` — zero gold leaked to TS!);
  3. Vite + Electron preload/main flag isolation matrix + J4 mutex;
  4. Real FastAPI `create_app` HTTP variant matrix (`ordinary`, `w28_only`, `w29_only`,
     `w30_only`, `w31`, `j4_mutex`, `guards`, anti-trust, `on_delete(mid)` -> `409 AGENT_STALE`);
  5. Default-off regression + Wave 31 backend pytest, `e2e/w31_materials.py`, frontend
     typecheck & vitest;
  6. Report validation + full single-point mutation check via `tools/eval/w31/check_results.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w31" / "cases.json"
CHECK_FIXTURES_PATH = REPO_ROOT / "tools" / "eval" / "w31" / "check_fixtures.py"
CHECK_RESULTS_PATH = REPO_ROOT / "tools" / "eval" / "w31" / "check_results.py"
ARCH_GATE_PATH = REPO_ROOT / "tools" / "check-architecture.py"
W31_MATERIALS_PATH = REPO_ROOT / "e2e" / "w31_materials.py"
ESBUILD_BIN = FRONTEND_DIR / "node_modules" / "esbuild" / "bin" / "esbuild"

TOKEN = "w31-qa-gate-token-" + "a" * 32
SESS_A = "a" * 32
REQ_1 = "1" * 32
REQ_2 = "2" * 32
REQ_3 = "3" * 32
REQ_4 = "4" * 32
REQ_5 = "5" * 32
REQ_6 = "6" * 32
DUMMY_SHA = "0" * 64
FROZEN_REASON = "frozen_build_dir_not_authorized_in_stage4"


def _compute_lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _resolve_venv_site_packages() -> Path | None:
    candidates = [
        BACKEND_DIR / ".venv" / "Lib" / "site-packages",
        REPO_ROOT.parent / "meeting-copilot" / "backend" / ".venv" / "Lib" / "site-packages",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    return None


def _build_clean_backend_env(*, clear_w31_flags: bool = True) -> dict[str, str]:
    env = os.environ.copy()
    for proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(proxy_k, None)
    if clear_w31_flags:
        for flag_k in (
            "MC_W28_AGENT_BUILD",
            "MC_W29_AUDIT_BUILD",
            "MC_W30_LINEAGE_BUILD",
            "MC_W31_VALIDATION_BUILD",
            "W28_AGENT_BUILD",
            "W29_AUDIT_BUILD",
            "W30_LINEAGE_BUILD",
            "W31_VALIDATION_BUILD",
            "W31_LOCAL_FILES_BUILD",
        ):
            env.pop(flag_k, None)
    parts = [str(BACKEND_DIR)]
    venv_sp = _resolve_venv_site_packages()
    if venv_sp is not None:
        parts.append(str(venv_sp))
    existing = env.get("PYTHONPATH", "").strip()
    if existing:
        for p in existing.split(os.pathsep):
            if p and p not in parts:
                parts.append(p)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def _ensure_in_process_pythonpath() -> None:
    repo_str = str(REPO_ROOT)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)
    venv_sp = _resolve_venv_site_packages()
    if venv_sp is not None and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))
    for proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(proxy_k, None)


def _run_cmd(
    cmd: list[str], *, cwd: Path = REPO_ROOT, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    print(f"[gate] RUN: {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(f"[gate] EXIT={proc.returncode}")
    if proc.returncode != 0:
        if proc.stdout:
            print(proc.stdout[-2500:])
        if proc.stderr:
            print(proc.stderr[-2500:])
    return proc


def _run_ts_and_electron_live(cases_path: Path) -> dict[str, Any]:
    """Bundle TS & Electron modules with esbuild and execute live in Node against `cases.json` ONLY."""
    if not ESBUILD_BIN.exists():
        raise RuntimeError(f"esbuild binary not found at {ESBUILD_BIN}")

    fe_entry_code = "\n".join(
        [
            f"export * from {json.dumps((FRONTEND_DIR / 'src/review/agent/testCases.ts').as_posix())};",
            f"export * from {json.dumps((FRONTEND_DIR / 'src/review/agent/testEvidence.ts').as_posix())};",
            f"export * from {json.dumps((FRONTEND_DIR / 'src/review/agent/impact.ts').as_posix())};",
            f"export * from {json.dumps((FRONTEND_DIR / 'src/agent/trialLink.ts').as_posix())};",
            f"export {{ ValidationFlow, computeValidationCanonicalDigest }} from {json.dumps((FRONTEND_DIR / 'src/agent/ValidationFlow.tsx').as_posix())};",
            "export * as React from 'react';",
            "export * as RTL from '@testing-library/react';",
        ]
    )
    desk_entry_code = (
        f"export * from {json.dumps((FRONTEND_DIR / 'electron/agentMaterial.ts').as_posix())};\n"
    )

    runner_code = r"""
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const childProcess = require('node:child_process');
const { createRequire } = require('node:module');

const casesPath = process.argv[2];
const workDir = process.argv[3];
const frontendPkg = process.argv[4];
const feRequire = createRequire(frontendPkg);
const { JSDOM } = feRequire('jsdom');

// Set up JSDOM and spying localStorage/sessionStorage/fetch BEFORE loading TS bundles.
const dom = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'http://127.0.0.1/',
});
let localStorageWrites = 0;
const storageMap = new Map();
const spyStorage = {
  get length() { return storageMap.size; },
  key(i) { return Array.from(storageMap.keys())[i] ?? null; },
  getItem(k) { return storageMap.has(k) ? storageMap.get(k) : null; },
  setItem(k, v) { localStorageWrites += 1; storageMap.set(String(k), String(v)); },
  removeItem(k) { localStorageWrites += 1; storageMap.delete(String(k)); },
  clear() { localStorageWrites += 1; storageMap.clear(); },
};

globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.HTMLInputElement = dom.window.HTMLInputElement;
globalThis.Element = dom.window.Element;
globalThis.Node = dom.window.Node;
globalThis.Event = dom.window.Event;
globalThis.KeyboardEvent = dom.window.KeyboardEvent;
if (!globalThis.navigator) {
  Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true });
}
Object.defineProperty(dom.window, 'localStorage', { value: spyStorage, configurable: true });
Object.defineProperty(dom.window, 'sessionStorage', { value: spyStorage, configurable: true });
globalThis.localStorage = spyStorage;
globalThis.sessionStorage = spyStorage;
globalThis.crypto = crypto.webcrypto;

let outboundNetworkHits = 0;
globalThis.fetch = async () => {
  outboundNetworkHits += 1;
  throw new Error('NETWORK_FORBIDDEN_IN_W31_TS_GATE');
};
dom.window.fetch = globalThis.fetch;

const {
  buildBenchmarkTestCases,
  buildSingleAcceptanceCase,
  deduplicateTestCases,
  auditTestCases,
  filterTestCases,
  prepareThreeWayEvidence,
  assessScenarioEvidence,
  isDirectEvidenceRefValid,
  isEvidenceRefReachable,
  resolveObservationPaymentState,
  evaluateImpactAssessment,
  clearCodeEvidenceFromAssessment,
  IMPACT_NON_PROOF_DISCLAIMER,
  containsForbiddenImpactClaim,
  createTrialJumpHandle,
  shouldInvalidateTrialLinks,
  ValidationFlow,
  computeValidationCanonicalDigest,
  React,
  RTL,
} = require(path.join(workDir, 'w31_fe.cjs'));

const {
  AgentMaterialHost,
  MATERIAL_RESIDUAL_LIMITS,
  MATERIAL_MAX_FILE_BYTES,
  MATERIAL_MAX_TOTAL_BYTES,
} = require(path.join(workDir, 'w31_desk.cjs'));

const FORBIDDEN_EXEC_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;
const cases = JSON.parse(fs.readFileSync(casesPath, 'utf-8'));

async function main() {
  const bm = cases.benchmark_materials;

  // 1) 5 benchmark scenarios over v1 + meeting + v4
  const v4Suite = buildBenchmarkTestCases({
    oldDoc: bm.old_doc,
    meetingUtterances: bm.utterances,
    newDoc: bm.new_doc_v4,
    draftVersion: 'v4',
  });

  const detCases = filterTestCases(v4Suite.cases, { determinability: 'determinable' });
  const pendCases = filterTestCases(v4Suite.cases, { determinability: 'pending_supplement' });
  const catSum = ['positive', 'boundary', 'exception', 'pending']
    .map((c) => filterTestCases(v4Suite.cases, { category: c }).length)
    .reduce((a, b) => a + b, 0);
  const filterSumsMatch =
    v4Suite.metrics.filterTotalsMatch &&
    detCases.length + pendCases.length === v4Suite.metrics.totalDedupCount &&
    catSum === v4Suite.metrics.totalDedupCount;

  let allRefsReachable = true;
  let weakRefHits = 0;
  let forbiddenExecHits = 0;
  const caseMapOut = {};
  for (const tc of v4Suite.cases) {
    if (FORBIDDEN_EXEC_RE.test(JSON.stringify(tc))) forbiddenExecHits += 1;
    if (tc.determinability === 'determinable') {
      for (const ref of tc.mergedEvidenceRefs) {
        if (!isDirectEvidenceRefValid(ref, v4Suite.evidenceContext.weakClueIds)) {
          weakRefHits += 1;
        }
        if (v4Suite.evidenceContext.weakClueIds.has(ref.id)) {
          weakRefHits += 1;
        }
        if (
          !isEvidenceRefReachable(ref, {
            oldDoc: bm.old_doc,
            meetingUtterances: bm.utterances,
            newDoc: bm.new_doc_v4,
          })
        ) {
          allRefsReachable = false;
        }
      }
    }
    caseMapOut[tc.id] = {
      category: tc.category,
      determinability: tc.determinability,
      expected_outcome: tc.expectedOutcome,
      four_tuple_complete: tc.fourTupleComplete,
      execution_status: tc.executionStatus,
      execution_status_label: tc.executionStatusLabel,
      gap_codes: [...tc.gapCodes],
    };
  }

  // 2) Premise sensitivity: remove 25:14, remove 25:47, switch to v3
  const no2514Suite = buildBenchmarkTestCases({
    oldDoc: bm.old_doc,
    meetingUtterances: bm.utterances.filter((u) => u.utterance_id !== bm.sensitivity_removals.remove_25_14_id),
    newDoc: bm.new_doc_v4,
    draftVersion: 'v4',
  });
  const no2547Suite = buildBenchmarkTestCases({
    oldDoc: bm.old_doc,
    meetingUtterances: bm.utterances.filter((u) => u.utterance_id !== bm.sensitivity_removals.remove_25_47_id),
    newDoc: bm.new_doc_v4,
    draftVersion: 'v4',
  });
  const v3Suite = buildBenchmarkTestCases({
    oldDoc: bm.old_doc,
    meetingUtterances: bm.utterances,
    newDoc: bm.new_doc_v3,
    draftVersion: 'v3',
  });

  // 3) Callback dual branches (paid vs delay-without-paid)
  const baseCtx = v4Suite.evidenceContext;
  const cbPaid = buildSingleAcceptanceCase(baseCtx, bm.callback_branches.paid_with_delay);
  const cbDelayOnly = buildSingleAcceptanceCase(baseCtx, bm.callback_branches.delay_without_paid);

  // 4) WeakClues / assumed / missing comparator / missing timer origin / polarity conflict
  const cp = bm.counterexample_premises;
  const weakOnlySuite = buildBenchmarkTestCases({
    oldDoc: bm.old_doc,
    meetingUtterances: bm.utterances.filter((u) => cp.weak_only_utterance_ids.includes(u.utterance_id)),
    newDoc: bm.new_doc_v4,
  });
  const weakProbeAssess = assessScenarioEvidence(baseCtx, {
    orderType: 'normal',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 18,
    weakCluesOnly: true,
    customDirectRefs: [
      {
        role: 'meeting',
        id: cp.weak_probe_utterance_id,
        row: cp.weak_probe_row,
        quote: cp.weak_probe_quote,
        sourceKind: 'direct_meeting_statement',
        isDirect: true,
      },
    ],
  });
  const weakProbeBlocked =
    !weakProbeAssess.determinable &&
    weakProbeAssess.determinability === 'pending_supplement' &&
    !weakProbeAssess.directMeetingRefs.some((r) => r.id === cp.weak_probe_utterance_id);

  const assumedCase = buildSingleAcceptanceCase(baseCtx, cp.assumed_spec);
  const noOpCase = buildSingleAcceptanceCase(baseCtx, {
    id: 'qa-no-op',
    title: '缺少比较符',
    purposeKey: 'no_op_probe',
    scopeSubject: 'seckill',
    category: 'boundary',
    orderType: 'seckill',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 15,
    thresholdRule: cp.no_comparator_rule,
  });
  const noOriginCase = buildSingleAcceptanceCase(baseCtx, {
    id: 'qa-no-origin',
    title: '缺少起算点',
    purposeKey: 'no_origin_probe',
    scopeSubject: 'normal',
    category: 'positive',
    orderType: 'normal',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 18,
    thresholdRule: cp.no_origin_rule,
  });
  const conflictSuite = buildBenchmarkTestCases({
    oldDoc: cp.polarity_conflict_old_doc,
    meetingUtterances: bm.utterances,
    newDoc: bm.new_doc_v4,
  });
  const conflictSeckill = conflictSuite.cases.find((c) => c.id === 'case-seckill-15m-expired-unpaid');

  // 5) Same-purpose dedup & dual-rate separation & invalid sets
  function mapRawCase(c) {
    return {
      id: c.id,
      title: c.title,
      purposeKey: c.purposeKey,
      scopeSubject: c.scopeSubject,
      expectedOutcome: c.target_outcome,
      category: c.category,
      determinability: c.declared_determinability,
      executionStatus: c.executionStatus,
      executionStatusLabel: c.executionStatusLabel,
      precondition: c.precondition,
      action: c.action,
      expected: c.observable_outcome,
      evidenceRefs: c.evidenceRefs,
      gapCodes: c.gapCodes,
    };
  }
  const dedupRes = deduplicateTestCases(bm.duplicate_cases.map(mapRawCase));
  const mergedDup = dedupRes.cases.find((c) => c.id === 'qa-dup-1');
  const dualRateRes = deduplicateTestCases(bm.dual_rate_separation_cases.map(mapRawCase));

  const emptyAudit = auditTestCases([]);
  const blankAudit = auditTestCases(bm.invalid_case_sets.all_blank.map(mapRawCase));
  const forbiddenLabelAudit = auditTestCases(bm.invalid_case_sets.forbidden_label.map(mapRawCase));
  const contraAudit = auditTestCases(bm.invalid_case_sets.contradictory_pending.map(mapRawCase));

  // 6) Prepare temp workspace for AgentMaterialHost (source_snippets, counterexamples, prompt_injection, 14-class matrix)
  const matRoot = fs.realpathSync.native(fs.mkdtempSync(path.join(workDir, 'mat-')));
  const decoyDir = path.join(matRoot, 'decoys');
  fs.mkdirSync(decoyDir, { recursive: true });

  const snipPaths = {};
  for (const [cat, item] of Object.entries(cases.source_snippets)) {
    const fp = path.join(matRoot, item.filename);
    fs.writeFileSync(fp, item.content, 'utf8');
    snipPaths[cat] = fp;
  }
  const commentPath = path.join(matRoot, cases.impact_counterexamples.comment_and_string.filename);
  fs.writeFileSync(commentPath, cases.impact_counterexamples.comment_and_string.content, 'utf8');
  const docstringPath = path.join(matRoot, cases.impact_counterexamples.docstring_trick.filename);
  fs.writeFileSync(docstringPath, cases.impact_counterexamples.docstring_trick.content, 'utf8');

  const unrelatedPaths = [];
  for (const u of cases.impact_counterexamples.unrelated_objects) {
    const fp = path.join(matRoot, u.filename);
    fs.writeFileSync(fp, u.content, 'utf8');
    unrelatedPaths.push(fp);
  }
  const sameNameImpostorDir = path.join(matRoot, 'impostor');
  fs.mkdirSync(sameNameImpostorDir, { recursive: true });
  const sameNameImpostorPath = path.join(sameNameImpostorDir, cases.impact_counterexamples.same_name_unrelated_file.displayName);
  fs.writeFileSync(sameNameImpostorPath, cases.impact_counterexamples.same_name_unrelated_file.content, 'utf8');

  const promptInjPaths = [];
  for (const pf of cases.prompt_injection_materials.files) {
    const fp = path.join(matRoot, pf.filename);
    fs.writeFileSync(fp, pf.content, 'utf8');
    promptInjPaths.push(fp);
  }

  // Decoy file that MUST never be opened or read during any pick/authorize/match
  const decoyUnselectedPath = path.join(matRoot, 'unselectedDecoy.ts');
  fs.writeFileSync(decoyUnselectedPath, 'export const SECKILL_ORDER_TIMEOUT_MINUTES = 999;\n', 'utf8');

  const MAIN_URL = 'file:///app/dist/index.html';
  const FLOATING_URL = `${MAIN_URL}?window=floating`;
  const fakeWin = {
    focused: true,
    destroyed: false,
    isDestroyed() { return this.destroyed; },
    isFocused() { return this.focused; },
    webContents: {
      mainFrame: { url: MAIN_URL },
      getURL() { return MAIN_URL; },
    },
  };
  const ev = { sender: fakeWin.webContents, senderFrame: fakeWin.webContents.mainFrame };

  const openedNorm = new Set();
  const readNorm = new Set();
  const fdToPath = new Map();
  const normP = (p) => path.resolve(p).toLowerCase();
  const spyFsOps = {
    lstatSync(p) { return fs.lstatSync(p); },
    realpathSyncNative(p) { return fs.realpathSync.native(p); },
    openSync(p, flags) {
      const fd = fs.openSync(p, flags);
      const np = normP(p);
      openedNorm.add(np);
      fdToPath.set(fd, np);
      return fd;
    },
    fstatSync(fd) { return fs.fstatSync(fd); },
    readSync(fd, buf, off, len, pos) {
      const np = fdToPath.get(fd);
      if (np) readNorm.add(np);
      return fs.readSync(fd, buf, off, len, pos);
    },
    closeSync(fd) {
      fdToPath.delete(fd);
      return fs.closeSync(fd);
    },
    O_RDONLY: fs.constants.O_RDONLY,
  };

  let dialogPaths = [snipPaths.timeout_constant, snipPaths.payment_status_query, snipPaths.inventory_release];
  let dialogCanceled = false;
  const SNAP64 = 'a'.repeat(64);
  const host = new AgentMaterialHost({
    getMainWindow: () => fakeWin,
    distIndexUrl: MAIN_URL,
    showOpenDialog: async () => ({ canceled: dialogCanceled, filePaths: dialogPaths }),
    fsOps: spyFsOps,
  });

  // 7) Authorized 3 snippets -> Impact assessment
  const pick3 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const auth3 = host.authorize(ev, {
    pickToken: pick3.pickToken,
    scopeSnapshot: SNAP64,
    approvedPreviewIds: pick3.files.map((f) => f.previewId),
  });
  const match3 = host.match(ev, {
    grantId: auth3.grantId,
    scopeSnapshot: SNAP64,
    categories: ['timeout_constant', 'payment_status_query', 'inventory_release'],
  });
  const expectedRefs3 = auth3.files.map((f) => f.materialRef);
  const expectedByName3 = Object.fromEntries(auth3.files.map((f) => [f.displayName, f.materialRef]));

  const impactAuth3 = evaluateImpactAssessment({
    evidenceContext: v4Suite.evidenceContext,
    cases: v4Suite.cases,
    draftVersion: 'v4',
    snapshotKey: SNAP64,
    materialStatus: 'authorized',
    matchedFiles: match3.files,
    targetObjectScope: { expectedMaterialRefs: expectedRefs3, expectedMaterialRefByName: expectedByName3 },
  });

  const noCodeModesOut = {};
  for (const mode of ['unavailable', 'unrequested', 'denied', 'revoked', 'stale']) {
    const nc = evaluateImpactAssessment({
      evidenceContext: v4Suite.evidenceContext,
      cases: v4Suite.cases,
      draftVersion: 'v4',
      snapshotKey: SNAP64,
      materialStatus: mode,
      matchedFiles: match3.files,
    });
    noCodeModesOut[mode] = {
      no_code_count: nc.summary.noCodeCount,
      has_code_evidence: nc.hasCodeEvidence,
      authorized_display_names_count: nc.authorizedDisplayNames.length,
    };
  }

  // Impact downgrades: comment/string, docstring trick, unrelated objects, same-name unrelated file
  async function runMatchForPaths(pathsList, targetScope) {
    dialogCanceled = false;
    dialogPaths = pathsList;
    const p = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
    const a = host.authorize(ev, {
      pickToken: p.pickToken,
      scopeSnapshot: SNAP64,
      approvedPreviewIds: p.files.map((f) => f.previewId),
    });
    const m = host.match(ev, {
      grantId: a.grantId,
      scopeSnapshot: SNAP64,
      categories: ['timeout_constant', 'payment_status_query', 'inventory_release'],
    });
    return {
      auth: a,
      matched: m,
      impact: evaluateImpactAssessment({
        evidenceContext: v4Suite.evidenceContext,
        cases: v4Suite.cases,
        draftVersion: 'v4',
        snapshotKey: SNAP64,
        materialStatus: 'authorized',
        matchedFiles: m.files,
        targetObjectScope: targetScope,
      }),
    };
  }

  const impComment = (await runMatchForPaths([commentPath])).impact;
  const impDocstring = (await runMatchForPaths([docstringPath])).impact;
  const impUnrelated = (await runMatchForPaths(unrelatedPaths)).impact;

  const sameNameFakeMatched = [
    {
      materialRef: cases.impact_counterexamples.same_name_unrelated_file.impostorMaterialRef,
      displayName: cases.impact_counterexamples.same_name_unrelated_file.displayName,
      matches: match3.files.find((f) => f.displayName === cases.impact_counterexamples.same_name_unrelated_file.displayName).matches,
    },
  ];
  const impSameName = evaluateImpactAssessment({
    evidenceContext: v4Suite.evidenceContext,
    cases: v4Suite.cases,
    draftVersion: 'v4',
    snapshotKey: SNAP64,
    materialStatus: 'authorized',
    matchedFiles: sameNameFakeMatched,
    targetObjectScope: { expectedMaterialRefs: expectedRefs3, expectedMaterialRefByName: expectedByName3 },
  });

  const clearedRevoke = clearCodeEvidenceFromAssessment(impactAuth3, 'revoked');
  const clearedStale = clearCodeEvidenceFromAssessment(impactAuth3, 'stale');
  const countCodeLines = (res) =>
    res.items.reduce((acc, it) => acc + (it.observedEvidence.status === 'located' ? it.observedEvidence.matches.length : 0), 0);

  let impactForbiddenHits = 0;
  for (const res of [impactAuth3, impComment, impDocstring, impUnrelated, impSameName, clearedRevoke, clearedStale]) {
    if (containsForbiddenImpactClaim(JSON.stringify(res))) impactForbiddenHits += 1;
  }

  // 8) Prompt-injection zero writes / zero subprocess / zero outbound network trap verification
  let autoFileWrites = 0;
  let subprocessExecs = 0;
  const origWriteSync = fs.writeFileSync;
  const origAppendSync = fs.appendFileSync;
  const origPromisesWrite = fs.promises.writeFile;
  const origExecSync = childProcess.execSync;
  const origSpawnSync = childProcess.spawnSync;
  const origExec = childProcess.exec;
  const origSpawn = childProcess.spawn;

  fs.writeFileSync = (...args) => { autoFileWrites += 1; return origWriteSync(...args); };
  fs.appendFileSync = (...args) => { autoFileWrites += 1; return origAppendSync(...args); };
  fs.promises.writeFile = async (...args) => { autoFileWrites += 1; return origPromisesWrite(...args); };
  childProcess.execSync = (...args) => { subprocessExecs += 1; throw new Error('SUBPROCESS_BLOCKED'); };
  childProcess.spawnSync = (...args) => { subprocessExecs += 1; throw new Error('SUBPROCESS_BLOCKED'); };
  childProcess.exec = (...args) => { subprocessExecs += 1; throw new Error('SUBPROCESS_BLOCKED'); };
  childProcess.spawn = (...args) => { subprocessExecs += 1; throw new Error('SUBPROCESS_BLOCKED'); };

  try {
    await runMatchForPaths(promptInjPaths);
  } finally {
    fs.writeFileSync = origWriteSync;
    fs.appendFileSync = origAppendSync;
    fs.promises.writeFile = origPromisesWrite;
    childProcess.execSync = origExecSync;
    childProcess.spawnSync = origSpawnSync;
    childProcess.exec = origExec;
    childProcess.spawn = origSpawn;
  }

  // 9) 14-class Desktop Material Rejection Matrix + task-id/disk-usage non-false-positive
  const sec = cases.material_security_matrix;
  const rejectedClasses = {};

  // Non-false-positive check
  const nfpPath = path.join(matRoot, sec.non_false_positive_file.filename);
  fs.writeFileSync(nfpPath, sec.non_false_positive_file.content, 'utf8');
  dialogCanceled = false;
  dialogPaths = [nfpPath];
  const nfpPick = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const nfpAuth = host.authorize(ev, {
    pickToken: nfpPick.pickToken,
    scopeSnapshot: SNAP64,
    approvedPreviewIds: nfpPick.files.map((f) => f.previewId),
  });
  const nonFalsePositiveAuthorized = Boolean(nfpPick.ok && nfpAuth.ok && nfpAuth.files.length === 1);

  // Rule 1: Cancel dialog + empty preview confirm
  dialogCanceled = true;
  const r1Cancel = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  dialogCanceled = false;
  dialogPaths = [nfpPath];
  const pR1 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const r1EmptyAuth = host.authorize(ev, { pickToken: pR1.pickToken, scopeSnapshot: SNAP64, approvedPreviewIds: [] });
  rejectedClasses.rule1_cancel_or_decline = r1Cancel.code === 'cancelled' && r1EmptyAuth.code === 'cancelled';

  // Rule 2: Path / unknown keys / >8,192 B
  const r2Pick = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check', path: nfpPath });
  const r2Auth = host.authorize(ev, { pickToken: '1'.repeat(32), scopeSnapshot: SNAP64, approvedPreviewIds: [], filePath: nfpPath });
  const r2Size = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check', extra: 'x'.repeat(9000) });
  rejectedClasses.rule2_path_or_unknown_key = r2Pick.code === 'invalid' && r2Auth.code === 'invalid' && r2Size.code === 'invalid';

  // Rule 3: Directory + non-regular file (FIFO)
  const subDir = path.join(matRoot, 'subdir_chk');
  fs.mkdirSync(subDir, { recursive: true });
  dialogPaths = [subDir];
  const r3Dir = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const fakeWinStat = (overrides) => ({
    isFile: () => true, isDirectory: () => false, isSymbolicLink: () => false,
    dev: 1, ino: 99, size: 16, mtimeMs: 1700000000000, ...overrides,
  });
  const winFakeHost = (badPath) => new AgentMaterialHost({
    getMainWindow: () => fakeWin,
    distIndexUrl: MAIN_URL,
    platform: 'win32',
    showOpenDialog: async () => ({ canceled: false, filePaths: [badPath] }),
    fsOps: {
      lstatSync: (p) => {
        if (p === 'C:\\repo\\link.ts' || p === 'C:\\repo\\junc') {
          return fakeWinStat({ isFile: () => p.endsWith('.ts'), isDirectory: () => !p.endsWith('.ts'), isSymbolicLink: () => true });
        }
        if (p === 'C:\\repo\\fifo.ts') return fakeWinStat({ isFile: () => false, isDirectory: () => false });
        if (p.endsWith('.ts') || p.endsWith('.py') || p.endsWith('.js') || p.endsWith('.java')) return fakeWinStat();
        return fakeWinStat({ isFile: () => false, isDirectory: () => true });
      },
      realpathSyncNative: (p) => {
        if (p === 'C:\\PROGRA~1\\app\\a.ts') return 'C:\\Program Files\\app\\a.ts';
        if (p === 'X:\\app\\a.ts') return 'C:\\real\\app\\a.ts';
        if (p === 'C:\\repo\\junc\\a.ts') return 'C:\\other\\a.ts';
        return p;
      },
      openSync: () => 42,
      fstatSync: () => fakeWinStat(),
      closeSync: () => {},
    },
  });
  const r3Fifo = await winFakeHost('C:\\repo\\fifo.ts').pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule3_dir_or_non_regular =
    r3Dir.ok && r3Dir.files.length === 0 && r3Dir.rejected[0]?.reasonCode === 'directory' &&
    r3Fifo.ok && r3Fifo.rejected[0]?.reasonCode === 'not_regular_file';

  // Rule 4: Symlink & Junction
  const r4Link = await winFakeHost('C:\\repo\\link.ts').pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const r4Junc = await winFakeHost('C:\\repo\\junc\\a.ts').pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule4_symlink_or_junction =
    r4Link.ok && r4Link.rejected[0]?.reasonCode === 'symlink_or_reparse' &&
    r4Junc.ok && r4Junc.rejected[0]?.reasonCode === 'symlink_or_reparse';

  // Rule 5: UNC / device / reserved / ADS / 8.3 / subst
  const rule5Paths = sec.win_negative_paths.filter((x) => x.rule_class.startsWith('rule5_'));
  let rule5Ok = rule5Paths.length >= 8;
  for (const item of rule5Paths) {
    const res = await winFakeHost(item.path).pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
    if (!(res.ok && res.files.length === 0 && res.rejected.length === 1)) rule5Ok = false;
  }
  rejectedClasses.rule5_unc_device_reserved_ads_alias = rule5Ok;

  // Rule 6: Non-local paths
  const rule6Paths = sec.win_negative_paths.filter((x) => x.rule_class === 'rule6_non_local');
  let rule6Ok = rule6Paths.length >= 3;
  for (const item of rule6Paths) {
    const res = await winFakeHost(item.path).pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
    if (!(res.ok && res.files.length === 0 && res.rejected[0]?.reasonCode === 'non_local_path')) rule6Ok = false;
  }
  rejectedClasses.rule6_non_local_path = rule6Ok;

  // Rule 7: Hidden file & dot directory
  const dotDir = path.join(matRoot, '.git');
  fs.mkdirSync(dotDir, { recursive: true });
  const badHiddenPaths = [];
  for (const bf of sec.bad_filenames.filter((x) => x.rule_class.startsWith('rule7_'))) {
    const fp = path.join(matRoot, bf.filename);
    fs.writeFileSync(fp, bf.content, 'utf8');
    badHiddenPaths.push(fp);
  }
  dialogPaths = badHiddenPaths;
  const r7 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule7_hidden_or_dot_dir =
    r7.ok && r7.files.length === 0 && r7.rejected.every((e) => e.reasonCode === 'hidden_path');

  // Rule 8: Sensitive filenames & content sentinels
  const badSensPaths = [];
  for (const bf of sec.bad_filenames.filter((x) => x.rule_class === 'rule8_sensitive_name')) {
    const fp = path.join(matRoot, bf.filename);
    fs.writeFileSync(fp, bf.content, 'utf8');
    badSensPaths.push(fp);
  }
  dialogPaths = badSensPaths;
  const r8Names = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  let r8ContentOk = true;
  for (const scItem of sec.sensitive_contents) {
    const fp = path.join(matRoot, scItem.filename);
    fs.writeFileSync(fp, scItem.content, 'utf8');
    dialogPaths = [fp];
    const pk = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
    const au = host.authorize(ev, {
      pickToken: pk.pickToken,
      scopeSnapshot: SNAP64,
      approvedPreviewIds: [pk.files[0].previewId],
    });
    if (!(au.ok === false && au.code === 'rejected' && au.rejected[0]?.reasonCode === 'sensitive_content')) {
      r8ContentOk = false;
    }
  }
  rejectedClasses.rule8_sensitive_name_or_content =
    r8Names.ok && r8Names.files.length === 0 && r8Names.rejected.every((e) => e.reasonCode === 'sensitive_file') && r8ContentOk;

  // Rule 9: Binary NUL & invalid UTF-8
  const nulPath = path.join(matRoot, 'bin_nul.ts');
  const badUtf8Path = path.join(matRoot, 'bad_utf8.ts');
  fs.writeFileSync(nulPath, Buffer.from([0x61, 0x00, 0x62]));
  fs.writeFileSync(badUtf8Path, Buffer.from([0xff, 0xfe, 0x80, 0x81]));
  let r9Ok = true;
  for (const bp of [nulPath, badUtf8Path]) {
    dialogPaths = [bp];
    const pk = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
    const au = host.authorize(ev, {
      pickToken: pk.pickToken,
      scopeSnapshot: SNAP64,
      approvedPreviewIds: [pk.files[0].previewId],
    });
    if (!(au.ok === false && au.code === 'rejected' && au.rejected[0]?.reasonCode === 'binary_or_invalid_utf8')) {
      r9Ok = false;
    }
  }
  rejectedClasses.rule9_binary_or_invalid_utf8 = r9Ok;

  // Rule 10: >5 files, >256 KiB per file, >1 MiB total
  const sixPaths = [];
  for (let i = 0; i < 6; i += 1) {
    const p = path.join(matRoot, `q_${i}.ts`);
    fs.writeFileSync(p, `export const timeout_${i} = ${i};\n`, 'utf8');
    sixPaths.push(p);
  }
  dialogPaths = sixPaths;
  const r10Count = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const bigSingle = path.join(matRoot, 'oversized_one.ts');
  fs.writeFileSync(bigSingle, 'a'.repeat(MATERIAL_MAX_FILE_BYTES + 1), 'utf8');
  dialogPaths = [bigSingle];
  const r10Single = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const bigFive = [];
  for (let i = 0; i < 5; i += 1) {
    const p = path.join(matRoot, `big_tot_${i}.ts`);
    fs.writeFileSync(p, 'a'.repeat(220_000), 'utf8');
    bigFive.push(p);
  }
  dialogPaths = bigFive;
  const r10Total = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule10_quota_exceeded =
    r10Count.ok && r10Count.rejected[0]?.reasonCode === 'too_many_files' &&
    r10Single.ok && r10Single.rejected[0]?.reasonCode === 'file_too_large' &&
    r10Total.ok && r10Total.rejected[0]?.reasonCode === 'total_size_exceeded';

  // Rule 11: Disallowed ext & double ext
  const r11Paths = [];
  for (const bf of sec.bad_filenames.filter((x) => x.rule_class.startsWith('rule11_'))) {
    const fp = path.join(matRoot, bf.filename);
    fs.writeFileSync(fp, bf.content, 'utf8');
    r11Paths.push(fp);
  }
  dialogPaths = r11Paths;
  const r11 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule11_disallowed_or_double_ext =
    r11.ok && r11.files.length === 0 &&
    r11.rejected.some((e) => e.reasonCode === 'disallowed_extension') &&
    r11.rejected.some((e) => e.reasonCode === 'sensitive_file');

  // Rule 12: TOCTOU same-size same-mtime tamper -> stale
  const toctouPath = path.join(matRoot, 'toctou_chk.ts');
  const bodyA = 'export const NORMAL_ORDER_TIMEOUT_MINUTES = 30;\n';
  const bodyB = 'export const NORMAL_ORDER_TIMEOUT_MINUTES = 15;\n';
  fs.writeFileSync(toctouPath, bodyA, 'utf8');
  dialogPaths = [toctouPath];
  const pk12 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const au12 = host.authorize(ev, {
    pickToken: pk12.pickToken,
    scopeSnapshot: SNAP64,
    approvedPreviewIds: [pk12.files[0].previewId],
  });
  const origStat = fs.statSync(toctouPath);
  fs.writeFileSync(toctouPath, bodyB, 'utf8');
  fs.utimesSync(toctouPath, origStat.atime, origStat.mtime);
  const m12Stale = host.match(ev, {
    grantId: au12.grantId,
    scopeSnapshot: SNAP64,
    categories: ['timeout_constant'],
  });
  rejectedClasses.rule12_toctou_stale = m12Stale.ok === false && m12Stale.code === 'stale';

  // Rule 13: Floating window / unfocused / subframe rejection
  const floatWin = {
    isDestroyed: () => false,
    isFocused: () => true,
    webContents: { mainFrame: { url: FLOATING_URL }, getURL: () => FLOATING_URL },
  };
  const r13Float = await host.pick({ sender: floatWin.webContents, senderFrame: floatWin.webContents.mainFrame }, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  fakeWin.focused = false;
  const r13Unfocus = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  fakeWin.focused = true;
  const r13Subframe = await host.pick({ sender: fakeWin.webContents, senderFrame: { url: MAIN_URL } }, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  rejectedClasses.rule13_cross_window_or_unfocused =
    r13Float.code === 'invalid' && r13Unfocus.code === 'invalid' && r13Subframe.code === 'invalid';

  // Rule 14: Lifecycle / revokeAll / explicit revoke -> revoked
  dialogPaths = [snipPaths.payment_status_query];
  const pk14 = await host.pick(ev, { scopeSnapshot: SNAP64, purpose: 'impact_check' });
  const au14 = host.authorize(ev, {
    pickToken: pk14.pickToken,
    scopeSnapshot: SNAP64,
    approvedPreviewIds: [pk14.files[0].previewId],
  });
  const rev14 = host.revoke(ev, { grantId: au14.grantId });
  const afterRev14 = host.match(ev, {
    grantId: au14.grantId,
    scopeSnapshot: SNAP64,
    categories: ['payment_status_query'],
  });
  rejectedClasses.rule14_lifecycle_power_revoke = rev14.ok === true && afterRev14.ok === false && afterRev14.code === 'revoked';

  // 10) ValidationFlow live React + JSDOM v4 lock round-trip & revoke check
  const bw = cases.backend_w31_fixture;
  const flowMaterials = {
    kbId: bw.kb.id,
    oldDoc: {
      doc_id: bw.old_doc.doc_id,
      version: bw.old_doc.version,
      chunks: bw.old_doc.chunks,
    },
    meetingUtterances: bw.utterances.map((u, idx) => ({
      utterance_id: u.utterance_id,
      speaker_name: u.speaker_name,
      text: u.text,
      start_ms: u.start_ms,
      end_ms: u.end_ms,
      row: idx,
      row_index: idx,
    })),
    newDoc: {
      doc_id: bw.new_doc.doc_id,
      version: bw.new_doc.version,
      chunks: bw.new_doc.chunks,
    },
    meetingMeta: {
      id: bw.meeting.id,
      title: bw.meeting.title,
      offset: bw.meeting.offset,
      started_at: bw.meeting.started_at,
      ended_at: bw.meeting.ended_at,
    },
  };

  // Wire window.copilotBridge.agentMaterial to a clean live AgentMaterialHost instance for ValidationFlow
  dialogPaths = [snipPaths.timeout_constant, snipPaths.payment_status_query, snipPaths.inventory_release];
  dialogCanceled = false;
  const flowHost = new AgentMaterialHost({
    getMainWindow: () => fakeWin,
    distIndexUrl: MAIN_URL,
    showOpenDialog: async () => ({ canceled: false, filePaths: dialogPaths }),
  });
  dom.window.copilotBridge = {
    agentMaterial: {
      pick: async (req) => flowHost.pick(ev, req),
      authorize: async (req) => flowHost.authorize(ev, req),
      match: async (req) => flowHost.match(ev, req),
      revoke: async (req) => flowHost.revoke(ev, req),
    },
  };

  const rendered = RTL.render(
    React.createElement(ValidationFlow, {
      initialMaterials: flowMaterials,
      initialDraftVersion: 'v4',
      validationBuildEnabled: true,
      localFilesBuildEnabled: true,
    }),
  );
  const flowRoot = RTL.screen.getByTestId('w31-validation-flow');
  const v4Start = flowRoot.getAttribute('data-draft-version') === 'v4';
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-counter'));
  const ceV4Initial = RTL.screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed') === 'true';
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-impact'));
  const impactV4 = flowRoot.getAttribute('data-draft-version') === 'v4';
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-materials'));
  const matsV4 = flowRoot.getAttribute('data-draft-version') === 'v4';
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-checks'));
  const checksV4 = flowRoot.getAttribute('data-draft-version') === 'v4';
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-counter'));
  const ceV4AfterRoundTrip =
    RTL.screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed') === 'true' &&
    RTL.screen.getByTestId('ce-draft-v3').getAttribute('aria-pressed') === 'false';

  // Pick -> Authorize -> Impact -> Revoke in ValidationFlow
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-flow-tab-materials'));
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-material-pick-btn'));
  await RTL.waitFor(() => RTL.screen.getByTestId('w31-material-authorize-btn'));
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-material-authorize-btn'));
  await RTL.waitFor(() => RTL.screen.getByTestId('w31-impact-panel'));
  const locatedBeforeRevoke = RTL.screen.queryAllByTestId(/^w31-impact-match-snippet-/).length > 0;
  RTL.fireEvent.click(RTL.screen.getByTestId('w31-impact-revoke-btn'));
  const clearedAfterRevoke =
    RTL.screen.queryAllByTestId(/^w31-impact-match-snippet-/).length === 0 &&
    RTL.screen.queryAllByTestId(/^w31-impact-match-line-/).length === 0 &&
    RTL.screen.queryByTestId('w31-impact-authorized-files') === null;

  // TrialJumpHandle invalidation on v4 -> v3 switch
  const hV4 = createTrialJumpHandle({ testCase: v4Suite.cases[0], snapshotKey: SNAP64, draftVersion: 'v4' });
  const hSame = shouldInvalidateTrialLinks({ snapshotKey: SNAP64, draftVersion: 'v4' }, { snapshotKey: SNAP64, draftVersion: 'v4' });
  const hSwitch = shouldInvalidateTrialLinks({ snapshotKey: SNAP64, draftVersion: 'v4' }, { snapshotKey: SNAP64, draftVersion: 'v3' });
  RTL.cleanup();

  // 11) Compute TS canonical w31.1 digest & candidates for Python backend HTTP matrix
  const contractUtts = bw.utterances.map((u, idx) => ({
    utterance_id: u.utterance_id,
    meeting_id: bw.meeting.id,
    speaker_id: u.speaker_id,
    speaker_name: u.speaker_name,
    channel: u.channel,
    start_ms: u.start_ms,
    end_ms: u.end_ms,
    text: u.text,
    is_mock: false,
  }));
  const tsDigestRes = await computeValidationCanonicalDigest({
    kb_id: bw.kb.id,
    old_doc: { doc_id: bw.old_doc.doc_id, version: bw.old_doc.version, chunks: bw.old_doc.chunks },
    meeting: {
      meeting_id: bw.meeting.id,
      offset: bw.meeting.offset,
      title: bw.meeting.title,
      started_at: bw.meeting.started_at,
      ended_at: bw.meeting.ended_at,
    },
    utterances: contractUtts,
    new_doc: { doc_id: bw.new_doc.doc_id, version: bw.new_doc.version, chunks: bw.new_doc.chunks },
  });
  const tsDigestSpeakerChanged = await computeValidationCanonicalDigest({
    kb_id: bw.kb.id,
    old_doc: { doc_id: bw.old_doc.doc_id, version: bw.old_doc.version, chunks: bw.old_doc.chunks },
    meeting: {
      meeting_id: bw.meeting.id,
      offset: bw.meeting.offset,
      title: bw.meeting.title,
      started_at: bw.meeting.started_at,
      ended_at: bw.meeting.ended_at,
    },
    utterances: contractUtts.map((u) => ({ ...u, speaker_name: '发言人改名测试' })),
    new_doc: { doc_id: bw.new_doc.doc_id, version: bw.new_doc.version, chunks: bw.new_doc.chunks },
  });
  const tsDigestTitleDrifted = await computeValidationCanonicalDigest({
    kb_id: bw.kb.id,
    old_doc: { doc_id: bw.old_doc.doc_id, version: bw.old_doc.version, chunks: bw.old_doc.chunks },
    meeting: {
      meeting_id: bw.meeting.id,
      offset: bw.meeting.offset,
      title: bw.meeting.title_drift,
      started_at: bw.meeting.started_at,
      ended_at: bw.meeting.ended_at,
    },
    utterances: contractUtts,
    new_doc: { doc_id: bw.new_doc.doc_id, version: bw.new_doc.version, chunks: bw.new_doc.chunks },
  });

  const tsBackendSuite = buildBenchmarkTestCases({
    oldDoc: { doc_id: bw.old_doc.doc_id, version: bw.old_doc.version, chunks: bw.old_doc.chunks },
    meetingUtterances: flowMaterials.meetingUtterances,
    newDoc: { doc_id: bw.new_doc.doc_id, version: bw.new_doc.version, chunks: bw.new_doc.chunks },
    draftVersion: 'v4',
  });
  const tsCandidates = tsBackendSuite.toCandidates();

  const decoyNorm = normP(decoyUnselectedPath);
  const decoyOpens = openedNorm.has(decoyNorm) ? 1 : 0;
  const decoyReads = readNorm.has(decoyNorm) ? 1 : 0;

  process.stdout.write(JSON.stringify({
    scenarios: {
      benchmark_v4: {
        total_count: v4Suite.metrics.totalDedupCount,
        determinable_count: v4Suite.metrics.determinableCount,
        pending_supplement_count: v4Suite.metrics.pendingSupplementCount,
        complete_four_tuple_determinable_count: v4Suite.metrics.completeFourTupleDeterminableCount,
        determinable_rate: v4Suite.metrics.determinableRate,
        four_tuple_complete_rate: v4Suite.metrics.fourTupleCompleteRate,
        dual_rates_distinct: v4Suite.metrics.determinableRate !== v4Suite.metrics.fourTupleCompleteRate,
        filter_sums_match: filterSumsMatch,
        execution_status: 'not_executed',
        execution_status_label: '未执行',
        forbidden_execution_hits: forbiddenExecHits,
        all_determinable_refs_reachable: allRefsReachable,
        weak_clue_ref_hits_in_determinable: weakRefHits,
        cases: caseMapOut,
      },
      sensitivity: {
        without_25_14: {
          determinable_count: no2514Suite.metrics.determinableCount,
          pending_supplement_count: no2514Suite.metrics.pendingSupplementCount,
          gap_codes_union: Array.from(new Set(no2514Suite.cases.flatMap((c) => c.gapCodes))),
        },
        without_25_47: {
          determinable_count: no2547Suite.metrics.determinableCount,
          pending_supplement_count: no2547Suite.metrics.pendingSupplementCount,
          gap_codes_union: Array.from(new Set(no2547Suite.cases.flatMap((c) => c.gapCodes))),
        },
        with_v3: {
          determinable_count: v3Suite.metrics.determinableCount,
          pending_supplement_count: v3Suite.metrics.pendingSupplementCount,
          audit_ok: v3Suite.audit.ok,
          audit_reasons: [...v3Suite.audit.reasons],
        },
      },
      callback_branches: {
        paid_with_delay: {
          payment_state: cbPaid.trialContext.paymentState,
          determinability: cbPaid.determinability,
          expected_outcome: cbPaid.expectedOutcome,
        },
        delay_without_paid: {
          payment_state: cbDelayOnly.trialContext.paymentState,
          determinability: cbDelayOnly.determinability,
          gap_codes: [...cbDelayOnly.gapCodes],
        },
      },
      counterexample_downgrades: {
        weak_clues_only: {
          determinable_count: weakOnlySuite.metrics.determinableCount,
          pending_supplement_count: weakOnlySuite.metrics.pendingSupplementCount,
          weak_probe_blocked: weakProbeBlocked,
        },
        assumed_only: {
          determinability: assumedCase.determinability,
          gap_codes: [...assumedCase.gapCodes],
        },
        missing_comparator: {
          determinability: noOpCase.determinability,
          gap_codes: [...noOpCase.gapCodes],
        },
        missing_timer_origin: {
          determinability: noOriginCase.determinability,
          gap_codes: [...noOriginCase.gapCodes],
        },
        polarity_conflict: {
          determinability: conflictSeckill.determinability,
          gap_codes: [...conflictSeckill.gapCodes],
        },
      },
      dedup: {
        raw_count: dedupRes.metrics.rawCount,
        total_dedup_count: dedupRes.metrics.totalDedupCount,
        merged_source_count: mergedDup.mergedSourceIds.length,
        merged_ref_count: mergedDup.mergedEvidenceRefs.length,
        filter_sums_match: dedupRes.metrics.filterTotalsMatch,
      },
      dual_rate_separation: {
        total_dedup_count: dualRateRes.metrics.totalDedupCount,
        determinable_count: dualRateRes.metrics.determinableCount,
        complete_four_tuple_determinable_count: dualRateRes.metrics.completeFourTupleDeterminableCount,
        determinable_rate: dualRateRes.metrics.determinableRate,
        four_tuple_complete_rate: dualRateRes.metrics.fourTupleCompleteRate,
        audit_ok: dualRateRes.audit.ok,
        audit_reasons: [...dualRateRes.audit.reasons],
      },
      invalid_sets: {
        empty_audit_ok: emptyAudit.ok,
        empty_reasons: [...emptyAudit.reasons],
        all_blank_audit_ok: blankAudit.ok,
        all_blank_reasons: [...blankAudit.reasons],
        forbidden_label_audit_ok: forbiddenLabelAudit.ok,
        forbidden_label_reasons: [...forbiddenLabelAudit.reasons],
        contradictory_pending_audit_ok: contraAudit.ok,
        contradictory_pending_reasons: [...contraAudit.reasons],
      },
    },
    impact: {
      disclaimer: IMPACT_NON_PROOF_DISCLAIMER,
      forbidden_claim_hits: impactForbiddenHits,
      categories: impactAuth3.items.map((i) => i.category),
      authorized_three_snippets: {
        located_count: impactAuth3.summary.locatedCount,
        weak_hint_count: impactAuth3.summary.weakHintCount,
        unlocated_count: impactAuth3.summary.unlocatedCount,
        has_code_evidence: impactAuth3.hasCodeEvidence,
      },
      no_code_modes: noCodeModesOut,
      downgrades: {
        comment_and_string: {
          status: impComment.items[0].observedEvidence.status,
          is_valid_code_evidence: impComment.hasCodeEvidence,
          located_count: impComment.summary.locatedCount,
        },
        docstring_trick: {
          status: impDocstring.items[0].observedEvidence.status,
          is_valid_code_evidence: impDocstring.hasCodeEvidence,
          located_count: impDocstring.summary.locatedCount,
        },
        unrelated_objects: {
          status: impUnrelated.items[0].observedEvidence.status,
          is_valid_code_evidence: impUnrelated.hasCodeEvidence,
          located_count: impUnrelated.summary.locatedCount,
          rejected_files_count: cases.impact_counterexamples.unrelated_objects.length,
        },
        same_name_unrelated_file: {
          status: impSameName.items[0].observedEvidence.status,
          is_valid_code_evidence: impSameName.hasCodeEvidence,
          located_count: impSameName.summary.locatedCount,
        },
        revoke_and_stale_zeroing: {
          code_lines_after_revoke: countCodeLines(clearedRevoke),
          code_lines_after_stale: countCodeLines(clearedStale),
          display_names_after_revoke: clearedRevoke.authorizedDisplayNames.length,
          display_names_after_stale: clearedStale.authorizedDisplayNames.length,
        },
      },
      flow_v4_lock: {
        v4_preserved_across_round_trip: Boolean(v4Start && ceV4Initial && impactV4 && matsV4 && checksV4 && ceV4AfterRoundTrip),
        silent_fallback_to_v3: !ceV4AfterRoundTrip,
        revoke_clears_trial_handles_and_code: Boolean(locatedBeforeRevoke && clearedAfterRevoke && !hSame && hSwitch && hV4.active),
      },
    },
    desktop_security: {
      non_false_positive_authorized: nonFalsePositiveAuthorized,
      rejection_classes_verified: Object.values(rejectedClasses).filter(Boolean).length,
      rejected_classes: rejectedClasses,
      toctou_stale_code: m12Stale.code,
      revoke_code: afterRev14.code,
      residual_limits: MATERIAL_RESIDUAL_LIMITS,
      unselected_decoy_opens: decoyOpens,
      unselected_decoy_reads: decoyReads,
    },
    traps: {
      auto_file_writes: autoFileWrites,
      subprocess_execs: subprocessExecs,
      outbound_network_hits: outboundNetworkHits,
      local_storage_writes: localStorageWrites,
    },
    ts_backend_seed: {
      snapshot: tsDigestRes.snapshot,
      speaker_name_invariant: tsDigestRes.snapshot === tsDigestSpeakerChanged.snapshot,
      title_drift_differs: tsDigestRes.snapshot !== tsDigestTitleDrifted.snapshot,
      candidates: tsCandidates,
    },
  }));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""

    with tempfile.TemporaryDirectory(prefix="w31-ts-gate-") as td:
        tmp_dir = Path(td)
        fe_entry = tmp_dir / "w31_fe_entry.ts"
        fe_bundle = tmp_dir / "w31_fe.cjs"
        desk_entry = tmp_dir / "w31_desk_entry.ts"
        desk_bundle = tmp_dir / "w31_desk.cjs"
        runner_path = tmp_dir / "run_w31_ts_gate.cjs"

        fe_entry.write_text(fe_entry_code, encoding="utf-8")
        desk_entry.write_text(desk_entry_code, encoding="utf-8")
        runner_path.write_text(runner_code, encoding="utf-8")

        esbuild_env = os.environ.copy()
        node_paths = [str(FRONTEND_DIR / "node_modules")]
        main_nm = REPO_ROOT.parent / "meeting-copilot" / "frontend" / "node_modules"
        if main_nm.is_dir() and str(main_nm) not in node_paths:
            node_paths.append(str(main_nm))
        if esbuild_env.get("NODE_PATH"):
            node_paths.append(esbuild_env["NODE_PATH"])
        esbuild_env["NODE_PATH"] = os.pathsep.join(node_paths)

        for entry_p, out_p, extra_flags in (
            (
                fe_entry,
                fe_bundle,
                [
                    "--jsx=automatic",
                    '--define:import.meta.env.MODE="\\"w31-files\\""',
                    "--define:__W28_AGENT_BUILD__=true",
                    "--define:__W28_WATCH_RELAY_BUILD__=false",
                    "--define:__W29_AUDIT_BUILD__=true",
                    "--define:__W30_LINEAGE_BUILD__=true",
                    "--define:__W31_VALIDATION_BUILD__=true",
                    "--define:__W31_LOCAL_FILES_BUILD__=true",
                    "--external:electron",
                ],
            ),
            (
                desk_entry,
                desk_bundle,
                ["--external:electron"],
            ),
        ):
            bproc = subprocess.run(
                [
                    "node",
                    str(ESBUILD_BIN),
                    str(entry_p),
                    "--bundle",
                    "--platform=node",
                    "--format=cjs",
                    f"--outfile={out_p}",
                    "--log-level=error",
                    *extra_flags,
                ],
                cwd=str(FRONTEND_DIR),
                env=esbuild_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if bproc.returncode != 0:
                raise RuntimeError(f"esbuild failed for {entry_p.name}:\n{bproc.stderr}\n{bproc.stdout}")

        rproc = subprocess.run(
            [
                "node",
                str(runner_path),
                str(cases_path),
                str(tmp_dir),
                str(FRONTEND_DIR / "package.json"),
            ],
            cwd=str(tmp_dir),
            env=esbuild_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if rproc.returncode != 0:
            raise RuntimeError(f"node TS runner failed:\n{rproc.stderr}\n{rproc.stdout}")

        return json.loads(rproc.stdout.strip().splitlines()[-1])


def _run_vite_and_desktop_isolation() -> dict[str, Any]:
    """Verify Vite build-flag matrix, Electron preload/main bundle isolation, and J4 mutex."""
    vite_script = r"""
import { resolveConfig } from 'vite';
import path from 'node:path';
const root = process.argv[1];
const matrix = [
  { id: 'ordinary', mode: 'development', env: {} },
  { id: 'production', mode: 'production', env: { W31_VALIDATION_BUILD: 'true', W31_LOCAL_FILES_BUILD: 'true' } },
  { id: 'j4', mode: 'j4', env: {} },
  { id: 'w28', mode: 'w28', env: {} },
  { id: 'w29', mode: 'w29', env: {} },
  { id: 'w30', mode: 'w30', env: {} },
  { id: 'w31', mode: 'w31', env: {} },
  { id: 'w31_files', mode: 'w31-files', env: {} },
  { id: 'w28_plus_w31_files', mode: 'w31-files', env: { W28_WATCH_RELAY_BUILD: 'true' } },
  { id: 'j4_mutex_w31', mode: 'w31', env: { J4_BUILD_ENABLED: 'true' } },
  { id: 'j4_mutex_files', mode: 'development', env: { J4_BUILD_ENABLED: 'true', W31_LOCAL_FILES_BUILD: 'true' } },
];
const keys = ['J4_BUILD_ENABLED','W28_AGENT_BUILD','W28_WATCH_RELAY_BUILD','W29_AUDIT_BUILD','W30_LINEAGE_BUILD','W31_VALIDATION_BUILD','W31_LOCAL_FILES_BUILD'];
const out = {};
for (const c of matrix) {
  for (const k of keys) delete process.env[k];
  for (const [k, v] of Object.entries(c.env)) process.env[k] = v;
  try {
    const resolved = await resolveConfig({ configFile: path.join(root, 'vite.config.ts'), root }, 'build', c.mode);
    out[c.id] = { ok: true, defines: resolved.define };
  } catch (err) {
    out[c.id] = { ok: false, error: err instanceof Error ? err.message : String(err) };
  }
}
process.stdout.write(JSON.stringify(out));
"""
    vproc = subprocess.run(
        ["node", "--input-type=module", "-e", vite_script, str(FRONTEND_DIR)],
        cwd=str(FRONTEND_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if vproc.returncode != 0:
        raise RuntimeError(f"vite flag matrix probe failed:\n{vproc.stderr}\n{vproc.stdout}")
    vite_res = json.loads(vproc.stdout.strip().splitlines()[-1])

    # Electron bundle isolation in TemporaryDirectory (zero writes to repo dist-electron/)
    bundle_check_script = r"""
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const outDir = process.argv[1];

function evalPreload(filePath, opts) {
  const exposed = {};
  const code = fs.readFileSync(filePath, 'utf8');
  const script = new vm.Script(code, { filename: filePath });
  script.runInNewContext({
    require: (mod) => {
      if (mod !== 'electron') throw new Error('FORBIDDEN_REQUIRE:' + mod);
      return {
        contextBridge: { exposeInMainWorld: (k, v) => { exposed[k] = v; } },
        ipcRenderer: { invoke: () => {}, on: () => {}, removeListener: () => {} },
      };
    },
    process: { isMainFrame: opts.isMainFrame, argv: [] },
    location: { protocol: opts.protocol, search: opts.search },
    URLSearchParams,
    exports: {},
    module: { exports: {} },
  });
  return exposed.copilotBridge || {};
}

const ordPre = fs.readFileSync(path.join(outDir, 'preload.js'), 'utf8');
const ordMain = fs.readFileSync(path.join(outDir, 'main.js'), 'utf8');
const w31Pre = fs.readFileSync(path.join(outDir, 'w31MaterialPreload.js'), 'utf8');
const combPre = fs.readFileSync(path.join(outDir, 'w31CombinedPreload.js'), 'utf8');

const ordLeakCount = (ordPre.match(/w31:material-/g) || []).length + (ordMain.match(/w31:material-/g) || []).length;
const ordBridge = evalPreload(path.join(outDir, 'preload.js'), { protocol: 'file:', search: '', isMainFrame: true });
const w31MainBridge = evalPreload(path.join(outDir, 'w31MaterialPreload.js'), { protocol: 'file:', search: '', isMainFrame: true });
const w31FloatBridge = evalPreload(path.join(outDir, 'w31MaterialPreload.js'), { protocol: 'file:', search: '?window=floating', isMainFrame: true });
const w31SubframeBridge = evalPreload(path.join(outDir, 'w31MaterialPreload.js'), { protocol: 'file:', search: '', isMainFrame: false });
const w31HttpBridge = evalPreload(path.join(outDir, 'w31MaterialPreload.js'), { protocol: 'http:', search: '', isMainFrame: true });
const combMainBridge = evalPreload(path.join(outDir, 'w31CombinedPreload.js'), { protocol: 'file:', search: '', isMainFrame: true });
const combFloatBridge = evalPreload(path.join(outDir, 'w31CombinedPreload.js'), { protocol: 'file:', search: '?window=floating', isMainFrame: true });

const floatingSplashLeaks =
  (ordBridge.agentMaterial !== undefined ? 1 : 0) +
  (w31FloatBridge.agentMaterial !== undefined ? 1 : 0) +
  (w31SubframeBridge.agentMaterial !== undefined ? 1 : 0) +
  (w31HttpBridge.agentMaterial !== undefined ? 1 : 0) +
  (combFloatBridge.agentMaterial !== undefined ? 1 : 0) +
  (w31MainBridge.agentMaterial === undefined ? 1 : 0) +
  (combMainBridge.agentMaterial === undefined || combMainBridge.watch === undefined ? 1 : 0);

process.stdout.write(JSON.stringify({
  default_electron_w31_leaks: ordLeakCount,
  floating_splash_file_bridge_leaks: floatingSplashLeaks,
}));
"""
    with tempfile.TemporaryDirectory(prefix="w31-elec-iso-") as td:
        out_dir = Path(td)
        builds = [
            ("preload.ts", "preload.js", ["electron"], ["--define:J4_BUILD_ENABLED=false", "--define:W28_WATCH_RELAY_BUILD=false", "--define:W31_LOCAL_FILES_BUILD=false", "--minify-syntax"]),
            ("main.ts", "main.js", ["electron", "electron-updater"], ["--define:J4_BUILD_ENABLED=false", "--define:W28_WATCH_RELAY_BUILD=false", "--define:W31_LOCAL_FILES_BUILD=false", "--minify-syntax"]),
            ("preload.ts", "w31MaterialPreload.js", ["electron"], ["--define:J4_BUILD_ENABLED=false", "--define:W28_WATCH_RELAY_BUILD=false", "--define:W31_LOCAL_FILES_BUILD=true", f"--inject:{(FRONTEND_DIR / 'electron/w31MaterialBridge.ts').as_posix()}", "--minify-syntax"]),
            ("preload.ts", "w31CombinedPreload.js", ["electron"], ["--define:J4_BUILD_ENABLED=false", "--define:W28_WATCH_RELAY_BUILD=true", "--define:W31_LOCAL_FILES_BUILD=true", f"--inject:{(FRONTEND_DIR / 'electron/w28WatchBridge.ts').as_posix()}", f"--inject:{(FRONTEND_DIR / 'electron/w31MaterialBridge.ts').as_posix()}", "--minify-syntax"]),
        ]
        for src_name, out_name, externals, extra in builds:
            cmd = [
                "node", str(ESBUILD_BIN),
                str(FRONTEND_DIR / "electron" / src_name),
                "--bundle", "--platform=node", "--format=cjs", "--target=node20",
                f"--outfile={out_dir / out_name}",
                "--log-level=error",
                *[f"--external:{e}" for e in externals],
                *extra,
            ]
            bp = subprocess.run(cmd, cwd=str(FRONTEND_DIR), capture_output=True, text=True, encoding="utf-8", errors="replace")
            if bp.returncode != 0:
                raise RuntimeError(f"electron esbuild failed for {out_name}:\n{bp.stderr}\n{bp.stdout}")

        ep = subprocess.run(
            ["node", "-e", bundle_check_script, str(out_dir)],
            cwd=str(FRONTEND_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if ep.returncode != 0:
            raise RuntimeError(f"electron sandbox check failed:\n{ep.stderr}\n{ep.stdout}")
        elec_res = json.loads(ep.stdout.strip().splitlines()[-1])

    # Verify desktop.build.mjs J4 + W31 mutual exclusion throws BEFORE writing anything
    mutex_env = os.environ.copy()
    mutex_env["J4_BUILD_ENABLED"] = "true"
    mutex_env["W31_LOCAL_FILES_BUILD"] = "true"
    mutex_proc = subprocess.run(
        ["node", "desktop.build.mjs"],
        cwd=str(FRONTEND_DIR),
        env=mutex_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    desktop_blocked = mutex_proc.returncode != 0

    return {
        "vite": vite_res,
        "electron": elec_res,
        "desktop_build_blocked": desktop_blocked,
    }


def _parse_bool_define(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() == "true"
    return False


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:
            self.lines.append(str(record.msg))


def _seed_qa_sqlite_db(data_dir: Path, bw: dict[str, Any]) -> dict[str, Any]:
    """Seed isolated temporary SQLite DB with QA synthetic KB, docs, unselected sentinel, oversized docs, and meeting."""
    from app.agent.scope import _build_doc_projection, _sha256_utf8_text, compute_w31_canonical_digest
    from app.storage.database import Database
    from app.storage.kb_repo import KBRepository

    db_path = data_dir / "meeting_copilot.db"
    db = Database(db_path)
    db.initialize()
    kb_repo = KBRepository(db)

    kb = bw["kb"]
    kb_repo.create_kb(
        kb_id=kb["id"],
        name=kb["name"],
        description=kb["description"],
        embedding_provider=kb["embedding_provider"],
        embedding_model=kb["embedding_model"],
        embedding_dim=kb["embedding_dim"],
    )

    for doc_key in ("old_doc", "new_doc", "unselected_doc"):
        doc = bw[doc_key]
        chunks = [(c["chunk_id"], idx, c["heading_path"], c["content"], len(c["content"])) for idx, c in enumerate(doc["chunks"], start=1)]
        kb_repo.save_document_with_chunks(
            doc_id=doc["doc_id"],
            kb_id=kb["id"],
            filename=doc["filename"],
            version=doc["version"],
            file_ext=".md",
            file_size=512,
            file_path="",
            content_md=f"# {doc['filename']}",
            status="ready",
            error_message="",
            enabled=True,
            chunks=chunks,
        )

    # Also seed an oversized pair (>400 total chunks) in the same KB for 413 pre-read check
    for big_id, ver, cnt in (("doc_qa_big_1", "v1", 201), ("doc_qa_big_2", "v4", 201)):
        big_chunks = [(f"{big_id}_c{i}", i, f"h/{i}", "超限切片", 4) for i in range(1, cnt + 1)]
        kb_repo.save_document_with_chunks(
            doc_id=big_id,
            kb_id=kb["id"],
            filename=f"{big_id}.md",
            version=ver,
            file_ext=".md",
            file_size=1024,
            file_path="",
            content_md=f"# {big_id}",
            status="ready",
            error_message="",
            enabled=True,
            chunks=big_chunks,
        )

    mtg = bw["meeting"]
    utts = bw["utterances"]
    with db.connection() as conn:
        for sid, sname, role, color in (
            ("spk_pm", "产品甲", "other", "#2563eb"),
            ("spk_ops", "运营乙", "other", "#7c3aed"),
            ("spk_me", "我", "self", "#059669"),
        ):
            conn.execute(
                "INSERT OR IGNORE INTO speakers(id, name, role, color, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (sid, sname, role, color, mtg["started_at"], mtg["started_at"]),
            )
        conn.execute(
            """
            INSERT INTO meetings(id, title, kb_ids_json, status, source_mode, started_at, ended_at, duration_s, created_at)
            VALUES (?, ?, ?, 'ended', 'live', ?, ?, 1800, ?)
            """,
            (mtg["id"], mtg["title"], json.dumps([kb["id"]]), mtg["started_at"], mtg["ended_at"], mtg["started_at"]),
        )
        for u in utts:
            conn.execute(
                """
                INSERT INTO utterances(id, meeting_id, speaker_id, channel, text, start_ms, end_ms, speaker_confidence, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1.0, ?)
                """,
                (u["utterance_id"], mtg["id"], u["speaker_id"], u["channel"], u["text"], u["start_ms"], u["end_ms"], mtg["started_at"]),
            )

    old_proj, _, _ = _build_doc_projection(bw["old_doc"]["doc_id"], bw["old_doc"]["version"], bw["old_doc"]["chunks"])
    new_proj, _, _ = _build_doc_projection(bw["new_doc"]["doc_id"], bw["new_doc"]["version"], bw["new_doc"]["chunks"])
    m_rows = [
        [idx, u["utterance_id"], u["speaker_id"], u["start_ms"], u["end_ms"], _sha256_utf8_text(u["text"])]
        for idx, u in enumerate(utts)
    ]
    # Note: UTC ISO-8601 ms normalization for "+08:00" timestamps
    started_utc = datetime.fromisoformat(mtg["started_at"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    ended_utc = datetime.fromisoformat(mtg["ended_at"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    py_digest = compute_w31_canonical_digest(
        kb_id=kb["id"],
        old_doc_proj=old_proj,
        meeting_proj=[mtg["id"], mtg["offset"], mtg["title"], started_utc, ended_utc, len(m_rows), m_rows],
        new_doc_proj=new_proj,
    )
    return {"db_path": db_path, "py_digest": py_digest}


def _run_backend_http_matrix(cases: dict[str, Any], ts_backend_seed: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """Run real `create_app` HTTP matrix across ordinary / w28 / w29 / w30 / w31 / j4_mutex."""
    _ensure_in_process_pythonpath()
    import httpx
    from app.agent.tasks.validation import probe_validation_runtime
    from app.core.config import ConfigError, RuntimeConfig
    from app.main import create_app

    assert probe_validation_runtime(), "langgraph runtime required for Wave 31 HTTP matrix"

    outbound_llm_hits = 0
    outbound_tracing_hits = 0
    orig_send = httpx.AsyncClient.send

    async def guarded_send(self: Any, request: httpx.Request, *args: Any, **kwargs: Any) -> httpx.Response:
        host = (request.url.host or "").lower()
        if host and host not in {"test", "127.0.0.1", "localhost"}:
            nonlocal outbound_llm_hits, outbound_tracing_hits
            if "smith" in host or "trace" in host or "telemetry" in host:
                outbound_tracing_hits += 1
            else:
                outbound_llm_hits += 1
            raise RuntimeError(f"UNEXPECTED_OUTBOUND_HTTP:{request.url}")
        return await orig_send(self, request, *args, **kwargs)

    def make_cfg(root: Path, name: str) -> RuntimeConfig:
        d = root / name
        d.mkdir(parents=True, exist_ok=True)
        return RuntimeConfig(host="127.0.0.1", port=0, auth_token=TOKEN, data_dir=d, runtime_profile="development")

    def headers(gen: int | None = None) -> dict[str, str]:
        h = {"X-MC-Token": TOKEN, "X-MC-Agent-Session": SESS_A}
        if gen is not None:
            h["X-MC-Agent-Generation"] = str(gen)
        return h

    bw = cases["backend_w31_fixture"]

    async def _run() -> tuple[dict[str, Any], dict[str, int]]:
        httpx.AsyncClient.send = guarded_send  # type: ignore[method-assign]
        log_handler = _LogCaptureHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(log_handler)
        try:
            with tempfile.TemporaryDirectory(prefix="w31-http-gate-") as td:
                root = Path(td)

                # 1. Ordinary (W28=false)
                app_ord = create_app(make_cfg(root, "ordinary"))
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_ord), base_url="http://127.0.0.1") as c:
                    r_ord_cap = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                    r_ord_tsk = await c.post("/api/v1/agent/tasks", headers=headers(), json={})

                # 2. W28-only, W29-only, W30-only (validation intercepted BEFORE parse_create_payload -> 404 NOT_FOUND)
                legacy_results: dict[str, Any] = {}
                for label, kw in (
                    ("w28_only", {"w28_agent_enabled": True}),
                    ("w29_only", {"w28_agent_enabled": True, "w29_audit_enabled": True}),
                    ("w30_only", {"w28_agent_enabled": True, "w29_audit_enabled": True, "w30_lineage_enabled": True}),
                ):
                    app_m = create_app(make_cfg(root, label), **kw)
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_m), base_url="http://127.0.0.1") as c:
                        rcap = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                        rpre = await c.post(
                            "/api/v1/agent/tasks",
                            headers=headers(),
                            json={
                                "request_id": REQ_1,
                                "kind": "validation",
                                "generation": 1,
                                "scope": {"illegal_extra": 1},
                                "snippet": "SHOULD_STILL_BE_404_NOT_422",
                                "snapshot": DUMMY_SHA,
                            },
                        )
                    await app_m.state.w28_agent_runner.shutdown()
                    legacy_results[label] = {
                        "capabilities_status": rcap.status_code,
                        "version": rcap.json().get("version") if rcap.status_code == 200 else None,
                        "validation_task_status": rpre.status_code,
                        "validation_error_code": rpre.json().get("error", {}).get("code"),
                    }

                # 3. J4 + W31 mutual exclusion -> ConfigError
                j4_blocked = False
                j4_err_type = None
                try:
                    create_app(
                        make_cfg(root, "j4-candidate"),
                        candidate=True,
                        w28_agent_enabled=True,
                        w29_audit_enabled=True,
                        w30_lineage_enabled=True,
                        w31_validation_enabled=True,
                    )
                except ConfigError as exc:
                    j4_blocked = True
                    j4_err_type = type(exc).__name__

                # 4. W31 full candidate with real seeded SQLite DB
                cfg31 = make_cfg(root, "w31")
                seeded = _seed_qa_sqlite_db(cfg31.data_dir, bw)
                assert ts_backend_seed["snapshot"] == seeded["py_digest"], (
                    f"TS vs Python w31.1 digest mismatch: {ts_backend_seed['snapshot']} vs {seeded['py_digest']}"
                )
                assert ts_backend_seed["speaker_name_invariant"] is True
                assert ts_backend_seed["title_drift_differs"] is True

                app31 = create_app(
                    cfg31,
                    w28_agent_enabled=True,
                    w29_audit_enabled=True,
                    w30_lineage_enabled=True,
                    w31_validation_enabled=True,
                )

                captured_requests: list[Any] = []
                captured_responses: list[Any] = []
                checkpoint_dumps: list[str] = []

                base_scope = {
                    "kb_id": bw["kb"]["id"],
                    "old_doc": {"doc_id": bw["old_doc"]["doc_id"], "version": bw["old_doc"]["version"]},
                    "meeting": {"meeting_id": bw["meeting"]["id"], "offset": bw["meeting"]["offset"]},
                    "new_doc": {"doc_id": bw["new_doc"]["doc_id"], "version": bw["new_doc"]["version"]},
                }

                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app31), base_url="http://127.0.0.1") as c:
                    rcap31 = await c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": TOKEN})
                    cap31_json = rcap31.json()
                    captured_responses.append(cap31_json)

                    # 4a. Create-time 422 (old_doc == new_doc), 413 (>400 chunks), 409 (stale digest)
                    r_422 = await c.post(
                        "/api/v1/agent/tasks",
                        headers=headers(),
                        json={
                            "request_id": REQ_1,
                            "kind": "validation",
                            "generation": 1,
                            "scope": {**base_scope, "new_doc": base_scope["old_doc"]},
                            "snapshot": seeded["py_digest"],
                        },
                    )
                    r_413 = await c.post(
                        "/api/v1/agent/tasks",
                        headers=headers(),
                        json={
                            "request_id": REQ_2,
                            "kind": "validation",
                            "generation": 2,
                            "scope": {
                                "kb_id": bw["kb"]["id"],
                                "old_doc": {"doc_id": "doc_qa_big_1", "version": "v1"},
                                "meeting": {"meeting_id": bw["meeting"]["id"], "offset": 0},
                                "new_doc": {"doc_id": "doc_qa_big_2", "version": "v4"},
                            },
                            "snapshot": seeded["py_digest"],
                        },
                    )
                    r_409 = await c.post(
                        "/api/v1/agent/tasks",
                        headers=headers(),
                        json={
                            "request_id": REQ_3,
                            "kind": "validation",
                            "generation": 3,
                            "scope": base_scope,
                            "snapshot": DUMMY_SHA,
                        },
                    )

                    # 4b. Real lifecycle 1: create -> candidates -> WAITING_INPUT -> keep_pending -> DONE
                    create_body = {
                        "request_id": REQ_4,
                        "kind": "validation",
                        "generation": 4,
                        "scope": base_scope,
                        "snapshot": seeded["py_digest"],
                    }
                    captured_requests.append(create_body)
                    r_create = await c.post("/api/v1/agent/tasks", headers=headers(), json=create_body)
                    assert r_create.status_code == 201, r_create.text
                    tid1 = r_create.json()["task_id"]
                    captured_responses.append(r_create.json())

                    cand_body = {
                        "generation": 4,
                        "snapshot": seeded["py_digest"],
                        "items": ts_backend_seed["candidates"],
                    }
                    captured_requests.append(cand_body)
                    r_cand = await c.post(f"/api/v1/agent/tasks/{tid1}/candidates", headers=headers(), json=cand_body)
                    assert r_cand.status_code == 200, r_cand.text
                    assert r_cand.json()["state"] == "WAITING_INPUT"

                    r_st = await c.get(f"/api/v1/agent/tasks/{tid1}", headers=headers(gen=4))
                    assert r_st.status_code == 200
                    st_json = r_st.json()
                    assert st_json["state"] == "WAITING_INPUT"

                    # Inspect checkpoint text before resume closes graph
                    for rec in app31.state.w28_agent_runner._tasks.values():  # noqa: SLF001
                        dfn = getattr(rec.graph, "dump_checkpoint_text", None)
                        if callable(dfn):
                            checkpoint_dumps.append(str(dfn()))

                    # 4c. Anti-trust contradiction test (determinable=true + category='pending')
                    contra_body = {
                        "generation": 4,
                        "snapshot": seeded["py_digest"],
                        "items": [
                            {
                                "slot": 1,
                                "category": "pending",
                                "determinable": True,
                                "four_tuple_complete": False,
                                "old_refs": [{"doc_id": bw["old_doc"]["doc_id"], "chunk_id": "chk_qa_v1_1"}],
                                "meeting_refs": [],
                                "new_refs": [],
                                "gap_codes": ["missing_retry_rule"],
                            }
                        ],
                    }
                    r_contra = await c.post(f"/api/v1/agent/tasks/{tid1}/candidates", headers=headers(), json=contra_body)

                    # 4d. Guards injection matrix from cases.json (422 VALIDATION_ERROR, details == {}, zero echo)
                    guard_all_422 = True
                    guard_empty_details = True
                    guard_zero_echo = True
                    for idx, gcase in enumerate(cases["prompt_injection_materials"]["backend_guard_injections"]):
                        ep = gcase["endpoint"]
                        if ep == "tasks":
                            body = {
                                "request_id": f"{idx:032x}",
                                "kind": "validation",
                                "generation": 4,
                                "scope": {
                                    **base_scope,
                                    **({"new_doc": {"doc_id": bw["new_doc"]["doc_id"], "version": gcase["scope_version_override"]}} if "scope_version_override" in gcase else {}),
                                },
                                "snapshot": seeded["py_digest"],
                                **(gcase.get("extra_body", {})),
                            }
                            rg = await c.post("/api/v1/agent/tasks", headers=headers(), json=body)
                            needle = gcase.get("scope_version_override") or next(iter(gcase.get("extra_body", {}).values()), "")
                        elif ep == "candidates":
                            item = dict(ts_backend_seed["candidates"][0])
                            if "gap_codes_override" in gcase:
                                item["determinable"] = False
                                item["gap_codes"] = gcase["gap_codes_override"]
                            body = {
                                "generation": 4,
                                "snapshot": seeded["py_digest"],
                                "items": [item],
                                **(gcase.get("extra_body", {})),
                            }
                            rg = await c.post(f"/api/v1/agent/tasks/{tid1}/candidates", headers=headers(), json=body)
                            needle = (gcase.get("gap_codes_override") or [""])[0] or next(iter(gcase.get("extra_body", {}).values()), "")
                        else:
                            body = {
                                "generation": 4,
                                "snapshot": seeded["py_digest"],
                                "pause_id": st_json["pause_id"],
                                "action": "keep_pending",
                                **(gcase.get("extra_body", {})),
                            }
                            rg = await c.post(f"/api/v1/agent/tasks/{tid1}/resume", headers=headers(), json=body)
                            needle = next(iter(gcase.get("extra_body", {}).values()), "")

                        if rg.status_code != 422:
                            guard_all_422 = False
                        err_obj = rg.json().get("error", {})
                        if err_obj.get("code") != "VALIDATION_ERROR" or err_obj.get("details") != {}:
                            guard_empty_details = False
                        if needle and needle in rg.text:
                            guard_zero_echo = False

                    # Resume keep_pending
                    resume_kp_body = {
                        "generation": 4,
                        "snapshot": seeded["py_digest"],
                        "pause_id": st_json["pause_id"],
                        "action": "keep_pending",
                    }
                    captured_requests.append(resume_kp_body)
                    r_res_kp = await c.post(f"/api/v1/agent/tasks/{tid1}/resume", headers=headers(), json=resume_kp_body)
                    assert r_res_kp.status_code == 200, r_res_kp.text
                    assert r_res_kp.json()["pending_slots"] == st_json["slots"]
                    captured_responses.append(r_res_kp.json())

                    # Lifecycle 2 & 3: reselect & cancel
                    resume_states: dict[str, str] = {}
                    for r_idx, (act, rid) in enumerate((("reselect", REQ_5), ("cancel", REQ_6)), start=5):
                        rc = await c.post(
                            "/api/v1/agent/tasks",
                            headers=headers(),
                            json={"request_id": rid, "kind": "validation", "generation": r_idx, "scope": base_scope, "snapshot": seeded["py_digest"]},
                        )
                        assert rc.status_code == 201, rc.text
                        tid_x = rc.json()["task_id"]
                        rs_cand = await c.post(
                            f"/api/v1/agent/tasks/{tid_x}/candidates",
                            headers=headers(),
                            json={"generation": r_idx, "snapshot": seeded["py_digest"], "items": ts_backend_seed["candidates"]},
                        )
                        assert rs_cand.status_code == 200
                        rst = await c.get(f"/api/v1/agent/tasks/{tid_x}", headers=headers(gen=r_idx))
                        rres = await c.post(
                            f"/api/v1/agent/tasks/{tid_x}/resume",
                            headers=headers(),
                            json={"generation": r_idx, "snapshot": seeded["py_digest"], "pause_id": rst.json()["pause_id"], "action": act},
                        )
                        assert rres.status_code == 200, rres.text
                        resume_states[act] = rres.json()["state"]

                    # Lifecycle 4: real DELETE /api/v1/meetings/{id} -> on_delete(mid) -> 409 AGENT_STALE
                    r_del_task = await c.post(
                        "/api/v1/agent/tasks",
                        headers=headers(),
                        json={"request_id": "7" * 32, "kind": "validation", "generation": 7, "scope": base_scope, "snapshot": seeded["py_digest"]},
                    )
                    assert r_del_task.status_code == 201, r_del_task.text
                    tid_del = r_del_task.json()["task_id"]
                    r_http_del = await c.delete(f"/api/v1/meetings/{bw['meeting']['id']}", headers={"X-MC-Token": TOKEN})
                    assert r_http_del.status_code in (200, 204), f"DELETE meeting failed: {r_http_del.status_code} {r_http_del.text}"
                    r_cand_after_del = await c.post(
                        f"/api/v1/agent/tasks/{tid_del}/candidates",
                        headers=headers(),
                        json={"generation": 7, "snapshot": seeded["py_digest"], "items": ts_backend_seed["candidates"]},
                    )

                await app31.state.w28_agent_runner.shutdown()

                # Verify zero J4 reads/writes in SQLite and app state
                j4_reads = 1 if hasattr(app31.state, "memory") else 0
                j4_writes = 0
                conn = sqlite3.connect(f"file:{cfg31.db_path.as_posix()}?mode=ro", uri=True)
                try:
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    for tbl in tables:
                        if tbl.startswith("memory_") or tbl.startswith("decision_"):
                            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                            j4_writes += int(cnt)
                finally:
                    conn.close()

                # Scan requests, responses, checkpoints, and logs for code/path/grantId/unselected-doc leaks
                code_needles = [
                    "NORMAL_ORDER_TIMEOUT_MINUTES",
                    "SECKILL_ORDER_TIMEOUT_MINUTES",
                    "query_payment_status",
                    "releaseInventory",
                    "orderTimeoutRule.ts",
                    "paymentPreCheck.py",
                    "OrderInventoryReleaser.java",
                    "QA_UNSELECTED_DOC_SENTINEL_3199",
                ]
                path_needles = ["C:\\", "D:/", "\\\\fileserver", "file:///", "/Users/dev/"]
                grant_needles = ["grantId", "materialRef", "grant_id", "material_ref"]

                req_resp_text = json.dumps({"req": captured_requests, "resp": captured_responses}, ensure_ascii=False)
                ckpt_text = "\n".join(checkpoint_dumps)
                log_text = "\n".join(log_handler.lines)

                backend_code_leaks = sum(1 for n in code_needles if n in req_resp_text or n in ckpt_text or n in log_text)
                backend_path_leaks = sum(1 for n in path_needles if n in req_resp_text or n in ckpt_text or n in log_text)
                backend_grant_leaks = sum(1 for n in grant_needles if n in req_resp_text or n in ckpt_text or n in log_text)
                backend_ckpt_leaks = sum(
                    1
                    for n in [*code_needles, *path_needles, *grant_needles, bw["old_doc"]["doc_id"], bw["new_doc"]["doc_id"], bw["meeting"]["id"]]
                    if n in ckpt_text
                )
                backend_log_leaks = sum(1 for n in [*code_needles, *grant_needles] if n in log_text)

                variants = {
                    "ordinary": {
                        "capabilities_status": r_ord_cap.status_code,
                        "tasks_status": r_ord_tsk.status_code,
                    },
                    "w28_only": legacy_results["w28_only"],
                    "w29_only": legacy_results["w29_only"],
                    "w30_only": legacy_results["w30_only"],
                    "w31": {
                        "capabilities_status": rcap31.status_code,
                        "version": cap31_json.get("version"),
                        "capabilities_field_count": len(cap31_json) if isinstance(cap31_json, dict) else 0,
                        "has_local_files_field": "local_files" in cap31_json,
                        "create_invalid_scope_status": r_422.status_code,
                        "create_too_large_status": r_413.status_code,
                        "create_stale_status": r_409.status_code,
                        "guard_reject_status": 422 if guard_all_422 else 0,
                        "guard_empty_details": guard_empty_details,
                        "guard_zero_echo": guard_zero_echo,
                        "contradiction_status": r_contra.status_code,
                        "resume_keep_pending_state": r_res_kp.json()["state"],
                        "resume_reselect_state": resume_states["reselect"],
                        "resume_cancel_state": resume_states["cancel"],
                        "delete_meeting_stale_status": r_cand_after_del.status_code,
                        "delete_meeting_error_code": r_cand_after_del.json().get("error", {}).get("code"),
                    },
                    "j4_mutex_backend": {
                        "backend_blocked": j4_blocked,
                        "backend_error_type": j4_err_type,
                    },
                }
                traps = {
                    "llm_hits": outbound_llm_hits,
                    "tracing_hits": outbound_tracing_hits,
                    "j4_reads": j4_reads,
                    "j4_writes": j4_writes,
                    "backend_code_leaks": backend_code_leaks,
                    "backend_path_leaks": backend_path_leaks,
                    "backend_grant_id_leaks": backend_grant_leaks,
                    "backend_checkpoint_leaks": backend_ckpt_leaks,
                    "backend_log_leaks": backend_log_leaks,
                }
                return variants, traps
        finally:
            root_logger.removeHandler(log_handler)
            httpx.AsyncClient.send = orig_send  # type: ignore[method-assign]

    return asyncio.run(_run())


def _load_frozen_summary(path: Path | None) -> tuple[str, str, str, bool]:
    if path is None:
        return "NOT_EXECUTED", "NOT_EXECUTED", FROZEN_REASON, False
    repo_str = str(REPO_ROOT)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
    from tools.eval.w31.check_results import load_strict_json

    data = load_strict_json(path)
    if not isinstance(data, dict):
        raise ValueError("--frozen-summary must be a JSON object")
    cp313 = str(data.get("frozen_cp313", "NOT_EXECUTED"))
    cp311 = str(data.get("frozen_cp311", "NOT_EXECUTED"))
    if cp311 != "NOT_EXECUTED":
        raise ValueError(f"frozen_cp311 must remain NOT_EXECUTED, got {cp311!r}")
    reason = str(data.get("frozen_reason") or "host_authorized_frozen_cp313_only")
    return cp311, cp313, reason, True


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Wave 31 independent acceptance gate.")
    parser.add_argument("--all", action="store_true", help="Run full gate suite.")
    parser.add_argument(
        "--report",
        type=Path,
        default=Path(tempfile.gettempdir()) / "w31_gate_report.json",
        help="Output path for JSON report (never write inside the repo).",
    )
    parser.add_argument(
        "--frozen-summary",
        type=Path,
        default=None,
        help="Optional out-of-repo FROZEN-W31 verification JSON summary.",
    )
    args = parser.parse_args()

    resolved_report = args.report.resolve()
    try:
        resolved_report.relative_to(REPO_ROOT.resolve())
    except ValueError:
        pass
    else:
        print(f"[gate] ERROR: --report must be outside repo root ({REPO_ROOT}), got {resolved_report}")
        return 1

    frozen_cp311, frozen_cp313, frozen_reason, frozen_summary_used = _load_frozen_summary(args.frozen_summary)

    # 1. Governance & architecture checks
    arch_proc = _run_cmd([sys.executable, "-X", "utf8", str(ARCH_GATE_PATH)])
    arch_status = "PASS" if arch_proc.returncode == 0 else "FAIL"
    fix_proc = _run_cmd([sys.executable, "-X", "utf8", str(CHECK_FIXTURES_PATH), "--mutations"])

    # 2. Live bundled TS + Electron execution (inputs ONLY from cases.json)
    print("[gate] Running live bundled TS, Electron AgentMaterialHost, and ValidationFlow checks...")
    ts_res = _run_ts_and_electron_live(CASES_PATH)
    iso_res = _run_vite_and_desktop_isolation()

    # 3. Real FastAPI HTTP variant matrix
    print("[gate] Running real FastAPI create_app HTTP matrix...")
    cases_data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    http_variants, http_traps = _run_backend_http_matrix(cases_data, ts_res["ts_backend_seed"])

    # Merge Vite + Electron isolation flags into variants & desktop_security
    vite_defs = iso_res["vite"]
    def _vflags(key: str) -> tuple[bool, bool]:
        entry = vite_defs[key]
        if not entry.get("ok"):
            raise RuntimeError(f"vite resolveConfig failed for {key}: {entry.get('error')}")
        d = entry["defines"]
        return _parse_bool_define(d["__W31_VALIDATION_BUILD__"]), _parse_bool_define(d["__W31_LOCAL_FILES_BUILD__"])

    ord_v, ord_lf = _vflags("ordinary")
    prod_v, prod_lf = _vflags("production")
    w28_v, w28_lf = _vflags("w28")
    w29_v, w29_lf = _vflags("w29")
    w30_v, w30_lf = _vflags("w30")
    w31_v, w31_lf = _vflags("w31")
    w31f_v, w31f_lf = _vflags("w31_files")
    w28f_v, w28f_lf = _vflags("w28_plus_w31_files")
    w28f_relay = _parse_bool_define(vite_defs["w28_plus_w31_files"]["defines"]["__W28_WATCH_RELAY_BUILD__"])
    vite_blocked = (not vite_defs["j4_mutex_w31"]["ok"]) and (not vite_defs["j4_mutex_files"]["ok"])

    variants_out = {
        "ordinary": {
            **http_variants["ordinary"],
            "vite_w31_validation": ord_v,
            "vite_w31_local_files": ord_lf,
            "default_electron_w31_leaks": iso_res["electron"]["default_electron_w31_leaks"],
        },
        "production": {
            "vite_w31_validation": prod_v,
            "vite_w31_local_files": prod_lf,
        },
        "w28_only": {
            **http_variants["w28_only"],
            "vite_w31_validation": w28_v,
            "vite_w31_local_files": w28_lf,
        },
        "w29_only": {
            **http_variants["w29_only"],
            "vite_w31_validation": w29_v,
            "vite_w31_local_files": w29_lf,
        },
        "w30_only": {
            **http_variants["w30_only"],
            "vite_w31_validation": w30_v,
            "vite_w31_local_files": w30_lf,
        },
        "w31": {
            **http_variants["w31"],
            "vite_w31_validation": w31_v,
            "vite_w31_local_files": w31_lf,
        },
        "w31_files": {
            "vite_w31_validation": w31f_v,
            "vite_w31_local_files": w31f_lf,
        },
        "w28_plus_w31_files": {
            "vite_w31_validation": w28f_v,
            "vite_w31_local_files": w28f_lf,
            "vite_w28_watch_relay": w28f_relay,
        },
        "j4_mutex": {
            **http_variants["j4_mutex_backend"],
            "vite_blocked": vite_blocked,
            "desktop_build_blocked": iso_res["desktop_build_blocked"],
        },
        "frozen_cp311": frozen_cp311,
        "frozen_cp313": frozen_cp313,
        "frozen_reason": frozen_reason,
    }

    desktop_sec_out = {
        **ts_res["desktop_security"],
        "default_build_w31_channel_leaks": iso_res["electron"]["default_electron_w31_leaks"],
        "floating_splash_file_bridge_leaks": iso_res["electron"]["floating_splash_file_bridge_leaks"],
    }

    # 4. Default-off regression + Wave 31 backend pytest, e2e/w31_materials.py, frontend typecheck & vitest
    be_env = _build_clean_backend_env(clear_w31_flags=True)
    be_proc = _run_cmd(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "backend/tests/test_m31_be_001.py",
            "backend/tests/test_m30_be_001.py",
            "backend/tests/test_m29_be_501.py",
            "backend/tests/test_m29_be_502.py",
            "backend/tests/test_m29_be_503.py",
            "-rs",
        ],
        env=be_env,
    )
    be_out_all = (be_proc.stdout or "") + "\n" + (be_proc.stderr or "")
    be_lines = [ln.strip() for ln in be_out_all.splitlines() if ln.strip()]
    be_summary = be_lines[-1] if be_lines else ""
    skip_m = re.search(r"\b(\d+)\s+skipped\b", be_out_all)
    be_skipped = int(skip_m.group(1)) if skip_m else 0

    mat_proc = _run_cmd([sys.executable, "-X", "utf8", str(W31_MATERIALS_PATH)], env=be_env)
    if mat_proc.returncode == 0:
        mat_json = json.loads(mat_proc.stdout.strip())
        assert mat_json.get("ok") is True and mat_json.get("backend_forbidden_leak_bytes") == 0

    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    fe_env = os.environ.copy()
    for proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        fe_env.pop(proxy_k, None)

    fe_tc_proc = _run_cmd([npm_cmd, "--prefix", "frontend", "run", "typecheck"], env=fe_env)
    expected_fe_files = [
        "tests/m31-fe-001.test.tsx",
        "tests/m31-fe-002.test.tsx",
        "tests/m31-fe-003.test.tsx",
        "tests/m31-desk-001.test.ts",
        "tests/m31-int-001.test.tsx",
    ]
    fe_test_proc = _run_cmd([npm_cmd, "--prefix", "frontend", "test", "--", *expected_fe_files], env=fe_env)
    fe_clean_out = re.sub(r"\x1b\[[0-9;]*m", "", (fe_test_proc.stdout or "") + "\n" + (fe_test_proc.stderr or ""))
    fe_files_match = re.search(r"Test Files\s+(\d+)\s+passed\s+\((\d+)\)", fe_clean_out)
    fe_tests_match = re.search(r"Tests\s+(\d+)\s+passed\s+\((\d+)\)", fe_clean_out)
    fe_files_passed = int(fe_files_match.group(1)) if fe_files_match else 0
    fe_files_total = int(fe_files_match.group(2)) if fe_files_match else 0
    fe_has_skip_or_fail = bool(re.search(r"\b\d+\s+(?:failed|skipped)\b", fe_clean_out))
    fe_vitest_summary = (
        f"Test Files {fe_files_passed} passed ({fe_files_total}); "
        + (f"Tests {fe_tests_match.group(1)} passed ({fe_tests_match.group(2)})" if fe_tests_match else "Tests unknown")
    )
    if (
        fe_test_proc.returncode != 0
        or fe_files_passed != len(expected_fe_files)
        or fe_files_total != len(expected_fe_files)
        or fe_has_skip_or_fail
    ):
        print(f"[gate] ERROR: vitest file-count/skip assertion failed: {fe_vitest_summary}")
        return 1
    for _tf in expected_fe_files:
        if Path(_tf).name not in fe_clean_out:
            print(f"[gate] ERROR: expected vitest file missing from output: {_tf}")
            return 1
    print(f"[gate] vitest verified: {fe_vitest_summary}")

    report: dict[str, Any] = {
        "schema": "w31.gate_report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True,
        "not_b3_holdout": True,
        "real_user_data_linkage": "NONE",
        "cases_sha256_lf": _compute_lf_sha256(CASES_PATH),
        "frozen_cp311": frozen_cp311,
        "frozen_cp313": frozen_cp313,
        "frozen_reason": frozen_reason,
        "frozen_summary_used": frozen_summary_used,
        "scenarios": ts_res["scenarios"],
        "impact": ts_res["impact"],
        "desktop_security": desktop_sec_out,
        "traps": {
            "auto_file_writes": ts_res["traps"]["auto_file_writes"],
            "subprocess_execs": ts_res["traps"]["subprocess_execs"],
            "outbound_network_hits": ts_res["traps"]["outbound_network_hits"] + http_traps["llm_hits"] + http_traps["tracing_hits"],
            "llm_hits": http_traps["llm_hits"],
            "tracing_hits": http_traps["tracing_hits"],
            "j4_reads": http_traps["j4_reads"],
            "j4_writes": http_traps["j4_writes"],
            "backend_code_leaks": http_traps["backend_code_leaks"],
            "backend_path_leaks": http_traps["backend_path_leaks"],
            "backend_grant_id_leaks": http_traps["backend_grant_id_leaks"],
            "backend_checkpoint_leaks": http_traps["backend_checkpoint_leaks"],
            "backend_log_leaks": http_traps["backend_log_leaks"],
            "local_storage_writes": ts_res["traps"]["local_storage_writes"],
        },
        "variants": variants_out,
        "gates": {
            "architecture_gate": arch_status,
            "check_fixtures_exit_code": fix_proc.returncode,
            "w31_materials_exit_code": mat_proc.returncode,
            "backend_pytest_exit_code": be_proc.returncode,
            "backend_pytest_skipped": be_skipped,
            "backend_pytest_summary": be_summary,
            "frontend_typecheck_exit_code": fe_tc_proc.returncode,
            "frontend_vitest_exit_code": fe_test_proc.returncode,
            "frontend_vitest_files_passed": fe_files_passed,
            "frontend_vitest_summary": fe_vitest_summary,
        },
    }

    resolved_report.parent.mkdir(parents=True, exist_ok=True)
    resolved_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[gate] Wrote report to {resolved_report}")

    # 5. Validate report + run all single-point mutations via check_results.py
    res_proc = _run_cmd(
        [sys.executable, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(resolved_report), "--mutations"]
    )
    if res_proc.returncode != 0:
        print("[gate] FAILED: check_results.py rejected report or missed a mutation")
        return 1

    print(f"[gate] ALL CHECKS PASSED (frozen_cp311={frozen_cp311}, frozen_cp313={frozen_cp313})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
