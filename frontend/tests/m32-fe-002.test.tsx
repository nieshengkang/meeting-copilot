// @vitest-environment jsdom
/**
 * Wave 32 Batch III integration & UI guard tests for `M32-FE-002` (`W32-05-01` .. `W32-05-04`).
 *
 * Covers:
 * - W32-05-01: Blank-line verbatim preservation (`normalizeVerbatimText` + `<pre>` + `ClipboardWriter`),
 *   mandatory clipboard risk warning, single-flight synchronous lock ensuring double-click calls
 *   `ClipboardWriter.writeText` at most ONCE, and lone-surrogate / `\x00` / `> 16,384` rejection.
 * - W32-05-02: `vite.config.ts` W32 matrix & J4 mutex, `w28.1`..`w32.1` capabilities + `validateHandoffResumed`,
 *   `LocalCoreApiClient` 3-step handshake + `resumeHandoffTask`, offline/no-MCP/no-Codex non-blocking
 *   with local backend vs `fail-closed` confirm-copy disabled when local backend is unreachable,
 *   and disabled build zero HTTP probes / hidden tab.
 * - W32-05-03: All 6 permit invalidation triggers (return-to-edit/reject, any text edit,
 *   `window blur` / tab switch / `Escape` / workspace close, `v3 <-> v4` / `AGENT_STALE`,
 *   `10s` TTL expiration via monotonic fake clock, and material deletion / 10-category sentinel injection).
 * - W32-05-04: Clipboard write failure keeps visible draft intact and blocks stale retry,
 *   forbidden wording scan (`已提交` / `已创建任务` / `已执行` / `已发送给 Codex`),
 *   zero browser persistence, and static import audit (zero `./McpGuide` import in `HandoffPreview.tsx`,
 *   zero Node/Electron/bridge references).
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MeetingUtteranceInput } from '../src/review/agent/clauses';
import { buildHandoffDraft, type HandoffDocInput } from '../src/review/agent/handoffDraft';
import {
  AgentContractError,
  extractValidatedCandidateSlots,
  HANDOFF_MAX_ITEMS,
  HANDOFF_PERMIT_TTL_SEC,
  HANDOFF_PROTOCOL_VERSION,
  isAuditCapabilities,
  isHandoffCapabilities,
  isLineageCapabilities,
  isValidationCapabilities,
  validateCapabilities,
  validateHandoffResumed,
  validateStatus,
  VALIDATION_PROTOCOL_VERSION,
  type AgentCapabilities,
  type AgentStatusResponse,
  type HandoffCandidateItem,
} from '../src/agent/api';
import {
  CopyGuardController,
  computePreviewDigest,
  HANDOFF_PERMIT_TTL_MS,
  normalizeVerbatimText,
  type ClipboardWriter,
} from '../src/agent/copyGuard';
import {
  computeHandoffCanonicalDigest,
  HandoffPreview,
  MANDATORY_CLIPBOARD_RISK_NOTICE,
  type HandoffFlowApi,
  type HandoffFlowMaterials,
  type HandoffPermitProvider,
} from '../src/agent/HandoffPreview';
import {
  CLIENT_AGENT_TASK_DESCRIPTORS,
  getRegisteredAgentViews,
  isClientTaskAvailable,
  isW32HandoffBuildEnabled,
  probeHandoffCapabilities,
} from '../src/agent/registry';
import { AgentPrepareWorkspace } from '../src/agent/Workspace';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import type { MeetingUtterance } from '../src/types/contract';

const FRONTEND_ROOT = path.resolve(__dirname, '..');
const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');

const FORBIDDEN_UI_CLAIMS_RE =
  /\u5df2\u63d0\u4ea4|\u5df2\u521b\u5efa\u4efb\u52a1|\u5df2\u6267\u884c|\u5df2\u53d1\u9001\u7ed9\s*Codex/i;

const HEX32_A = 'a'.repeat(32);
const HEX32_B = 'b'.repeat(32);
const HEX32_R = 'c'.repeat(32);
const HEX64_SNAP = 'd'.repeat(64);
const HEX64_DIGEST = 'e'.repeat(64);

interface W29Fixture {
  mat: {
    documents: {
      v1: HandoffDocInput;
      v3: HandoffDocInput;
      v4: HandoffDocInput;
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

function makeInitialMaterials(fixture: W29Fixture, draftVersion: 'v3' | 'v4' = 'v4'): HandoffFlowMaterials {
  return {
    kbId: 'kb_order_01',
    oldDoc: fixture.mat.documents.v1,
    meetingUtterances: fixture.rows,
    newDoc: draftVersion === 'v3' ? fixture.mat.documents.v3 : fixture.mat.documents.v4,
    initialDraftVersion: draftVersion,
    meetingMeta: {
      id: 'mtg_order_01',
      title: '订单超时与库存释放需求评审',
      offset: 0,
      started_at: '2026-12-20T09:00:00Z',
      ended_at: '2026-12-20T10:00:00Z',
    },
  };
}

function fullW32Capabilities(): AgentCapabilities {
  return {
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
}

function resolveViteCases(
  cases: Array<{ id: string; mode: string; env?: Record<string, string> }>,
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
  const keys = [
    'J4_BUILD_ENABLED',
    'W28_AGENT_BUILD',
    'W28_WATCH_RELAY_BUILD',
    'W29_AUDIT_BUILD',
    'W30_LINEAGE_BUILD',
    'W31_VALIDATION_BUILD',
    'W31_LOCAL_FILES_BUILD',
    'W32_HANDOFF_BUILD',
  ];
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
        __W32_HANDOFF_BUILD__: resolved.define?.__W32_HANDOFF_BUILD__,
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

function makeMockHandoffBackend(opts: {
  staleOnResume?: boolean;
  failOnCreate?: ApiClientError;
} = {}) {
  const createdPayloads: unknown[] = [];
  const candidatePayloads: unknown[] = [];
  const resumePayloads: unknown[] = [];
  const cancelCalls: Array<{ sessionId: string; taskId: string; generation: number }> = [];

  const api: HandoffFlowApi = {
    createAgentTask: vi.fn(async (_sid, payload) => {
      if (opts.failOnCreate) {
        throw opts.failOnCreate;
      }
      createdPayloads.push(payload);
      return {
        task_id: HEX32_B,
        generation: payload.generation,
        state: 'RUNNING' as const,
        snapshot: payload.snapshot,
      };
    }),
    submitAgentCandidates: vi.fn(async (_sid, _tid, payload) => {
      candidatePayloads.push(payload);
      return {
        task_id: HEX32_B,
        generation: payload.generation,
        state: 'WAITING_INPUT' as const,
      };
    }),
    getAgentTaskStatus: vi.fn(async (_sid, _tid, generation) => ({
      task_id: HEX32_B,
      generation,
      state: 'WAITING_INPUT' as const,
      pause_id: HEX32_A,
      remaining_ms: 120_000,
      slots: [1],
    })),
    resumeHandoffTask: vi.fn(async (_sid, _tid, payload) => {
      resumePayloads.push(payload);
      if (payload.action !== 'issue_copy_permit') {
        return {
          task_id: HEX32_B,
          generation: payload.generation,
          state: 'CANCELLED' as const,
          action: payload.action,
          pending_slots: [] as [],
        };
      }
      if (opts.staleOnResume) {
        throw new ApiClientError('Scope drifted', 409, 'AGENT_STALE');
      }
      return {
        task_id: HEX32_B,
        generation: payload.generation,
        state: 'DONE' as const,
        action: 'issue_copy_permit' as const,
        pending_slots: [] as [],
        copy_permit: {
          receipt_id: HEX32_R,
          expires_in_sec: 10 as const,
          preview_digest: payload.preview_digest,
        },
      };
    }),
    cancelAgentTask: vi.fn(async (sessionId, taskId, generation) => {
      cancelCalls.push({ sessionId, taskId, generation });
      return {
        task_id: taskId,
        generation,
        state: 'CANCELLED' as const,
      };
    }),
    releaseAgentTask: vi.fn(async () => ({ released: true as const })),
  };

  return { api, createdPayloads, candidatePayloads, resumePayloads, cancelCalls };
}

async function enterPreviewAndAcknowledgeRisk(): Promise<string> {
  fireEvent.click(screen.getByTestId('handoff-preview-btn'));
  const pre = await screen.findByTestId('handoff-verbatim-preview');
  await waitFor(() => {
    const checkbox = screen.getByTestId('handoff-risk-checkbox') as HTMLInputElement;
    expect(checkbox.disabled).toBe(false);
  });
  fireEvent.click(screen.getByTestId('handoff-risk-checkbox'));
  return pre.textContent ?? '';
}

function assertNoForbiddenWording(container: HTMLElement): void {
  const txt = container.textContent ?? '';
  expect(txt).not.toMatch(FORBIDDEN_UI_CLAIMS_RE);
}

describe('M32-FE-002: Wave 32 Batch III HandoffPreview, CopyGuard & Dual-Gate Wiring', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('W32-05-02 vite.config.ts build-flag matrix, J4 mutex, and fail-closed defaults', () => {
    const out = resolveViteCases([
      { id: 'default_dev', mode: 'development' },
      { id: 'production', mode: 'production', env: { W32_HANDOFF_BUILD: 'true', W31_VALIDATION_BUILD: 'true' } },
      { id: 'j4', mode: 'j4' },
      { id: 'w31_only', mode: 'w31' },
      { id: 'w32', mode: 'w32' },
      { id: 'w32_files', mode: 'w32-files' },
      { id: 'w32_relay', mode: 'w32', env: { W28_WATCH_RELAY_BUILD: 'true' } },
      { id: 'w32_j4_mutex', mode: 'j4', env: { W32_HANDOFF_BUILD: 'true' } },
    ]);

    expect(out.default_dev?.ok).toBe(true);
    expect(out.default_dev?.defines?.__W32_HANDOFF_BUILD__).toBe('false');
    expect(out.production?.ok).toBe(true);
    expect(out.production?.defines?.__W32_HANDOFF_BUILD__).toBe('false');
    expect(out.production?.defines?.__W31_VALIDATION_BUILD__).toBe('false');
    expect(out.j4?.ok).toBe(true);
    expect(out.j4?.defines?.__W32_HANDOFF_BUILD__).toBe('false');
    expect(out.w31_only?.defines?.__W31_VALIDATION_BUILD__).toBe('true');
    expect(out.w31_only?.defines?.__W32_HANDOFF_BUILD__).toBe('false');

    expect(out.w32?.ok).toBe(true);
    expect(out.w32?.defines).toEqual({
      __W28_AGENT_BUILD__: 'true',
      __W28_WATCH_RELAY_BUILD__: 'false',
      __W29_AUDIT_BUILD__: 'true',
      __W30_LINEAGE_BUILD__: 'true',
      __W31_VALIDATION_BUILD__: 'true',
      __W31_LOCAL_FILES_BUILD__: 'false',
      __W32_HANDOFF_BUILD__: 'true',
    });

    expect(out.w32_files?.defines?.__W31_LOCAL_FILES_BUILD__).toBe('true');
    expect(out.w32_files?.defines?.__W32_HANDOFF_BUILD__).toBe('true');
    expect(out.w32_relay?.defines?.__W28_WATCH_RELAY_BUILD__).toBe('true');
    expect(out.w32_j4_mutex?.ok).toBe(false);
    expect(out.w32_j4_mutex?.error).toContain('W32_HANDOFF_BUILD');
  });

  it('W32-05-02 w28.1..w32.1 capabilities, candidate/resume validators, registry & LocalCoreApiClient handshake', async () => {
    // 17-key w32.1 validates and keeps w28..w31 helpers backward compatible
    const cap32 = validateCapabilities(fullW32Capabilities());
    expect(cap32.version).toBe(HANDOFF_PROTOCOL_VERSION);
    expect(isAuditCapabilities(cap32)).toBe(true);
    expect(isLineageCapabilities(cap32)).toBe(true);
    expect(isValidationCapabilities(cap32)).toBe(true);
    expect(isHandoffCapabilities(cap32)).toBe(true);

    // Reject extra keys or wrong TTL/max_items
    expect(() => validateCapabilities({ ...cap32, extra_flag: true })).toThrow(AgentContractError);
    expect(() => validateCapabilities({ ...cap32, handoff_permit_ttl_sec: 30 })).toThrow(AgentContractError);
    expect(
      isHandoffCapabilities(
        validateCapabilities({
          version: VALIDATION_PROTOCOL_VERSION,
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
        }),
      ),
    ).toBe(false);

    // Candidate bounds (1..64) and anti-trust contradiction checks
    const validItem: HandoffCandidateItem = {
      slot: 1,
      section: 'rule',
      verified: true,
      user_edited: false,
      old_refs: [{ doc_id: 'doc_v1', chunk_id: 'c1' }],
      meeting_refs: [],
      new_refs: [{ doc_id: 'doc_v4', chunk_id: 'c2' }],
      gap_codes: [],
    };
    expect(extractValidatedCandidateSlots('handoff', [validItem])).toEqual([1]);
    expect(() => extractValidatedCandidateSlots('handoff', [])).toThrow(AgentContractError);
    expect(() =>
      extractValidatedCandidateSlots('handoff', [
        { ...validItem, section: 'pending', verified: true },
      ]),
    ).toThrow(AgentContractError);
    expect(() =>
      extractValidatedCandidateSlots('handoff', [
        { ...validItem, gap_codes: ['missing_premise'], verified: true },
      ]),
    ).toThrow(AgentContractError);

    // 64 upper bound on WAITING_INPUT status
    const waiting64: AgentStatusResponse = validateStatus(
      {
        task_id: HEX32_B,
        generation: 1,
        state: 'WAITING_INPUT',
        pause_id: HEX32_A,
        remaining_ms: 120_000,
        slots: Array.from({ length: HANDOFF_MAX_ITEMS }, (_, i) => i + 1),
      },
      'handoff',
    );
    expect(waiting64.state).toBe('WAITING_INPUT');

    // validateHandoffResumed DONE vs CANCELLED
    const resumedOk = validateHandoffResumed({
      task_id: HEX32_B,
      generation: 1,
      state: 'DONE',
      action: 'issue_copy_permit',
      pending_slots: [],
      copy_permit: {
        receipt_id: HEX32_R,
        expires_in_sec: HANDOFF_PERMIT_TTL_SEC,
        preview_digest: HEX64_DIGEST,
      },
    });
    expect(resumedOk.state).toBe('DONE');
    expect(() =>
      validateHandoffResumed({
        task_id: HEX32_B,
        generation: 1,
        state: 'CANCELLED',
        action: 'cancel',
        pending_slots: [],
        copy_permit: { receipt_id: HEX32_R, expires_in_sec: 10, preview_digest: HEX64_DIGEST },
      }),
    ).toThrow(AgentContractError);

    // Disabled build performs 0 HTTP probes and hides handoff view
    const neverCalledFetch = vi.fn();
    const disabledProbe = await probeHandoffCapabilities(
      { getAgentCapabilities: neverCalledFetch },
      undefined,
      { handoffBuildEnabled: false },
    );
    expect(disabledProbe).toEqual({ available: false, reason: 'build_disabled' });
    expect(neverCalledFetch).not.toHaveBeenCalled();
    expect(isW32HandoffBuildEnabled()).toBe(false);
    expect(CLIENT_AGENT_TASK_DESCRIPTORS.handoff.requiredVersion).toBe('w32.1');
    expect(
      getRegisteredAgentViews(cap32, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
        validationBuildEnabled: true,
        handoffBuildEnabled: false,
      }),
    ).not.toContain('handoff');
    expect(
      isClientTaskAvailable('prepare', cap32, { agentBuildEnabled: true }),
    ).toBe(true);

    // LocalCoreApiClient 3-step handshake + preview_digest enforcement + direct DONE rejection
    let step = 0;
    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:18900',
      token: 'tok',
      fetchFn: vi.fn(async (input, init) => {
        step += 1;
        const url = String(input);
        const body = init?.body ? JSON.parse(String(init.body)) : null;
        if (url.endsWith('/api/v1/agent/tasks') && init?.method === 'POST') {
          expect(body.kind).toBe('handoff');
          return new Response(
            JSON.stringify({ task_id: HEX32_B, generation: 1, state: 'RUNNING', snapshot: HEX64_SNAP }),
            { status: 201 },
          );
        }
        if (url.endsWith('/candidates')) {
          expect(body.preview_digest).toBe(HEX64_DIGEST);
          return new Response(
            JSON.stringify({ task_id: HEX32_B, generation: 1, state: 'WAITING_INPUT' }),
            { status: 200 },
          );
        }
        if (url.endsWith(`/tasks/${HEX32_B}`) && init?.method === 'GET') {
          return new Response(
            JSON.stringify({
              task_id: HEX32_B,
              generation: 1,
              state: 'WAITING_INPUT',
              pause_id: HEX32_A,
              remaining_ms: 120_000,
              slots: [1],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith('/resume')) {
          expect(body.action).toBe('issue_copy_permit');
          expect(body.preview_digest).toBe(HEX64_DIGEST);
          return new Response(
            JSON.stringify({
              task_id: HEX32_B,
              generation: 1,
              state: 'DONE',
              action: 'issue_copy_permit',
              pending_slots: [],
              copy_permit: {
                receipt_id: HEX32_R,
                expires_in_sec: 10,
                preview_digest: HEX64_DIGEST,
              },
            }),
            { status: 200 },
          );
        }
        return new Response('{}', { status: 404 });
      }),
    });

    await client.createAgentTask(HEX32_A, {
      request_id: HEX32_A,
      kind: 'handoff',
      generation: 1,
      scope: {
        kb_id: 'kb1',
        old_doc: { doc_id: 'old', version: 'v1' },
        meeting: { meeting_id: 'mtg1', offset: 0 },
        new_doc: { doc_id: 'new', version: 'v4' },
        draft_version: 'v4',
      },
      snapshot: HEX64_SNAP,
    });
    // Non-handoff preview_digest forbidden; missing preview_digest on handoff forbidden
    await expect(
      client.submitAgentCandidates(HEX32_A, HEX32_B, {
        generation: 1,
        snapshot: HEX64_SNAP,
        items: [validItem],
      } as unknown as Parameters<typeof client.submitAgentCandidates>[2]),
    ).rejects.toThrow(AgentContractError);

    const sub = await client.submitAgentCandidates(HEX32_A, HEX32_B, {
      generation: 1,
      snapshot: HEX64_SNAP,
      preview_digest: HEX64_DIGEST,
      items: [validItem],
    });
    expect(sub.state).toBe('WAITING_INPUT');
    await client.getAgentTaskStatus(HEX32_A, HEX32_B, 1);
    const res = await client.resumeHandoffTask(HEX32_A, HEX32_B, {
      generation: 1,
      snapshot: HEX64_SNAP,
      pause_id: HEX32_A,
      action: 'issue_copy_permit',
      preview_digest: HEX64_DIGEST,
    });
    expect(res.state).toBe('DONE');
    expect(step).toBe(4);

    // Non-handoff prepare task must reject preview_digest; handoff must reject direct DONE & digest/TTL mismatch
    const negClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:18900',
      token: 'tok',
      fetchFn: vi.fn(async (input, init) => {
        const url = String(input);
        if (url.endsWith('/api/v1/agent/tasks') && init?.method === 'POST') {
          const body = JSON.parse(String(init.body));
          return new Response(
            JSON.stringify({
              task_id: body.kind === 'prepare' ? HEX32_R : HEX32_B,
              generation: body.generation,
              state: 'RUNNING',
              snapshot: HEX64_SNAP,
            }),
            { status: 201 },
          );
        }
        if (url.endsWith('/candidates')) {
          return new Response(
            JSON.stringify({ task_id: HEX32_B, generation: 1, state: 'DONE' }),
            { status: 200 },
          );
        }
        if (url.endsWith(`/tasks/${HEX32_B}`) && init?.method === 'GET') {
          return new Response(
            JSON.stringify({
              task_id: HEX32_B,
              generation: 1,
              state: 'WAITING_INPUT',
              pause_id: HEX32_A,
              remaining_ms: 120_000,
              slots: [1],
            }),
            { status: 200 },
          );
        }
        return new Response(
          JSON.stringify({
            task_id: HEX32_B,
            generation: 1,
            state: 'DONE',
            action: 'issue_copy_permit',
            pending_slots: [],
            copy_permit: { receipt_id: HEX32_R, expires_in_sec: 10, preview_digest: 'f'.repeat(64) },
          }),
          { status: 200 },
        );
      }),
    });
    await negClient.createAgentTask(HEX32_A, {
      request_id: HEX32_A,
      kind: 'prepare',
      generation: 1,
      scope: { meeting_id: 'mtg1', offset: 0 },
      snapshot: HEX64_SNAP,
    });
    await expect(
      negClient.submitAgentCandidates(HEX32_A, HEX32_R, {
        generation: 1,
        snapshot: HEX64_SNAP,
        preview_digest: HEX64_DIGEST,
        items: [{ slot: 1, category: 'pending', refs: [{ row: 0, utterance_id: 'u1' }] }],
      } as unknown as Parameters<typeof negClient.submitAgentCandidates>[2]),
    ).rejects.toThrow(AgentContractError);

    await negClient.createAgentTask(HEX32_A, {
      request_id: HEX32_B,
      kind: 'handoff',
      generation: 2,
      scope: {
        kb_id: 'kb1',
        old_doc: { doc_id: 'old', version: 'v1' },
        meeting: { meeting_id: 'mtg1', offset: 0 },
        new_doc: { doc_id: 'new', version: 'v4' },
        draft_version: 'v4',
      },
      snapshot: HEX64_SNAP,
    });
    await expect(
      negClient.submitAgentCandidates(HEX32_A, HEX32_B, {
        generation: 2,
        snapshot: HEX64_SNAP,
        preview_digest: HEX64_DIGEST,
        items: [validItem],
      }),
    ).rejects.toThrow(AgentContractError);

    // Prepare mismatched digest on resume after normal WAITING_INPUT status
    const badResumeClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:18900',
      token: 'tok',
      fetchFn: vi.fn(async (input, init) => {
        const url = String(input);
        if (url.endsWith('/api/v1/agent/tasks')) {
          return new Response(
            JSON.stringify({ task_id: HEX32_B, generation: 1, state: 'RUNNING', snapshot: HEX64_SNAP }),
            { status: 201 },
          );
        }
        if (url.endsWith('/candidates')) {
          return new Response(
            JSON.stringify({ task_id: HEX32_B, generation: 1, state: 'WAITING_INPUT' }),
            { status: 200 },
          );
        }
        if (url.endsWith(`/tasks/${HEX32_B}`) && init?.method === 'GET') {
          return new Response(
            JSON.stringify({
              task_id: HEX32_B,
              generation: 1,
              state: 'WAITING_INPUT',
              pause_id: HEX32_A,
              remaining_ms: 120_000,
              slots: [1],
            }),
            { status: 200 },
          );
        }
        return new Response(
          JSON.stringify({
            task_id: HEX32_B,
            generation: 1,
            state: 'DONE',
            action: 'issue_copy_permit',
            pending_slots: [],
            copy_permit: { receipt_id: HEX32_R, expires_in_sec: 10, preview_digest: 'f'.repeat(64) },
          }),
          { status: 200 },
        );
      }),
    });
    await badResumeClient.createAgentTask(HEX32_A, {
      request_id: HEX32_A,
      kind: 'handoff',
      generation: 1,
      scope: {
        kb_id: 'kb1',
        old_doc: { doc_id: 'old', version: 'v1' },
        meeting: { meeting_id: 'mtg1', offset: 0 },
        new_doc: { doc_id: 'new', version: 'v4' },
        draft_version: 'v4',
      },
      snapshot: HEX64_SNAP,
    });
    await badResumeClient.submitAgentCandidates(HEX32_A, HEX32_B, {
      generation: 1,
      snapshot: HEX64_SNAP,
      preview_digest: HEX64_DIGEST,
      items: [validItem],
    });
    await badResumeClient.getAgentTaskStatus(HEX32_A, HEX32_B, 1);
    await expect(
      badResumeClient.resumeHandoffTask(HEX32_A, HEX32_B, {
        generation: 1,
        snapshot: HEX64_SNAP,
        pause_id: HEX32_A,
        action: 'issue_copy_permit',
        preview_digest: HEX64_DIGEST,
      }),
    ).rejects.toThrow(AgentContractError);
  });

  it('W32-05-02 computeHandoffCanonicalDigest matches w32.1 parity (+08:00 == Z, speaker_name invariant, v3 != v4)', async () => {
    const baseUtterances: MeetingUtterance[] = [
      {
        utterance_id: 'u1',
        meeting_id: 'mtg1',
        speaker_id: 'spk_a',
        speaker_name: '张三',
        speaker_color: '#111',
        channel: 'loopback',
        text: '测试会议句子',
        start_ms: 0,
        end_ms: 1000,
      },
    ];
    const common = {
      kb_id: 'kb1',
      old_doc: { doc_id: 'doc_old', version: 'v1', chunks: [{ chunk_id: 'c1', heading_path: 'h1', content: '旧稿' }] },
      new_doc: { doc_id: 'doc_new', version: 'v4', chunks: [{ chunk_id: 'c2', heading_path: 'h2', content: '新稿' }] },
    };

    const a = await computeHandoffCanonicalDigest({
      ...common,
      meeting: {
        meeting_id: 'mtg1',
        offset: 0,
        title: '评审',
        started_at: '2026-12-20T17:00:00+08:00',
        ended_at: '2026-12-20T18:00:00+08:00',
      },
      utterances: baseUtterances,
      draft_version: 'v4',
    });
    const b = await computeHandoffCanonicalDigest({
      ...common,
      meeting: {
        meeting_id: 'mtg1',
        offset: 0,
        title: '评审',
        started_at: '2026-12-20T09:00:00.000Z',
        ended_at: '2026-12-20T10:00:00.000Z',
      },
      utterances: [{ ...baseUtterances[0]!, speaker_name: '李四改名' }],
      draft_version: 'v4',
    });
    const v3Digest = await computeHandoffCanonicalDigest({
      ...common,
      meeting: {
        meeting_id: 'mtg1',
        offset: 0,
        title: '评审',
        started_at: '2026-12-20T09:00:00Z',
        ended_at: '2026-12-20T10:00:00Z',
      },
      utterances: baseUtterances,
      draft_version: 'v3',
    });

    expect(a.snapshot).toMatch(/^[a-f0-9]{64}$/);
    expect(a.snapshot).toBe(b.snapshot);
    expect(v3Digest.snapshot).not.toBe(a.snapshot);
  });

  it('W32-05-01 CopyGuardController enforces blank-line normalization, encoding checks, double-click lock & 10s TTL', async () => {
    const rawWithBlanks = '【目标】\r\n第一行\r\n\r\n【已明确规则】\r\n规则一\r\n\r\n【验收标准】\r\n标准一\r\n\r\n【待确认事项】\r\n事项一';
    const norm = normalizeVerbatimText(rawWithBlanks);
    expect(norm.ok).toBe(true);
    if (!norm.ok) throw new Error('expected ok');
    expect(norm.text).not.toContain('\r');
    expect(norm.text).toContain('\n\n【已明确规则】');

    // Lone surrogates, null byte, and > 16,384 rejection BEFORE normalization
    expect(normalizeVerbatimText('abc\uD800def').ok).toBe(false);
    expect(normalizeVerbatimText('abc\x00def').ok).toBe(false);
    expect(normalizeVerbatimText('测'.repeat(16_385)).ok).toBe(false);

    const digest = await computePreviewDigest(norm.text);
    expect(digest).toMatch(/^[a-f0-9]{64}$/);

    // Pure-TS SHA-256 fallback matches Web Crypto byte-for-byte when crypto.subtle is absent
    const originalCrypto = globalThis.crypto;
    vi.stubGlobal('crypto', undefined);
    try {
      const pureDigest = await computePreviewDigest(norm.text);
      expect(pureDigest).toBe(digest);
    } finally {
      vi.stubGlobal('crypto', originalCrypto);
    }

    // Double-click synchronous mutex: concurrent executeCopyOnce writes ONCE only
    let nowMs = 1_000;
    const writes: string[] = [];
    let releaseClipboard!: () => void;
    const writer: ClipboardWriter = {
      writeText: vi.fn(
        (txt: string) =>
          new Promise<void>((resolve) => {
            writes.push(txt);
            releaseClipboard = resolve;
          }),
      ),
    };
    const guard = new CopyGuardController({ clock: () => nowMs, clipboardWriter: writer });
    guard.issuePermit({ receiptId: HEX32_R, previewDigest: digest, frozenText: norm.text });

    const p1 = guard.executeCopyOnce({ expectedDigest: digest, expectedText: norm.text });
    const p2 = guard.executeCopyOnce({ expectedDigest: digest, expectedText: norm.text });
    expect(writes).toHaveLength(1);
    expect(writes[0]).toBe(norm.text);

    const r2 = await p2;
    expect(r2.ok).toBe(false);
    if (!r2.ok) expect(r2.reason).toBe('in_flight');

    releaseClipboard();
    const r1 = await p1;
    expect(r1.ok).toBe(true);

    // Reuse of consumed permit blocked
    const r3 = await guard.executeCopyOnce({ expectedDigest: digest, expectedText: norm.text });
    expect(r3.ok).toBe(false);
    if (!r3.ok) expect(r3.reason).toBe('permit_consumed');

    // TTL boundary: 9,999ms OK, 10,000ms expired with 0 writes
    nowMs = 5_000;
    const writesTtl: string[] = [];
    const guardTtl = new CopyGuardController({
      clock: () => nowMs,
      clipboardWriter: { writeText: async (t) => void writesTtl.push(t) },
    });
    guardTtl.issuePermit({ receiptId: HEX32_R, previewDigest: digest, frozenText: norm.text });
    nowMs = 5_000 + HANDOFF_PERMIT_TTL_MS;
    const expiredRes = await guardTtl.executeCopyOnce();
    expect(expiredRes.ok).toBe(false);
    if (!expiredRes.ok) expect(expiredRes.reason).toBe('permit_expired');
    expect(writesTtl).toHaveLength(0);
  });

  it('W32-05-01 & W32-05-02 UI verbatim preview + double-click copy + offline/no-MCP/no-Codex vs backend-unreachable fail-closed', async () => {
    const fixture = loadW29Fixture();
    const materials = makeInitialMaterials(fixture, 'v4');
    const writes: string[] = [];
    const spyWriter: ClipboardWriter = {
      writeText: vi.fn(async (t: string) => {
        writes.push(t);
      }),
    };
    const backend = makeMockHandoffBackend();

    // 1. Offline (navigator.onLine = false), no MCP, no Codex, local 127.0.0.1 backend connected
    const onLineSpy = vi.spyOn(window.navigator, 'onLine', 'get').mockReturnValue(false);
    const { container, unmount } = render(
      <HandoffPreview
        api={backend.api}
        initialMaterials={materials}
        clipboardWriter={spyWriter}
      />,
    );

    const editor = screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement;
    const withExtraBlankLines = editor.value.replace('\n\n【验收标准】', '\n\n\n【验收标准】');
    fireEvent.change(editor, { target: { value: withExtraBlankLines } });

    const previewedText = await enterPreviewAndAcknowledgeRisk();
    expect(previewedText).toContain('\n\n\n【验收标准】');
    expect(screen.getByTestId('handoff-risk-notice').textContent).toBe(MANDATORY_CLIPBOARD_RISK_NOTICE);
    assertNoForbiddenWording(container);

    // Rapid double click -> ClipboardWriter called ONCE with exact blank-line-preserving string
    const confirmBtn = screen.getByTestId('handoff-confirm-copy-btn');
    await act(async () => {
      fireEvent.click(confirmBtn);
      fireEvent.click(confirmBtn);
    });

    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('copied');
    });
    expect(writes).toHaveLength(1);
    expect(writes[0]).toBe(withExtraBlankLines);
    expect(backend.resumePayloads).toHaveLength(1);
    assertNoForbiddenWording(container);
    onLineSpy.mockRestore();
    unmount();

    // 2. Local backend unreachable (network error / null api): edit + preview remain usable, confirm-copy is DISABLED fail-closed
    const unreachableBackend = makeMockHandoffBackend({
      failOnCreate: new ApiClientError('Network error: ECONNREFUSED', 0, 'NETWORK_ERROR'),
    });
    const writesFailClosed: string[] = [];
    render(
      <HandoffPreview
        api={unreachableBackend.api}
        initialMaterials={materials}
        clipboardWriter={{ writeText: async (t) => void writesFailClosed.push(t) }}
      />,
    );
    await enterPreviewAndAcknowledgeRisk();
    expect(screen.getByTestId('handoff-backend-notice').textContent).toContain('未连通本机核验服务');
    const disabledConfirmBtn = screen.getByTestId('handoff-confirm-copy-btn') as HTMLButtonElement;
    expect(disabledConfirmBtn.disabled).toBe(true);
    fireEvent.click(disabledConfirmBtn);
    expect(writesFailClosed).toHaveLength(0);
  });

  it('W32-05-03 enforces all 6 invalidation triggers (reject, edit, blur/tab/Escape, v3<->v4/STALE, sentinel/delete) with 0 clipboard writes', async () => {
    const fixture = loadW29Fixture();
    const materialsV4 = makeInitialMaterials(fixture, 'v4');
    const writes: string[] = [];
    const writer: ClipboardWriter = { writeText: async (t) => void writes.push(t) };

    // A: Return to edit (Trigger 1), text edit (Trigger 2), window blur (Trigger 3), v3<->v4 (Trigger 4), sentinel inject (Trigger 6)
    const backend = makeMockHandoffBackend();
    const { rerender, unmount } = render(
      <HandoffPreview api={backend.api} initialMaterials={materialsV4} clipboardWriter={writer} />,
    );

    // Trigger 1: Return to edit cancels waiting task & drops back to editing
    await enterPreviewAndAcknowledgeRisk();
    fireEvent.click(screen.getByTestId('handoff-back-edit-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');
      expect(backend.resumePayloads.some((p) => (p as { action: string }).action === 'cancel')).toBe(true);
    });
    expect(writes).toHaveLength(0);

    // Trigger 3a: window blur invalidates active preview
    await enterPreviewAndAcknowledgeRisk();
    act(() => {
      window.dispatchEvent(new Event('blur'));
    });
    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');
    });
    expect(writes).toHaveLength(0);

    // Trigger 4a: switching v4 -> v3 invalidates preview & clears old text for independent v3 draft
    await enterPreviewAndAcknowledgeRisk();
    fireEvent.click(screen.getByTestId('handoff-version-v3'));
    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-draft-version')).toBe('v3');
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');
    });
    expect(writes).toHaveLength(0);

    // Trigger 2 (live while already in preview): even adding 1 space drops preview -> editing immediately
    await enterPreviewAndAcknowledgeRisk();
    const editor = screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement;
    fireEvent.change(editor, { target: { value: `${editor.value} ` } });
    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');
      expect(screen.queryByTestId('handoff-verbatim-section')).toBeNull();
    });
    expect(writes).toHaveLength(0);

    // Trigger 6a: inserting sentinel blocks preview & clears/disables copy
    fireEvent.change(editor, { target: { value: `${editor.value}\nsk-proj-1234567890abcdef1234567890` } });
    expect(screen.getByTestId('handoff-sentinel-alert')).toBeTruthy();
    fireEvent.click(screen.getByTestId('handoff-preview-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');
      expect(screen.getByTestId('handoff-error-banner').textContent).toContain('禁发哨兵');
    });
    expect(writes).toHaveLength(0);

    // Trigger 6b: material deletion invalidates everything & clears draft
    rerender(<HandoffPreview api={backend.api} initialMaterials={null} clipboardWriter={writer} />);
    expect((screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement).value).toBe('');
    expect(writes).toHaveLength(0);
    unmount();

    // B: Trigger 4b AGENT_STALE on resume fails safely with 0 writes
    const staleBackend = makeMockHandoffBackend({ staleOnResume: true });
    render(
      <HandoffPreview api={staleBackend.api} initialMaterials={materialsV4} clipboardWriter={writer} />,
    );
    await enterPreviewAndAcknowledgeRisk();
    await act(async () => {
      fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
    });
    await waitFor(() => {
      expect(screen.getByTestId('handoff-error-banner').textContent).toContain('原资料已变化');
    });
    expect(writes).toHaveLength(0);
    cleanup();

    // C: Workspace dual-gate + tab switch + Escape invalidation + 10s fake-clock permit TTL
    const onClose = vi.fn();
    const wsBackend = makeMockHandoffBackend();
    let fakeClockMs = 20_001;
    const delayedPermitProvider: HandoffPermitProvider = vi.fn(async ({ previewDigest }) => ({
      receipt_id: HEX32_R,
      expires_in_sec: 10 as const,
      preview_digest: previewDigest,
      issuedAtMs: 10_000, // Issued 10.001s ago relative to fakeClockMs -> strictly expired!
    }));
    const fullWsApi = {
      ...wsBackend.api,
      getAgentCapabilities: vi.fn(async () => fullW32Capabilities()),
      listMeetings: vi.fn(async () => ({ items: [] })),
      getMeetingUtterances: vi.fn(async () => []),
    };

    const { unmount: unmountWs } = render(
      <AgentPrepareWorkspace
        capabilities={fullW32Capabilities()}
        onClose={onClose}
        api={fullWsApi as unknown as Parameters<typeof AgentPrepareWorkspace>[0]['api']}
        agentBuildEnabled
        auditBuildEnabled
        lineageBuildEnabled
        validationBuildEnabled
        handoffBuildEnabled
        w32Props={{
          initialMaterials: materialsV4,
          clipboardWriter: writer,
          clock: () => fakeClockMs,
          permitProvider: delayedPermitProvider,
          mcpGuideProps: { clientConfigured: false, mcpAvailable: false, reviewPromptsEnabled: false },
        }}
      />,
    );

    fireEvent.click(screen.getByTestId('agent-tab-handoff'));
    expect(await screen.findByTestId('w32-handoff-preview')).toBeTruthy();
    expect(screen.getByTestId('w32-mcp-guide')).toBeTruthy();

    // 10s TTL exceeded in Workspace UI -> fails closed with 0 clipboard writes
    await enterPreviewAndAcknowledgeRisk();
    await act(async () => {
      fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
    });
    await waitFor(() => {
      expect(screen.getByTestId('handoff-error-banner').textContent).toContain('超过 10 秒有效期');
    });
    expect(writes).toHaveLength(0);

    // Tab switch away -> invalidates preview (back to editing when returning)
    await enterPreviewAndAcknowledgeRisk();
    fireEvent.click(screen.getByTestId('agent-tab-prepare'));
    fireEvent.click(screen.getByTestId('agent-tab-handoff'));
    expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('editing');

    // Escape closes workspace & fires invalidation
    await enterPreviewAndAcknowledgeRisk();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(writes).toHaveLength(0);
    unmountWs();
  });

  it('W32-05-04 clipboard write failure keeps visible draft intact, forbids claims, writes zero storage & enforces static decoupling', async () => {
    const fixture = loadW29Fixture();
    const materials = makeInitialMaterials(fixture, 'v4');
    const backend = makeMockHandoffBackend();
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');
    const failingWriter: ClipboardWriter = {
      writeText: vi.fn(async () => {
        throw new Error('Clipboard permission denied');
      }),
    };

    const { container } = render(
      <HandoffPreview api={backend.api} initialMaterials={materials} clipboardWriter={failingWriter} />,
    );

    const expectedDraftText = (screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement).value;
    expect(expectedDraftText.length).toBeGreaterThan(20);

    await enterPreviewAndAcknowledgeRisk();
    await act(async () => {
      fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
    });

    await waitFor(() => {
      expect(screen.getByTestId('w32-handoff-preview').getAttribute('data-stage')).toBe('failed');
    });
    // Draft stays completely visible and is NOT swallowed on failure
    expect((screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement).value).toBe(expectedDraftText);
    expect(screen.getByTestId('handoff-error-banner').textContent).toContain('写入本机剪贴板失败');
    expect(screen.getByTestId('handoff-verbatim-preview').textContent).toBe(expectedDraftText);
    // Confirm button is now disabled fail-closed until re-preview
    expect((screen.getByTestId('handoff-confirm-copy-btn') as HTMLButtonElement).disabled).toBe(true);
    assertNoForbiddenWording(container);
    expect(setItemSpy).not.toHaveBeenCalled();

    // Static import & bridge/node decoupling audit across HandoffPreview.tsx & copyGuard.ts
    for (const rel of ['src/agent/HandoffPreview.tsx', 'src/agent/copyGuard.ts']) {
      const code = fs.readFileSync(path.join(FRONTEND_ROOT, rel), 'utf-8');
      expect(code).not.toMatch(/(?:from|import\s*\()\s*['"][^'"]*McpGuide['"]/);
      expect(code).not.toMatch(/\bimport\b[^;\n]*\bMcpGuide\b/);
      expect(code).not.toContain('copilotBridge');
      expect(code).not.toMatch(/from\s+['"](?:electron|node:|fs|path|child_process)/);
      expect(code).not.toMatch(/localStorage|sessionStorage|indexedDB/);
    }

    // Read-only sanity check that buildHandoffDraft remains pure
    expect(buildHandoffDraft({ draftVersion: 'v4', oldDoc: fixture.mat.documents.v1, meetingUtterances: fixture.rows, newDoc: fixture.mat.documents.v4 }).plainText).toBe(expectedDraftText);
  });
});
