/**
 * Wave 29.5 Batch II tests for M29-FE-501 (W29-54-01 .. W29-54-04).
 *
 * Covers:
 * - W29-54-01: prepare strictly bounded to 1..6 (6 passes; [7], duplicate, descending reject;
 *   empty selection returns CANCELLED with [] unaffected by audit's 120 cap).
 * - W29-54-02: audit with 120 submitted items: [7], [120], and full 1..120 round-trip cleanly
 *   through WAITING_INPUT and keep_pending; [121], duplicate, and non-integer reject without truncation.
 * - W29-54-03: unbound RUNNING GET keeps auth headers + no-store and creates NO binding;
 *   unbound WAITING_INPUT / submit / resume reject; unsubmitted slot, ticket rotation, slot drift
 *   ([7,120] -> [7] or [8]), swapped action/pause_id, partial keep_pending, non-empty cancel/reselect,
 *   and mismatched prepare selected_slots all reject.
 * - W29-54-04: v3 -> v4 switch with late v3 GET never overwrites v4 binding; release, cancel,
 *   disconnect (status 0), and session switch clear bindings strictly by ownership; dual-gate
 *   frontend-only or version mismatch keeps task entry unavailable.
 */

import { describe, expect, it, vi } from 'vitest';
import {
  AgentContractError,
  AUDIT_MAX_CLAUSES,
  PREPARE_MAX_SLOTS,
  validateAuditResumed,
  validatePublicStatus,
  validateResumed,
  validateStatus,
  type AgentCandidateItem,
  type AuditCandidateItem,
} from '../src/agent/api';
import {
  CLIENT_AGENT_TASK_DESCRIPTORS,
  getClientTaskDescriptor,
  isClientTaskAvailable,
  probeAgentCapabilities,
  probeAuditCapabilities,
} from '../src/agent/registry';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';

const SESS_A = 'a'.repeat(32);
const SESS_B = 'b'.repeat(32);
const TASK_1 = '1'.repeat(32);
const TASK_2 = '2'.repeat(32);
const REQ_1 = 'c'.repeat(32);
const PAUSE_1 = 'd'.repeat(32);
const PAUSE_2 = 'e'.repeat(32);
const SNAP_1 = '9'.repeat(64);
const SNAP_2 = '8'.repeat(64);

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
  });
}

function makePrepareItems(count: number): AgentCandidateItem[] {
  return Array.from({ length: count }, (_, idx) => ({
    slot: idx + 1,
    category: 'pending',
    refs: [{ row: 0, utterance_id: 'utt_01' }],
  }));
}

function makeAuditItems(count: number): AuditCandidateItem[] {
  return Array.from({ length: count }, (_, idx) => ({
    slot: idx + 1,
    verdict: 'insufficient',
    dimensions: ['subject'],
    old_refs: [{ doc_id: 'doc_v1', chunk_id: 'chk_1' }],
    meeting_refs: [{ row: 0, utterance_id: 'utt_01' }],
    new_refs: [{ doc_id: 'doc_v3', chunk_id: 'chk_2' }],
    weak_clue_count: 0,
    gap_codes: ['missing_retry_rule'],
  }));
}

function makeClient(queue: Array<() => Response | Promise<Response>>) {
  const fetchFn = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    const next = queue.shift();
    if (!next) {
      throw new Error('Unexpected fetch call with empty mock queue');
    }
    return next();
  });
  const client = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:19999',
    token: 'tok-m29-fe-501',
    fetchFn: fetchFn as unknown as typeof fetch,
  });
  return { client, fetchFn };
}

function prepareCreate(generation: number) {
  return {
    request_id: REQ_1,
    kind: 'prepare' as const,
    generation,
    scope: { meeting_id: 'mtg_1', offset: 0 },
    snapshot: SNAP_1,
  };
}

function auditCreate(generation: number, snapshot = SNAP_1, newDocId = 'doc_v3') {
  return {
    request_id: REQ_1,
    kind: 'audit' as const,
    generation,
    scope: {
      kb_id: 'kb_1',
      old_doc: { doc_id: 'doc_v1', version: 'v1' },
      meeting: { meeting_id: 'mtg_1', offset: 0 },
      new_doc: { doc_id: newDocId, version: newDocId === 'doc_v4' ? 'v4' : 'v3' },
    },
    snapshot,
  };
}

describe('M29-FE-501 typed client binding and wait/resume validation', () => {
  it.each(['cancel', 'release', 'clear'])('does not rebind a late duplicate 201 after %s', async (end) => {
    let resolve!: (res: Response) => void;
    const late = new Promise<Response>((done) => { resolve = done; });
    const created = () => jsonResp({task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1}, 201);
    const {client, fetchFn} = makeClient([
      () => late,
      created,
      () => end === 'cancel'
        ? jsonResp({task_id: TASK_1, generation: 1, state: 'CANCELLED'})
        : jsonResp({released: true}),
    ]);
    const delayed = client.createAgentTask(SESS_A, prepareCreate(1));
    await client.createAgentTask(SESS_A, prepareCreate(1));
    if (end === 'clear') client.clearAgentSessionBindings(SESS_A);
    else if (end === 'cancel') await client.cancelAgentTask(SESS_A, TASK_1, 1);
    else await client.releaseAgentTask(SESS_A, TASK_1, 1);
    resolve(created());
    await delayed;
    await expect(client.submitAgentCandidates(SESS_A, TASK_1, {
      generation: 1, snapshot: SNAP_1, items: makePrepareItems(1),
    })).rejects.toThrow(AgentContractError);
    expect(fetchFn).toHaveBeenCalledTimes(end === 'clear' ? 2 : 3);
  });

  it('W29-54-01: keeps prepare strictly bounded to 1..6 and supports empty cancel', async () => {
    expect(getClientTaskDescriptor('prepare')).toEqual({
      kind: 'prepare',
      requiredVersion: 'w28.1',
      maxSlots: PREPARE_MAX_SLOTS,
    });
    expect(CLIENT_AGENT_TASK_DESCRIPTORS.prepare.maxSlots).toBe(6);

    // Direct invalid bounds rejected on prepare
    for (const bad of [[7], [2, 2], [3, 1], [1.5]]) {
      expect(() =>
        validateStatus(
          { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: bad },
          'prepare',
        ),
      ).toThrow(AgentContractError);
      expect(() =>
        validateResumed({ task_id: TASK_1, generation: 1, state: 'DONE', selected_slots: bad }),
      ).toThrow(AgentContractError);
    }

    // Full prepare flow with 6 candidates: select [6] succeeds
    const q: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 10000, slots: [6] }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'DONE', selected_slots: [6] }),
    ];
    const { client } = makeClient(q);
    await client.createAgentTask(SESS_A, prepareCreate(1));
    await client.submitAgentCandidates(SESS_A, TASK_1, {
      generation: 1,
      snapshot: SNAP_1,
      items: makePrepareItems(6),
    });
    const st = await client.getAgentTaskStatus(SESS_A, TASK_1, 1);
    expect(st).toEqual({
      task_id: TASK_1,
      generation: 1,
      state: 'WAITING_INPUT',
      pause_id: PAUSE_1,
      remaining_ms: 10000,
      slots: [6],
    });
    const res = await client.resumeAgentTask(SESS_A, TASK_1, {
      generation: 1,
      snapshot: SNAP_1,
      pause_id: PAUSE_1,
      selected_slots: [6],
    });
    expect(res).toEqual({ task_id: TASK_1, generation: 1, state: 'DONE', selected_slots: [6] });

    // Submitting 7 items to prepare fails client-side before fetch
    const q7: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 2, state: 'RUNNING', snapshot: SNAP_1 }, 201),
    ];
    const c7 = makeClient(q7);
    await c7.client.createAgentTask(SESS_A, prepareCreate(2));
    await expect(
      c7.client.submitAgentCandidates(SESS_A, TASK_1, {
        generation: 2,
        snapshot: SNAP_1,
        items: makePrepareItems(7),
      }),
    ).rejects.toThrow(AgentContractError);
    expect(c7.fetchFn).toHaveBeenCalledTimes(1);

    // Empty selection cancels prepare with selected_slots: []
    const qCancel: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 3, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_1, generation: 3, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_1, generation: 3, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 10000, slots: [1, 6] }),
      () => jsonResp({ task_id: TASK_1, generation: 3, state: 'CANCELLED', selected_slots: [] }),
    ];
    const cCancel = makeClient(qCancel);
    await cCancel.client.createAgentTask(SESS_A, prepareCreate(3));
    await cCancel.client.submitAgentCandidates(SESS_A, TASK_1, {
      generation: 3,
      snapshot: SNAP_1,
      items: makePrepareItems(6),
    });
    await cCancel.client.getAgentTaskStatus(SESS_A, TASK_1, 3);
    const cancelled = await cCancel.client.resumeAgentTask(SESS_A, TASK_1, {
      generation: 3,
      snapshot: SNAP_1,
      pause_id: PAUSE_1,
      selected_slots: [],
    });
    expect(cancelled).toEqual({ task_id: TASK_1, generation: 3, state: 'CANCELLED', selected_slots: [] });
  });

  it('W29-54-02: audit round-trips [7], [120], and full 1..120 pending slots and rejects [121]/dup/float', async () => {
    expect(getClientTaskDescriptor('audit')).toEqual({
      kind: 'audit',
      requiredVersion: 'w29.1',
      maxSlots: AUDIT_MAX_CLAUSES,
    });

    const full120 = Array.from({ length: 120 }, (_, i) => i + 1);
    for (const [idx, expectedSlots] of ([[7], [120], full120] as const).entries()) {
      const gen = idx + 1;
      const tid = String(idx + 1).repeat(32);
      const q: Array<() => Response> = [
        () => jsonResp({ task_id: tid, generation: gen, state: 'RUNNING', snapshot: SNAP_1 }, 201),
        () => jsonResp({ task_id: tid, generation: gen, state: 'WAITING_INPUT' }),
        () => jsonResp({ task_id: tid, generation: gen, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 90000, slots: [...expectedSlots] }),
        () => jsonResp({ task_id: tid, generation: gen, state: 'DONE', action: 'keep_pending', pending_slots: [...expectedSlots] }),
      ];
      const { client } = makeClient(q);
      await client.createAgentTask(SESS_A, auditCreate(gen));
      await client.submitAgentCandidates(SESS_A, tid, {
        generation: gen,
        snapshot: SNAP_1,
        items: makeAuditItems(120),
      });
      const st = await client.getAgentTaskStatus(SESS_A, tid, gen);
      expect(st.state).toBe('WAITING_INPUT');
      if (st.state === 'WAITING_INPUT') {
        expect(st.slots).toEqual([...expectedSlots]);
      }
      const resumed = await client.resumeAuditTask(SESS_A, tid, {
        generation: gen,
        snapshot: SNAP_1,
        pause_id: PAUSE_1,
        action: 'keep_pending',
      });
      expect(resumed).toEqual({
        task_id: tid,
        generation: gen,
        state: 'DONE',
        action: 'keep_pending',
        pending_slots: [...expectedSlots],
      });
    }

    // [121], duplicates, and non-integer values are rejected without truncation
    for (const bad of [[121], [7, 7], [7.5]]) {
      expect(() =>
        validateStatus(
          { task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: bad },
          'audit',
        ),
      ).toThrow(AgentContractError);
      expect(() =>
        validateAuditResumed({
          task_id: TASK_1,
          generation: 1,
          state: 'DONE',
          action: 'keep_pending',
          pending_slots: bad,
        }),
      ).toThrow(AgentContractError);
    }

    const q121: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
    ];
    const c121 = makeClient(q121);
    await c121.client.createAgentTask(SESS_A, auditCreate(1));
    await expect(
      c121.client.submitAgentCandidates(SESS_A, TASK_1, {
        generation: 1,
        snapshot: SNAP_1,
        items: makeAuditItems(121),
      }),
    ).rejects.toThrow(AgentContractError);
    expect(c121.fetchFn).toHaveBeenCalledTimes(1);
  });

  it('W29-54-03: enforces binding rules, rejects unbound WAITING_INPUT/submit/resume, ticket rotation & slot drift', async () => {
    // Unbound slotless RUNNING GET keeps auth headers & no-store, does NOT create binding
    const qUnbound: Array<() => Response> = [
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING' }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [1] }),
    ];
    const cUnbound = makeClient(qUnbound);
    const pub = await cUnbound.client.getAgentTaskStatus(SESS_A, TASK_1, 1);
    expect(pub).toEqual({ task_id: TASK_1, generation: 1, state: 'RUNNING' });
    const [, init] = cUnbound.fetchFn.mock.calls[0] as [string, RequestInit];
    expect(init.cache).toBe('no-store');
    const hdrs = init.headers as Record<string, string>;
    expect(hdrs['X-MC-Token']).toBe('tok-m29-fe-501');
    expect(hdrs['X-MC-Agent-Session']).toBe(SESS_A);
    expect(hdrs['X-MC-Agent-Generation']).toBe('1');

    // Public validator itself rejects WAITING_INPUT
    expect(() =>
      validatePublicStatus({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [1] }),
    ).toThrow(AgentContractError);

    // Subsequent WAITING_INPUT on still-unbound task is rejected
    await expect(cUnbound.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow(AgentContractError);

    // Unbound submit / resume rejected with ZERO HTTP requests
    const cZero = makeClient([]);
    await expect(
      cZero.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makePrepareItems(1) }),
    ).rejects.toThrow(AgentContractError);
    await expect(
      cZero.client.resumeAgentTask(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_1, selected_slots: [1] }),
    ).rejects.toThrow(AgentContractError);
    await expect(
      cZero.client.resumeAuditTask(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_1, action: 'keep_pending' }),
    ).rejects.toThrow(AgentContractError);
    expect(cZero.fetchFn).not.toHaveBeenCalled();

    // Unsubmitted slot in WAITING_INPUT rejected (submitted 1..5, server returns [6])
    const qUnsub = makeClient([
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [6] }),
    ]);
    await qUnsub.client.createAgentTask(SESS_A, prepareCreate(1));
    await qUnsub.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makePrepareItems(5) });
    await expect(qUnsub.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow(AgentContractError);

    // Slot drift ([7, 120] -> [7] or [8]) & ticket rotation rejected on subsequent polls
    const qDrift = makeClient([
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [7, 120] }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 4000, slots: [7] }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 3000, slots: [8] }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_2, remaining_ms: 2000, slots: [7, 120] }),
      // Swapped pause_id rejected before fetch; then partial keep_pending [7] rejected
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'DONE', action: 'keep_pending', pending_slots: [7] }),
    ]);
    await qDrift.client.createAgentTask(SESS_A, auditCreate(1));
    await qDrift.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makeAuditItems(120) });
    await qDrift.client.getAgentTaskStatus(SESS_A, TASK_1, 1);
    await expect(qDrift.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow(AgentContractError);
    await expect(qDrift.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow(AgentContractError);
    await expect(qDrift.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow(AgentContractError);
    await expect(
      qDrift.client.resumeAuditTask(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_2, action: 'keep_pending' }),
    ).rejects.toThrow(AgentContractError);
    await expect(
      qDrift.client.resumeAuditTask(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_1, action: 'keep_pending' }),
    ).rejects.toThrow(AgentContractError);

    // Mismatched prepare selected_slots in response rejected
    const qPrepEcho = makeClient([
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [1, 2] }),
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'DONE', selected_slots: [2] }),
    ]);
    await qPrepEcho.client.createAgentTask(SESS_A, prepareCreate(1));
    await qPrepEcho.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makePrepareItems(2) });
    await qPrepEcho.client.getAgentTaskStatus(SESS_A, TASK_1, 1);
    await expect(
      qPrepEcho.client.resumeAgentTask(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_1, selected_slots: [1] }),
    ).rejects.toThrow(AgentContractError);

    // Non-empty pending_slots on cancel/reselect rejected
    const qCancelNonEmpty = makeClient([
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'WAITING_INPUT' }),
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 5000, slots: [7] }),
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'CANCELLED', action: 'reselect', pending_slots: [7] }),
    ]);
    await qCancelNonEmpty.client.createAgentTask(SESS_A, auditCreate(1));
    await qCancelNonEmpty.client.submitAgentCandidates(SESS_A, TASK_2, { generation: 1, snapshot: SNAP_1, items: makeAuditItems(7) });
    await qCancelNonEmpty.client.getAgentTaskStatus(SESS_A, TASK_2, 1);
    await expect(
      qCancelNonEmpty.client.resumeAuditTask(SESS_A, TASK_2, { generation: 1, snapshot: SNAP_1, pause_id: PAUSE_1, action: 'reselect' }),
    ).rejects.toThrow(AgentContractError);
  });

  it('W29-54-04: isolates v3->v4 late GET, clears bindings on release/cancel/disconnect/session-switch, enforces dual gate', async () => {
    let resolveLateV3!: (res: Response) => void;
    const lateV3Promise = new Promise<Response>((resolve) => {
      resolveLateV3 = resolve;
    });

    const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const sess = headers['X-MC-Agent-Session'];
      const gen = Number(headers['X-MC-Agent-Generation'] ?? '0');

      if (url.endsWith('/api/v1/agent/tasks') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}'));
        const tid = body.generation === 1 ? TASK_1 : TASK_2;
        return jsonResp({ task_id: tid, generation: body.generation, state: 'RUNNING', snapshot: body.snapshot }, 201);
      }
      if (url.endsWith(`/tasks/${TASK_1}`) && method === 'GET' && gen === 1) {
        return lateV3Promise;
      }
      if (url.endsWith(`/tasks/${TASK_2}/candidates`) && method === 'POST') {
        return jsonResp({ task_id: TASK_2, generation: 2, state: 'WAITING_INPUT' });
      }
      if (url.endsWith(`/tasks/${TASK_2}`) && method === 'GET' && gen === 2) {
        return jsonResp({ task_id: TASK_2, generation: 2, state: 'WAITING_INPUT', pause_id: PAUSE_2, remaining_ms: 8000, slots: [7] });
      }
      if (url.endsWith(`/tasks/${TASK_2}/cancel`) && method === 'POST') {
        return jsonResp({ task_id: TASK_2, generation: 2, state: 'CANCELLED' });
      }
      if (url.endsWith(`/tasks/${TASK_2}`) && method === 'DELETE') {
        return jsonResp({ released: true });
      }
      if (url.endsWith(`/tasks/${TASK_1}`) && method === 'GET' && sess === SESS_B) {
        throw new ApiClientError('network lost', 0, 'NETWORK_ERROR');
      }
      throw new Error(`Unexpected call: ${method} ${url}`);
    });

    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:19999',
      token: 'tok-m29-fe-501',
      fetchFn: fetchFn as unknown as typeof fetch,
    });

    // Create v3 (gen 1), start in-flight GET, switch to v4 (gen 2), resolve late v3 WAITING_INPUT -> rejected
    await client.createAgentTask(SESS_A, auditCreate(1, SNAP_1, 'doc_v3'));
    const lateGet = client.getAgentTaskStatus(SESS_A, TASK_1, 1);

    await client.createAgentTask(SESS_A, auditCreate(2, SNAP_2, 'doc_v4'));
    await client.submitAgentCandidates(SESS_A, TASK_2, { generation: 2, snapshot: SNAP_2, items: makeAuditItems(7) });
    const v4St = await client.getAgentTaskStatus(SESS_A, TASK_2, 2);
    expect(v4St.state === 'WAITING_INPUT' && v4St.slots).toEqual([7]);

    resolveLateV3(jsonResp({ task_id: TASK_1, generation: 1, state: 'WAITING_INPUT', pause_id: PAUSE_1, remaining_ms: 1000, slots: [1] }));
    await expect(lateGet).rejects.toThrow(AgentContractError);

    // Cancel clears v4 binding
    await client.cancelAgentTask(SESS_A, TASK_2, 2);
    await expect(
      client.resumeAuditTask(SESS_A, TASK_2, { generation: 2, snapshot: SNAP_2, pause_id: PAUSE_2, action: 'keep_pending' }),
    ).rejects.toThrow(AgentContractError);

    // Release clears binding
    await client.createAgentTask(SESS_A, auditCreate(2, SNAP_2, 'doc_v4'));
    await client.releaseAgentTask(SESS_A, TASK_2, 2);
    await expect(
      client.submitAgentCandidates(SESS_A, TASK_2, { generation: 2, snapshot: SNAP_2, items: makeAuditItems(7) }),
    ).rejects.toThrow(AgentContractError);

    // Late lower-generation createAgentTask(v3, gen=1) arriving after v4(gen=2) must NOT bind v3 or overwrite v4
    let resolveLateCreateV3!: (res: Response) => void;
    const lateCreateV3 = new Promise<Response>((resolve) => {
      resolveLateCreateV3 = resolve;
    });
    const cLateCreate = makeClient([
      () => lateCreateV3,
      () => jsonResp({ task_id: TASK_2, generation: 2, state: 'RUNNING', snapshot: SNAP_2 }, 201),
    ]);
    const pCreateV3 = cLateCreate.client.createAgentTask(SESS_A, auditCreate(1, SNAP_1, 'doc_v3'));
    await cLateCreate.client.createAgentTask(SESS_A, auditCreate(2, SNAP_2, 'doc_v4'));
    resolveLateCreateV3(jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201));
    await pCreateV3;
    await expect(
      cLateCreate.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makeAuditItems(7) }),
    ).rejects.toThrow(AgentContractError);

    // Disconnect (network failure) clears ONLY SESS_A binding; SESS_B remains usable
    const qDisc = makeClient([
      () => jsonResp({ task_id: TASK_1, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'RUNNING', snapshot: SNAP_1 }, 201),
      () => Promise.reject(new ApiClientError('down', 0, 'NETWORK_ERROR')),
      () => jsonResp({ task_id: TASK_2, generation: 1, state: 'WAITING_INPUT' }),
    ]);
    await qDisc.client.createAgentTask(SESS_A, auditCreate(1));
    await qDisc.client.createAgentTask(SESS_B, auditCreate(1));
    await expect(qDisc.client.getAgentTaskStatus(SESS_A, TASK_1, 1)).rejects.toThrow();
    await expect(
      qDisc.client.submitAgentCandidates(SESS_A, TASK_1, { generation: 1, snapshot: SNAP_1, items: makeAuditItems(7) }),
    ).rejects.toThrow(AgentContractError);
    // SESS_B binding is still alive after SESS_A disconnect
    const sessBSub = await qDisc.client.submitAgentCandidates(SESS_B, TASK_2, {
      generation: 1,
      snapshot: SNAP_1,
      items: makeAuditItems(7),
    });
    expect(sessBSub.state).toBe('WAITING_INPUT');

    // Explicit session clear removes SESS_B binding
    qDisc.client.clearAgentSessionBindings(SESS_B);
    await expect(
      qDisc.client.submitAgentCandidates(SESS_B, TASK_2, { generation: 1, snapshot: SNAP_1, items: makeAuditItems(7) }),
    ).rejects.toThrow(AgentContractError);

    // Dual-gate: frontend flag alone or version mismatch keeps entry unavailable
    const w28Cap = { version: 'w28.1' as const, prepare: true as const, watch: true as const, max_topics: 6 as const };
    const w29Cap = {
      ...w28Cap,
      version: 'w29.1' as const,
      audit: true as const,
      audit_max_clauses: 120 as const,
      audit_max_weak_clues: 3 as const,
    };
    expect(isClientTaskAvailable('prepare', w28Cap, { agentBuildEnabled: false })).toBe(false);
    expect(isClientTaskAvailable('audit', w28Cap, { agentBuildEnabled: true, auditBuildEnabled: true })).toBe(false);
    expect(isClientTaskAvailable('audit', w29Cap, { agentBuildEnabled: true, auditBuildEnabled: false })).toBe(false);
    expect(isClientTaskAvailable('audit', w29Cap, { agentBuildEnabled: true, auditBuildEnabled: true })).toBe(true);

    const transportBad = {
      getAgentCapabilities: vi.fn(async () => ({ ...w29Cap, version: 'w29.9' })),
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    };
    expect(await probeAgentCapabilities(transportBad, undefined, { buildEnabled: true })).toEqual({
      available: false,
      reason: 'mismatch',
    });
    expect(
      await probeAuditCapabilities(transportBad, undefined, { agentBuildEnabled: true, auditBuildEnabled: true }),
    ).toEqual({ available: false, reason: 'mismatch' });
  });
});
