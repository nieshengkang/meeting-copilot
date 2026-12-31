// @vitest-environment jsdom
/**
 * Wave 31 Batch IV integration tests for `M31-INT-001` (`W31-07-01` .. `W31-07-04`).
 *
 * Covers:
 * - W31-07-01: Locked `v4` & order inputs preserved across `checks <-> counter <-> impact <-> materials`
 *   round-trips without silent `v4 -> v3` fallback; unmodified `<CounterExample>` key reset on
 *   jumpNonce; `Impact` -> `Checks` jump with `focusNonce` expansion; ephemeral `AgendaDraft`
 *   single-item removal and full clearing.
 * - W31-07-02: `vite.config.ts` build-flag matrix (`development`, `production`, `j4`, `w28`, `w29`,
 *   `w30`, `w31`, `w31-files`, env combinations) and J4 mutex throws; `w31.1` capabilities
 *   validation (14 keys, rejecting `local_files`, backward compatibility for `prepare`/`audit`/`lineage`);
 *   `validateValidationResumed` & `extractValidatedCandidateSlots`/`validateStatus` 64-case upper bound;
 *   `LocalCoreApiClient.resumeValidationTask`; `memoryBuild` J4 short-circuit; 0 HTTP probes when disabled;
 *   and `AgentPrepareWorkspace` dual-gate view mounting.
 * - W31-07-03: Dual-gated `window.copilotBridge.agentMaterial` lifecycle, immediate `revoke` and total
 *   zeroing of code snippets/line numbers/file-derived conclusions on user revoke, `v4 -> v3` switch,
 *   same-name replacement (`expectedMaterialRefByName` mismatch), and `stale` status; manual no-code
 *   business checklist rebuild; zero persistence (`localStorage`/`sessionStorage`/`indexedDB`) & zero
 *   direct Node/FS imports.
 * - W31-07-04: Exact `w31.1` canonical digest parity (7-element `meeting_proj`, UTC ms ISO equivalence,
 *   title sensitivity, speaker_name invariance) and zero code snippets, file names, local paths,
 *   `grantId`, or `materialRef` leakage across real `LocalCoreApiClient` `kind="validation"` HTTP requests.
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DocInput, MeetingUtteranceInput } from '../src/review/agent/clauses';
import { IMPACT_NON_PROOF_DISCLAIMER } from '../src/review/agent/impact';
import { buildBenchmarkTestCases, TEST_EXECUTION_STATUS_LABEL } from '../src/review/agent/testCases';
import {
  AGENT_PROTOCOL_VERSION,
  AgentContractError,
  AUDIT_PROTOCOL_VERSION,
  LINEAGE_PROTOCOL_VERSION,
  VALIDATION_MAX_CASES,
  VALIDATION_MAX_GAP_CODES,
  VALIDATION_MAX_REFS,
  VALIDATION_PROTOCOL_VERSION,
  extractValidatedCandidateSlots,
  isAuditCapabilities,
  isLineageCapabilities,
  isValidationCapabilities,
  validateCapabilities,
  validateStatus,
  validateValidationResumed,
  type AgentCapabilities,
  type AgentStatusResponse,
  type ValidationCandidateItem,
} from '../src/agent/api';
import type { AuditChunkItem } from '../src/agent/snapshot';
import {
  CLIENT_AGENT_TASK_DESCRIPTORS,
  getRegisteredAgentViews,
  isClientTaskAvailable,
  isW31LocalFilesBuildEnabled,
  isW31ValidationBuildEnabled,
  probeValidationCapabilities,
} from '../src/agent/registry';
import {
  computeValidationCanonicalDigest,
  ValidationFlow,
  type ValidationFlowMaterials,
} from '../src/agent/ValidationFlow';
import { AgentPrepareWorkspace } from '../src/agent/Workspace';
import { LocalCoreApiClient } from '../src/services/apiClient';
import type {
  AgentMaterialBridge,
  AgentMaterialMatchedFile,
  CopilotBridgeApi,
} from '../src/types/bridge';
import type { MeetingUtterance } from '../src/types/contract';

const FRONTEND_ROOT = path.resolve(__dirname, '..');
const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');

const FORBIDDEN_EXEC_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;
const FORBIDDEN_IMPACT_RE =
  /\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u4e0a\u7ebf|\u771f\u5b9e\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u5728\u751f\u4ea7\u8c03\u7528/;

interface W29Fixture {
  mat: {
    documents: {
      v1: DocInput;
      v3: DocInput;
      v4: DocInput;
    };
    comparisons: {
      v1_vs_v3: { snapshot_sha256: string };
      v1_vs_v4: { snapshot_sha256: string };
    };
  };
  rows: MeetingUtteranceInput[];
}

function loadW29Fixture(): W29Fixture {
  const mat = JSON.parse(fs.readFileSync(path.join(FIXTURE_DIR, 'materials.json'), 'utf-8'));
  const rows = fs
    .readFileSync(path.join(FIXTURE_DIR, 'transcript.jsonl'), 'utf-8')
    .split('\n')
    .filter((ln) => ln.trim().length > 0)
    .map((ln) => JSON.parse(ln) as MeetingUtteranceInput);
  return { mat, rows };
}

function buildInitialFlowMaterials(fixture: W29Fixture): ValidationFlowMaterials {
  return {
    kbId: 'kb_order_01',
    oldDoc: fixture.mat.documents.v1,
    meetingUtterances: fixture.rows,
    newDoc: fixture.mat.documents.v4,
    initialSnapshotKey: fixture.mat.comparisons.v1_vs_v4.snapshot_sha256,
    meetingMeta: {
      id: 'mtg_order_01',
      title: '订单超时与库存释放需求评审',
      offset: 0,
      started_at: '2026-12-20T09:00:00Z',
      ended_at: '2026-12-20T10:00:00Z',
    },
  };
}

const HEX32_A = 'a'.repeat(32);
const HEX32_B = 'b'.repeat(32);
const HEX32_C = 'c'.repeat(32);
const HEX64 = 'd'.repeat(64);

interface TestCapabilityOverrides {
  prepare?: boolean;
  watch?: boolean;
  max_topics?: number;
  audit?: boolean;
  audit_max_clauses?: number;
  audit_max_weak_clues?: number;
  lineage?: boolean;
  coach?: boolean;
  lineage_max_meetings?: number;
  lineage_max_slots?: number;
  checks?: boolean;
  impact?: boolean;
  validation_max_cases?: number;
}

function makeW31Capabilities(overrides: TestCapabilityOverrides = {}): AgentCapabilities {
  return {
    version: 'w31.1',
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
    ...overrides,
  } as unknown as AgentCapabilities;
}

function makeW30Capabilities(overrides: TestCapabilityOverrides = {}): AgentCapabilities {
  const {
    checks: _c,
    impact: _i,
    validation_max_cases: _vm,
    ...rest
  } = overrides;
  return {
    version: 'w30.1',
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
    ...rest,
  } as unknown as AgentCapabilities;
}

function getSeedCandidate(fixture: W29Fixture): ValidationCandidateItem {
  const suite = buildBenchmarkTestCases({
    oldDoc: fixture.mat.documents.v1,
    meetingUtterances: fixture.rows,
    newDoc: fixture.mat.documents.v4,
    draftVersion: 'v4',
  });
  const candidates = suite.toCandidates();
  expect(candidates.length).toBeGreaterThan(0);
  return candidates[0]!;
}

function makeCandidateItem(index: number, seed: ValidationCandidateItem): ValidationCandidateItem {
  return {
    ...seed,
    slot: index,
    determinable: index % 4 !== 0,
    gap_codes: index % 4 === 0 ? ['missing_threshold'] : [],
  };
}

function attachAgentMaterialBridge(bridge: AgentMaterialBridge): CopilotBridgeApi {
  const api = { agentMaterial: bridge } as unknown as CopilotBridgeApi;
  window.copilotBridge = api;
  return api;
}

function makeSyntheticMatchedFiles(materialRef = 'ref_order_close_ts_01'): AgentMaterialMatchedFile[] {
  return [
    {
      materialRef,
      displayName: 'orderClose.ts',
      matches: [
        {
          category: 'timeout_constant',
          lineNumber: 14,
          startLine: 12,
          endLine: 17,
          snippet: [
            'export const SECKILL_ORDER_TIMEOUT_MINUTES = 15;',
            'export const NORMAL_ORDER_TIMEOUT_MINUTES = 30;',
            'export function isOrderExpired(orderType: string, elapsedMin: number) {',
            '  return elapsedMin >= (orderType === "seckill" ? 15 : 30);',
            '}',
          ].join('\n'),
          inCommentOrString: false,
        },
      ],
    },
  ];
}

function runViteMatrixBatch(
  cases: Array<{ id: string; mode: string; env: Record<string, string>; expectThrow?: string }>,
): Record<
  string,
  {
    ok: boolean;
    error?: string;
    defines?: Record<string, unknown>;
  }
> {
  const script = `
import { resolveConfig } from 'vite';
import path from 'node:path';
const cases = JSON.parse(process.argv[1]);
const root = ${JSON.stringify(FRONTEND_ROOT)};
const out = {};
for (const c of cases) {
  const saved = {};
  const keys = ['J4_BUILD_ENABLED','W28_AGENT_BUILD','W28_WATCH_RELAY_BUILD','W29_AUDIT_BUILD','W30_LINEAGE_BUILD','W31_VALIDATION_BUILD','W31_LOCAL_FILES_BUILD'];
  for (const k of keys) {
    saved[k] = process.env[k];
    delete process.env[k];
  }
  for (const [k, v] of Object.entries(c.env || {})) {
    process.env[k] = v;
  }
  try {
    const resolved = await resolveConfig({ configFile: path.join(root, 'vite.config.ts'), root }, 'build', c.mode);
    out[c.id] = {
      ok: true,
      defines: {
        __W28_AGENT_BUILD__: resolved.define?.__W28_AGENT_BUILD__,
        __W28_WATCH_RELAY_BUILD__: resolved.define?.__W28_WATCH_RELAY_BUILD__,
        __W29_AUDIT_BUILD__: resolved.define?.__W29_AUDIT_BUILD__,
        __W30_LINEAGE_BUILD__: resolved.define?.__W30_LINEAGE_BUILD__,
        __W31_VALIDATION_BUILD__: resolved.define?.__W31_VALIDATION_BUILD__,
        __W31_LOCAL_FILES_BUILD__: resolved.define?.__W31_LOCAL_FILES_BUILD__,
      },
    };
  } catch (err) {
    out[c.id] = { ok: false, error: err instanceof Error ? err.message : String(err) };
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}
process.stdout.write(JSON.stringify(out));
`;
  const stdout = execFileSync(
    process.execPath,
    ['--input-type=module', '-e', script, JSON.stringify(cases)],
    { cwd: FRONTEND_ROOT, encoding: 'utf-8' },
  );
  return JSON.parse(stdout);
}

function makeBridgeMock(opts: {
  initialMaterialRef?: string;
  onMatch?: (grantId: string, callCount: number) => Promise<ReturnType<AgentMaterialBridge['match']>> | ReturnType<AgentMaterialBridge['match']>;
} = {}) {
  const initialRef = opts.initialMaterialRef ?? 'ref_order_close_ts_01';
  let matchCalls = 0;

  const pick = vi.fn<AgentMaterialBridge['pick']>(async () => ({
    ok: true,
    pickToken: 'pick_w31_01',
    expiresInMs: 60_000,
    files: [
      {
        previewId: 'prev_order_close',
        displayName: 'orderClose.ts',
        ext: '.ts',
        lineCount: 24,
        sizeBytes: 512,
      },
    ],
    rejected: [],
  }));

  const authorize = vi.fn<AgentMaterialBridge['authorize']>(async () => ({
    ok: true,
    grantId: 'grant_secret_999',
    scopeSnapshot: 'scope_snap',
    files: [
      {
        materialRef: initialRef,
        displayName: 'orderClose.ts',
        ext: '.ts',
        lineCount: 24,
        sizeBytes: 512,
        contentSha256: 'e'.repeat(64),
      },
    ],
    rejected: [],
  }));

  const match = vi.fn<AgentMaterialBridge['match']>(async (req) => {
    matchCalls += 1;
    if (opts.onMatch) {
      return opts.onMatch(req.grantId, matchCalls);
    }
    return {
      ok: true,
      grantId: req.grantId,
      files: makeSyntheticMatchedFiles(initialRef),
    };
  });

  const revoke = vi.fn<AgentMaterialBridge['revoke']>(async () => ({ ok: true }));

  const bridge: AgentMaterialBridge = { pick, authorize, match, revoke };
  return { bridge, pick, authorize, match, revoke };
}

describe('M31-INT-001: Wave 31 Batch IV End-to-End Integration', () => {
  const originalBridge = window.copilotBridge;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    cleanup();
    window.copilotBridge = originalBridge;
    vi.restoreAllMocks();
  });

  describe('W31-07-01: v4 lock round-trip, CounterExample key reset, Impact jump focus & AgendaDraft ops', () => {
    it('preserves locked v4 and order inputs across checks <-> counter <-> impact <-> materials round-trips', () => {
      const fixture = loadW29Fixture();
      const materials = buildInitialFlowMaterials(fixture);

      const { container } = render(
        <ValidationFlow
          initialMaterials={materials}
          initialDraftVersion="v4"
          validationBuildEnabled={true}
          localFilesBuildEnabled={false}
        />,
      );

      const flowRoot = screen.getByTestId('w31-validation-flow');
      expect(flowRoot.getAttribute('data-draft-version')).toBe('v4');
      expect(flowRoot.getAttribute('data-stage')).toBe('checks');
      expect(screen.getByTestId('w31-locked-draft-badge').textContent).toContain('v4');

      // Find the seckill 15m case row & click jump-to-counter
      const jumpButtons = screen.getAllByTestId(/^checks-jump-btn-/);
      const seckillJumpBtn = jumpButtons.find((btn) => {
        const card = btn.closest('[data-testid^="checks-case-"]');
        const txt = card?.textContent ?? '';
        return txt.includes('秒杀') && txt.includes('15');
      });
      expect(seckillJumpBtn).toBeDefined();
      fireEvent.click(seckillJumpBtn!);

      // Landed in CounterExample locked on v4 with seckill 15m unpaid_confirmed
      expect(flowRoot.getAttribute('data-stage')).toBe('counter');
      expect(screen.getByTestId('counter-example-panel')).toBeTruthy();
      expect(screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-draft-v3').getAttribute('aria-pressed')).toBe('false');
      expect(screen.getByTestId('ce-order-seckill').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-payment-unpaid_confirmed').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-elapsed-display').textContent).toContain('15');

      // Interact inside unmodified CounterExample -> updates ValidationFlow orderInputs
      fireEvent.click(screen.getByTestId('ce-order-normal'));
      fireEvent.click(screen.getByTestId('ce-preset-30'));
      expect(screen.getByTestId('ce-order-normal').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-elapsed-display').textContent).toContain('30');
      expect(screen.getByTestId('w31-locked-order-badge').textContent).toContain('普通订单');
      expect(screen.getByTestId('w31-locked-order-badge').textContent).toContain('30 分钟');

      // Round-trip: counter -> impact -> materials -> checks -> counter
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-panel')).toBeTruthy();
      expect(flowRoot.getAttribute('data-draft-version')).toBe('v4');

      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      expect(screen.getByTestId('w31-materials-stage')).toBeTruthy();
      expect(flowRoot.getAttribute('data-draft-version')).toBe('v4');

      fireEvent.click(screen.getByTestId('w31-flow-tab-checks'));
      expect(screen.getByTestId('w31-checks-panel')).toBeTruthy();
      expect(flowRoot.getAttribute('data-draft-version')).toBe('v4');

      fireEvent.click(screen.getByTestId('w31-flow-tab-counter'));
      // NEVER silently reverts v4 -> v3; order inputs preserved
      expect(screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-draft-v3').getAttribute('aria-pressed')).toBe('false');
      expect(screen.getByTestId('ce-order-normal').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-elapsed-display').textContent).toContain('30');

      // Re-jump from Checks resets <CounterExample> cleanly via key={`${snapshotKey}-${jumpNonce}`}
      fireEvent.click(screen.getByTestId('w31-flow-tab-checks'));
      const refreshedSeckillJump = screen.getAllByTestId(/^checks-jump-btn-/).find((btn) => {
        const card = btn.closest('[data-testid^="checks-case-"]');
        const txt = card?.textContent ?? '';
        return txt.includes('秒杀') && txt.includes('15');
      });
      expect(refreshedSeckillJump).toBeDefined();
      fireEvent.click(refreshedSeckillJump!);
      expect(screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-order-seckill').getAttribute('aria-pressed')).toBe('true');
      expect(screen.getByTestId('ce-elapsed-display').textContent).toContain('15');

      // Ephemeral AgendaDraft add -> single remove -> full clear in Checks
      fireEvent.click(screen.getByTestId('w31-flow-tab-checks'));
      const agendaButtons = screen.getAllByTestId(/^checks-agenda-btn-/);
      expect(agendaButtons.length).toBeGreaterThanOrEqual(2);
      fireEvent.click(agendaButtons[0]!);
      fireEvent.click(agendaButtons[1]!);

      const removeButtonsBefore = container.querySelectorAll('[data-testid^="checks-agenda-remove-"]');
      expect(removeButtonsBefore.length).toBe(2);
      fireEvent.click(removeButtonsBefore[0]!);
      const removeButtonsAfterOne = container.querySelectorAll('[data-testid^="checks-agenda-remove-"]');
      expect(removeButtonsAfterOne.length).toBe(1);

      fireEvent.click(screen.getByTestId('checks-agenda-clear'));
      expect(container.querySelectorAll('[data-testid^="checks-agenda-remove-"]').length).toBe(0);

      // Impact -> Checks jump focuses and expands case repeatedly via focusNonce
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      const impactJumpBtn = screen.getAllByTestId(/^w31-impact-jump-case-/)[0]!;
      const targetCaseId = impactJumpBtn
        .getAttribute('data-testid')!
        .replace('w31-impact-jump-case-', '');

      fireEvent.click(impactJumpBtn);
      expect(flowRoot.getAttribute('data-stage')).toBe('checks');
      expect(screen.getByTestId(`checks-drilldown-${targetCaseId}`)).toBeTruthy();

      // Manually collapse the drilldown, then jump again from Impact -> focusNonce re-expands it!
      fireEvent.click(screen.getByTestId(`checks-toggle-drilldown-${targetCaseId}`));
      expect(screen.queryByTestId(`checks-drilldown-${targetCaseId}`)).toBeNull();

      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      fireEvent.click(screen.getByTestId(`w31-impact-jump-case-${targetCaseId}`));
      expect(screen.getByTestId(`checks-drilldown-${targetCaseId}`)).toBeTruthy();

      // Fixed no-execution & non-proof wording check across rendered DOM
      expect(screen.getByTestId('w31-checks-panel').textContent).toContain(TEST_EXECUTION_STATUS_LABEL);
      expect(FORBIDDEN_EXEC_RE.test(flowRoot.textContent ?? '')).toBe(false);
      expect(FORBIDDEN_IMPACT_RE.test(flowRoot.textContent ?? '')).toBe(false);
    });
  });

  describe('W31-07-02: Build flag matrix, w31.1 capabilities/64-bound contracts & Workspace dual-gate', () => {
    it('evaluates vite.config.ts boolean formulas and J4 mutex throws accurately', () => {
      const matrix = runViteMatrixBatch([
        { id: 'dev_default', mode: 'development', env: {} },
        {
          id: 'prod_override_attempt',
          mode: 'production',
          env: {
            W28_AGENT_BUILD: 'true',
            W29_AUDIT_BUILD: 'true',
            W30_LINEAGE_BUILD: 'true',
            W31_VALIDATION_BUILD: 'true',
            W31_LOCAL_FILES_BUILD: 'true',
            W28_WATCH_RELAY_BUILD: 'true',
          },
        },
        { id: 'j4_clean', mode: 'j4', env: {} },
        { id: 'j4_env_clean', mode: 'development', env: { J4_BUILD_ENABLED: 'true' } },
        { id: 'w28_only', mode: 'w28', env: {} },
        { id: 'w28_with_w31_env', mode: 'w28', env: { W31_VALIDATION_BUILD: 'true' } },
        { id: 'w29_only', mode: 'w29', env: {} },
        { id: 'w30_only', mode: 'w30', env: {} },
        { id: 'w30_with_w31_env', mode: 'w30', env: { W31_VALIDATION_BUILD: 'true' } },
        { id: 'w31_mode', mode: 'w31', env: {} },
        { id: 'w31_with_local_env', mode: 'w31', env: { W31_LOCAL_FILES_BUILD: 'true' } },
        { id: 'w31_files_mode', mode: 'w31-files', env: {} },
        { id: 'w31_files_with_relay', mode: 'w31-files', env: { W28_WATCH_RELAY_BUILD: 'true' } },
        { id: 'mutex_j4_plus_w31_env', mode: 'j4', env: { W31_VALIDATION_BUILD: 'true' } },
        { id: 'mutex_j4_plus_local_env', mode: 'j4', env: { W31_LOCAL_FILES_BUILD: 'true' } },
        { id: 'mutex_w31_plus_j4_env', mode: 'w31', env: { J4_BUILD_ENABLED: 'true' } },
        { id: 'mutex_w31_files_plus_j4_env', mode: 'w31-files', env: { J4_BUILD_ENABLED: 'true' } },
      ]);

      expect(matrix.dev_default?.defines).toEqual({
        __W28_AGENT_BUILD__: 'false',
        __W28_WATCH_RELAY_BUILD__: 'false',
        __W29_AUDIT_BUILD__: 'false',
        __W30_LINEAGE_BUILD__: 'false',
        __W31_VALIDATION_BUILD__: 'false',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.prod_override_attempt?.defines).toEqual({
        __W28_AGENT_BUILD__: 'false',
        __W28_WATCH_RELAY_BUILD__: 'false',
        __W29_AUDIT_BUILD__: 'false',
        __W30_LINEAGE_BUILD__: 'false',
        __W31_VALIDATION_BUILD__: 'false',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.j4_clean?.defines?.__W31_VALIDATION_BUILD__).toBe('false');
      expect(matrix.j4_clean?.defines?.__W31_LOCAL_FILES_BUILD__).toBe('false');
      expect(matrix.j4_env_clean?.defines?.__W31_VALIDATION_BUILD__).toBe('false');
      expect(matrix.j4_env_clean?.defines?.__W31_LOCAL_FILES_BUILD__).toBe('false');

      expect(matrix.w28_only?.defines).toMatchObject({
        __W28_AGENT_BUILD__: 'true',
        __W29_AUDIT_BUILD__: 'false',
        __W30_LINEAGE_BUILD__: 'false',
        __W31_VALIDATION_BUILD__: 'false',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.w28_with_w31_env?.defines).toMatchObject({
        __W28_AGENT_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'false',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.w29_only?.defines).toMatchObject({
        __W28_AGENT_BUILD__: 'true',
        __W29_AUDIT_BUILD__: 'true',
        __W30_LINEAGE_BUILD__: 'false',
        __W31_VALIDATION_BUILD__: 'false',
      });
      expect(matrix.w30_only?.defines).toMatchObject({
        __W28_AGENT_BUILD__: 'true',
        __W29_AUDIT_BUILD__: 'true',
        __W30_LINEAGE_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'false',
      });
      expect(matrix.w30_with_w31_env?.defines).toMatchObject({
        __W28_AGENT_BUILD__: 'true',
        __W29_AUDIT_BUILD__: 'true',
        __W30_LINEAGE_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'true',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.w31_mode?.defines).toEqual({
        __W28_AGENT_BUILD__: 'true',
        __W28_WATCH_RELAY_BUILD__: 'false',
        __W29_AUDIT_BUILD__: 'true',
        __W30_LINEAGE_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'true',
        __W31_LOCAL_FILES_BUILD__: 'false',
      });
      expect(matrix.w31_with_local_env?.defines).toMatchObject({
        __W31_VALIDATION_BUILD__: 'true',
        __W31_LOCAL_FILES_BUILD__: 'true',
      });
      expect(matrix.w31_files_mode?.defines).toEqual({
        __W28_AGENT_BUILD__: 'true',
        __W28_WATCH_RELAY_BUILD__: 'false',
        __W29_AUDIT_BUILD__: 'true',
        __W30_LINEAGE_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'true',
        __W31_LOCAL_FILES_BUILD__: 'true',
      });
      expect(matrix.w31_files_with_relay?.defines).toMatchObject({
        __W28_WATCH_RELAY_BUILD__: 'true',
        __W31_VALIDATION_BUILD__: 'true',
        __W31_LOCAL_FILES_BUILD__: 'true',
      });

      expect(matrix.mutex_j4_plus_w31_env?.ok).toBe(false);
      expect(matrix.mutex_j4_plus_w31_env?.error).toContain('mutually exclusive');
      expect(matrix.mutex_j4_plus_local_env?.ok).toBe(false);
      expect(matrix.mutex_j4_plus_local_env?.error).toContain('mutually exclusive');
      expect(matrix.mutex_w31_plus_j4_env?.ok).toBe(false);
      expect(matrix.mutex_w31_plus_j4_env?.error).toContain('mutually exclusive');
      expect(matrix.mutex_w31_files_plus_j4_env?.ok).toBe(false);
      expect(matrix.mutex_w31_files_plus_j4_env?.error).toContain('mutually exclusive');
    }, 15_000);

    it('validates w31.1 14-key capabilities (no local_files), 64-case upper bounds, and resumeValidationTask', async () => {
      expect(AGENT_PROTOCOL_VERSION).toBe('w28.1');
      expect(AUDIT_PROTOCOL_VERSION).toBe('w29.1');
      expect(LINEAGE_PROTOCOL_VERSION).toBe('w30.1');
      expect(VALIDATION_PROTOCOL_VERSION).toBe('w31.1');
      expect(VALIDATION_MAX_CASES).toBe(64);
      expect(VALIDATION_MAX_REFS).toBe(32);
      expect(VALIDATION_MAX_GAP_CODES).toBe(8);
      expect(CLIENT_AGENT_TASK_DESCRIPTORS.validation).toEqual({
        kind: 'validation',
        requiredVersion: 'w31.1',
        maxSlots: 64,
      });

      const validCap = validateCapabilities(makeW31Capabilities());
      expect(validCap.version).toBe('w31.1');
      expect(isValidationCapabilities(validCap)).toBe(true);
      expect(isLineageCapabilities(validCap)).toBe(true);
      expect(isAuditCapabilities(validCap)).toBe(true);
      expect(
        isClientTaskAvailable('prepare', validCap, {
          agentBuildEnabled: true,
        }),
      ).toBe(true);
      expect(
        isClientTaskAvailable('lineage', validCap, {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
        }),
      ).toBe(true);

      const w30OnlyCap = validateCapabilities(makeW30Capabilities());
      expect(isValidationCapabilities(w30OnlyCap)).toBe(false);
      expect(
        isClientTaskAvailable('prepare', w30OnlyCap, {
          agentBuildEnabled: true,
        }),
      ).toBe(true);

      // Must NOT accept checks=false, impact=false, local_files, or mismatched validation_max_cases
      expect(() =>
        validateCapabilities(makeW31Capabilities({ checks: false, impact: false })),
      ).toThrow(AgentContractError);
      expect(() =>
        validateCapabilities({ ...makeW31Capabilities(), local_files: true }),
      ).toThrow(AgentContractError);
      expect(() =>
        validateCapabilities(makeW31Capabilities({ validation_max_cases: 12 })),
      ).toThrow(AgentContractError);

      // 64-case candidate slot extraction & validateStatus(kind='validation')
      const fixture = loadW29Fixture();
      const seedCandidate = getSeedCandidate(fixture);
      const twelveSlots = Array.from({ length: 12 }, (_, idx) => makeCandidateItem(idx + 1, seedCandidate));
      const sixtyFourSlots = Array.from({ length: 64 }, (_, idx) => makeCandidateItem(idx + 1, seedCandidate));
      expect(extractValidatedCandidateSlots('validation', sixtyFourSlots)).toHaveLength(64);
      expect(() =>
        extractValidatedCandidateSlots(
          'validation',
          Array.from({ length: 65 }, (_, idx) => makeCandidateItem(idx + 1, seedCandidate)),
        ),
      ).toThrow(AgentContractError);
      expect(() =>
        extractValidatedCandidateSlots('validation', [
          { ...makeCandidateItem(1, seedCandidate), gap_codes: ['INVALID-UPPERCASE'] },
        ]),
      ).toThrow(AgentContractError);
      expect(() =>
        extractValidatedCandidateSlots('validation', [
          { ...makeCandidateItem(1, seedCandidate), unexpected_path: 'foo.ts' },
        ]),
      ).toThrow(AgentContractError);

      const statusPayload: AgentStatusResponse = {
        task_id: HEX32_A,
        generation: 1,
        state: 'WAITING_INPUT',
        pause_id: HEX32_C,
        remaining_ms: 5000,
        slots: [1, 2, 12],
      };
      const parsedStatus = validateStatus(statusPayload, 'validation');
      expect(parsedStatus.state).toBe('WAITING_INPUT');
      expect(parsedStatus.state === 'WAITING_INPUT' ? parsedStatus.slots : []).toEqual([1, 2, 12]);
      expect(() =>
        validateStatus(
          {
            task_id: HEX32_A,
            generation: 1,
            state: 'WAITING_INPUT',
            pause_id: HEX32_C,
            remaining_ms: 5000,
            slots: Array.from({ length: 65 }, (_, idx) => idx + 1),
          },
          'validation',
        ),
      ).toThrow(AgentContractError);

      // validateValidationResumed accepts pending_slots up to 64 and rejects 65 / extra keys
      const sixtyFourPending = Array.from({ length: 64 }, (_, idx) => idx + 1);
      const resumedOk = validateValidationResumed({
        task_id: HEX32_A,
        generation: 1,
        state: 'DONE',
        action: 'keep_pending',
        pending_slots: sixtyFourPending,
      });
      expect(resumedOk.state).toBe('DONE');
      expect(resumedOk.pending_slots).toHaveLength(64);
      expect(() =>
        validateValidationResumed({
          task_id: HEX32_A,
          generation: 1,
          state: 'DONE',
          action: 'keep_pending',
          pending_slots: Array.from({ length: 65 }, (_, idx) => idx + 1),
        }),
      ).toThrow(AgentContractError);
      expect(() =>
        validateValidationResumed({
          task_id: HEX32_A,
          generation: 1,
          state: 'CANCELLED',
          action: 'cancel',
          pending_slots: [],
          local_files: true,
        }),
      ).toThrow(AgentContractError);

      // LocalCoreApiClient.resumeValidationTask kind validation & completion flow
      const fetchCalls: Array<{ url: string; body: unknown }> = [];
      const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = init?.body ? JSON.parse(String(init.body)) : null;
        fetchCalls.push({ url, body });
        if (url.endsWith('/tasks') && init?.method === 'POST') {
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: 1,
              state: 'RUNNING',
              snapshot: HEX64,
            }),
            { status: 201 },
          );
        }
        if (url.endsWith('/candidates')) {
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: 1,
              state: 'WAITING_INPUT',
            }),
            { status: 200 },
          );
        }
        if ((url.endsWith(`/tasks/${HEX32_A}`) || url.includes(`/tasks/${HEX32_A}?`)) && init?.method !== 'POST') {
          return new Response(JSON.stringify(statusPayload), { status: 200 });
        }
        if (url.endsWith('/resume')) {
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: 1,
              state: 'CANCELLED',
              action: 'cancel',
              pending_slots: [],
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 });
      });

      const client = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:18080',
        token: 'tok_w31_secret',
        fetchFn: fetchFn as unknown as typeof fetch,
      });
      await client.createAgentTask(HEX32_B, {
        request_id: HEX32_C,
        kind: 'validation',
        generation: 1,
        snapshot: HEX64,
        scope: {
          kb_id: 'kb_1',
          old_doc: { doc_id: 'doc_old', version: 'v1' },
          meeting: { meeting_id: 'mtg_1', offset: 0 },
          new_doc: { doc_id: 'doc_new', version: 'v4' },
        },
      });
      await client.submitAgentCandidates(HEX32_B, HEX32_A, {
        generation: 1,
        snapshot: HEX64,
        items: twelveSlots,
      });
      await client.getAgentTaskStatus(HEX32_B, HEX32_A, 1);
      const resumed = await client.resumeValidationTask(HEX32_B, HEX32_A, {
        generation: 1,
        snapshot: HEX64,
        pause_id: HEX32_C,
        action: 'cancel',
      });
      expect(resumed.state).toBe('CANCELLED');
      expect(resumed.action).toBe('cancel');
      expect(fetchCalls.some((c) => c.url.endsWith('/resume'))).toBe(true);
    });

    it('enforces memoryBuild short-circuit, zero HTTP probe when disabled, and Workspace dual-gate isolation', async () => {
      // Dynamic check of memoryBuild === true short-circuit
      vi.resetModules();
      vi.doMock('../src/review/availability', () => ({ memoryBuild: true }));
      const regWithJ4 = await import('../src/agent/registry');
      expect(regWithJ4.isW31ValidationBuildEnabled(true, true, true, true)).toBe(false);
      expect(regWithJ4.isW31LocalFilesBuildEnabled(true, true, true, true, true)).toBe(false);
      vi.doUnmock('../src/review/availability');
      vi.resetModules();

      expect(isW31ValidationBuildEnabled(true, true, true, false)).toBe(false);
      expect(isW31ValidationBuildEnabled(true, true, true, true)).toBe(true);
      expect(isW31LocalFilesBuildEnabled(true, true, true, true, false)).toBe(false);
      expect(isW31LocalFilesBuildEnabled(true, true, true, true, true)).toBe(true);

      // 0 HTTP calls when build flag is false
      const mkTransport = (getAgentCapabilities: () => Promise<AgentCapabilities>) => ({
        getAgentCapabilities,
        createAgentTask: vi.fn(),
        submitAgentCandidates: vi.fn(),
        getAgentTaskStatus: vi.fn(),
        resumeAgentTask: vi.fn(),
        cancelAgentTask: vi.fn(),
        releaseAgentTask: vi.fn(),
      });
      const probeMock = vi.fn(async () => makeW31Capabilities());
      const disabledProbe = await probeValidationCapabilities(
        mkTransport(probeMock),
        undefined,
        {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: false,
        },
      );
      expect(disabledProbe).toEqual({ available: false, reason: 'build_disabled' });
      expect(probeMock).not.toHaveBeenCalled();

      // Returns validation_not_enabled on w30.1 server and mismatch on malformed w31.1
      const capDisabledProbe = await probeValidationCapabilities(
        mkTransport(async () => makeW30Capabilities()),
        undefined,
        {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: true,
        },
      );
      expect(capDisabledProbe).toEqual({ available: false, reason: 'validation_not_enabled' });

      const capMismatchProbe = await probeValidationCapabilities(
        mkTransport(async () => makeW31Capabilities({ checks: false, impact: false })),
        undefined,
        {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: true,
        },
      );
      expect(capMismatchProbe).toEqual({ available: false, reason: 'mismatch' });

      // getRegisteredAgentViews strict dual-gate check
      expect(
        getRegisteredAgentViews(makeW30Capabilities(), {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: true,
        }),
      ).not.toContain('checks');
      expect(
        getRegisteredAgentViews(makeW31Capabilities(), {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: false,
        }),
      ).not.toContain('impact');
      expect(
        getRegisteredAgentViews(makeW31Capabilities(), {
          agentBuildEnabled: true,
          auditBuildEnabled: true,
          lineageBuildEnabled: true,
          validationBuildEnabled: true,
        }),
      ).toEqual(['prepare', 'audit', 'history-line', 'coach', 'checks', 'impact']);

      const fixture = loadW29Fixture();
      const materials = buildInitialFlowMaterials(fixture);
      const mockValidationHttpCalls = vi.fn();

      // (a) Ordinary / W30 build: tabs hidden, 0 validation HTTP calls
      const { rerender } = render(
        <AgentPrepareWorkspace
          capabilities={makeW30Capabilities()}
          onClose={() => {}}
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={false}
          localFilesBuildEnabled={false}
          w31Props={{
            initialMaterials: materials,
            initialDraftVersion: 'v4',
            api: {
              listKnowledgeBases: vi.fn(),
              listKbDocuments: vi.fn(),
              listMeetings: vi.fn(),
              getDocumentDetail: vi.fn(),
              getMeetingUtterances: vi.fn(),
              createAgentTask: mockValidationHttpCalls,
            },
          }}
        />,
      );
      expect(screen.queryByTestId('agent-tab-checks')).toBeNull();
      expect(screen.queryByTestId('agent-tab-impact')).toBeNull();
      expect(mockValidationHttpCalls).not.toHaveBeenCalled();

      // (b) w31.1 capability present, build flag still false -> STILL hidden
      rerender(
        <AgentPrepareWorkspace
          capabilities={makeW31Capabilities()}
          onClose={() => {}}
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={false}
          localFilesBuildEnabled={false}
          w31Props={{ initialMaterials: materials, initialDraftVersion: 'v4' }}
        />,
      );
      expect(screen.queryByTestId('agent-tab-checks')).toBeNull();
      expect(screen.queryByTestId('agent-tab-impact')).toBeNull();

      // (c) build flag true, w30.1 server (validation absent) -> STILL hidden
      rerender(
        <AgentPrepareWorkspace
          capabilities={makeW30Capabilities()}
          onClose={() => {}}
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={true}
          localFilesBuildEnabled={false}
          w31Props={{ initialMaterials: materials, initialDraftVersion: 'v4' }}
        />,
      );
      expect(screen.queryByTestId('agent-tab-checks')).toBeNull();
      expect(screen.queryByTestId('agent-tab-impact')).toBeNull();

      // (d) Both enabled -> Checks & Impact tabs mounted, switching preserves v4 & order inputs
      rerender(
        <AgentPrepareWorkspace
          capabilities={makeW31Capabilities()}
          onClose={() => {}}
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={true}
          localFilesBuildEnabled={false}
          w31Props={{ initialMaterials: materials, initialDraftVersion: 'v4' }}
        />,
      );
      expect(screen.getByTestId('agent-tab-checks')).toBeTruthy();
      expect(screen.getByTestId('agent-tab-impact')).toBeTruthy();

      fireEvent.click(screen.getByTestId('agent-tab-checks'));
      expect(screen.getByTestId('w31-workspace-checks')).toBeTruthy();
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-draft-version')).toBe('v4');

      // Switch to counter inside Workspace -> pick seckill -> switch to Workspace Impact -> stays v4 & seckill!
      fireEvent.click(screen.getByTestId('w31-flow-tab-counter'));
      fireEvent.click(screen.getByTestId('ce-order-seckill'));
      fireEvent.click(screen.getByTestId('agent-tab-impact'));
      expect(screen.getByTestId('w31-workspace-impact')).toBeTruthy();
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-draft-version')).toBe('v4');
      expect(screen.getByTestId('w31-locked-order-badge').textContent).toContain('秒杀订单');
    });
  });

  describe('W31-07-03: Local material revoke/zeroing on revoke, v4->v3, same-name swap, stale & manual rebuild', () => {
    it('hides local material pick when build flag is false even if bridge exists', () => {
      const fixture = loadW29Fixture();
      const materials = buildInitialFlowMaterials(fixture);
      const mock = makeBridgeMock();
      attachAgentMaterialBridge(mock.bridge);

      render(
        <ValidationFlow
          initialMaterials={materials}
          initialDraftVersion="v4"
          initialStage="materials"
          validationBuildEnabled={true}
          localFilesBuildEnabled={false}
        />,
      );

      expect(screen.getByTestId('w31-local-files-unavailable')).toBeTruthy();
      expect(screen.queryByTestId('w31-material-pick-btn')).toBeNull();
      expect(mock.pick).not.toHaveBeenCalled();
    });

    it('immediately calls revoke and clears code snippets/lines across all 4 invalidation triggers + manual rebuild', async () => {
      const fixture = loadW29Fixture();
      const materials = buildInitialFlowMaterials(fixture);

      let mode: 'normal' | 'swap_ref' | 'stale_error' = 'normal';
      const mock = makeBridgeMock({
        initialMaterialRef: 'ref_orig_01',
        onMatch: async (grantId) => {
          if (mode === 'swap_ref') {
            return {
              ok: true,
              grantId,
              files: makeSyntheticMatchedFiles('ref_swapped_same_name_99'),
            };
          }
          if (mode === 'stale_error') {
            return {
              ok: false,
              code: 'stale',
              message: 'file changed on disk',
            };
          }
          return {
            ok: true,
            grantId,
            files: makeSyntheticMatchedFiles('ref_orig_01'),
          };
        },
      });
      attachAgentMaterialBridge(mock.bridge);

      render(
        <ValidationFlow
          initialMaterials={materials}
          initialDraftVersion="v4"
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={true}
          localFilesBuildEnabled={true}
        />,
      );

      async function authorizeHelper() {
        fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
        fireEvent.click(screen.getByTestId('w31-material-pick-btn'));
        await waitFor(() => expect(screen.getByTestId('w31-material-preview-panel')).toBeTruthy());
        fireEvent.click(screen.getByTestId('w31-material-authorize-btn'));
        await waitFor(() =>
          expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe(
            'authorized',
          ),
        );
        const impactPanel = screen.getByTestId('w31-impact-panel');
        expect(impactPanel.textContent).toContain('orderClose.ts');
        expect(impactPanel.textContent).toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
        expect(within(impactPanel).getByTestId('w31-impact-match-line-0').textContent).toContain('14');
        expect(impactPanel.textContent).toContain(IMPACT_NON_PROOF_DISCLAIMER);
      }

      // Trigger (a): Explicit user revoke button in Impact
      await authorizeHelper();
      const revokeBeforeA = mock.revoke.mock.calls.length;
      fireEvent.click(screen.getByTestId('w31-impact-revoke-btn'));
      expect(mock.revoke.mock.calls.length).toBe(revokeBeforeA + 1);
      expect(mock.revoke.mock.calls[revokeBeforeA]?.[0]).toEqual({ grantId: 'grant_secret_999' });
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe('revoked');
      expect(screen.getByTestId('w31-impact-no-code')).toBeTruthy();
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('orderClose.ts');
      expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();

      // Manual rebuild restores clean no-code checklist
      fireEvent.click(screen.getByTestId('w31-impact-rebuild-btn'));
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe('unrequested');
      expect(screen.getByTestId('w31-impact-no-code')).toBeTruthy();
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');

      // Trigger (b): Switching v4 -> v3 immediately revokes authorization, clears snippets, collapses Checks drilldown
      await authorizeHelper();
      fireEvent.click(screen.getByTestId('w31-flow-tab-checks'));
      const firstToggle = screen.getAllByTestId(/^checks-toggle-drilldown-/)[0]!;
      const expandedCaseId = firstToggle.getAttribute('data-testid')!.replace('checks-toggle-drilldown-', '');
      fireEvent.click(firstToggle);
      expect(screen.getByTestId(`checks-drilldown-${expandedCaseId}`)).toBeTruthy();

      const revokeBeforeB = mock.revoke.mock.calls.length;
      fireEvent.click(screen.getByTestId('w31-draft-v3'));
      expect(mock.revoke.mock.calls.length).toBe(revokeBeforeB + 1);
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-draft-version')).toBe('v3');
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe('revoked');
      expect(screen.queryByTestId(`checks-drilldown-${expandedCaseId}`)).toBeNull();
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
      expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();

      // Switch explicitly back to v4 before testing same-name swap & stale
      fireEvent.click(screen.getByTestId('w31-draft-v4'));

      // Trigger (c): Same-name replacement (`expectedMaterialRefByName` mismatch on rematch)
      mode = 'normal';
      await authorizeHelper();
      mode = 'swap_ref';
      const revokeBeforeC = mock.revoke.mock.calls.length;
      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      fireEvent.click(screen.getByTestId('w31-material-rematch-btn'));
      await waitFor(() =>
        expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe(
          'stale',
        ),
      );
      expect(mock.revoke.mock.calls.length).toBe(revokeBeforeC + 1);
      expect(screen.getByTestId('w31-material-notice').textContent).toContain('同名替换');
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
      expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();

      // Trigger (d): Bridge `match` returns `{ ok: false, code: 'stale' }`
      mode = 'normal';
      await authorizeHelper();
      mode = 'stale_error';
      const revokeBeforeD = mock.revoke.mock.calls.length;
      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      fireEvent.click(screen.getByTestId('w31-material-rematch-btn'));
      await waitFor(() =>
        expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe(
          'stale',
        ),
      );
      expect(mock.revoke.mock.calls.length).toBe(revokeBeforeD + 1);
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-no-code')).toBeTruthy();
      expect(screen.getByTestId('w31-impact-panel').textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
      expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();

      // Manual rebuild works after stale as well
      fireEvent.click(screen.getByTestId('w31-impact-rebuild-btn'));
      expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe('unrequested');
      expect(screen.getByTestId('w31-impact-no-code')).toBeTruthy();

      // Zero browser persistence leakage
      expect(window.localStorage.length).toBe(0);
      expect(window.sessionStorage.length).toBe(0);

      // Source isolation audit across Batch IV files
      for (const rel of [
        'src/agent/ValidationFlow.tsx',
        'src/agent/Workspace.tsx',
        'src/agent/registry.ts',
        'src/agent/api.ts',
        'src/services/apiClient.ts',
      ]) {
        const src = fs.readFileSync(path.join(FRONTEND_ROOT, rel), 'utf-8');
        expect(src).not.toMatch(/localStorage|sessionStorage|indexedDB/);
        expect(src).not.toMatch(/from\s+['"](?:electron|fs|node:fs|child_process|node:child_process)['"]/);
      }
    });
  });

  describe('Review regressions for live selection and material ownership', () => {
    const fileProps = {
      agentBuildEnabled: true, auditBuildEnabled: true, lineageBuildEnabled: true,
      validationBuildEnabled: true, localFilesBuildEnabled: true,
    };

    it.each(['pick', 'authorize', 'match'] as const)(
      'R08 host invalidation drops a late %s response and does not re-open the preview',
      async (step) => {
        const mock = makeBridgeMock();
        attachAgentMaterialBridge(mock.bridge);
        let resume!: () => void;
        const gate = new Promise<void>((resolve) => { resume = resolve; });
        const delay = async <T,>(call: Promise<T>) => {
          const value = await call;
          await gate;
          return value;
        };
        if (step === 'pick') mock.bridge.pick = (req) => delay(mock.pick(req));
        if (step === 'authorize') mock.bridge.authorize = (req) => delay(mock.authorize(req));
        if (step === 'match') mock.bridge.match = (req) => delay(mock.match(req));
        const materials = buildInitialFlowMaterials(loadW29Fixture());
        render(<ValidationFlow initialMaterials={materials} initialStage="materials" {...fileProps} />);
        fireEvent.click(screen.getByTestId('w31-material-pick-btn'));
        if (step !== 'pick') {
          fireEvent.click(await screen.findByTestId('w31-material-authorize-btn'));
        }
        await waitFor(() => expect(mock[step]).toHaveBeenCalledTimes(1));
        fireEvent(window, new Event('w31-materials-revoked'));
        await act(async () => { resume(); await gate; });
        expect(mock.revoke).toHaveBeenCalled();
        expect(screen.getByTestId('w31-validation-flow')).toHaveAttribute('data-material-status', 'revoked');
        expect(screen.queryByTestId('w31-material-preview-panel')).toBeNull();
        expect(screen.queryByTestId('w31-material-authorized-summary')).toBeNull();
        if (step !== 'match') expect(mock.match).not.toHaveBeenCalled();
        fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
        expect(screen.getByTestId('w31-impact-panel')).not.toHaveTextContent('orderClose.ts');
        expect(screen.getByTestId('w31-impact-no-code')).toBeInTheDocument();
      },
    );

    it('R08 tolerates native picker blur but purges an already displayed match on host revocation', async () => {
      const mock = makeBridgeMock();
      attachAgentMaterialBridge(mock.bridge);
      render(<ValidationFlow initialMaterials={buildInitialFlowMaterials(loadW29Fixture())}
        initialStage="materials" {...fileProps} />);
      fireEvent.click(screen.getByTestId('w31-material-pick-btn'));
      fireEvent(window, new Event('blur'));
      fireEvent.click(await screen.findByTestId('w31-material-authorize-btn'));
      expect(await screen.findByTestId('w31-impact-match-line-0')).toHaveTextContent('14');
      fireEvent(window, new Event('w31-materials-revoked'));
      expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();
      expect(screen.getByTestId('w31-impact-panel')).not.toHaveTextContent('orderClose.ts');
      expect(screen.getByTestId('w31-impact-panel')).not.toHaveTextContent('SECKILL_ORDER_TIMEOUT_MINUTES');
      expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('满 15 分钟');
    });

    it('R09 switching in the simulator never attributes v4 evidence to v3, even on manual rebuild', () => {
      const mock = makeBridgeMock();
      attachAgentMaterialBridge(mock.bridge);
      render(<ValidationFlow initialMaterials={buildInitialFlowMaterials(loadW29Fixture())}
        initialStage="counter" {...fileProps} />);
      fireEvent.click(screen.getByTestId('ce-draft-v3'));
      expect(screen.getByTestId('ce-draft-v3')).toHaveAttribute('aria-pressed', 'true');
      expect(screen.getByTestId('w31-locked-draft-badge')).toHaveTextContent('v3');
      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      expect(screen.getByTestId('w31-material-pick-btn')).toBeDisabled();
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      fireEvent.click(screen.getByTestId('w31-impact-rebuild-btn'));
      expect(screen.getByTestId('w31-impact-col-rule-basis')).not.toHaveTextContent('满 15 分钟');
      fireEvent.click(screen.getByTestId('w31-draft-v4'));
      expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('满 15 分钟');
    });

    it('R02/R07 loads selected local API documents only on submit and clears evidence on version drift', async () => {
      const fixture = loadW29Fixture();
      const kb = { id: 'kb_order_01', name: '评审库', enabled: true };
      const meeting = {
        id: 'mtg_w29_syn_001', offset: 0, title: '订单规则评审', status: 'ended', source_mode: 'live',
        started_at: '2025-02-01T10:00:00Z', ended_at: '2025-02-01T10:30:00Z',
        duration_s: 1800, utterance_count: fixture.rows.length, speaker_count: 2, segment_count: 1, has_summary: false,
      };
      const docs = Object.values(fixture.mat.documents).map((d) => ({
        id: d.doc_id, kb_id: kb.id, version: d.version, filename: d.version + '.md', file_ext: '.md',
        chunk_count: d.chunks.length, file_size: 500, status: 'ready' as const, enabled: true,
        created_at: '', updated_at: '', error_message: '',
      }));
      const bodies: string[] = [];
      let drift = false;
      let taskCount = 0;
      const api = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:18080', token: 'synthetic',
        fetchFn: async (url, init) => {
          const path = new URL(String(url)).pathname;
          const reply = (value: unknown, status = 200) =>
            new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
          if (path.endsWith('/kbs')) return reply({ items: [kb] });
          if (path.endsWith('/documents')) return reply({ items: docs });
          if (path.endsWith('/meetings')) return reply({ items: [meeting], total: 1 });
          if (path.endsWith('/utterances')) return reply({ items: fixture.rows });
          const meta = docs.find((d) => path.endsWith('/documents/' + d.id));
          if (meta) {
            bodies.push(meta.id);
            const doc = Object.values(fixture.mat.documents).find((d) => d.doc_id === meta.id)!;
            return reply({
              document: drift ? { ...meta, version: 'v5' } : meta,
              chunks: doc.chunks.map(({ chunk_id, ...chunk }) => ({ id: chunk_id, ...chunk })),
            });
          }
          const body = JSON.parse(String(init?.body ?? '{}'));
          const task = { task_id: HEX32_A, generation: body.generation };
          if (path.endsWith('/tasks') && body.kind === 'validation') {
            taskCount++;
            return reply({ ...task, snapshot: body.snapshot, state: 'RUNNING' }, 201);
          }
          if (path.endsWith('/candidates')) return reply({ ...task, state: 'DONE' });
          return reply({ ...task, state: 'CANCELLED' });
        },
      });
      const onSelectKb = vi.fn();
      const { items } = await api.listKnowledgeBases();
      render(<ValidationFlow api={api} knowledgeBases={items} meetings={[meeting]}
        documents={docs} onSelectKb={onSelectKb} />);
      const change = (name: string, value: string) => fireEvent.change(screen.getByLabelText(name), { target: { value } });
      change('知识库', kb.id);
      expect(onSelectKb).toHaveBeenCalledWith(kb.id);
      change('主会定稿', meeting.id);
      change('会前旧稿', fixture.mat.documents.v1.doc_id);
      change('会后新稿', fixture.mat.documents.v4.doc_id);
      expect(bodies).toEqual([]);
      fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
      await waitFor(() => expect(screen.getByTestId('w31-task-status')).toHaveTextContent('ready'));
      expect(taskCount).toBe(1);
      expect(bodies).toEqual([fixture.mat.documents.v1.doc_id, fixture.mat.documents.v4.doc_id]);
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('满 15 分钟');
      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      change('会后新稿', fixture.mat.documents.v3.doc_id);
      drift = true;
      fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
      await waitFor(() => expect(screen.getByTestId('w31-task-status')).toHaveTextContent('stale'));
      expect(taskCount).toBe(1);
      fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
      expect(screen.getByTestId('w31-impact-col-rule-basis')).not.toHaveTextContent('满 15 分钟');
    });
  });

  describe('W31-07-04: Canonical w31.1 digest parity & zero code/path/grantId/materialRef HTTP leakage', () => {
    it('computes exact w31.1 canonical digest matching 7-element meeting_proj semantics', async () => {
      const oldChunks: AuditChunkItem[] = [
        { chunk_id: 'c_old_1', heading_path: '1.1', content: '普通订单超时30分钟关闭。' },
      ];
      const newChunks: AuditChunkItem[] = [
        { chunk_id: 'c_new_1', heading_path: '2.1', content: '秒杀订单15分钟关闭，普通订单30分钟关闭。' },
      ];
      const baseUtterances: MeetingUtterance[] = [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_1',
          speaker_id: 'spk_pm',
          speaker_name: '产品经理A',
          speaker_color: '#2563eb',
          channel: 'mic',
          start_ms: 0,
          end_ms: 1500,
          text: '秒杀订单十五分钟未支付必须释放库存。',
        },
      ];

      const dUtc = await computeValidationCanonicalDigest({
        kb_id: 'kb_1',
        old_doc: { doc_id: 'doc_old', version: 'v1', chunks: oldChunks },
        meeting: {
          meeting_id: 'mtg_1',
          offset: 0,
          title: '需求评审会',
          started_at: '2026-12-20T09:00:00Z',
          ended_at: '2026-12-20T10:00:00.000Z',
        },
        utterances: baseUtterances,
        new_doc: { doc_id: 'doc_new', version: 'v4', chunks: newChunks },
      });

      // +08:00 representation of identical instant must yield IDENTICAL digest
      const dPlus8 = await computeValidationCanonicalDigest({
        kb_id: 'kb_1',
        old_doc: { doc_id: 'doc_old', version: 'v1', chunks: oldChunks },
        meeting: {
          meeting_id: 'mtg_1',
          offset: 0,
          title: '需求评审会',
          started_at: '2026-12-20T17:00:00+08:00',
          ended_at: '2026-12-20T18:00:00+08:00',
        },
        // Changing speaker_name only (keeping speaker_id) MUST NOT alter digest
        utterances: [{ ...baseUtterances[0]!, speaker_name: '已改名说话人' }],
        new_doc: { doc_id: 'doc_new', version: 'v4', chunks: newChunks },
      });
      expect(dUtc.snapshot).toMatch(/^[0-9a-f]{64}$/);
      expect(dPlus8.snapshot).toBe(dUtc.snapshot);

      // Changing meeting title MUST change digest (included in 7-element meeting_proj)
      const dTitleChanged = await computeValidationCanonicalDigest({
        kb_id: 'kb_1',
        old_doc: { doc_id: 'doc_old', version: 'v1', chunks: oldChunks },
        meeting: {
          meeting_id: 'mtg_1',
          offset: 0,
          title: '临时修改标题',
          started_at: '2026-12-20T09:00:00Z',
          ended_at: '2026-12-20T10:00:00Z',
        },
        utterances: baseUtterances,
        new_doc: { doc_id: 'doc_new', version: 'v4', chunks: newChunks },
      });
      expect(dTitleChanged.snapshot).not.toBe(dUtc.snapshot);
    });

    it('sends strictly opaque candidates via LocalCoreApiClient with 0 bytes of code, paths, filenames, grantId or materialRef', async () => {
      const fixture = loadW29Fixture();
      const materials: ValidationFlowMaterials = {
        ...buildInitialFlowMaterials(fixture),
        initialSnapshotKey: undefined,
      };

      const capturedRequests: Array<{ method: string; url: string; bodyText: string }> = [];
      let currentStatusState: 'WAITING_INPUT' | 'DONE' = 'WAITING_INPUT';

      const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        const bodyText = init?.body ? String(init.body) : '';
        capturedRequests.push({ method, url, bodyText });

        if (url.endsWith('/capabilities')) {
          return new Response(JSON.stringify(makeW31Capabilities()), { status: 200 });
        }
        if (url.endsWith('/tasks') && method === 'POST') {
          const parsed = JSON.parse(bodyText);
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: parsed.generation,
              state: 'RUNNING',
              snapshot: parsed.snapshot,
            }),
            { status: 201 },
          );
        }
        if (url.endsWith('/candidates') && method === 'POST') {
          const parsed = JSON.parse(bodyText);
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: parsed.generation,
              state: 'WAITING_INPUT',
            }),
            { status: 200 },
          );
        }
        if ((url.endsWith(`/tasks/${HEX32_A}`) || url.includes(`/tasks/${HEX32_A}?`)) && method === 'GET') {
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: 1,
              state: currentStatusState,
              pause_id: HEX32_C,
              remaining_ms: 5000,
              slots: [1],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/resume') && method === 'POST') {
          currentStatusState = 'DONE';
          return new Response(
            JSON.stringify({
              task_id: HEX32_A,
              generation: 1,
              state: 'DONE',
              action: 'keep_pending',
              pending_slots: [1],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/release') || url.endsWith('/cancel')) {
          return new Response(
            JSON.stringify({ task_id: HEX32_A, generation: 1, state: 'CANCELLED' }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ detail: 'unexpected endpoint' }), { status: 404 });
      });

      const client = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:18080',
        token: 'tok_w31_int',
        fetchFn: fetchFn as unknown as typeof fetch,
      });

      // Authorize sensitive desktop material with secret tokens that MUST NEVER reach backend
      const secretSnippet = 'export const SECRET_SENTINEL_SECKILL_TIMEOUT = 15; // C:\\Users\\dev\\secret_repo\\orderClose.ts';
      const bridge: AgentMaterialBridge = {
        pick: vi.fn(async () => ({
          ok: true as const,
          pickToken: 'pick_secret_777',
          expiresInMs: 60_000,
          files: [
            {
              previewId: 'prev_secret_1',
              displayName: 'orderClose.ts',
              ext: '.ts' as const,
              lineCount: 19,
              sizeBytes: 420,
            },
          ],
          rejected: [],
        })),
        authorize: vi.fn(async () => ({
          ok: true as const,
          grantId: 'grant_secret_999',
          scopeSnapshot: 'snap_unused',
          files: [
            {
              materialRef: 'ref_secret_material_888',
              displayName: 'orderClose.ts',
              ext: '.ts' as const,
              lineCount: 19,
              sizeBytes: 420,
              contentSha256: 'f'.repeat(64),
            },
          ],
          rejected: [],
        })),
        match: vi.fn(async (req) => ({
          ok: true as const,
          grantId: req.grantId,
          files: [
            {
              materialRef: 'ref_secret_material_888',
              displayName: 'orderClose.ts',
              matches: [
                {
                  category: 'timeout_constant' as const,
                  lineNumber: 7,
                  startLine: 5,
                  endLine: 9,
                  snippet: secretSnippet,
                  inCommentOrString: false,
                },
              ],
            },
          ],
        })),
        revoke: vi.fn(async () => ({ ok: true as const })),
      };
      attachAgentMaterialBridge(bridge);

      render(
        <ValidationFlow
          api={client}
          initialMaterials={materials}
          initialDraftVersion="v4"
          autoStartTask={true}
          agentBuildEnabled={true}
          auditBuildEnabled={true}
          lineageBuildEnabled={true}
          validationBuildEnabled={true}
          localFilesBuildEnabled={true}
        />,
      );

      // Wait until autoStartTask reaches waiting_input
      await waitFor(() =>
        expect(screen.getByTestId('w31-waiting-input-bar')).toBeTruthy(),
      );

      // Authorize local desktop material alongside active backend task, then resume keep_pending
      fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
      fireEvent.click(screen.getByTestId('w31-material-pick-btn'));
      await waitFor(() => expect(screen.getByTestId('w31-material-authorize-btn')).toBeTruthy());
      fireEvent.click(screen.getByTestId('w31-material-authorize-btn'));
      await waitFor(() =>
        expect(screen.getByTestId('w31-validation-flow').getAttribute('data-material-status')).toBe(
          'authorized',
        ),
      );
      fireEvent.click(screen.getByTestId('w31-resume-keep-pending'));
      await waitFor(() =>
        expect(screen.getByTestId('w31-task-status').textContent).toContain('kept_pending'),
      );

      const createReq = capturedRequests.find((r) => r.url.endsWith('/tasks') && r.method === 'POST');
      const submitReq = capturedRequests.find((r) => r.url.endsWith('/candidates') && r.method === 'POST');
      const resumeReq = capturedRequests.find((r) => r.url.endsWith('/resume') && r.method === 'POST');
      expect(createReq).toBeDefined();
      expect(submitReq).toBeDefined();
      expect(resumeReq).toBeDefined();

      const parsedCreate = JSON.parse(createReq!.bodyText);
      expect(parsedCreate.kind).toBe('validation');
      expect(parsedCreate.snapshot).toMatch(/^[0-9a-f]{64}$/);

      const parsedSubmit = JSON.parse(submitReq!.bodyText);
      expect(parsedSubmit.items.length).toBeGreaterThan(0);
      expect(parsedSubmit.items[0].slot).toBe(1);
      expect(Object.keys(parsedSubmit.items[0]).sort()).toEqual(
        Object.keys(getSeedCandidate(fixture)).sort(),
      );

      const serializedAllRequests = JSON.stringify(capturedRequests);
      for (const secretToken of [
        'orderClose.ts',
        'SECRET_SENTINEL_SECKILL_TIMEOUT',
        'secret_repo',
        'grant_secret_999',
        'ref_secret_material_888',
        'pick_secret_777',
        'C:\\Users',
      ]) {
        expect(serializedAllRequests).not.toContain(secretToken);
      }
    });
  });
});
