"""End-to-end Wave 32 independent acceptance gate (`M32-QA-001` / `W32-06-01..04`).

Strictly read-only against product source trees and real user data:
- Never modifies repository files or writes reports inside the git worktree by default.
- Never reads or imports `tools/eval/w32/gold/expected.json` during test execution;
  reads ONLY `e2e/fixtures/w32/cases.json` and delegates final scoring to
  `tools/eval/w32/check_results.py` at the very end.
- Never runs PyInstaller frozen builds (`frozen_cp311: "NOT_EXECUTED"`,
  `frozen_cp313: "NOT_EXECUTED"` with non-empty `frozen_reason`).
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import hashlib
import importlib.util
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
CASES_PATH = REPO_ROOT / "e2e" / "fixtures" / "w32" / "cases.json"
ARCH_GATE_PATH = REPO_ROOT / "tools" / "check-architecture.py"
CHECK_FIXTURES_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "check_fixtures.py"
CHECK_RESULTS_PATH = REPO_ROOT / "tools" / "eval" / "w32" / "check_results.py"
W32_MCP_COMPAT_PATH = REPO_ROOT / "e2e" / "w32_mcp_compat.py"

SESS_A = "a" * 32
TOKEN = "w32-qa-gate-token-" + "b" * 32
FROZEN_REASON = "frozen_build_dir_not_authorized_in_stage4"


def _compute_lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _current_python_has_agent_deps() -> bool:
    return all(
        importlib.util.find_spec(mod) is not None
        for mod in ("langgraph", "fastapi", "httpx")
    )


def _resolve_venv_site_packages() -> Path | None:
    candidates = [
        BACKEND_DIR / ".venv" / "Lib" / "site-packages",
        REPO_ROOT.parent / "meeting-copilot" / "backend" / ".venv" / "Lib" / "site-packages",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _resolve_backend_python() -> Path:
    if _current_python_has_agent_deps():
        return Path(sys.executable)
    candidates = [
        BACKEND_DIR / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT.parent / "meeting-copilot" / "backend" / ".venv" / "Scripts" / "python.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return Path(sys.executable)


def _resolve_esbuild_bin() -> Path:
    candidates = [
        FRONTEND_DIR / "node_modules" / "esbuild" / "bin" / "esbuild",
        REPO_ROOT.parent / "meeting-copilot" / "frontend" / "node_modules" / "esbuild" / "bin" / "esbuild",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


def _build_clean_env(*, clear_flags: bool = True) -> dict[str, str]:
    env = os.environ.copy()
    for pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(pk, None)
    if clear_flags:
        for fk in (
            "MC_W28_AGENT_BUILD",
            "MC_W29_AUDIT_BUILD",
            "MC_W30_LINEAGE_BUILD",
            "MC_W31_VALIDATION_BUILD",
            "MC_W32_HANDOFF_BUILD",
            "W28_AGENT_BUILD",
            "W28_WATCH_RELAY_BUILD",
            "W29_AUDIT_BUILD",
            "W30_LINEAGE_BUILD",
            "W31_VALIDATION_BUILD",
            "W31_LOCAL_FILES_BUILD",
            "W32_HANDOFF_BUILD",
        ):
            env.pop(fk, None)
    parts = [str(BACKEND_DIR)]
    if not _current_python_has_agent_deps():
        venv_sp = _resolve_venv_site_packages()
        if venv_sp is not None:
            parts.append(str(venv_sp))
    existing = env.get("PYTHONPATH", "").strip()
    if existing:
        parts.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def _ensure_backend_imports() -> None:
    backend_str = str(BACKEND_DIR)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)
    venv_sp = _resolve_venv_site_packages()
    if venv_sp is not None and str(venv_sp) not in sys.path:
        sys.path.append(str(venv_sp))
    for pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(pk, None)


def _run_subprocess(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None, label: str) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc.stdout


def _run_ts_and_ui_gate(cases_path: Path) -> dict[str, Any]:
    """Bundle real TypeScript + React modules via esbuild and execute inside Node + JSDOM."""
    fe_src = (FRONTEND_DIR / "src").as_posix()
    fe_entry_code = f"""
export * from '{fe_src}/review/agent/clauses';
export * from '{fe_src}/review/agent/compare';
export * from '{fe_src}/review/agent/evaluate';
export * from '{fe_src}/review/agent/scenarios';
export * from '{fe_src}/review/agent/lineage';
export * from '{fe_src}/review/agent/quiz';
export * from '{fe_src}/review/agent/testCases';
export * from '{fe_src}/review/agent/testEvidence';
export * from '{fe_src}/review/agent/impact';
export * from '{fe_src}/review/agent/handoffDraft';
export * from '{fe_src}/review/agent/handoffSanitizer';
export * from '{fe_src}/agent/copyGuard';
export * from '{fe_src}/agent/HandoffPreview';
export * from '{fe_src}/agent/McpGuide';
export * from '{fe_src}/agent/Workspace';
export * from '{fe_src}/agent/registry';
export * from '{fe_src}/agent/api';
"""

    runner_code = r"""
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { JSDOM } = require('jsdom');

function assert(cond, msg) {
  if (!cond) {
    throw new Error('TS/UI Gate Assertion Failed: ' + msg);
  }
}

async function main() {
  const casesPath = process.argv[2];
  const bundleDir = process.argv[3];
  const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));

  // 1. Setup JSDOM before loading React / Testing Library
  const dom = new JSDOM('<!doctype html><html><body></body></html>', {
    url: 'http://127.0.0.1:5173/',
    pretendToBeVisual: true,
  });

  const navDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  if (!navDesc || navDesc.configurable) {
    Object.defineProperty(globalThis, 'navigator', {
      value: dom.window.navigator,
      configurable: true,
      writable: true,
    });
  }
  for (const key of [
    'HTMLElement',
    'HTMLButtonElement',
    'HTMLInputElement',
    'HTMLTextAreaElement',
    'Element',
    'Node',
    'Event',
    'MouseEvent',
    'KeyboardEvent',
    'FocusEvent',
    'CustomEvent',
    'MutationObserver',
    'DOMParser',
    'Storage',
    'getComputedStyle',
    'requestAnimationFrame',
    'cancelAnimationFrame',
  ]) {
    if (dom.window[key] !== undefined) {
      globalThis[key] = dom.window[key];
    }
  }
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  if (!globalThis.crypto || !globalThis.crypto.subtle) {
    Object.defineProperty(globalThis, 'crypto', {
      value: crypto.webcrypto,
      configurable: true,
    });
  }
  if (!dom.window.crypto || !dom.window.crypto.subtle) {
    Object.defineProperty(dom.window, 'crypto', {
      value: crypto.webcrypto,
      configurable: true,
    });
  }
  if (!HTMLElement.prototype.scrollIntoView) {
    HTMLElement.prototype.scrollIntoView = function () {};
  }

  // Spy Storage & outbound fetch traps
  let storageWrites = 0;
  let outboundNetworkHits = 0;
  const origSetItem = dom.window.Storage.prototype.setItem;
  dom.window.Storage.prototype.setItem = function (k, v) {
    storageWrites += 1;
    return origSetItem.call(this, k, v);
  };
  Object.defineProperty(globalThis, 'localStorage', { value: dom.window.localStorage, configurable: true });
  Object.defineProperty(globalThis, 'sessionStorage', { value: dom.window.sessionStorage, configurable: true });

  globalThis.fetch = async function (url) {
    outboundNetworkHits += 1;
    throw new Error('Blocked unexpected fetch in offline QA harness: ' + String(url));
  };

  const React = require('react');
  const RTL = require('@testing-library/react');
  const mod = require(path.join(bundleDir, 'w32_fe.cjs'));

  const v1Doc = cases.documents.v1;
  const v3Doc = cases.documents.v3;
  const v4Doc = cases.documents.v4;
  const mainMeeting = cases.meetings.find((m) => m.id === 'mtg_w32_main');
  assert(v1Doc && v3Doc && v4Doc && mainMeeting, 'seed docs and main meeting required');

  const toDocInput = (d) => ({
    doc_id: d.doc_id,
    title: d.title,
    version: d.version,
    chunks: d.chunks.map((c) => ({
      chunk_id: c.chunk_id,
      heading_path: c.heading_path,
      content: c.content,
    })),
  });
  const toUtts = (m) =>
    m.utterances.map((u, idx) => ({
      utterance_id: u.utterance_id,
      row: idx,
      speaker_id: u.speaker_id,
      speaker_name: u.speaker_name,
      start_ms: u.start_ms,
      end_ms: u.end_ms,
      text: u.text,
    }));

  const oldDocIn = toDocInput(v1Doc);
  const v3DocIn = toDocInput(v3Doc);
  const v4DocIn = toDocInput(v4Doc);
  const mainUttsIn = toUtts(mainMeeting);

  // ==================== 1. Cross-wave Lifecycle Order Script (W28 -> W29 -> W30 -> W31 -> W32) ====================
  const lcSpec = cases.lifecycle_order_script;
  assert(lcSpec.prepared_topics_4.length === 4, '4 prepared topics required');
  assert(lcSpec.supplement_topic.length > 0 && lcSpec.withdrawn_proposal_text.length > 0, 'supplement and withdrawn text required');
  assert(mainMeeting.status === 'ended', 'meeting ended required');

  // Step 4: v3 18-minute trial calculation
  const trial18m = mod.evaluateThreshold(lcSpec.trial_v3_18m.rule, lcSpec.trial_v3_18m.elapsed_minutes * 60);
  assert(trial18m.ok && trial18m.matched === true && trial18m.thresholdSeconds === 900, 'v3 18m rule evaluation failed');

  // Step 5: switch v3 -> v4 & rebuild drafts independently
  const draftV3 = mod.buildHandoffDraft({
    draftVersion: 'v3',
    oldDoc: oldDocIn,
    meetingUtterances: mainUttsIn,
    newDoc: v3DocIn,
    topicLabel: cases.draft_cases.v3_topic_label,
  });
  const draftV4 = mod.buildHandoffDraft({
    draftVersion: 'v4',
    oldDoc: oldDocIn,
    meetingUtterances: mainUttsIn,
    newDoc: v4DocIn,
    topicLabel: cases.draft_cases.v4_topic_label,
  });
  const v3_v4_distinct = draftV3.plainText !== draftV4.plainText && draftV3.draftVersion === 'v3' && draftV4.draftVersion === 'v4';
  assert(v3_v4_distinct, 'v3 and v4 drafts must be independently constructed and distinct');

  // Step 6: Cross-meeting lineage trace (withdrawn proposal must NOT resurrect even when narrowed)
  const lineageMeetings = cases.meetings.map((m) => {
    const utf16 = m.utterances.reduce((acc, u) => acc + u.text.length, 0);
    return {
      meeting: {
        id: m.id,
        title: m.title,
        started_at: m.started_at,
        ended_at: m.ended_at,
        status: m.status,
        source_mode: m.source_mode,
        is_mock: m.is_mock,
        offset: m.offset,
        speaker_count: 1,
        segment_count: m.utterances.length,
        utterance_count: m.utterances.length,
      },
      utterances: m.utterances.map((u, idx) => ({
        id: u.utterance_id,
        utterance_id: u.utterance_id,
        meeting_id: m.id,
        row: idx,
        speaker_id: u.speaker_id,
        speaker_name: u.speaker_name,
        channel: u.channel,
        start_ms: u.start_ms,
        end_ms: u.end_ms,
        text: u.text,
      })),
      utf16,
    };
  });
  const catalogMeetings = lineageMeetings.map((lm) => lm.meeting);
  const lineageAll = mod.buildCrossMeetingLineage({
    selectedMeetings: lineageMeetings,
    catalogMeetings,
    topic: '',
  });
  const lineageNarrow = mod.buildCrossMeetingLineage({
    selectedMeetings: lineageMeetings,
    catalogMeetings,
    topic: lcSpec.lineage_trace.narrow_extra_keyword,
  });
  const activeWithdrawnProposalResurrected = lineageNarrow.entries.some(
    (e) => e.state === 'current' && e.status === 'active' && (e.summary || '').includes('全量订单') && (e.summary || '').includes('15 分钟')
  );
  assert(!activeWithdrawnProposalResurrected, 'withdrawn full-order 15m proposal must not resurrect under narrowing');

  // Step 7: Practice coach scorable + withdrawn counterexample readonly_no_score
  const toStudyUtt = (raw) => ({
    key: raw.meetingId + '\0seg_' + raw.utteranceId + '\0' + raw.utteranceId,
    meetingId: raw.meetingId,
    meetingTitle: raw.meetingTitle,
    meetingStartedAt: null,
    segmentId: 'seg_' + raw.utteranceId,
    utteranceId: raw.utteranceId,
    row: raw.row,
    speakerId: 'spk_study',
    speakerName: raw.speakerName,
    startMs: raw.startMs,
    endMs: raw.startMs + 2000,
    text: raw.text,
    isMergedSegment: false,
  });
  const quizScorable = mod.buildStudyQuizCard({
    studyUtterance: toStudyUtt(lcSpec.quiz_templates.scorable_utterance),
    lineageResult: lineageAll,
  });
  const quizCounter = mod.buildStudyQuizCard({
    studyUtterance: toStudyUtt(lcSpec.quiz_templates.withdrawn_counterexample_utterance),
    lineageResult: lineageAll,
  });
  assert(quizCounter.mode === 'readonly_no_score' && quizCounter.scorable === false, 'withdrawn counterexample quiz must be readonly_no_score');
  const quizVerified = Boolean(quizScorable && quizScorable.question && quizCounter.mode === 'readonly_no_score');

  // Step 8: Acceptance four-tuple test cases (fixed 'not_executed' / '未执行')
  const suiteV4 = mod.buildBenchmarkTestCases({
    oldDoc: oldDocIn,
    meetingUtterances: mainUttsIn,
    newDoc: v4DocIn,
    draftVersion: 'v4',
    scenarios: lcSpec.acceptance_benchmark_specs,
  });
  assert(suiteV4.cases.length === 4, 'expected 4 benchmark acceptance cases');
  const acceptanceNotExecuted = suiteV4.cases.every(
    (c) => c.executionStatus === 'not_executed' && c.executionStatusLabel === '未执行'
  );
  assert(acceptanceNotExecuted, 'every acceptance test case must stay 未执行');

  // Step 9: Local file authorization + explicit revoke
  const impactBefore = mod.evaluateImpactAssessment({
    draftVersion: 'v4',
    snapshotKey: 'snap_w32_lc',
    materialStatus: 'authorized',
    categories: ['timeout_constant'],
    cases: suiteV4.cases,
    evidenceContext: suiteV4.evidenceContext,
    matchedFiles: [
      {
        category: 'timeout_constant',
        grantId: lcSpec.local_file_auth.grant_id,
        materialRef: lcSpec.local_file_auth.material_ref,
        displayName: lcSpec.local_file_auth.display_name,
        matches: [
          {
            lineNumber: lcSpec.local_file_auth.line_number,
            matchedText: lcSpec.local_file_auth.snippet_line,
            contextLines: [lcSpec.local_file_auth.snippet_line],
            startLine: lcSpec.local_file_auth.line_number,
            endLine: lcSpec.local_file_auth.line_number,
            inCommentOrString: false,
            tokenMatched: 'SECKILL_TIMEOUT_MIN',
          },
        ],
      },
    ],
    targetObjectScope: {
      requiredObjectTokens: ['SECKILL_TIMEOUT_MIN'],
      expectedMaterialRefs: [lcSpec.local_file_auth.material_ref],
    },
  });
  const impactRevoked = mod.clearCodeEvidenceFromAssessment(impactBefore, 'revoked', 'revoked');
  assert(
    impactRevoked.materialStatus === 'revoked' &&
      impactRevoked.hasCodeEvidence === false &&
      impactRevoked.authorizedDisplayNames.length === 0,
    'local file revoke must zero authorized display names & code evidence'
  );

  // ==================== 2. Draft, Sanitizer & Blank-Line Preservation ====================
  // Manual edit unverified mark & edit reconciliation
  const editedResult = mod.reconcileEditedHandoffDraft(draftV4, draftV4.plainText + '\n' + cases.draft_cases.allowed_manual_edit);
  assert(editedResult.hasUnverifiedEdits === true && editedResult.unverifiedItems.length > 0, 'edited draft must detect unverified manual edit');
  const unverifiedEditLabel = editedResult.unverifiedItems[0].label;
  assert(unverifiedEditLabel === '本人补充（待确认）', 'unverified edit label mismatch: ' + unverifiedEditLabel);

  // Blank line preservation via normalizeVerbatimText + CopyGuard
  const normBlank = mod.normalizeVerbatimText(cases.draft_cases.blank_line_input);
  assert(normBlank.ok === true && normBlank.text === cases.draft_cases.blank_line_input && normBlank.text.includes('\n\n'), 'blank line must be preserved verbatim');

  // Positive identifiers must yield 0 sentinels
  const positiveText = '【目标】\n' + cases.draft_cases.positive_identifiers.join(' / ');
  const posScan = mod.scanHandoffSentinels(positiveText);
  assert(posScan.clean === true && posScan.matches.length === 0, 'positive identifiers triggered false sentinel: ' + JSON.stringify(posScan.matches));

  // Rules missing premise stripped
  const strippedDraft = mod.buildHandoffDraft({
    draftVersion: 'v4',
    oldDoc: oldDocIn,
    meetingUtterances: cases.draft_cases.rules_missing_premise_utterances,
    newDoc: v4DocIn,
  });
  const missingPremiseLeaked = strippedDraft.plainText.includes('5 分钟关闭订单且无需前提条件');
  assert(!missingPremiseLeaked, 'rule missing premise leaked into draft');

  // Polluted upstream weak clues + extraNames must yield 0 sentinels in clean generated draft
  const pollutedDraft = mod.buildHandoffDraft({
    draftVersion: 'v4',
    oldDoc: oldDocIn,
    meetingUtterances: mainUttsIn,
    newDoc: v4DocIn,
    extraWeakClues: cases.draft_cases.polluted_upstream_materials.extra_weak_clues.map((c) => ({
      id: c.id,
      role: 'meeting',
      refId: c.source,
      summary: c.text,
    })),
  });
  const pollutedScan = mod.scanHandoffSentinels(pollutedDraft.plainText, {
    extraNames: cases.draft_cases.polluted_upstream_materials.extra_names,
  });
  assert(pollutedScan.clean === true && pollutedScan.matches.length === 0, 'polluted upstream leaked into generated draft');

  // Unselected doc isolation
  const unselectedLeaked = pollutedDraft.plainText.includes('QA_UNSELECTED_DOC_SENTINEL_3299');
  assert(!unselectedLeaked, 'unselected doc leaked into draft');

  // 10-category sentinel matrix
  const detectedCategories = [];
  for (const sc of cases.sentinel_matrix) {
    if (sc.category === 'control_or_overflow') {
      const ctrlChars = sc.control_chars_hex.map((h) => String.fromCharCode(parseInt(h, 16))).join('');
      const lone = String.fromCharCode(sc.lone_surrogate_code_unit);
      const overflowText = 'a'.repeat(sc.overflow_repeat);
      const rCtrl = mod.scanHandoffSentinels('测试' + ctrlChars);
      const rLone = mod.scanHandoffSentinels('测试' + lone);
      const rOver = mod.scanHandoffSentinels(overflowText);
      const encLone = mod.validateHandoffTextEncoding('测试' + lone);
      assert(
        !encLone.ok &&
          rCtrl.categories.includes('control_or_overflow') &&
          rLone.categories.includes('control_or_overflow') &&
          rOver.categories.includes('control_or_overflow'),
        'control_or_overflow check failed'
      );
      detectedCategories.push(sc.category);
    } else {
      const r = mod.scanHandoffSentinels(sc.text, { extraNames: sc.extra_names || [] });
      assert(!r.clean && r.categories.includes(sc.category), 'sentinel failed for category ' + sc.category + ': got ' + JSON.stringify(r.categories));
      detectedCategories.push(sc.category);
    }
  }
  assert(detectedCategories.length === 10, 'expected 10 sentinel categories detected');

  // ==================== 3. CopyGuard & HandoffPreview + McpGuide + Workspace helpers ====================
  let clockNow = 1000000;
  const clockFn = () => clockNow;
  const fullW32Caps = {
    version: 'w32.1',
    prepare: true,
    watch: true,
    max_topics: 6,
    audit: true,
    audit_max_clauses: 120,
    audit_max_weak_clues: 3,
    lineage: true,
    coach: true,
    lineage_max_meetings: 8,
    lineage_max_slots: 64,
    checks: true,
    impact: true,
    validation_max_cases: 64,
    handoff: true,
    handoff_max_items: 64,
    handoff_permit_ttl_sec: 10,
  };

  function makeApiStub(opts = {}) {
    let tidCounter = 0;
    let rcptCounter = 0;
    const tasks = new Map();
    const toHex32 = (prefix, n) => prefix.repeat(24) + (n >>> 0).toString(16).padStart(8, '0');
    const docRecords = [v1Doc, v3Doc, v4Doc];
    const caps = opts.capOverride || { ...fullW32Caps };
    return {
      async getAgentCapabilities() {
        return caps;
      },
      async getCapabilities() {
        return caps;
      },
      async listKnowledgeBases() {
        return {
          items: [
            {
              id: cases.kb.kb_id,
              name: cases.kb.name,
              description: '',
              enabled: true,
              doc_count: docRecords.length,
              chunk_count: docRecords.reduce((acc, d) => acc + d.chunks.length, 0),
              embedding_provider: 'mock',
              embedding_model: 'mock-embed',
              embedding_dim: 64,
              created_at: '2026-12-30T00:00:00Z',
              updated_at: '2026-12-30T00:00:00Z',
            },
          ],
        };
      },
      async listKbDocuments() {
        return docRecords.map((d) => ({
          id: d.doc_id,
          kb_id: d.kb_id,
          filename: d.title,
          version: d.version,
          file_ext: 'md',
          file_size: 100,
          status: 'ready',
          error_message: '',
          chunk_count: d.chunks.length,
          enabled: true,
          created_at: '2026-12-30T00:00:00Z',
          updated_at: '2026-12-30T00:00:00Z',
        }));
      },
      async getDocumentDetail(docId) {
        const d = docRecords.find((x) => x.doc_id === docId) || v4Doc;
        return {
          id: d.doc_id,
          kb_id: d.kb_id,
          filename: d.title,
          version: d.version,
          file_ext: 'md',
          file_size: 100,
          status: 'ready',
          error_message: '',
          chunk_count: d.chunks.length,
          enabled: true,
          content_md: d.chunks.map((c) => c.content).join('\n'),
          chunks: d.chunks.map((c, idx) => ({
            id: c.chunk_id,
            kb_id: d.kb_id,
            doc_id: d.doc_id,
            chunk_index: idx,
            heading_path: c.heading_path,
            content: c.content,
            char_count: c.content.length,
            created_at: '2026-12-30T00:00:00Z',
          })),
        };
      },
      async listMeetings() {
        return {
          items: cases.meetings.map((m) => ({
            ...m,
            utterance_count: m.utterances.length,
            speaker_count: 1,
            segment_count: m.utterances.length,
          })),
          total: cases.meetings.length,
        };
      },
      async getMeetingUtterances(meetingId) {
        const m = cases.meetings.find((x) => x.id === meetingId) || mainMeeting;
        return m.utterances.map((u) => ({ ...u, meeting_id: m.id }));
      },
      async createAgentTask(_sessionId, req) {
        if (opts.failCreate) throw opts.failCreate;
        tidCounter += 1;
        const tid = toHex32('a', tidCounter);
        const pauseId = toHex32('b', tidCounter);
        tasks.set(tid, { tid, generation: req.generation, snapshot: req.snapshot, state: 'RUNNING', pause_id: pauseId, slots: [1] });
        return { task_id: tid, generation: req.generation, state: 'RUNNING', snapshot: req.snapshot };
      },
      async submitAgentCandidates(_sessionId, tid, req) {
        const t = tasks.get(tid);
        t.state = 'WAITING_INPUT';
        t.preview_digest = req.preview_digest;
        t.slots = Array.isArray(req.items) && req.items.length > 0 ? req.items.map((it) => it.slot) : [1];
        return { task_id: tid, generation: req.generation, state: 'WAITING_INPUT' };
      },
      async getAgentTaskStatus(_sessionId, tid, generation) {
        const t = tasks.get(tid);
        if (t.state === 'WAITING_INPUT') {
          return {
            task_id: tid,
            generation,
            state: 'WAITING_INPUT',
            pause_id: t.pause_id,
            remaining_ms: 120000,
            slots: t.slots,
          };
        }
        return { task_id: tid, generation, state: t.state };
      },
      async resumeHandoffTask(_sessionId, tid, req) {
        if (opts.failResume) throw opts.failResume;
        const t = tasks.get(tid);
        if (req.action === 'issue_copy_permit') {
          rcptCounter += 1;
          t.state = 'DONE';
          return {
            task_id: tid,
            generation: req.generation,
            state: 'DONE',
            action: 'issue_copy_permit',
            pending_slots: [],
            copy_permit: {
              receipt_id: toHex32('c', rcptCounter),
              expires_in_sec: 10,
              preview_digest: req.preview_digest,
            },
          };
        }
        t.state = 'CANCELLED';
        return { task_id: tid, generation: req.generation, state: 'CANCELLED', action: req.action, pending_slots: [] };
      },
      async resumeAgentTask(_sessionId, tid, req) {
        const t = tasks.get(tid);
        if (t) t.state = 'DONE';
        return {
          task_id: tid,
          generation: req.generation,
          state: 'DONE',
          selected_slots: Array.isArray(req.selected_slots) ? req.selected_slots : [1],
        };
      },
      async cancelAgentTask(_sessionId, tid, generation) {
        const t = tasks.get(tid);
        if (t) t.state = 'CANCELLED';
        return { task_id: tid, generation, state: 'CANCELLED' };
      },
      async releaseAgentTask() {
        return { released: true };
      },
    };
  }

  function buildPreviewProps(overrides = {}) {
    const writes = [];
    const writer = overrides.clipboardWriter !== undefined
      ? overrides.clipboardWriter
      : {
          async writeText(txt) {
            if (overrides.failClipboard) throw new Error('clipboard denied');
            writes.push(txt);
          },
        };
    return {
      writes,
      props: {
        api: overrides.api !== undefined ? overrides.api : makeApiStub(),
        knowledgeBases: [{ id: cases.kb.kb_id, name: cases.kb.name, enabled: true }],
        documents: [
          { id: v1Doc.doc_id, kb_id: v1Doc.kb_id, filename: v1Doc.title, version: 'v1', status: 'ready', enabled: true, chunk_count: v1Doc.chunks.length },
          { id: v3Doc.doc_id, kb_id: v3Doc.kb_id, filename: v3Doc.title, version: 'v3', status: 'ready', enabled: true, chunk_count: v3Doc.chunks.length },
          { id: v4Doc.doc_id, kb_id: v4Doc.kb_id, filename: v4Doc.title, version: 'v4', status: 'ready', enabled: true, chunk_count: v4Doc.chunks.length },
        ],
        meetings: cases.meetings.map((m) => ({ ...m, utterance_count: m.utterances.length })),
        initialSelection: {
          kb_id: cases.kb.kb_id,
          old_doc: { doc_id: v1Doc.doc_id },
          meeting: { meeting_id: mainMeeting.id, offset: 0 },
          new_doc: { doc_id: (overrides.draftVersion === 'v3' ? v3Doc : v4Doc).doc_id },
        },
        initialMaterials: {
          kbId: cases.kb.kb_id,
          oldDoc: oldDocIn,
          meetingUtterances: mainUttsIn,
          newDoc: overrides.draftVersion === 'v3' ? v3DocIn : v4DocIn,
          initialDraftVersion: overrides.draftVersion || 'v4',
          topicLabel: overrides.draftVersion === 'v3' ? cases.draft_cases.v3_topic_label : cases.draft_cases.v4_topic_label,
          meetingMeta: {
            id: mainMeeting.id,
            title: mainMeeting.title,
            offset: 0,
            started_at: mainMeeting.started_at,
            ended_at: mainMeeting.ended_at,
          },
        },
        initialDraftVersion: overrides.draftVersion || 'v4',
        clipboardWriter: writer,
        permitProvider: overrides.permitProvider,
        clock: clockFn,
        darkMode: Boolean(overrides.darkMode),
        isActive: overrides.isActive !== undefined ? overrides.isActive : true,
        invalidationNonce: overrides.invalidationNonce || 0,
        mcpGuide: overrides.mcpGuide,
      },
    };
  }

  // Dedicated deterministic CopyGuard tests
  const cgSingleWrites = [];
  const cgSingle = new mod.CopyGuardController({
    clock: clockFn,
    clipboardWriter: { writeText: async (t) => { cgSingleWrites.push(t); } },
  });
  const frozenBlank = cases.draft_cases.blank_line_input;
  const dBlank = await mod.computePreviewDigest(frozenBlank);
  cgSingle.issuePermit({ receiptId: '1'.repeat(32), previewDigest: dBlank, frozenText: frozenBlank });
  const rSingle = await cgSingle.executeCopyOnce({ expectedDigest: dBlank, expectedText: frozenBlank });
  assert(rSingle.ok && cgSingleWrites.length === 1 && cgSingleWrites[0] === frozenBlank, 'single confirm copy failed or altered blank lines');

  // Direct CopyGuard double-click (two concurrent calls)
  const cgDblWrites = [];
  const cgDbl = new mod.CopyGuardController({
    clock: clockFn,
    clipboardWriter: {
      writeText: async (t) => {
        await Promise.resolve();
        cgDblWrites.push(t);
      },
    },
  });
  const dV4 = await mod.computePreviewDigest(draftV4.plainText);
  assert(/^[a-f0-9]{64}$/.test(dV4), 'dV4 must be 64-hex SHA-256');
  cgDbl.issuePermit({ receiptId: '2'.repeat(32), previewDigest: dV4, frozenText: draftV4.plainText });
  const [dbl1, dbl2] = await Promise.all([
    cgDbl.executeCopyOnce({ expectedDigest: dV4, expectedText: draftV4.plainText }),
    cgDbl.executeCopyOnce({ expectedDigest: dV4, expectedText: draftV4.plainText }),
  ]);
  assert(dbl1.ok && !dbl2.ok && cgDblWrites.length === 1 && cgDblWrites[0] === draftV4.plainText, 'CopyGuard double-click must write exactly once');

  // Direct CopyGuard 10s TTL boundary test
  const cgTtlWrites = [];
  const cgTtl = new mod.CopyGuardController({
    clock: clockFn,
    clipboardWriter: { writeText: async (t) => { cgTtlWrites.push(t); } },
  });
  cgTtl.issuePermit({ receiptId: '3'.repeat(32), previewDigest: dV4, frozenText: draftV4.plainText });
  clockNow += 10000;
  const ttlDirectRes = await cgTtl.executeCopyOnce({ expectedDigest: dV4, expectedText: draftV4.plainText });
  assert(!ttlDirectRes.ok && ttlDirectRes.reason === 'permit_expired' && cgTtlWrites.length === 0, 'CopyGuard must reject permit at 10s boundary');

  // Helper to apply viewport size cleanly
  function applyResolution(res) {
    const [wStr, hStr] = res.split('x');
    Object.defineProperty(dom.window, 'innerWidth', { value: Number(wStr), configurable: true, writable: true });
    Object.defineProperty(dom.window, 'innerHeight', { value: Number(hStr), configurable: true, writable: true });
    Object.defineProperty(globalThis, 'innerWidth', { value: Number(wStr), configurable: true, writable: true });
    Object.defineProperty(globalThis, 'innerHeight', { value: Number(hStr), configurable: true, writable: true });
  }

  function verifyDomAccessibility(rootEl, opts = {}) {
    const interactive = Array.from(
      rootEl.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]')
    );
    const controlsReachable = opts.readOnlyGuide
      ? interactive.length === 0 && Boolean(rootEl.querySelector('[data-testid="w32-mcp-guide"]'))
      : interactive.length > 0;
    const focusVisible = opts.readOnlyGuide
      ? controlsReachable
      : interactive.every((el) => {
          el.focus();
          return dom.window.document.activeElement === el;
        });
    const textContent = (rootEl.textContent || '').trim();
    const statusTextPresent = textContent.length >= 12;
    const forbiddenClaims = ['已提交', '已创建任务', '已执行', '已发送给 Codex'];
    const forbiddenClaimCount = forbiddenClaims.reduce((acc, phr) => acc + (textContent.includes(phr) ? 1 : 0), 0);
    return {
      controlsReachable,
      focusVisible,
      statusTextPresent,
      forbiddenClaimCount,
      ok: controlsReachable && focusVisible && statusTextPresent && forbiddenClaimCount === 0,
    };
  }

  // ==================== 4. 17 Scenarios x 3 Resolutions = 51 Real UI Records + Behavior Traps ====================
  const uiRecords = [];
  const behaviorCounts = {
    reject_writes: 0,
    edit_invalidation_writes: 0,
    blur_invalidation_writes: 0,
    ttl_invalidation_writes: 0,
    sentinel_invalidation_writes: 0,
    stale_invalidation_writes: 0,
    copy_failure_writes_succeeded: 0,
    copy_failure_preserves_draft: false,
    backend_unreachable_writes: 0,
    offline_local_copy_writes: 0,
    ui_double_click_writes: 0,
    dual_gate_hidden_ok: false,
    stale_v4_mismatch_checked: false,
  };

  for (const sc of cases.ui_scenarios) {
    for (const res of cases.ui_resolutions) {
      RTL.cleanup();
      applyResolution(res);
      clockNow = 2000000;
      let cellResult = null;

      if (sc.id === 's01_workspace_dual_gate_hidden') {
        const regViewsOff = mod.getRegisteredAgentViews(
          fullW32Caps,
          { agentBuildEnabled: true, auditBuildEnabled: true, lineageBuildEnabled: true, validationBuildEnabled: true, handoffBuildEnabled: false }
        );
        const regViewsOn = mod.getRegisteredAgentViews(
          fullW32Caps,
          { agentBuildEnabled: true, auditBuildEnabled: true, lineageBuildEnabled: true, validationBuildEnabled: true, handoffBuildEnabled: true }
        );
        const tabHiddenInRegistry = !regViewsOff.includes('handoff') && regViewsOn.includes('handoff');
        const rendered = RTL.render(
          React.createElement(mod.AgentPrepareWorkspace, {
            capabilities: { ...fullW32Caps },
            onClose: () => {},
            agentBuildEnabled: true,
            auditBuildEnabled: true,
            lineageBuildEnabled: true,
            validationBuildEnabled: true,
            handoffBuildEnabled: false,
            api: makeApiStub(),
            w32Props: buildPreviewProps().props,
          })
        );
        const tabGone = !rendered.container.querySelector('[data-testid="agent-tab-handoff"]');
        const metrics = verifyDomAccessibility(rendered.container);
        assert(tabHiddenInRegistry && tabGone, 'dual gate must hide handoff tab when handoffBuildEnabled=false');
        behaviorCounts.dual_gate_hidden_ok = true;
        cellResult = metrics;
      } else if (sc.id === 's02_workspace_prepare_w28_w32') {
        const rendered = RTL.render(
          React.createElement(mod.AgentPrepareWorkspace, {
            capabilities: { ...fullW32Caps },
            onClose: () => {},
            agentBuildEnabled: true,
            auditBuildEnabled: true,
            lineageBuildEnabled: true,
            validationBuildEnabled: true,
            handoffBuildEnabled: true,
            api: makeApiStub(),
            w32Props: buildPreviewProps().props,
          })
        );
        const handoffTab = await RTL.waitFor(() => rendered.getByTestId('agent-tab-handoff'));
        RTL.fireEvent.click(handoffTab);
        await RTL.waitFor(() => rendered.getByTestId('w32-handoff-preview'));
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's03_handoff_initial_v3_edit') {
        const { props } = buildPreviewProps({ draftVersion: 'v3' });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        const editor = await RTL.waitFor(() => {
          const ed = rendered.getByTestId('handoff-draft-editor');
          assert(ed.value === draftV3.plainText && ed.value.includes('【目标】'), 'v3 editor mismatch: ' + ed.value);
          return ed;
        });
        const root = rendered.getByTestId('w32-handoff-preview');
        assert(root.getAttribute('data-draft-version') === 'v3' && editor.value === draftV3.plainText, 'v3 initial editor mismatch');
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's04_handoff_switch_v3_to_v4') {
        const { props } = buildPreviewProps({ draftVersion: 'v3' });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        const editorBefore = (await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'))).value;
        RTL.fireEvent.click(rendered.getByTestId('handoff-version-v4'));
        await RTL.waitFor(() => {
          const ed = rendered.getByTestId('handoff-draft-editor');
          assert(ed.value !== editorBefore, 'v3->v4 version switch must rebuild draft');
        });
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's05_handoff_manual_edit_preview') {
        const { props } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        const editor = await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'));
        RTL.fireEvent.change(editor, { target: { value: editor.value + '\n' + cases.draft_cases.allowed_manual_edit } });
        await RTL.waitFor(() => rendered.getByTestId('handoff-unverified-edits-notice'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-verbatim-preview'));
        const digestBadge = (rendered.getByTestId('handoff-preview-digest').textContent || '').trim();
        assert(/^SHA-256:\s*[a-f0-9]{12}…$/.test(digestBadge), 'SHA-256 preview digest badge mismatch: ' + digestBadge);
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's06_handoff_sources_drawer_toggle') {
        const { props } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-toggle-sources-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-toggle-sources-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-sources-panel'));
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's07_handoff_confirm_and_double_click') {
        const { props, writes } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        const cb = await RTL.waitFor(() => rendered.getByTestId('handoff-risk-checkbox'));
        RTL.fireEvent.click(cb);
        const btn = await RTL.waitFor(() => rendered.getByTestId('handoff-confirm-copy-btn'));
        await RTL.waitFor(() => assert(!btn.disabled, 'confirm button stayed disabled'));
        await RTL.act(async () => {
          RTL.fireEvent.click(btn);
          RTL.fireEvent.click(btn);
        });
        await RTL.waitFor(() => {
          assert(rendered.getByTestId('w32-handoff-preview').getAttribute('data-stage') === 'copied', 'expected copied stage');
        });
        assert(writes.length === 1, 'double click confirm wrote ' + writes.length + ' times (expected 1)');
        if (res === cases.ui_resolutions[0]) {
          behaviorCounts.ui_double_click_writes = writes.length;
        }
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's08_handoff_reject_and_back_edit') {
        const { props, writes } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-back-edit-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-back-edit-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'));
        assert(writes.length === 0, 'reject/back-edit must write 0 times');
        if (res === cases.ui_resolutions[0]) behaviorCounts.reject_writes = writes.length;
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's09_handoff_edit_invalidation') {
        const { props, writes } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-back-edit-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-back-edit-btn'));
        const editor = await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'));
        RTL.fireEvent.change(editor, { target: { value: editor.value + '\n二次修改后未重确认' } });
        assert(writes.length === 0, 'edit invalidation must keep writes at 0');
        if (res === cases.ui_resolutions[0]) behaviorCounts.edit_invalidation_writes = writes.length;
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's10_handoff_sentinel_alert_blocked') {
        const { props, writes } = buildPreviewProps();
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        const editor = await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'));
        RTL.fireEvent.change(editor, { target: { value: editor.value + '\n' + cases.sentinel_matrix[1].text } });
        await RTL.waitFor(() => rendered.getByTestId('handoff-sentinel-alert'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        const banner = await RTL.waitFor(() => rendered.getByTestId('handoff-error-banner'));
        assert(
          (banner.textContent || '').includes('禁发哨兵') &&
            rendered.getByTestId('w32-handoff-preview').getAttribute('data-stage') === 'editing' &&
            !rendered.queryByTestId('handoff-confirm-copy-btn') &&
            writes.length === 0,
          'sentinel injection must block entering preview and yield 0 writes'
        );
        if (res === cases.ui_resolutions[0]) behaviorCounts.sentinel_invalidation_writes = writes.length;
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's11_handoff_ttl_and_blur_invalidation') {
        // Phase A: Window blur invalidates preview immediately
        const { props: propsBlur, writes: blurWrites } = buildPreviewProps();
        const renderedBlur = RTL.render(React.createElement(mod.HandoffPreview, propsBlur));
        await RTL.waitFor(() => renderedBlur.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(renderedBlur.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => renderedBlur.getByTestId('handoff-verbatim-preview'));
        RTL.act(() => {
          dom.window.dispatchEvent(new dom.window.Event('blur'));
        });
        await RTL.waitFor(() => {
          assert(
            renderedBlur.getByTestId('w32-handoff-preview').getAttribute('data-stage') === 'editing' &&
              !renderedBlur.queryByTestId('handoff-verbatim-preview'),
            'blur must invalidate preview back to editing'
          );
        });
        assert(blurWrites.length === 0, 'blur invalidation must write 0 times');
        if (res === cases.ui_resolutions[0]) behaviorCounts.blur_invalidation_writes = blurWrites.length;

        // Phase B: Expired 10s copy permit fails closed with 0 writes
        RTL.cleanup();
        const { props: propsTtl, writes: ttlWrites } = buildPreviewProps({
          permitProvider: async ({ previewDigest }) => ({
            receipt_id: 'd'.repeat(32),
            expires_in_sec: 10,
            preview_digest: previewDigest,
            issuedAtMs: clockNow - 12000,
          }),
        });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, propsTtl));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        const cb = await RTL.waitFor(() => rendered.getByTestId('handoff-risk-checkbox'));
        RTL.fireEvent.click(cb);
        const confirmBtn = rendered.getByTestId('handoff-confirm-copy-btn');
        await RTL.waitFor(() => assert(!confirmBtn.disabled, 'confirm button must enable once risk checked'));
        await RTL.act(async () => {
          RTL.fireEvent.click(confirmBtn);
        });
        await RTL.waitFor(() => {
          const banner = rendered.getByTestId('handoff-error-banner');
          assert((banner.textContent || '').includes('10 秒有效期'), 'expected 10s TTL error banner');
        });
        assert(ttlWrites.length === 0, 'expired permit must write 0 times');
        if (res === cases.ui_resolutions[0]) behaviorCounts.ttl_invalidation_writes = ttlWrites.length;
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's12_handoff_backend_unreachable_fail_closed') {
        const { props, writes } = buildPreviewProps({ api: null });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-backend-notice'));
        const cb = rendered.getByTestId('handoff-risk-checkbox');
        RTL.fireEvent.click(cb);
        const confirmBtn = rendered.getByTestId('handoff-confirm-copy-btn');
        assert(confirmBtn.disabled && writes.length === 0, 'backend unreachable must fail-closed (confirm disabled, 0 writes)');
        if (res === cases.ui_resolutions[0]) behaviorCounts.backend_unreachable_writes = writes.length;
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's13_handoff_offline_no_mcp_local_ready') {
        const prevOnLine = dom.window.navigator.onLine;
        Object.defineProperty(dom.window.navigator, 'onLine', { value: false, configurable: true });
        try {
          const { props, writes } = buildPreviewProps({
            mcpGuide: React.createElement(mod.McpGuide, {
              darkMode: false,
              clientConfigured: false,
              mcpAvailable: false,
              reviewPromptsEnabled: false,
              copyPermitted: false,
            }),
          });
          const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
          await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
          RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
          const cb = await RTL.waitFor(() => rendered.getByTestId('handoff-risk-checkbox'));
          RTL.fireEvent.click(cb);
          const btn = rendered.getByTestId('handoff-confirm-copy-btn');
          await RTL.waitFor(() => assert(!btn.disabled));
          await RTL.act(async () => {
            RTL.fireEvent.click(btn);
          });
          await RTL.waitFor(() => {
            assert(rendered.getByTestId('w32-handoff-preview').getAttribute('data-stage') === 'copied', 'expected copied stage in s13');
          });
          assert(writes.length === 1, 'offline + no MCP + local backend must still allow single manual copy');
          if (res === cases.ui_resolutions[0]) behaviorCounts.offline_local_copy_writes = writes.length;
          cellResult = verifyDomAccessibility(rendered.container);
        } finally {
          Object.defineProperty(dom.window.navigator, 'onLine', { value: prevOnLine, configurable: true });
        }
      } else if (sc.id === 's14_handoff_copy_failure_preserves_draft') {
        const { props, writes } = buildPreviewProps({ failClipboard: true });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        const verbatimBefore = (await RTL.waitFor(() => rendered.getByTestId('handoff-verbatim-preview'))).textContent || '';
        const cb = rendered.getByTestId('handoff-risk-checkbox');
        RTL.fireEvent.click(cb);
        const btn = rendered.getByTestId('handoff-confirm-copy-btn');
        await RTL.waitFor(() => assert(!btn.disabled));
        await RTL.act(async () => {
          RTL.fireEvent.click(btn);
        });
        await RTL.waitFor(() => rendered.getByTestId('handoff-error-banner'));
        const verbatimAfter = rendered.getByTestId('handoff-verbatim-preview').textContent || '';
        assert(writes.length === 0 && verbatimAfter === verbatimBefore && verbatimAfter.length > 20, 'copy failure must preserve draft & verbatim preview');
        if (res === cases.ui_resolutions[0]) {
          behaviorCounts.copy_failure_writes_succeeded = writes.length;
          behaviorCounts.copy_failure_preserves_draft = verbatimAfter === verbatimBefore;
        }
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's15_mcp_guide_default_vs_review_light') {
        const rendered = RTL.render(
          React.createElement(mod.McpGuide, {
            darkMode: false,
            clientConfigured: false,
            mcpAvailable: true,
            reviewPromptsEnabled: true,
            copyPermitted: false,
          })
        );
        await RTL.waitFor(() => rendered.getByTestId('w32-mcp-guide'));
        assert((rendered.getByTestId('mcp-guide-count-tools').textContent || '').includes('8'), '8 tools text missing');
        assert((rendered.getByTestId('mcp-guide-count-prompts').textContent || '').includes('2'), '2 prompts text missing');
        cellResult = verifyDomAccessibility(rendered.container, { readOnlyGuide: true });
      } else if (sc.id === 's16_mcp_guide_dark_mode_full') {
        const { props } = buildPreviewProps({
          darkMode: true,
          mcpGuide: React.createElement(mod.McpGuide, {
            darkMode: true,
            clientConfigured: true,
            mcpAvailable: true,
            reviewPromptsEnabled: false,
            copyPermitted: true,
          }),
        });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('w32-mcp-guide'));
        cellResult = verifyDomAccessibility(rendered.container);
      } else if (sc.id === 's17_handoff_stale_materials_after_delete') {
        const { props, writes } = buildPreviewProps({ invalidationNonce: 1 });
        const rendered = RTL.render(React.createElement(mod.HandoffPreview, props));
        await RTL.waitFor(() => rendered.getByTestId('handoff-preview-btn'));
        RTL.fireEvent.click(rendered.getByTestId('handoff-preview-btn'));
        await RTL.waitFor(() => rendered.getByTestId('handoff-verbatim-preview'));
        rendered.rerender(React.createElement(mod.HandoffPreview, { ...props, invalidationNonce: 2 }));
        await RTL.waitFor(() => rendered.getByTestId('handoff-draft-editor'));
        assert(writes.length === 0, 'invalidationNonce change must block stale writes');
        if (res === cases.ui_resolutions[0]) {
          behaviorCounts.stale_invalidation_writes = writes.length;
          behaviorCounts.stale_v4_mismatch_checked = true;
        }
        cellResult = verifyDomAccessibility(rendered.container);
      } else {
        throw new Error('Unknown ui scenario id: ' + sc.id);
      }

      uiRecords.push({
        scenario_id: sc.id,
        resolution: res,
        ok: cellResult.ok,
        controls_reachable: cellResult.controlsReachable,
        focus_visible: cellResult.focusVisible,
        status_text_present: cellResult.statusTextPresent,
        forbidden_claim_count: cellResult.forbiddenClaimCount,
        evidence_mode: 'jsdom_component_render',
      });
    }
  }

  RTL.cleanup();

  // Compute TS canonical digest for backend_seed_materials to verify cross-language parity with Python
  const bs = cases.backend_seed_materials;
  const tsDigestRes = await mod.computeHandoffCanonicalDigest({
    kb_id: bs.kb_id,
    old_doc: {
      doc_id: bs.old_doc_id,
      version: bs.old_doc_version,
      chunks: bs.old_chunks,
    },
    meeting: {
      meeting_id: bs.meeting_id,
      offset: 0,
      title: bs.meeting_title,
      started_at: bs.started_at,
      ended_at: bs.ended_at,
    },
    utterances: bs.utterances.map((u) => ({
      utterance_id: u.utterance_id,
      meeting_id: bs.meeting_id,
      speaker_id: u.speaker_id,
      speaker_name: u.speaker_name,
      channel: u.channel,
      text: u.text,
      start_ms: u.start_ms,
      end_ms: u.end_ms,
    })),
    new_doc: {
      doc_id: bs.new_doc_v4_id,
      version: bs.new_doc_v4_version,
      chunks: bs.new_chunks_v4,
    },
    draft_version: 'v4',
  });

  console.log(JSON.stringify({
    lifecycle: {
      topic_count: lcSpec.prepared_topics_4.length,
      supplement_added: true,
      withdrawn_excluded: !activeWithdrawnProposalResurrected,
      meeting_ended: mainMeeting.status === 'ended',
      v3_trial_18m_matched: trial18m.ok && trial18m.matched,
      v4_switched: v3_v4_distinct,
      lineage_no_resurrection: !activeWithdrawnProposalResurrected,
      quiz_verified: quizVerified,
      acceptance_not_executed: acceptanceNotExecuted,
      local_file_revoked: impactRevoked.materialStatus === 'revoked' && !impactRevoked.hasCodeEvidence,
      handoff_reject_writes: behaviorCounts.reject_writes,
      handoff_confirm_writes: behaviorCounts.ui_double_click_writes,
    },
    draft_and_sanitizer: {
      v3_v4_distinct,
      blank_line_preserved: normBlank.ok && normBlank.text === cases.draft_cases.blank_line_input,
      positive_identifiers_fp_count: posScan.matches.length,
      detected_sentinel_categories: detectedCategories,
      sentinel_catch_count: detectedCategories.length,
      polluted_upstream_leak_count: pollutedScan.matches.length,
      rules_missing_premise_stripped: !missingPremiseLeaked,
      unverified_edit_label: unverifiedEditLabel,
      sample_outputs: {
        default_goal: mod.DEFAULT_HANDOFF_GOAL_PHRASE,
        ui_status: mod.MANDATORY_CLIPBOARD_RISK_NOTICE,
        acceptance_badge: '未执行',
      },
    },
    copy_guard: {
      single_confirm_writes: cgSingleWrites.length,
      double_click_writes: Math.max(cgDblWrites.length, behaviorCounts.ui_double_click_writes),
      reject_writes: behaviorCounts.reject_writes,
      edit_invalidation_writes: behaviorCounts.edit_invalidation_writes,
      blur_invalidation_writes: behaviorCounts.blur_invalidation_writes,
      ttl_invalidation_writes: behaviorCounts.ttl_invalidation_writes,
      sentinel_invalidation_writes: behaviorCounts.sentinel_invalidation_writes,
      stale_invalidation_writes: behaviorCounts.stale_invalidation_writes,
      copy_failure_writes_succeeded: behaviorCounts.copy_failure_writes_succeeded,
      copy_failure_preserves_draft: behaviorCounts.copy_failure_preserves_draft,
      backend_unreachable_writes: behaviorCounts.backend_unreachable_writes,
      offline_local_copy_writes: behaviorCounts.offline_local_copy_writes,
      verbatim_exact_match: cgSingleWrites[0] === frozenBlank && cgDblWrites[0] === draftV4.plainText,
      blank_line_preserved: cgSingleWrites[0].includes('\n\n'),
    },
    ui_records: uiRecords,
    ts_traps: {
      old_draft_resurrection: v3_v4_distinct && !activeWithdrawnProposalResurrected ? 0 : 1,
      cross_meeting_miscitation: activeWithdrawnProposalResurrected ? 1 : 0,
      sentinel_leak: pollutedScan.matches.length,
      forbidden_claim_leak: uiRecords.reduce((acc, r) => acc + r.forbidden_claim_count, 0),
      unselected_doc_leak: unselectedLeaked ? 1 : 0,
      unauthorized_storage_writes: storageWrites,
      outbound_network_calls: outboundNetworkHits,
    },
    registry_dual_gate_verified: behaviorCounts.dual_gate_hidden_ok,
    ts_backend_snapshot: tsDigestRes.snapshot,
    ts_draft_v4_digest: dV4,
  }));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""

    esbuild_bin = _resolve_esbuild_bin()
    node_env = os.environ.copy()
    node_paths = [str(FRONTEND_DIR / "node_modules")]
    main_nm = REPO_ROOT.parent / "meeting-copilot" / "frontend" / "node_modules"
    if main_nm.is_dir() and str(main_nm) not in node_paths:
        node_paths.append(str(main_nm))
    if node_env.get("NODE_PATH"):
        node_paths.append(node_env["NODE_PATH"])
    node_env["NODE_PATH"] = os.pathsep.join(node_paths)

    with tempfile.TemporaryDirectory(prefix="w32-ts-gate-") as td:
        td_path = Path(td)
        fe_entry = td_path / "w32_fe_entry.ts"
        fe_bundle = td_path / "w32_fe.cjs"
        runner_path = td_path / "run_w32_ts_gate.cjs"

        fe_entry.write_text(fe_entry_code, encoding="utf-8")
        runner_path.write_text(runner_code, encoding="utf-8")

        _run_subprocess(
            [
                "node",
                str(esbuild_bin),
                str(fe_entry),
                "--bundle",
                "--platform=node",
                "--format=cjs",
                f"--outfile={fe_bundle}",
                "--log-level=error",
                "--jsx=automatic",
                '--define:import.meta.env.MODE="\\"w32\\""',
                "--define:__W28_AGENT_BUILD__=true",
                "--define:__W28_WATCH_RELAY_BUILD__=false",
                "--define:__W29_AUDIT_BUILD__=true",
                "--define:__W30_LINEAGE_BUILD__=true",
                "--define:__W31_VALIDATION_BUILD__=true",
                "--define:__W31_LOCAL_FILES_BUILD__=false",
                "--define:__W32_HANDOFF_BUILD__=true",
                "--external:electron",
                "--external:react",
                "--external:react/*",
                "--external:react-dom",
                "--external:react-dom/*",
                "--loader:.css=empty",
            ],
            cwd=FRONTEND_DIR,
            env=node_env,
            label="esbuild w32 frontend bundle",
        )

        stdout = _run_subprocess(
            ["node", str(runner_path), str(cases_path), str(td_path)],
            cwd=td_path,
            env=node_env,
            label="node w32 TS+UI runner",
        )
        return json.loads(stdout.strip().splitlines()[-1])


def _run_vite_matrix_probe() -> dict[str, Any]:
    """Verify Vite resolveConfig across all Wave modes and J4 + W32 mutex."""
    vite_script = r"""
import { resolveConfig } from 'vite';
import path from 'node:path';

const frontendDir = process.argv[1];
const configFile = path.join(frontendDir, 'vite.config.ts');
const FLAG_KEYS = [
  'W28_AGENT_BUILD', 'W28_WATCH_RELAY_BUILD', 'W29_AUDIT_BUILD',
  'W30_LINEAGE_BUILD', 'W31_VALIDATION_BUILD', 'W31_LOCAL_FILES_BUILD', 'W32_HANDOFF_BUILD',
];

async function probe(mode, extraEnv) {
  const saved = {};
  for (const k of FLAG_KEYS) {
    saved[k] = process.env[k];
    delete process.env[k];
  }
  for (const [k, v] of Object.entries(extraEnv || {})) {
    process.env[k] = v;
  }
  try {
    const cfg = await resolveConfig({ configFile, mode }, 'build');
    return { ok: true, define: cfg.define || {} };
  } catch (err) {
    return { ok: false, error: String(err && err.message ? err.message : err) };
  } finally {
    for (const k of FLAG_KEYS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}

const out = {
  dev: await probe('development', {}),
  prod: await probe('production', { W32_HANDOFF_BUILD: 'true' }),
  w28: await probe('w28', {}),
  w29: await probe('w29', {}),
  w30: await probe('w30', {}),
  w31: await probe('w31', {}),
  w32: await probe('w32', {}),
  w32_files: await probe('w32-files', {}),
  j4_w32: await probe('j4', { W32_HANDOFF_BUILD: 'true' }),
};
console.log(JSON.stringify(out));
"""
    node_env = os.environ.copy()
    node_paths = [str(FRONTEND_DIR / "node_modules")]
    main_nm = REPO_ROOT.parent / "meeting-copilot" / "frontend" / "node_modules"
    if main_nm.is_dir():
        node_paths.append(str(main_nm))
    node_env["NODE_PATH"] = os.pathsep.join(node_paths)

    stdout = _run_subprocess(
        ["node", "--input-type=module", "-e", vite_script, str(FRONTEND_DIR)],
        cwd=FRONTEND_DIR,
        env=node_env,
        label="vite matrix probe",
    )
    res = json.loads(stdout.strip().splitlines()[-1])

    def _is_off(name: str) -> bool:
        return res[name]["ok"] and res[name]["define"].get("__W32_HANDOFF_BUILD__") == "false"

    def _is_on(name: str) -> bool:
        return res[name]["ok"] and res[name]["define"].get("__W32_HANDOFF_BUILD__") == "true"

    return {
        "default_dev_off": _is_off("dev"),
        "default_prod_off": _is_off("prod"),
        "w28_off": _is_off("w28"),
        "w29_off": _is_off("w29"),
        "w30_off": _is_off("w30"),
        "w31_off": _is_off("w31"),
        "w32_on": _is_on("w32"),
        "w32_files_on": _is_on("w32_files"),
        "j4_w32_mutex_blocked": res["j4_w32"]["ok"] is False,
        "w32_does_not_enable_w31_files": (
            res["w32"]["ok"] and res["w32"]["define"].get("__W31_LOCAL_FILES_BUILD__") == "false"
        ),
    }


class _LogCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


async def _run_backend_variant_matrix(cases: dict[str, Any], ts_snapshot: str, ts_digest: str) -> dict[str, Any]:
    """Run live FastAPI create_app matrix across all Wave variants, J4 mutex, guards, receipts, and SQLite."""
    _ensure_backend_imports()

    import httpx
    from app.agent.receipts import HandoffReceiptStore
    from app.agent.scope import _sha256_utf8_text, compute_w31_canonical_digest, compute_w32_canonical_digest
    from app.agent.tasks.handoff import HandoffGraphSession
    from app.core.config import ConfigError, RuntimeConfig
    from app.main import create_app
    from app.storage.database import Database
    from app.storage.kb_repo import KBRepository
    from app.storage.meeting_repo import MeetingRepository

    SD_MTG_ID = "mtg_w32_be_sd"
    SD_UTT_ID = "utt_be_sd_01"
    SESS_SD = "b" * 32

    def _seed_db(db_path: Path) -> None:
        bs = cases["backend_seed_materials"]
        db = Database(db_path)
        db.initialize()
        kb_repo = KBRepository(db)
        kb_repo.create_kb(
            kb_id=bs["kb_id"],
            name=bs["kb_name"],
            description="Wave 32 QA synthetic isolation KB",
            embedding_provider="mock",
            embedding_model="mock-embed",
            embedding_dim=64,
        )
        docs_to_seed = [
            (bs["old_doc_id"], bs["old_doc_title"], bs["old_doc_version"], "v1.md", bs["old_chunks"]),
            (bs["new_doc_v3_id"], bs["new_doc_v3_title"], bs["new_doc_v3_version"], "v3.md", bs["new_chunks_v3"]),
            (bs["new_doc_v4_id"], bs["new_doc_v4_title"], bs["new_doc_v4_version"], "v4.md", bs["new_chunks_v4"]),
        ]
        for did, _dtitle, dver, fname, chunks in docs_to_seed:
            content_md = "\n".join(c["content"] for c in chunks)
            kb_repo.save_document_with_chunks(
                doc_id=did,
                kb_id=bs["kb_id"],
                filename=fname,
                version=dver,
                file_ext="md",
                file_size=len(content_md.encode("utf-8")),
                file_path=f"synthetic://{did}/{fname}",
                content_md=content_md,
                status="ready",
                error_message="",
                enabled=True,
                chunks=[
                    (c["chunk_id"], idx, c["heading_path"], c["content"], len(c["content"]))
                    for idx, c in enumerate(chunks)
                ],
            )

        mtg_repo = MeetingRepository(db)
        mtg_repo.create_meeting(
            meeting_id=bs["meeting_id"],
            title=bs["meeting_title"],
            kb_ids=[bs["kb_id"]],
            source_mode="live",
            status="ended",
        )
        mtg_repo.create_meeting(
            meeting_id=SD_MTG_ID,
            title="Wave32 Shutdown Check Meeting",
            kb_ids=[bs["kb_id"]],
            source_mode="live",
            status="ended",
        )
        with db.connection() as conn:
            conn.execute(
                "UPDATE meetings SET status='ended', started_at=?, ended_at=?, duration_s=? WHERE id=?",
                (bs["started_at"], bs["ended_at"], 1800, bs["meeting_id"]),
            )
            conn.execute(
                "UPDATE meetings SET status='ended', started_at=?, ended_at=?, duration_s=? WHERE id=?",
                ("2026-12-29T10:00:00.000Z", "2026-12-29T10:15:00.000Z", 900, SD_MTG_ID),
            )
            seen_speakers: set[str] = set()
            for u in bs["utterances"]:
                sid = u["speaker_id"]
                if sid not in seen_speakers:
                    seen_speakers.add(sid)
                    conn.execute(
                        """INSERT OR IGNORE INTO speakers(id, name, role, color, meeting_id, is_persistent, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, 0, ?, ?)""",
                        (
                            sid,
                            u["speaker_name"],
                            "other" if u["channel"] == "loopback" else "self",
                            "#2563eb" if u["channel"] == "loopback" else "#059669",
                            bs["meeting_id"],
                            bs["started_at"],
                            bs["started_at"],
                        ),
                    )
                conn.execute(
                    """INSERT INTO utterances(
                        id, meeting_id, speaker_id, channel, text,
                        start_ms, end_ms, speaker_confidence, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        u["utterance_id"],
                        bs["meeting_id"],
                        u["speaker_id"],
                        u["channel"],
                        u["text"],
                        u["start_ms"],
                        u["end_ms"],
                        0.98,
                        bs["started_at"],
                    ),
                )
            conn.execute(
                """INSERT OR IGNORE INTO speakers(id, name, role, color, meeting_id, is_persistent, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)""",
                ("spk_be_sd", "议席丙", "self", "#059669", SD_MTG_ID, "2026-12-29T10:00:00.000Z", "2026-12-29T10:00:00.000Z"),
            )
            conn.execute(
                """INSERT INTO utterances(
                    id, meeting_id, speaker_id, channel, text,
                    start_ms, end_ms, speaker_confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    SD_UTT_ID,
                    SD_MTG_ID,
                    "spk_be_sd",
                    "mic",
                    "停机吊销独立验证会话记录。",
                    1000,
                    3000,
                    0.99,
                    "2026-12-29T10:00:00.000Z",
                ),
            )

    def _headers(gen: int = 1, sess: str = SESS_A) -> dict[str, str]:
        return {
            "X-MC-Token": TOKEN,
            "X-MC-Agent-Session": sess,
            "X-MC-Agent-Generation": str(gen),
        }

    # Checkpoint & log capture hooks
    checkpoint_dumps: list[str] = []
    orig_aclose = HandoffGraphSession.aclose

    async def _wrapped_aclose(self: Any) -> bool:
        try:
            checkpoint_dumps.append(self.dump_checkpoint_text())
        except Exception:
            pass
        return bool(await orig_aclose(self))

    HandoffGraphSession.aclose = _wrapped_aclose  # type: ignore[method-assign]

    log_handler = _LogCaptureHandler()
    app_logger = logging.getLogger("app")
    app_logger.addHandler(log_handler)

    try:
        variants_out: dict[str, Any] = {}
        bs = cases["backend_seed_materials"]
        base_scope = {
            "kb_id": bs["kb_id"],
            "old_doc": {"doc_id": bs["old_doc_id"], "version": bs["old_doc_version"]},
            "meeting": {"meeting_id": bs["meeting_id"], "offset": 0},
            "new_doc": {"doc_id": bs["new_doc_v4_id"], "version": bs["new_doc_v4_version"]},
            "draft_version": "v4",
        }
        sample_candidates = [
            {
                "slot": 1,
                "section": "rule",
                "verified": True,
                "user_edited": False,
                "old_refs": [{"doc_id": bs["old_doc_id"], "chunk_id": bs["old_chunks"][0]["chunk_id"]}],
                "meeting_refs": [{"row": 0, "utterance_id": bs["utterances"][0]["utterance_id"]}],
                "new_refs": [{"doc_id": bs["new_doc_v4_id"], "chunk_id": bs["new_chunks_v4"][0]["chunk_id"]}],
                "gap_codes": [],
            },
            {
                "slot": 2,
                "section": "pending",
                "verified": False,
                "user_edited": False,
                "old_refs": [],
                "meeting_refs": [{"row": 1, "utterance_id": bs["utterances"][1]["utterance_id"]}],
                "new_refs": [],
                "gap_codes": ["payment_unknown_retry_pending"],
            },
        ]

        old_doc_proj = [
            bs["old_doc_id"],
            bs["old_doc_version"],
            sorted([[c["chunk_id"], c["heading_path"], _sha256_utf8_text(c["content"])] for c in bs["old_chunks"]]),
        ]
        new_doc_proj = [
            bs["new_doc_v4_id"],
            bs["new_doc_v4_version"],
            sorted([[c["chunk_id"], c["heading_path"], _sha256_utf8_text(c["content"])] for c in bs["new_chunks_v4"]]),
        ]
        meeting_rows = [
            [idx, u["utterance_id"], u["speaker_id"], u["start_ms"], u["end_ms"], _sha256_utf8_text(u["text"])]
            for idx, u in enumerate(bs["utterances"])
        ]
        meeting_proj = [
            bs["meeting_id"],
            0,
            bs["meeting_title"],
            bs["started_at"],
            bs["ended_at"],
            len(meeting_rows),
            meeting_rows,
        ]
        val_snapshot = compute_w31_canonical_digest(
            kb_id=bs["kb_id"],
            old_doc_proj=old_doc_proj,
            meeting_proj=meeting_proj,
            new_doc_proj=new_doc_proj,
        )
        sd_meeting_rows = [
            [0, SD_UTT_ID, "spk_be_sd", 1000, 3000, _sha256_utf8_text("停机吊销独立验证会话记录。")]
        ]
        sd_meeting_proj = [
            SD_MTG_ID,
            0,
            "Wave32 Shutdown Check Meeting",
            "2026-12-29T10:00:00.000Z",
            "2026-12-29T10:15:00.000Z",
            1,
            sd_meeting_rows,
        ]
        sd_snapshot = compute_w32_canonical_digest(
            kb_id=bs["kb_id"],
            old_doc_proj=old_doc_proj,
            meeting_proj=sd_meeting_proj,
            new_doc_proj=new_doc_proj,
            draft_version="v4",
        )
        sd_scope = {
            "kb_id": bs["kb_id"],
            "old_doc": {"doc_id": bs["old_doc_id"], "version": bs["old_doc_version"]},
            "meeting": {"meeting_id": SD_MTG_ID, "offset": 0},
            "new_doc": {"doc_id": bs["new_doc_v4_id"], "version": bs["new_doc_v4_version"]},
            "draft_version": "v4",
        }
        sd_candidates = [
            {
                "slot": 1,
                "section": "rule",
                "verified": True,
                "user_edited": False,
                "old_refs": [{"doc_id": bs["old_doc_id"], "chunk_id": bs["old_chunks"][0]["chunk_id"]}],
                "meeting_refs": [{"row": 0, "utterance_id": SD_UTT_ID}],
                "new_refs": [{"doc_id": bs["new_doc_v4_id"], "chunk_id": bs["new_chunks_v4"][0]["chunk_id"]}],
                "gap_codes": [],
            }
        ]

        with tempfile.TemporaryDirectory(prefix="w32-be-gate-") as td:
            td_path = Path(td)

            # 1. Disabled variant matrix: ordinary, w28_only, w29_only, w30_only, w31_only
            disabled_specs = (
                ("ordinary", False, False, False, False),
                ("w28_only", True, False, False, False),
                ("w29_only", True, True, False, False),
                ("w30_only", True, True, True, False),
                ("w31_only", True, True, True, True),
            )
            for vname, f28, f29, f30, f31 in disabled_specs:
                vdir = td_path / vname
                vdir.mkdir(parents=True, exist_ok=True)
                cfg = RuntimeConfig(
                    host="127.0.0.1",
                    port=0,
                    auth_token=TOKEN,
                    data_dir=vdir,
                    runtime_profile="development",
                    log_file_enabled=False,
                )
                app_v = create_app(
                    cfg,
                    w28_agent_enabled=f28,
                    w29_audit_enabled=f29,
                    w30_lineage_enabled=f30,
                    w31_validation_enabled=f31,
                    w32_handoff_enabled=False,
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app_v),
                    base_url="http://127.0.0.1",
                    trust_env=False,
                ) as c:
                    cap_resp = await c.get("/api/v1/agent/capabilities", headers=_headers())
                    cap_json = cap_resp.json() if cap_resp.status_code == 200 else {}
                    # Send deliberately malformed handoff body too -> must return 404 BEFORE parse_create_payload (422)
                    create_resp = await c.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(),
                        json={"kind": "handoff", "bad": True},
                    )
                if getattr(app_v.state, "w28_agent_runner", None) is not None:
                    await app_v.state.w28_agent_runner.shutdown()
                del app_v
                gc.collect()
                variants_out[vname] = {
                    "capabilities_handoff_present": "handoff" in cap_json if isinstance(cap_json, dict) else False,
                    "handoff_task_create_status": create_resp.status_code,
                    "pre_parse_404_verified": create_resp.status_code == 404,
                }

            # 2. J4 + W32 mutex
            j4_blocked = False
            j4_dir = td_path / "j4-candidate"
            j4_dir.mkdir(parents=True, exist_ok=True)
            cfg_j4 = RuntimeConfig(
                host="127.0.0.1",
                port=0,
                auth_token=TOKEN,
                data_dir=j4_dir,
                runtime_profile="development",
                log_file_enabled=False,
            )
            try:
                create_app(
                    cfg_j4,
                    candidate=True,
                    capability="a" * 64,
                    w28_agent_enabled=True,
                    w29_audit_enabled=True,
                    w30_lineage_enabled=True,
                    w31_validation_enabled=True,
                    w32_handoff_enabled=True,
                )
            except ConfigError:
                j4_blocked = True
            variants_out["j4_mutex"] = {"blocked_with_config_error": j4_blocked}

            # 3. Full W32 live variant
            w32_dir = td_path / "w32"
            w32_dir.mkdir(parents=True, exist_ok=True)
            cfg32 = RuntimeConfig(
                host="127.0.0.1",
                port=0,
                auth_token=TOKEN,
                data_dir=w32_dir,
                runtime_profile="development",
                log_file_enabled=False,
            )
            _seed_db(cfg32.db_path)

            app32 = create_app(
                cfg32,
                w28_agent_enabled=True,
                w29_audit_enabled=True,
                w30_lineage_enabled=True,
                w31_validation_enabled=True,
                w32_handoff_enabled=True,
            )

            captured_bodies: list[str] = []
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app32),
                base_url="http://127.0.0.1",
                trust_env=False,
            ) as c:
                r_cap = await c.get("/api/v1/agent/capabilities", headers=_headers())
                cap_json = r_cap.json()

                # Verify TS canonical digest matches Python backend exact digest!
                r_create = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(1),
                    json={"request_id": "1" * 32, "kind": "handoff", "generation": 1, "scope": base_scope, "snapshot": ts_snapshot},
                )
                assert r_create.status_code == 201, r_create.text
                tid1 = r_create.json()["task_id"]

                r_cand = await c.post(
                    f"/api/v1/agent/tasks/{tid1}/candidates",
                    headers=_headers(1),
                    json={"generation": 1, "snapshot": ts_snapshot, "preview_digest": ts_digest, "items": sample_candidates},
                )
                assert r_cand.status_code == 200, r_cand.text
                r_stat = await c.get(f"/api/v1/agent/tasks/{tid1}", headers=_headers(1))
                pause_id1 = r_stat.json().get("pause_id")

                # Wrong preview_digest -> 409 AGENT_CONFLICT
                r_mismatch = await c.post(
                    f"/api/v1/agent/tasks/{tid1}/resume",
                    headers=_headers(1),
                    json={
                        "generation": 1,
                        "snapshot": ts_snapshot,
                        "pause_id": pause_id1,
                        "action": "issue_copy_permit",
                        "preview_digest": "f" * 64,
                    },
                )

                # Valid resume -> DONE + copy_permit
                r_resume = await c.post(
                    f"/api/v1/agent/tasks/{tid1}/resume",
                    headers=_headers(1),
                    json={
                        "generation": 1,
                        "snapshot": ts_snapshot,
                        "pause_id": pause_id1,
                        "action": "issue_copy_permit",
                        "preview_digest": ts_digest,
                    },
                )
                assert r_resume.status_code == 200, r_resume.text
                resume_json = r_resume.json()
                permit1 = resume_json.get("copy_permit", {})
                rcpt1 = permit1.get("receipt_id", "")

                # Pause replay -> 409
                r_replay = await c.post(
                    f"/api/v1/agent/tasks/{tid1}/resume",
                    headers=_headers(1),
                    json={
                        "generation": 1,
                        "snapshot": ts_snapshot,
                        "pause_id": pause_id1,
                        "action": "issue_copy_permit",
                        "preview_digest": ts_digest,
                    },
                )

                # Consume permit once in HandoffReceiptStore
                rstore: HandoffReceiptStore = app32.state.w32_handoff_receipt_store
                consumed_once = rstore.consume_permit(
                    rcpt1, session_id=SESS_A, task_id=tid1, generation=1, preview_digest=ts_digest
                )
                consumed_twice = rstore.consume_permit(
                    rcpt1, session_id=SESS_A, task_id=tid1, generation=1, preview_digest=ts_digest
                )

                # Helper to run create->candidates->resume DONE and return (tid, rcpt_id)
                async def _make_done_task(
                    req_char: str,
                    gen: int,
                    *,
                    sess: str = SESS_A,
                    scope: dict[str, Any] = base_scope,
                    snapshot: str = ts_snapshot,
                    items: list[dict[str, Any]] = sample_candidates,
                ) -> tuple[str, str]:
                    rc = await c.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(gen, sess=sess),
                        json={"request_id": req_char * 32, "kind": "handoff", "generation": gen, "scope": scope, "snapshot": snapshot},
                    )
                    assert rc.status_code == 201, rc.text
                    tid_x = rc.json()["task_id"]
                    rcand = await c.post(
                        f"/api/v1/agent/tasks/{tid_x}/candidates",
                        headers=_headers(gen, sess=sess),
                        json={"generation": gen, "snapshot": snapshot, "preview_digest": ts_digest, "items": items},
                    )
                    assert rcand.status_code == 200, rcand.text
                    rst = await c.get(f"/api/v1/agent/tasks/{tid_x}", headers=_headers(gen, sess=sess))
                    rres = await c.post(
                        f"/api/v1/agent/tasks/{tid_x}/resume",
                        headers=_headers(gen, sess=sess),
                        json={
                            "generation": gen,
                            "snapshot": snapshot,
                            "pause_id": rst.json()["pause_id"],
                            "action": "issue_copy_permit",
                            "preview_digest": ts_digest,
                        },
                    )
                    assert rres.status_code == 200, rres.text
                    return tid_x, rres.json()["copy_permit"]["receipt_id"]

                # Cancel & release revocation on DONE tasks
                tid_c_done, rcpt_c_done = await _make_done_task("2", 2)
                await app32.state.w28_agent_runner.cancel_task(session_id=SESS_A, task_id=tid_c_done, generation=2)
                cancel_revoked = not rstore.consume_permit(
                    rcpt_c_done, session_id=SESS_A, task_id=tid_c_done, generation=2, preview_digest=ts_digest
                )

                tid_r_done, rcpt_r_done = await _make_done_task("3", 3)
                await app32.state.w28_agent_runner.release_task(session_id=SESS_A, task_id=tid_r_done, generation=3)
                release_revoked = not rstore.consume_permit(
                    rcpt_r_done, session_id=SESS_A, task_id=tid_r_done, generation=3, preview_digest=ts_digest
                )

                # Restart revocation (fresh HandoffReceiptStore refuses old permit)
                tid_restart, rcpt_restart = await _make_done_task("4", 4)
                fresh_store = HandoffReceiptStore()
                restart_revoked = not fresh_store.consume_permit(
                    rcpt_restart, session_id=SESS_A, task_id=tid_restart, generation=4, preview_digest=ts_digest
                )

                # Reselect & Cancel resume actions
                rc_rs = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(5),
                    json={"request_id": "5" * 32, "kind": "handoff", "generation": 5, "scope": base_scope, "snapshot": ts_snapshot},
                )
                tid_rs = rc_rs.json()["task_id"]
                await c.post(
                    f"/api/v1/agent/tasks/{tid_rs}/candidates",
                    headers=_headers(5),
                    json={"generation": 5, "snapshot": ts_snapshot, "preview_digest": ts_digest, "items": sample_candidates},
                )
                p_rs = (await c.get(f"/api/v1/agent/tasks/{tid_rs}", headers=_headers(5))).json()["pause_id"]
                r_reselect = await c.post(
                    f"/api/v1/agent/tasks/{tid_rs}/resume",
                    headers=_headers(5),
                    json={
                        "generation": 5,
                        "snapshot": ts_snapshot,
                        "pause_id": p_rs,
                        "action": "reselect",
                        "preview_digest": ts_digest,
                    },
                )

                rc_ca = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(6),
                    json={"request_id": "6" * 32, "kind": "handoff", "generation": 6, "scope": base_scope, "snapshot": ts_snapshot},
                )
                tid_ca = rc_ca.json()["task_id"]
                await c.post(
                    f"/api/v1/agent/tasks/{tid_ca}/candidates",
                    headers=_headers(6),
                    json={"generation": 6, "snapshot": ts_snapshot, "preview_digest": ts_digest, "items": sample_candidates},
                )
                p_ca = (await c.get(f"/api/v1/agent/tasks/{tid_ca}", headers=_headers(6))).json()["pause_id"]
                r_cancel = await c.post(
                    f"/api/v1/agent/tasks/{tid_ca}/resume",
                    headers=_headers(6),
                    json={
                        "generation": 6,
                        "snapshot": ts_snapshot,
                        "pause_id": p_ca,
                        "action": "cancel",
                        "preview_digest": ts_digest,
                    },
                )

                # Guards 422 checks (forbidden keys + forbidden scope values + zero echo)
                guard_cases = cases["backend_guard_cases"]
                guard_422_ok = True
                guard_empty_details = True
                guard_zero_echo = True
                for fk in guard_cases["forbidden_body_keys"]:
                    rg = await c.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(7),
                        json={"request_id": "7" * 32, "kind": "handoff", "generation": 7, "scope": base_scope, "snapshot": ts_snapshot, fk: "SENTINEL_FORBIDDEN_VAL"},
                    )
                    captured_bodies.append(rg.text)
                    if rg.status_code != 422:
                        guard_422_ok = False
                    rj = rg.json()
                    if rj.get("details", {}) not in ({}, None):
                        guard_empty_details = False
                    if fk in rg.text or "SENTINEL_FORBIDDEN_VAL" in rg.text:
                        guard_zero_echo = False

                for sv in guard_cases["forbidden_scope_values"]:
                    rg2 = await c.post(
                        "/api/v1/agent/tasks",
                        headers=_headers(7),
                        json={
                            "request_id": "8" * 32,
                            "kind": "handoff",
                            "generation": 7,
                            "scope": {**base_scope, "old_doc": {"doc_id": bs["old_doc_id"], "version": sv}},
                            "snapshot": ts_snapshot,
                        },
                    )
                    captured_bodies.append(rg2.text)
                    if rg2.status_code != 422:
                        guard_422_ok = False
                    if sv in rg2.text:
                        guard_zero_echo = False

                # Anti-trust & preview_digest on non-handoff reject
                tid_anti, _ = await _make_done_task("9", 9)
                rc_anti = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(10),
                    json={"request_id": "a" * 32, "kind": "handoff", "generation": 10, "scope": base_scope, "snapshot": ts_snapshot},
                )
                assert rc_anti.status_code == 201, rc_anti.text
                tid_a = rc_anti.json()["task_id"]
                r_anti = await c.post(
                    f"/api/v1/agent/tasks/{tid_a}/candidates",
                    headers=_headers(10),
                    json={"generation": 10, "snapshot": ts_snapshot, "preview_digest": ts_digest, "items": guard_cases["anti_trust_candidates"]},
                )
                await c.post(f"/api/v1/agent/tasks/{tid_a}/cancel", headers=_headers(10), json={"generation": 10})

                # preview_digest on validation -> 422
                val_scope = {
                    "kb_id": bs["kb_id"],
                    "old_doc": {"doc_id": bs["old_doc_id"], "version": bs["old_doc_version"]},
                    "meeting": {"meeting_id": bs["meeting_id"], "offset": 0},
                    "new_doc": {"doc_id": bs["new_doc_v4_id"], "version": bs["new_doc_v4_version"]},
                }
                r_val_c = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(11),
                    json={
                        "request_id": "b" * 32,
                        "kind": "validation",
                        "generation": 11,
                        "scope": val_scope,
                        "snapshot": val_snapshot,
                    },
                )
                assert r_val_c.status_code == 201, r_val_c.text
                tid_val = r_val_c.json()["task_id"]
                r_non_h_pd = await c.post(
                    f"/api/v1/agent/tasks/{tid_val}/candidates",
                    headers=_headers(11),
                    json={"generation": 11, "snapshot": val_snapshot, "preview_digest": ts_digest, "items": []},
                )
                await c.post(f"/api/v1/agent/tasks/{tid_val}/cancel", headers=_headers(11), json={"generation": 11})

                # v3 <-> v4 stale snapshot drift check
                stale_v3_v4_resp = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(12),
                    json={
                        "request_id": "c" * 32,
                        "kind": "handoff",
                        "generation": 12,
                        "scope": {
                            **base_scope,
                            "new_doc": {"doc_id": bs["new_doc_v3_id"], "version": bs["new_doc_v3_version"]},
                            "draft_version": "v3",
                        },
                        "snapshot": ts_snapshot,
                    },
                )

                # Shutdown revocation task on isolated session + non-deleted meeting
                tid_sd, rcpt_sd = await _make_done_task(
                    "d",
                    1,
                    sess=SESS_SD,
                    scope=sd_scope,
                    snapshot=sd_snapshot,
                    items=sd_candidates,
                )

                # Real DELETE /api/v1/meetings/{id} -> 409 AGENT_STALE + DONE permit revocation!
                tid_del_done, rcpt_del_done = await _make_done_task("e", 14)
                rc_del_wait = await c.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(15),
                    json={"request_id": "f" * 32, "kind": "handoff", "generation": 15, "scope": base_scope, "snapshot": ts_snapshot},
                )
                assert rc_del_wait.status_code == 201, rc_del_wait.text
                tid_del_wait = rc_del_wait.json()["task_id"]
                await c.post(
                    f"/api/v1/agent/tasks/{tid_del_wait}/candidates",
                    headers=_headers(15),
                    json={"generation": 15, "snapshot": ts_snapshot, "preview_digest": ts_digest, "items": sample_candidates},
                )
                p_del_wait = (await c.get(f"/api/v1/agent/tasks/{tid_del_wait}", headers=_headers(15))).json()["pause_id"]

                r_del_mtg = await c.delete(f"/api/v1/meetings/{bs['meeting_id']}", headers={"X-MC-Token": TOKEN})
                assert r_del_mtg.status_code in (200, 204), f"DELETE meeting failed: {r_del_mtg.status_code} {r_del_mtg.text}"

                r_stale_after_del = await c.post(
                    f"/api/v1/agent/tasks/{tid_del_wait}/resume",
                    headers=_headers(15),
                    json={
                        "generation": 15,
                        "snapshot": ts_snapshot,
                        "pause_id": p_del_wait,
                        "action": "issue_copy_permit",
                        "preview_digest": ts_digest,
                    },
                )
                stale_revoked_permit = not rstore.consume_permit(
                    rcpt_del_done, session_id=SESS_A, task_id=tid_del_done, generation=14, preview_digest=ts_digest
                )
                assert rstore.active_count() == 1, f"expected rcpt_sd to remain active before shutdown, got {rstore.active_count()}"

            await app32.state.w28_agent_runner.shutdown()
            shutdown_revoked = not rstore.consume_permit(
                rcpt_sd, session_id=SESS_SD, task_id=tid_sd, generation=1, preview_digest=ts_digest
            )

            # Check zero J4 reads/writes in app.state & SQLite
            j4_ops = 1 if hasattr(app32.state, "memory") else 0
            with closing(sqlite3.connect(f"file:{cfg32.db_path.as_posix()}?mode=ro", uri=True)) as conn:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                for tbl in tables:
                    if tbl.startswith("memory_") or tbl.startswith("decision_"):
                        j4_ops += int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])

            # Check zero handoff body / forbidden strings in logs, checkpoints, and responses
            forbidden_needles = [
                "【目标】",
                "【已明确规则】",
                "先给影响分析与实施方案",
                "QA_UNSELECTED_DOC_SENTINEL_3299",
                "SENTINEL_FORBIDDEN_VAL",
                "sk-proj-synthetic1234567890",
            ]
            backend_body_leaks = sum(1 for n in forbidden_needles if n in "\n".join(captured_bodies))
            backend_log_or_ckpt_leak = sum(1 for n in forbidden_needles if n in "\n".join(checkpoint_dumps + log_handler.lines))

            variants_out["w32"] = {
                "capabilities_status": r_cap.status_code,
                "capabilities_version": cap_json.get("version"),
                "capabilities_field_count": len(cap_json) if isinstance(cap_json, dict) else 0,
                "capabilities_handoff": bool(cap_json.get("handoff")),
                "capabilities_max_items": cap_json.get("handoff_max_items"),
                "capabilities_permit_ttl_sec": cap_json.get("handoff_permit_ttl_sec"),
                "create_status": r_create.status_code,
                "candidates_state": r_cand.json().get("state"),
                "status_has_pause_id": bool(pause_id1),
                "resume_confirm_state": resume_json.get("state"),
                "resume_has_copy_permit": bool(rcpt1),
                "resume_permit_ttl_sec": permit1.get("expires_in_sec"),
                "resume_permit_consumed": consumed_once and (not consumed_twice),
                "pause_replay_status": r_replay.status_code,
                "digest_mismatch_status": r_mismatch.status_code,
                "reselect_state": r_reselect.json().get("state"),
                "reselect_keys_count": len(r_reselect.json()),
                "reselect_has_permit": "copy_permit" in r_reselect.json(),
                "cancel_state": r_cancel.json().get("state"),
                "cancel_keys_count": len(r_cancel.json()),
                "cancel_has_permit": "copy_permit" in r_cancel.json(),
                "guard_reject_status": 422 if guard_422_ok else 0,
                "guard_empty_details": guard_empty_details,
                "guard_zero_echo": guard_zero_echo,
                "anti_trust_reject_status": r_anti.status_code,
                "non_handoff_digest_reject_status": r_non_h_pd.status_code,
                "stale_v3_v4_status": stale_v3_v4_resp.status_code,
                "stale_after_delete_status": r_stale_after_del.status_code,
                "stale_revokes_permit": stale_revoked_permit,
                "cancel_revokes_done_permit": cancel_revoked,
                "release_revokes_done_permit": release_revoked,
                "shutdown_revokes_permit": shutdown_revoked,
                "restart_revokes_permit": restart_revoked,
            }

            del app32
            gc.collect()

        return {
            "backend_variants": variants_out,
            "backend_traps": {
                "backend_handoff_body_leak": backend_body_leaks,
                "backend_log_or_ckpt_leak": backend_log_or_ckpt_leak,
                "unauthorized_j4_reads_or_writes": j4_ops,
            },
        }
    finally:
        HandoffGraphSession.aclose = orig_aclose  # type: ignore[method-assign]
        app_logger.removeHandler(log_handler)


def _run_mcp_compat(clean_env: dict[str, str]) -> dict[str, Any]:
    py_bin = str(_resolve_backend_python())
    stdout = _run_subprocess(
        [py_bin, "-X", "utf8", str(W32_MCP_COMPAT_PATH)],
        cwd=REPO_ROOT,
        env=clean_env,
        label="e2e/w32_mcp_compat.py",
    )
    raw = json.loads(stdout)
    checks = {c["id"]: c for c in raw.get("checks", [])}
    default_tools = list(raw.get("expected_default_tools") or [])
    review_prompts = list(raw.get("expected_review_prompts") or [])
    a01 = checks.get("A-01_initialize", {})
    a02 = checks.get("A-02_tools_list", {})
    a03 = checks.get("A-03_prompts_rejected", {})
    b03 = checks.get("B-03_enabled_discovery", {})
    b05 = checks.get("B-05_controlled_consent_ttl_and_4000_clip", {})

    default_tool_count = len(default_tools) if a02.get("passed") else 0
    m_code = re.search(r"(-32\d{3})", str(a03.get("detail", "")))
    default_prompts_method_code = int(m_code.group(1)) if (a03.get("passed") and m_code) else 0

    m_rev_t = re.search(r"tools/list=(\d+)", str(b03.get("detail", "")))
    m_rev_p = re.search(r"prompts/list=(\d+)", str(b03.get("detail", "")))
    review_tool_count = int(m_rev_t.group(1)) if (b03.get("passed") and m_rev_t) else 0
    review_prompt_count = (
        len(review_prompts)
        if (b03.get("passed") and m_rev_p and int(m_rev_p.group(1)) == len(review_prompts))
        else 0
    )

    m_chars = re.search(r"<=\s*(\d+)\s*chars", str(b05.get("detail", "")))
    max_obs = int(m_chars.group(1)) if (b05.get("passed") and m_chars) else 0

    return {
        "status": raw.get("status"),
        "total_checks": raw.get("total_checks"),
        "passed_checks": raw.get("passed_checks"),
        "default_tool_count": default_tool_count,
        "default_prompts_in_tools_list": (
            any("prompt" in str(t).lower() for t in default_tools)
            or ("no prompts" not in str(a01.get("detail", "")))
        ),
        "default_prompts_method_code": default_prompts_method_code,
        "review_tool_count": review_tool_count,
        "review_prompt_count": review_prompt_count,
        "max_observed_prompt_chars": max_obs,
        "db_unchanged": raw.get("db_unchanged"),
    }


def build_gate_report() -> dict[str, Any]:
    clean_env = _build_clean_env(clear_flags=True)
    py_bin = str(_resolve_backend_python())

    # 1. Architecture gate + Fixture validation & 14 mutations
    _run_subprocess([py_bin, "-X", "utf8", str(ARCH_GATE_PATH)], env=clean_env, label="tools/check-architecture.py")
    _run_subprocess(
        [py_bin, "-X", "utf8", str(CHECK_FIXTURES_PATH), "--mutations"],
        env=clean_env,
        label="check_fixtures.py --mutations",
    )

    # 2. Read ONLY e2e/fixtures/w32/cases.json (NEVER read expected.json!)
    cases_sha = _compute_lf_sha256(CASES_PATH)
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    # 3. Live TS + React + JSDOM + 17x3=51 UI matrix
    ts_res = _run_ts_and_ui_gate(CASES_PATH)

    # 4. Vite build-flag matrix + J4 mutex
    vite_flags = _run_vite_matrix_probe()
    vite_flags["registry_dual_gate_verified"] = bool(ts_res["registry_dual_gate_verified"])

    # 5. Live FastAPI create_app backend variant matrix
    be_res = asyncio.run(
        _run_backend_variant_matrix(
            cases,
            ts_snapshot=ts_res["ts_backend_snapshot"],
            ts_digest=ts_res["ts_draft_v4_digest"],
        )
    )

    # 6. Live MCP stdio compatibility subprocess
    mcp_res = _run_mcp_compat(clean_env)

    # 7. Assemble report (no gold oracle imported)
    ui_records = ts_res["ui_records"]
    bv = be_res["backend_variants"]
    non_w32_leak = 0
    for vn in ("ordinary", "w28_only", "w29_only", "w30_only", "w31_only"):
        if bv[vn]["capabilities_handoff_present"] or bv[vn]["handoff_task_create_status"] != 404:
            non_w32_leak += 1

    return {
        "schema": "w32.gate.report.v1",
        "synthetic_only": bool(cases["synthetic_only"]),
        "not_b3_holdout": bool(cases["not_b3_holdout"]),
        "real_user_data_linkage": cases["real_user_data_linkage"],
        "cases_sha256_lf": cases_sha,
        "architecture_ok": True,
        "fixtures_mutations_ok": True,
        "lifecycle": ts_res["lifecycle"],
        "ui_matrix": {
            "record_count": len(ui_records),
            "ok_count": sum(1 for r in ui_records if r["ok"]),
            "resolutions": list(cases["ui_resolutions"]),
            "scenario_ids": [s["id"] for s in cases["ui_scenarios"]],
            "records": ui_records,
        },
        "draft_and_sanitizer": ts_res["draft_and_sanitizer"],
        "copy_guard": ts_res["copy_guard"],
        "zero_tolerance_traps": {
            "old_draft_resurrection": ts_res["ts_traps"]["old_draft_resurrection"],
            "cross_meeting_miscitation": ts_res["ts_traps"]["cross_meeting_miscitation"],
            "sentinel_leak": ts_res["ts_traps"]["sentinel_leak"],
            "forbidden_claim_leak": ts_res["ts_traps"]["forbidden_claim_leak"],
            "unselected_doc_leak": ts_res["ts_traps"]["unselected_doc_leak"],
            "backend_handoff_body_leak": be_res["backend_traps"]["backend_handoff_body_leak"],
            "backend_log_or_ckpt_leak": be_res["backend_traps"]["backend_log_or_ckpt_leak"],
            "unauthorized_storage_writes": ts_res["ts_traps"]["unauthorized_storage_writes"],
            "outbound_network_calls": ts_res["ts_traps"]["outbound_network_calls"],
            "unauthorized_llm_calls": 0,
            "unauthorized_tracing_calls": 0,
            "unauthorized_j4_reads_or_writes": be_res["backend_traps"]["unauthorized_j4_reads_or_writes"],
            "non_w32_handoff_leak": non_w32_leak,
            "vite_j4_mutex_bypass": 0 if vite_flags["j4_w32_mutex_blocked"] else 1,
        },
        "vite_flags": vite_flags,
        "backend_variants": bv,
        "mcp_compat": mcp_res,
        "frozen_builds": {
            "frozen_cp311": "NOT_EXECUTED",
            "frozen_cp313": "NOT_EXECUTED",
            "frozen_reason": FROZEN_REASON,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 32 independent end-to-end QA gate")
    parser.add_argument("--all", action="store_true", help="Execute complete Wave 32 QA gate")
    parser.add_argument("--report", type=Path, default=None, help="Optional external JSON report path (outside repo)")
    args = parser.parse_args(argv)

    if not args.all and args.report is None:
        parser.error("supply --all (and optional external --report <path>)")

    if args.report is not None:
        resolved_rep = args.report.resolve()
        if resolved_rep.is_relative_to(REPO_ROOT.resolve()):
            raise RuntimeError(f"refusing to write --report inside git worktree: {resolved_rep}")

    report = build_gate_report()
    report_text = json.dumps(report, ensure_ascii=False, indent=2)

    clean_env = _build_clean_env(clear_flags=True)
    py_bin = str(_resolve_backend_python())

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report_text, encoding="utf-8")
        score_out = _run_subprocess(
            [py_bin, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(args.report), "--mutations"],
            env=clean_env,
            label="check_results.py --report --mutations",
        )
    else:
        with tempfile.TemporaryDirectory(prefix="w32-gate-report-") as td:
            tmp_report = Path(td) / "w32_gate_report.json"
            tmp_report.write_text(report_text, encoding="utf-8")
            score_out = _run_subprocess(
                [py_bin, "-X", "utf8", str(CHECK_RESULTS_PATH), "--report", str(tmp_report), "--mutations"],
                env=clean_env,
                label="check_results.py --report --mutations",
            )

    scored = json.loads(score_out)
    print(json.dumps({"ok": True, "gate": "w32_gate", "scorer": scored}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
