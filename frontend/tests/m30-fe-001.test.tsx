/**
 * Wave 30 Batch II frontend tests for M30-FE-001 (`W30-02-01` .. `W30-02-04`).
 */

import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  AgentContractError,
  extractValidatedCandidateSlots,
  isAuditCapabilities,
  isLineageCapabilities,
  LINEAGE_MAX_SLOTS,
  validateCapabilities,
  validateLineageResumed,
  validateStatus,
  type LineageCandidateItem,
} from '../src/agent/api';
import {
  CLIENT_AGENT_TASK_DESCRIPTORS,
  getClientTaskDescriptor,
  getRegisteredAgentViews,
  isClientCoachAvailable,
  isClientTaskAvailable,
  isW30LineageBuildEnabled,
  probeLineageCapabilities,
} from '../src/agent/registry';
import {
  classifyCandidateMeeting,
  computeLineageCanonicalDigest,
  LINEAGE_MAX_TRANSCRIPT_UTF16,
  LINEAGE_MAX_UTTERANCES,
  LineageSelectionController,
  LineageSnapshotError,
  loadLineageSnapshot,
  normalizeLineageTopic,
  validateLineageSelection,
  type LineageMeetingChoice,
  type LineageScopeReader,
} from '../src/agent/topicScope';
import { PriorPicker } from '../src/agent/PriorPicker';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import type { MeetingUtterance } from '../src/types/contract';

const GOLDEN_W30_DIGEST = '6f9427b364757c786d51c75629beb6034709379dd524018cda6a3b702ddb37ef';
const FIXED_NOW_MS = Date.parse('2026-12-29T00:00:00.000Z');
const SESS_A = 'a'.repeat(32);
const TASK_1 = '1'.repeat(32);
const REQ_1 = 'c'.repeat(32);
const PAUSE_1 = 'd'.repeat(32);
const SNAP_1 = GOLDEN_W30_DIGEST;

const W28_CAP = {
  version: 'w28.1' as const,
  prepare: true as const,
  watch: true as const,
  max_topics: 6 as const,
};

const W29_CAP = {
  ...W28_CAP,
  version: 'w29.1' as const,
  audit: true as const,
  audit_max_clauses: 120 as const,
  audit_max_weak_clues: 3 as const,
};

const W30_CAP = {
  ...W29_CAP,
  version: 'w30.1' as const,
  lineage: true as const,
  coach: true as const,
  lineage_max_meetings: 8 as const,
  lineage_max_slots: 64 as const,
};

function makeMeeting(
  overrides: Partial<LineageMeetingChoice> & { id: string; is_mock?: boolean },
): LineageMeetingChoice {
  return {
    title: '评审会议',
    status: 'ended',
    source_mode: 'live',
    started_at: '2026-12-28T06:00:00Z',
    ended_at: '2026-12-28T06:26:00Z',
    duration_s: 1560,
    utterance_count: 1,
    has_summary: false,
    offset: 0,
    ...overrides,
  } as LineageMeetingChoice;
}

function makeUtt(overrides: Partial<MeetingUtterance> & { utterance_id: string; meeting_id: string }): MeetingUtterance {
  return {
    speaker_id: 'spk_1',
    speaker_name: '张三',
    speaker_color: '#123456',
    channel: 'loopback',
    text: '示例内容',
    start_ms: 1000,
    end_ms: 3000,
    is_mock: false,
    ...overrides,
  };
}

function makeGoldenFixture() {
  const mtg28 = makeMeeting({
    id: 'mtg_28',
    title: '评审主会',
    started_at: '2026-12-28T06:00:00Z',
    ended_at: '2026-12-28T06:26:00Z',
    utterance_count: 1,
  });
  const mtg21 = makeMeeting({
    id: 'mtg_21',
    title: '前序讨论',
    started_at: '2026-12-21T06:00:00Z',
    ended_at: '2026-12-21T06:30:00Z',
    utterance_count: 1,
  });
  const mtg22 = makeMeeting({
    id: 'mtg_22',
    title: '方案复核',
    started_at: '2026-12-22T06:00:00Z',
    ended_at: '2026-12-22T06:25:00Z',
    utterance_count: 1,
  });

  const bodies: Record<string, MeetingUtterance[]> = {
    mtg_28: [
      makeUtt({
        utterance_id: 'utt_28_1',
        meeting_id: 'mtg_28',
        speaker_id: 'spk_1',
        speaker_name: '王五',
        start_ms: 1000,
        end_ms: 3200,
        text: '本次秒杀订单付款时限定为 15 分钟',
      }),
    ],
    mtg_21: [
      makeUtt({
        utterance_id: 'utt_21_1',
        meeting_id: 'mtg_21',
        speaker_id: 'spk_2',
        speaker_name: '李四',
        start_ms: 500,
        end_ms: 2600,
        text: '提议全量订单 15 分钟未付自动关单',
      }),
    ],
    mtg_22: [
      makeUtt({
        utterance_id: 'utt_22_1',
        meeting_id: 'mtg_22',
        speaker_id: 'spk_2',
        speaker_name: '李四',
        start_ms: 800,
        end_ms: 2900,
        text: '撤回上述全量 15 分钟方案',
      }),
    ],
  };

  return { mtg28, mtg21, mtg22, bodies };
}

function makeReader(
  meetings: LineageMeetingChoice[],
  bodies: Record<string, MeetingUtterance[]>,
  opts?: {
    mutateAfterFirstList?: (items: LineageMeetingChoice[]) => LineageMeetingChoice[];
  },
) {
  let listCalls = 0;
  const uttCallsById = new Map<string, number>();
  const api: LineageScopeReader = {
    listMeetings: vi.fn(async (params) => {
      listCalls += 1;
      const offset = params?.offset ?? 0;
      const currentItems =
        listCalls > 1 && opts?.mutateAfterFirstList
          ? opts.mutateAfterFirstList(meetings.map((m) => ({ ...m })))
          : meetings;
      const pageItems = currentItems.filter((m) => m.offset === offset);
      return { items: pageItems, total: currentItems.length };
    }) as LineageScopeReader['listMeetings'],
    getMeetingUtterances: vi.fn(async (meetingId: string) => {
      uttCallsById.set(meetingId, (uttCallsById.get(meetingId) ?? 0) + 1);
      return bodies[meetingId] ?? [];
    }) as LineageScopeReader['getMeetingUtterances'],
  };
  return {
    api,
    listCalls: () => listCalls,
    uttCallsFor: (id: string) => uttCallsById.get(id) ?? 0,
    totalUttCalls: () => Array.from(uttCallsById.values()).reduce((a, b) => a + b, 0),
  };
}

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
  });
}

function makeLineageItems(count: number): LineageCandidateItem[] {
  return Array.from({ length: count }, (_, idx) => ({
    slot: idx + 1,
    status: 'ambiguous',
    refs: [{ meeting_id: 'mtg_28', row: 0, utterance_id: `utt_${idx + 1}` }],
    has_unverified_premise: false,
    same_name_distinct_object: false,
  }));
}

describe('M30-FE-001 (W30-02-01..04)', () => {
  it('W30-02-01: reads only selected current meeting (0 prior reads), enforces budgets & drift checks', async () => {
    const { mtg28, mtg21, mtg22, bodies } = makeGoldenFixture();
    const reader = makeReader([mtg28, mtg21, mtg22], bodies);

    const loaded = await loadLineageSnapshot(
      reader.api,
      { current: mtg28, prior: [], topic: '' },
      1,
      undefined,
      FIXED_NOW_MS,
    );
    expect(loaded.current.meeting.id).toBe('mtg_28');
    expect(loaded.prior).toHaveLength(0);
    expect(reader.uttCallsFor('mtg_28')).toBe(1);
    expect(reader.uttCallsFor('mtg_21')).toBe(0);
    expect(reader.uttCallsFor('mtg_22')).toBe(0);

    // Pre-read budget overflow: zero utterance reads.
    const bigMtg = makeMeeting({ id: 'mtg_big', utterance_count: LINEAGE_MAX_UTTERANCES + 1 });
    const bigReader = makeReader([bigMtg], { mtg_big: [] });
    await expect(
      loadLineageSnapshot(bigReader.api, { current: bigMtg, prior: [], topic: '' }, 2, undefined, FIXED_NOW_MS),
    ).rejects.toMatchObject({ code: 'TOO_LARGE' });
    expect(bigReader.totalUttCalls()).toBe(0);

    // Post-read UTF-16 budget overflow.
    const hugeText = 'x'.repeat(LINEAGE_MAX_TRANSCRIPT_UTF16 + 1);
    const hugeMtg = makeMeeting({ id: 'mtg_utf16', utterance_count: 1 });
    const hugeReader = makeReader([hugeMtg], {
      mtg_utf16: [makeUtt({ utterance_id: 'u1', meeting_id: 'mtg_utf16', text: hugeText })],
    });
    await expect(
      loadLineageSnapshot(hugeReader.api, { current: hugeMtg, prior: [], topic: '' }, 3, undefined, FIXED_NOW_MS),
    ).rejects.toMatchObject({ code: 'TOO_LARGE' });

    // Metadata drift between pre-read and post-read catalog checks throws STALE.
    const driftReader = makeReader([mtg28], bodies, {
      mutateAfterFirstList: (items) => items.map((m) => ({ ...m, title: '已改标题' })),
    });
    await expect(
      loadLineageSnapshot(driftReader.api, { current: mtg28, prior: [], topic: '' }, 4, undefined, FIXED_NOW_MS),
    ).rejects.toMatchObject({ code: 'STALE' });

    // Atomic invalidation controller bumps generation and aborts in-flight loads.
    const gens: number[] = [];
    const ctrl = new LineageSelectionController((g) => gens.push(g));
    const p1 = ctrl.selectAndLoad(
      {
        listMeetings: vi.fn(
          (_params, signal) =>
            new Promise((_resolve, reject) => {
              signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
            }),
        ) as LineageScopeReader['listMeetings'],
        getMeetingUtterances: vi.fn(),
      },
      { current: mtg28, prior: [], topic: '' },
      FIXED_NOW_MS,
    );
    const g2 = ctrl.invalidate();
    expect(await p1).toBeNull();
    expect(g2).toBe(2);
    expect(gens).toEqual([1, 2]);
    expect(ctrl.activeSnapshot).toBeNull();
  });

  it('W30-02-02: matches cross-end golden SHA-256 across orders, +08:00 timestamps, and speaker_name edits', async () => {
    const { mtg28, mtg21, mtg22, bodies } = makeGoldenFixture();

    const r1 = await computeLineageCanonicalDigest({
      topic: '  付款时限  ',
      current: { meeting: mtg28, utterances: bodies.mtg_28! },
      prior: [
        { meeting: mtg21, utterances: bodies.mtg_21! },
        { meeting: mtg22, utterances: bodies.mtg_22! },
      ],
    });
    expect(r1.snapshot).toBe(GOLDEN_W30_DIGEST);
    expect(r1.topicNormalized).toBe('付款时限');

    // Reversed prior order + +08:00 equivalent timestamps + renamed speaker_name -> identical hash.
    const mtg28Tz = { ...mtg28, started_at: '2026-12-28T14:00:00+08:00', ended_at: '2026-12-28T14:26:00+08:00' };
    const mtg21Tz = { ...mtg21, started_at: '2026-12-21T14:00:00+08:00', ended_at: '2026-12-21T14:30:00+08:00' };
    const mtg22Tz = { ...mtg22, started_at: '2026-12-22T14:00:00+08:00', ended_at: '2026-12-22T14:25:00+08:00' };
    const renamedBodies = structuredClone(bodies);
    renamedBodies.mtg_28![0]!.speaker_name = '已改名说话人';
    renamedBodies.mtg_21![0]!.speaker_name = '另一显示名';
    const r2 = await computeLineageCanonicalDigest({
      topic: '付款时限',
      current: { meeting: mtg28Tz, utterances: renamedBodies.mtg_28! },
      prior: [
        { meeting: mtg22Tz, utterances: renamedBodies.mtg_22! },
        { meeting: mtg21Tz, utterances: renamedBodies.mtg_21! },
      ],
    });
    expect(r2.snapshot).toBe(GOLDEN_W30_DIGEST);

    // All 6 permutations of 3 prior meetings yield the exact same w30.1 SHA-256.
    const mtg20 = makeMeeting({
      id: 'mtg_20',
      title: '立项讨论',
      started_at: '2026-12-20T06:00:00Z',
      ended_at: '2026-12-20T06:20:00Z',
      utterance_count: 1,
    });
    const u20 = [makeUtt({ utterance_id: 'utt_20_1', meeting_id: 'mtg_20', text: '初始需求' })];
    const items = [
      { meeting: mtg20, utterances: u20 },
      { meeting: mtg21, utterances: bodies.mtg_21! },
      { meeting: mtg22, utterances: bodies.mtg_22! },
    ];
    const perms = [
      [0, 1, 2],
      [0, 2, 1],
      [1, 0, 2],
      [1, 2, 0],
      [2, 0, 1],
      [2, 1, 0],
    ];
    const hashes = await Promise.all(
      perms.map((p) =>
        computeLineageCanonicalDigest({
          topic: '付款时限',
          current: { meeting: mtg28, utterances: bodies.mtg_28! },
          prior: p.map((idx) => items[idx]!),
        }).then((res) => res.snapshot),
      ),
    );
    expect(new Set(hashes).size).toBe(1);

    // Dual-gate & capability validation & backward compatibility.
    expect(isW30LineageBuildEnabled()).toBe(false);
    expect(validateCapabilities(W30_CAP)).toEqual(W30_CAP);
    expect(() => validateCapabilities({ ...W30_CAP, extra: true })).toThrow(AgentContractError);
    expect(() => validateCapabilities({ ...W30_CAP, lineage_max_slots: 65 })).toThrow(AgentContractError);
    expect(isAuditCapabilities(W29_CAP)).toBe(true);
    expect(isAuditCapabilities(W30_CAP)).toBe(true);
    expect(isLineageCapabilities(W29_CAP)).toBe(false);
    expect(isLineageCapabilities(W30_CAP)).toBe(true);

    expect(getClientTaskDescriptor('lineage')).toEqual({
      kind: 'lineage',
      requiredVersion: 'w30.1',
      maxSlots: LINEAGE_MAX_SLOTS,
    });
    expect(CLIENT_AGENT_TASK_DESCRIPTORS.lineage.maxSlots).toBe(64);
    expect(isClientTaskAvailable('prepare', W30_CAP, { agentBuildEnabled: true })).toBe(true);
    expect(
      isClientTaskAvailable('audit', W30_CAP, { agentBuildEnabled: true, auditBuildEnabled: true }),
    ).toBe(true);
    expect(
      isClientTaskAvailable('lineage', W30_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: false,
      }),
    ).toBe(false);
    expect(
      isClientTaskAvailable('lineage', W30_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toBe(true);
    expect(
      isClientCoachAvailable(W30_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toBe(true);
    expect(
      isClientCoachAvailable(W29_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toBe(false);

    // M30-FE-001 must NOT mount history-line or coach views in getRegisteredAgentViews.
    expect(
      getRegisteredAgentViews(W30_CAP, { agentBuildEnabled: true, auditBuildEnabled: true }),
    ).toEqual(['prepare', 'audit']);

    // probeLineageCapabilities rejects disabled build and w29.1 server.
    const transport = {
      getAgentCapabilities: vi.fn<() => Promise<unknown>>(async () => W30_CAP),
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    };
    expect(
      await probeLineageCapabilities(transport, undefined, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: false,
      }),
    ).toEqual({ available: false, reason: 'build_disabled' });
    expect(transport.getAgentCapabilities).not.toHaveBeenCalled();

    transport.getAgentCapabilities.mockResolvedValueOnce(W29_CAP);
    expect(
      await probeLineageCapabilities(transport, undefined, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toEqual({ available: false, reason: 'lineage_not_enabled' });
    expect(
      await probeLineageCapabilities(transport, undefined, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toEqual({ available: true, capabilities: W30_CAP });
  });

  it('W30-02-02b: validates lineage slots/refs/resume and forwards AbortSignal in getMeetingSegments', async () => {
    // Three-way slot bounds
    expect(
      validateStatus(
        { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 1000, slots: [64] },
        'lineage',
      ),
    ).toMatchObject({ state: 'WAITING_INPUT', slots: [64] });
    expect(() =>
      validateStatus(
        { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 1000, slots: [65] },
        'lineage',
      ),
    ).toThrow(AgentContractError);
    expect(() =>
      validateStatus(
        { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 1000, slots: [7] },
        'prepare',
      ),
    ).toThrow(AgentContractError);
    expect(
      validateStatus(
        { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 1000, slots: [120] },
        'audit',
      ),
    ).toMatchObject({ slots: [120] });

    // extractValidatedCandidateSlots strictness for lineage
    expect(extractValidatedCandidateSlots('lineage', makeLineageItems(64))).toHaveLength(64);
    expect(() => extractValidatedCandidateSlots('lineage', [])).toThrow(AgentContractError);
    expect(() => extractValidatedCandidateSlots('lineage', makeLineageItems(65))).toThrow(AgentContractError);
    expect(() =>
      extractValidatedCandidateSlots('lineage', [
        {
          slot: 1,
          status: 'active',
          refs: [
            { meeting_id: 'mtg_28', row: 0, utterance_id: 'utt_1' },
            { meeting_id: 'mtg_28', row: 0, utterance_id: 'utt_1' },
          ],
          has_unverified_premise: false,
          same_name_distinct_object: false,
        },
      ]),
    ).toThrow(AgentContractError);
    expect(() =>
      extractValidatedCandidateSlots('lineage', [
        {
          slot: 1,
          status: 'active',
          refs: Array.from({ length: 17 }, (_, i) => ({
            meeting_id: 'mtg_28',
            row: i,
            utterance_id: `utt_${i}`,
          })),
          has_unverified_premise: false,
          same_name_distinct_object: false,
        },
      ]),
    ).toThrow(AgentContractError);
    expect(() =>
      extractValidatedCandidateSlots('lineage', [
        {
          slot: 1,
          status: 'active',
          refs: [{ meeting_id: 'mtg_28', row: 6000, utterance_id: 'utt_1' }],
          has_unverified_premise: false,
          same_name_distinct_object: false,
        },
      ]),
    ).toThrow(AgentContractError);

    expect(
      validateLineageResumed({
        task_id: TASK_1,
        generation: 1,
        state: 'DONE',
        action: 'keep_pending',
        pending_slots: [1, 64],
      }),
    ).toEqual({ task_id: TASK_1, generation: 1, state: 'DONE', action: 'keep_pending', pending_slots: [1, 64] });
    expect(() =>
      validateLineageResumed({
        task_id: TASK_1,
        generation: 1,
        state: 'DONE',
        action: 'keep_pending',
        pending_slots: [65],
      }),
    ).toThrow(AgentContractError);
    expect(() =>
      validateLineageResumed({
        task_id: TASK_1,
        generation: 1,
        state: 'CANCELLED',
        action: 'cancel',
        pending_slots: [1],
      }),
    ).toThrow(AgentContractError);

    // LocalCoreApiClient.resumeLineageTask lifecycle + AbortSignal forwarding in getMeetingSegments
    const queue: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT' }),
      () =>
        jsonResp({
          task_id: TASK_1,
          generation: 1,
          state: 'WAITING_INPUT',
          pause_id: PAUSE_1,
          remaining_ms: 60_000,
          slots: [1, 2],
        }),
      () =>
        jsonResp({
          task_id: TASK_1,
          generation: 1,
          state: 'DONE',
          action: 'keep_pending',
          pending_slots: [1, 2],
        }),
      () => jsonResp({ items: [] }),
    ];
    let seenSignal: AbortSignal | undefined;
    const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes('/segments')) {
        seenSignal = init?.signal ?? undefined;
      }
      return queue.shift()!();
    });
    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:19999',
      token: 'tok-w30',
      fetchFn: fetchFn as unknown as typeof fetch,
    });

    await client.createAgentTask(SESS_A, {
      request_id: REQ_1,
      kind: 'lineage',
      generation: 1,
      scope: { current: { meeting_id: 'mtg_28', offset: 0 }, prior: [], topic: '' },
      snapshot: SNAP_1,
    });
    await client.submitAgentCandidates(SESS_A, TASK_1, {
      generation: 1,
      snapshot: SNAP_1,
      items: makeLineageItems(2),
    });
    const status = await client.getAgentTaskStatus(SESS_A, TASK_1, 1);
    expect(status.state).toBe('WAITING_INPUT');

    const resumed = await client.resumeLineageTask(SESS_A, TASK_1, {
      generation: 1,
      snapshot: SNAP_1,
      pause_id: PAUSE_1,
      action: 'keep_pending',
    });
    expect(resumed).toEqual({
      task_id: TASK_1,
      generation: 1,
      state: 'DONE',
      action: 'keep_pending',
      pending_slots: [1, 2],
    });

    // Binding is cleared after terminal DONE so second resume throws AgentContractError.
    await expect(
      client.resumeLineageTask(SESS_A, TASK_1, {
        generation: 1,
        snapshot: SNAP_1,
        pause_id: PAUSE_1,
        action: 'keep_pending',
      }),
    ).rejects.toThrow(AgentContractError);

    // AbortSignal forwarded to getMeetingSegments.
    const ac = new AbortController();
    await client.getMeetingSegments('mtg_28', ac.signal);
    expect(seenSignal).toBe(ac.signal);

    // Terminal 409 AGENT_STALE clears binding on resumeLineageTask.
    const staleClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:19999',
      token: 'tok-w30',
      fetchFn: vi
        .fn()
        .mockResolvedValueOnce(jsonResp({ task_id: TASK_1, generation: 2, state: 'RUNNING', snapshot: SNAP_1 }))
        .mockResolvedValueOnce(jsonResp({ task_id: TASK_1, generation: 2, state: 'WAITING_INPUT' }))
        .mockResolvedValueOnce(
          jsonResp({
            task_id: TASK_1,
            generation: 2,
            state: 'WAITING_INPUT',
            pause_id: PAUSE_1,
            remaining_ms: 50_000,
            slots: [1],
          }),
        )
        .mockResolvedValueOnce(jsonResp({ error: { code: 'AGENT_STALE', message: 'stale' } }, 409)) as unknown as typeof fetch,
    });
    await staleClient.createAgentTask(SESS_A, {
      request_id: REQ_1,
      kind: 'lineage',
      generation: 2,
      scope: { current: { meeting_id: 'mtg_28', offset: 0 }, prior: [], topic: '' },
      snapshot: SNAP_1,
    });
    await staleClient.submitAgentCandidates(SESS_A, TASK_1, {
      generation: 2,
      snapshot: SNAP_1,
      items: makeLineageItems(1),
    });
    await staleClient.getAgentTaskStatus(SESS_A, TASK_1, 2);
    await expect(
      staleClient.resumeLineageTask(SESS_A, TASK_1, {
        generation: 2,
        snapshot: SNAP_1,
        pause_id: PAUSE_1,
        action: 'cancel',
      }),
    ).rejects.toBeInstanceOf(ApiClientError);
    await expect(
      staleClient.resumeLineageTask(SESS_A, TASK_1, {
        generation: 2,
        snapshot: SNAP_1,
        pause_id: PAUSE_1,
        action: 'cancel',
      }),
    ).rejects.toThrow(AgentContractError);

    // M-2: strict utterance validation rejects empty meeting_id, bad utterance_id, non-string text.
    const baseCur = makeMeeting({
      id: 'mtg_28',
      title: '评审主会',
      started_at: '2026-12-28T06:00:00Z',
      ended_at: '2026-12-28T06:26:00Z',
    });
    await expect(
      computeLineageCanonicalDigest({
        topic: '',
        current: {
          meeting: baseCur,
          utterances: [makeUtt({ utterance_id: 'utt_1', meeting_id: '', speaker_id: 'spk_1', start_ms: 0, end_ms: 100, text: 'ok' })],
        },
        prior: [],
      }),
    ).rejects.toMatchObject({ code: 'STALE' });
    await expect(
      computeLineageCanonicalDigest({
        topic: '',
        current: {
          meeting: baseCur,
          utterances: [makeUtt({ utterance_id: 'bad id!', meeting_id: 'mtg_28', speaker_id: 'spk_1', start_ms: 0, end_ms: 100, text: 'ok' })],
        },
        prior: [],
      }),
    ).rejects.toMatchObject({ code: 'STALE' });
    await expect(
      computeLineageCanonicalDigest({
        topic: '',
        current: {
          meeting: baseCur,
          utterances: [
            makeUtt({
              utterance_id: 'utt_1',
              meeting_id: 'mtg_28',
              speaker_id: 'spk_1',
              start_ms: 0,
              end_ms: 100,
              text: 123 as unknown as string,
            }),
          ],
        },
        prior: [],
      }),
    ).rejects.toMatchObject({ code: 'STALE' });

    // L-6: reselect/cancel branches return CANCELLED with empty pending_slots.
    for (const action of ['reselect', 'cancel'] as const) {
      const cancelClient = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:19999',
        token: 'tok-w30',
        fetchFn: vi
          .fn()
          .mockResolvedValueOnce(jsonResp({ task_id: TASK_1, generation: 3, state: 'RUNNING', snapshot: SNAP_1 }))
          .mockResolvedValueOnce(jsonResp({ task_id: TASK_1, generation: 3, state: 'WAITING_INPUT' }))
          .mockResolvedValueOnce(
            jsonResp({
              task_id: TASK_1,
              generation: 3,
              state: 'WAITING_INPUT',
              pause_id: PAUSE_1,
              remaining_ms: 40_000,
              slots: [1],
            }),
          )
          .mockResolvedValueOnce(
            jsonResp({
              task_id: TASK_1,
              generation: 3,
              state: 'CANCELLED',
              action,
              pending_slots: [],
            }),
          ) as unknown as typeof fetch,
      });
      await cancelClient.createAgentTask(SESS_A, {
        request_id: REQ_1,
        kind: 'lineage',
        generation: 3,
        scope: { current: { meeting_id: 'mtg_28', offset: 0 }, prior: [], topic: '' },
        snapshot: SNAP_1,
      });
      await cancelClient.submitAgentCandidates(SESS_A, TASK_1, {
        generation: 3,
        snapshot: SNAP_1,
        items: makeLineageItems(1),
      });
      await cancelClient.getAgentTaskStatus(SESS_A, TASK_1, 3);
      const cancelled = await cancelClient.resumeLineageTask(SESS_A, TASK_1, {
        generation: 3,
        snapshot: SNAP_1,
        pause_id: PAUSE_1,
        action,
      });
      expect(cancelled).toEqual({
        task_id: TASK_1,
        generation: 3,
        state: 'CANCELLED',
        action,
        pending_slots: [],
      });
    }
  });

  it('W30-02-03: rejects invalid meetings, duplicates, 9th meeting, prior >= current, with Chinese reasons & 0 reads', async () => {
    const current = makeMeeting({
      id: 'mtg_cur',
      title: '同名评审',
      started_at: '2026-12-28T06:00:00Z',
      ended_at: '2026-12-28T06:30:00Z',
    });
    const future = makeMeeting({
      id: 'mtg_fut',
      started_at: '2026-12-29T01:00:00Z',
      ended_at: '2026-12-29T02:00:00Z',
    });
    const active = makeMeeting({ id: 'mtg_act', status: 'active' });
    const mockMtg = makeMeeting({ id: 'mtg_mock', is_mock: true });
    const replay = makeMeeting({ id: 'mtg_rep', source_mode: 'replay' });
    const noUtt = makeMeeting({ id: 'mtg_empty', utterance_count: 0 });
    const laterPrior = makeMeeting({
      id: 'mtg_later',
      started_at: '2026-12-28T06:00:00Z',
      ended_at: '2026-12-28T06:10:00Z',
    });
    const eightPriors = Array.from({ length: 8 }, (_, i) =>
      makeMeeting({
        id: `mtg_p${i}`,
        title: `前会 ${i}`,
        started_at: `2026-12-${String(10 + i).padStart(2, '0')}T06:00:00Z`,
        ended_at: `2026-12-${String(10 + i).padStart(2, '0')}T06:30:00Z`,
      }),
    );

    expect(classifyCandidateMeeting(future, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'future_time',
    });
    expect(classifyCandidateMeeting(active, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'not_ended',
    });
    expect(classifyCandidateMeeting(mockMtg, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'mock',
    });
    expect(classifyCandidateMeeting(replay, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'not_live',
    });
    expect(classifyCandidateMeeting(noUtt, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'no_utterances',
    });
    expect(classifyCandidateMeeting(laterPrior, current, [], FIXED_NOW_MS)).toMatchObject({
      eligible: false,
      code: 'not_earlier_than_current',
    });
    expect(
      classifyCandidateMeeting(
        eightPriors[7]!,
        current,
        eightPriors.slice(0, 7).map((m) => m.id),
        FIXED_NOW_MS,
      ),
    ).toMatchObject({
      eligible: false,
      code: 'limit_exceeded',
    });

    // validateLineageSelection rejects duplicate ID, 9th meeting, prior >= current, and invalid meetings.
    expect(() =>
      validateLineageSelection({ current, prior: [current], topic: '付款时限' }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);
    expect(() =>
      validateLineageSelection({ current, prior: eightPriors, topic: '付款时限' }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);
    expect(() =>
      validateLineageSelection({ current, prior: [laterPrior], topic: '付款时限' }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);

    const reader = makeReader([current, future, active, mockMtg, replay], {});
    await expect(
      loadLineageSnapshot(reader.api, { current, prior: [future], topic: '付款' }, 1, undefined, FIXED_NOW_MS),
    ).rejects.toMatchObject({ code: 'INVALID_SCOPE' });
    expect(reader.totalUttCalls()).toBe(0);
  });

  it('W30-02-04: enforces NFKC code-point topic validation, Vite build matrix, and PriorPicker a11y/zero-localStorage', () => {
    const current = makeMeeting({
      id: 'mtg_28',
      title: '同名评审',
      started_at: '2026-12-28T06:00:00Z',
      ended_at: '2026-12-28T06:26:00Z',
    });
    const priorDup = makeMeeting({
      id: 'mtg_21',
      title: '同名评审',
      started_at: '2026-12-21T06:00:00Z',
      ended_at: '2026-12-21T06:30:00Z',
    });
    const future = makeMeeting({
      id: 'mtg_fut',
      title: '未来会议',
      started_at: '2026-12-29T01:00:00Z',
      ended_at: '2026-12-29T02:00:00Z',
    });

    // NFKC expansion: 'ﬁ' (1 code unit) expands to 'fi' (2 code points)
    expect(normalizeLineageTopic('ﬁ'.repeat(30)).codePoints).toBe(60);
    expect(normalizeLineageTopic('ﬁ'.repeat(31)).codePoints).toBe(62);
    expect(() =>
      validateLineageSelection({ current, prior: [priorDup], topic: '   ' }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);
    expect(() =>
      validateLineageSelection({ current, prior: [priorDup], topic: 'ﬁ'.repeat(31) }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);
    expect(
      validateLineageSelection({ current, prior: [priorDup], topic: 'ﬁ'.repeat(30) }, FIXED_NOW_MS).codePoints,
    ).toBe(60);

    // Emoji surrogate pairs: 60 emojis = 120 UTF-16 code units, 60 Unicode code points -> allowed!
    expect(normalizeLineageTopic('😀'.repeat(60)).codePoints).toBe(60);
    expect(
      validateLineageSelection({ current, prior: [priorDup], topic: '😀'.repeat(60) }, FIXED_NOW_MS).codePoints,
    ).toBe(60);
    expect(() =>
      validateLineageSelection({ current, prior: [priorDup], topic: '😀'.repeat(61) }, FIXED_NOW_MS),
    ).toThrow(LineageSnapshotError);

    // Lone surrogate rejected
    expect(() => normalizeLineageTopic('\uD800')).toThrow(LineageSnapshotError);

    // PriorPicker renders disambiguated duplicate titles, exclusion reasons, topic alert, and zero localStorage access
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');
    const getItemSpy = vi.spyOn(Storage.prototype, 'getItem');
    const onInvalidate = vi.fn();
    const onCurrentMeetingChange = vi.fn();
    const onPriorIdsChange = vi.fn();
    const onTopicChange = vi.fn();
    const onSubmit = vi.fn();

    render(
      <PriorPicker
        meetings={[current, priorDup, future]}
        currentMeetingId="mtg_28"
        selectedPriorIds={['mtg_21']}
        topic=""
        nowMs={FIXED_NOW_MS}
        onCurrentMeetingChange={onCurrentMeetingChange}
        onPriorIdsChange={onPriorIdsChange}
        onTopicChange={onTopicChange}
        onInvalidate={onInvalidate}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getAllByText(/同名评审 · 2026-12-28T06:00:00Z · mtg_28/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/同名评审 · 2026-12-21T06:00:00Z · mtg_21/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/会议时间晚于当前时间，不可选/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('alert')).toHaveTextContent('必须填写主题关键词');
    expect(screen.getByRole('button', { name: '加载跨会脉络' })).toBeDisabled();

    fireEvent.change(screen.getByLabelText('主题关键词'), { target: { value: '付款时限' } });
    expect(onInvalidate).toHaveBeenCalledTimes(1);
    expect(onTopicChange).toHaveBeenCalledWith('付款时限');
    expect(setItemSpy).not.toHaveBeenCalled();
    expect(getItemSpy).not.toHaveBeenCalled();
    setItemSpy.mockRestore();
    getItemSpy.mockRestore();

    // Vite resolveConfig matrix for __W30_LINEAGE_BUILD__ and J4 mutual exclusion
    const configPath = resolve(process.cwd(), 'vite.config.ts');
    const script = `
      import { resolveConfig } from 'vite';
      const cases = [
        { key: 'default', mode: 'development', env: {} },
        { key: 'production', mode: 'production', env: {} },
        { key: 'j4', mode: 'j4', env: {} },
        { key: 'w28', mode: 'w28', env: {} },
        { key: 'w28_w30_only', mode: 'w28', env: { W30_LINEAGE_BUILD: 'true' } },
        { key: 'w29', mode: 'w29', env: {} },
        { key: 'w30', mode: 'w30', env: {} },
        { key: 'w29_env_w30', mode: 'w29', env: { W30_LINEAGE_BUILD: 'true' } },
        { key: 'w28_w29_w30', mode: 'w28', env: { W29_AUDIT_BUILD: 'true', W30_LINEAGE_BUILD: 'true' } },
      ];
      const out = {};
      for (const c of cases) {
        delete process.env.W28_WATCH_RELAY_BUILD;
        delete process.env.W29_AUDIT_BUILD;
        delete process.env.W30_LINEAGE_BUILD;
        delete process.env.J4_BUILD_ENABLED;
        Object.assign(process.env, c.env);
        const cfg = await resolveConfig({ configFile: ${JSON.stringify(configPath)}, mode: c.mode }, 'build');
        out[c.key] = {
          agent: cfg.define.__W28_AGENT_BUILD__,
          audit: cfg.define.__W29_AUDIT_BUILD__,
          lineage: cfg.define.__W30_LINEAGE_BUILD__,
        };
      }
      const mutexErrors = [];
      for (const combo of [
        { mode: 'j4', env: { W30_LINEAGE_BUILD: 'true' } },
        { mode: 'w30', env: { J4_BUILD_ENABLED: 'true' } },
      ]) {
        delete process.env.W28_WATCH_RELAY_BUILD;
        delete process.env.W29_AUDIT_BUILD;
        delete process.env.W30_LINEAGE_BUILD;
        delete process.env.J4_BUILD_ENABLED;
        Object.assign(process.env, combo.env);
        try {
          await resolveConfig({ configFile: ${JSON.stringify(configPath)}, mode: combo.mode }, 'build');
          mutexErrors.push('NO_ERROR');
        } catch (err) {
          mutexErrors.push(String(err.message));
        }
      }
      console.log(JSON.stringify({ out, mutexErrors }));
    `;
    const raw = execFileSync(process.execPath, ['--input-type=module', '-e', script], {
      encoding: 'utf-8',
      cwd: process.cwd(),
    });
    const { out, mutexErrors } = JSON.parse(raw.trim().split('\n').pop()!);
    expect(out.default.lineage).toBe('false');
    expect(out.production.lineage).toBe('false');
    expect(out.j4.lineage).toBe('false');
    expect(out.w28.lineage).toBe('false');
    expect(out.w28_w30_only.lineage).toBe('false');
    expect(out.w29.lineage).toBe('false');
    expect(out.w30).toEqual({ agent: 'true', audit: 'true', lineage: 'true' });
    expect(out.w29_env_w30).toEqual({ agent: 'true', audit: 'true', lineage: 'true' });
    expect(out.w28_w29_w30).toEqual({ agent: 'true', audit: 'true', lineage: 'true' });
    expect(mutexErrors).toHaveLength(2);
    expect(mutexErrors[0]).toContain('mutually exclusive');
    expect(mutexErrors[1]).toContain('mutually exclusive');
  });
});
