/**
 * Wave 28 Batch II frontend unit & contract tests (M28-FE-001).
 *
 * Covers W28-07-01 ~ W28-07-04:
 * - Dual-gate isolation: build flag off makes zero HTTP capability probes; watch relay stays false
 * - Exact capability matching (`w28.1`, `prepare: true`, `watch: true`, `max_topics: 6`)
 * - Strict runtime validation for all 7 response shapes (rejects extra keys, bad slots, invalid states)
 * - Error recovery mapping for 401/404/409/410/413/422/429/503/504/network/invalid_response
 * - CSPRNG 32-hex session ID, monotonic generation, 30s AbortController deadline & late-response drop
 * - LocalCoreApiClient sends named X-MC-Agent-Session / X-MC-Agent-Generation headers with no-store
 * - AgentPrepareWorkspace keyboard Escape closes & restores focus to trigger element
 */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { describe, expect, it, vi } from 'vitest';
import {
  AgentContractError,
  classifyAgentError,
  validateCapabilities,
  validateCreated,
  validateReleased,
  validateResumed,
  validateStatus,
  validateSubmitted,
  validateTerminal,
} from '../src/agent/api';
import {
  isW28BuildEnabled,
  isW28WatchRelayEnabled,
  probeAgentCapabilities,
} from '../src/agent/registry';
import {
  AgentSessionController,
  createAgentSessionId,
  MAX_AGENT_GENERATION,
} from '../src/agent/session';
import { AgentPrepareWorkspace } from '../src/agent/Workspace';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';

const HEX32_A = 'a'.repeat(32);
const HEX32_B = 'b'.repeat(32);
const HEX64 = '9793151f014aa2cf98db14eddd183b1d5559ce525a05c60d11edeccbd5a752c7';

import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';

describe('M28-FE-001 extended acceptance coverage (W28-07-01 ~ W28-07-04)', () => {
  it('W28-07-01: evaluates all 4 combinations of buildEnabled x serverCap plus version mismatch', async () => {
    const validCap = { version: 'w28.1', prepare: true, watch: true, max_topics: 6 };
    const mkTransport = (impl: () => Promise<unknown>) => ({
      getAgentCapabilities: vi.fn(impl),
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    });

    // (off, down)
    const t1 = mkTransport(() => Promise.reject(new Error('404')));
    expect((await probeAgentCapabilities(t1, undefined, { buildEnabled: false })).available).toBe(false);
    expect(t1.getAgentCapabilities).not.toHaveBeenCalled();

    // (off, up)
    const t2 = mkTransport(() => Promise.resolve(validCap));
    expect((await probeAgentCapabilities(t2, undefined, { buildEnabled: false })).available).toBe(false);
    expect(t2.getAgentCapabilities).not.toHaveBeenCalled();

    // (on, down)
    const t3 = mkTransport(() => Promise.reject(new ApiClientError('unavailable', 503, 'AGENT_UNAVAILABLE')));
    expect((await probeAgentCapabilities(t3, undefined, { buildEnabled: true })).available).toBe(false);
    expect(t3.getAgentCapabilities).toHaveBeenCalledTimes(1);

    // (on, up)
    const t4 = mkTransport(() => Promise.resolve(validCap));
    expect((await probeAgentCapabilities(t4, undefined, { buildEnabled: true })).available).toBe(true);
    expect(t4.getAgentCapabilities).toHaveBeenCalledTimes(1);

    // (on, wrong version)
    const t5 = mkTransport(() => Promise.resolve({ ...validCap, version: 'w28.9' }));
    expect(await probeAgentCapabilities(t5, undefined, { buildEnabled: true })).toEqual({
      available: false,
      reason: 'mismatch',
    });
  });

  it('W28-07-02: vite.config locks __W28_AGENT_BUILD__ off for production/j4 and on for w28; relay opt-in only', () => {
    const configPath = resolve(process.cwd(), 'vite.config.ts');
    const script = `
      import { resolveConfig } from 'vite';
      const cases = [
        { key: 'production', mode: 'production', env: {} },
        { key: 'j4', mode: 'j4', env: {} },
        { key: 'w28', mode: 'w28', env: {} },
        { key: 'w28-relay', mode: 'w28-relay', env: {} },
        { key: 'w28-env-relay', mode: 'w28', env: { W28_WATCH_RELAY_BUILD: 'true' } },
      ];
      const out = {};
      for (const c of cases) {
        delete process.env.W28_WATCH_RELAY_BUILD;
        delete process.env.J4_BUILD_ENABLED;
        Object.assign(process.env, c.env);
        const cfg = await resolveConfig({ configFile: ${JSON.stringify(configPath)}, mode: c.mode }, 'build');
        out[c.key] = {
          agent: cfg.define?.__W28_AGENT_BUILD__,
          relay: cfg.define?.__W28_WATCH_RELAY_BUILD__,
        };
      }
      let j4ConflictBlocked = false;
      try {
        process.env.W28_WATCH_RELAY_BUILD = 'true';
        process.env.J4_BUILD_ENABLED = 'true';
        await resolveConfig({ configFile: ${JSON.stringify(configPath)}, mode: 'w28' }, 'build');
      } catch {
        j4ConflictBlocked = true;
      }
      out.j4ConflictBlocked = j4ConflictBlocked;
      console.log(JSON.stringify(out));
    `;
    const stdout = execFileSync(process.execPath, ['--input-type=module', '-e', script], {
      cwd: process.cwd(),
      encoding: 'utf8',
    });
    const out = JSON.parse(stdout.trim()) as Record<string, unknown>;
    expect(out.production).toEqual({ agent: 'false', relay: 'false' });
    expect(out.j4).toEqual({ agent: 'false', relay: 'false' });
    expect(out.w28).toEqual({ agent: 'true', relay: 'false' });
    expect(out['w28-relay']).toEqual({ agent: 'true', relay: 'true' });
    expect(out['w28-env-relay']).toEqual({ agent: 'true', relay: 'true' });
    expect(out.j4ConflictBlocked).toBe(true);
  }, 20_000);

  it('W28-07-03: LocalCoreApiClient rejects malformed taskId and non-JSON 200 responses as AgentContractError', async () => {
    const fetchBadJson = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => {
        throw new SyntaxError('Unexpected token <');
      },
    });
    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:19999',
      token: 'tok-test',
      fetchFn: fetchBadJson as unknown as typeof fetch,
    });

    await expect(client.getAgentCapabilities()).rejects.toThrow(AgentContractError);
    await expect(client.getAgentTaskStatus(HEX32_B, 'not-hex32', 1)).rejects.toThrow(
      AgentContractError,
    );
    await expect(client.getAgentTaskStatus(HEX32_B, HEX32_A, 0)).rejects.toThrow(
      AgentContractError,
    );
    expect(fetchBadJson).toHaveBeenCalledTimes(1);
  });

  it('W28-07-04: late response after invalidate/source switch cannot pass isCurrent()', () => {
    const ctrl = new AgentSessionController();
    const op1 = ctrl.beginOperation();
    expect(op1.isCurrent()).toBe(true);
    ctrl.invalidate();
    expect(op1.signal.aborted).toBe(true);
    expect(op1.isCurrent()).toBe(false);
    const op2 = ctrl.beginOperation();
    expect(op2.generation).toBeGreaterThan(op1.generation);
    expect(op2.isCurrent()).toBe(true);
    expect(op1.isCurrent()).toBe(false);
  });
});

describe('M28-FE-001 dual gate & capabilities probe', () => {
  it('W28-07-01: default build disables agent & watch relay with zero HTTP calls', async () => {
    expect(isW28BuildEnabled()).toBe(false);
    expect(isW28WatchRelayEnabled()).toBe(false);
    expect(isW28WatchRelayEnabled(true, false)).toBe(false);

    const getAgentCapabilities = vi.fn();
    const res = await probeAgentCapabilities({
      getAgentCapabilities,
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    });
    expect(res).toEqual({ available: false, reason: 'build_disabled' });
    expect(getAgentCapabilities).not.toHaveBeenCalled();
  });

  it('W28-07-01: accepts exact w28.1 capabilities and rejects mismatched payloads', async () => {
    const transport = {
      getAgentCapabilities: vi.fn().mockResolvedValue({
        version: 'w28.1',
        prepare: true,
        watch: true,
        max_topics: 6,
      }),
      createAgentTask: vi.fn(),
      submitAgentCandidates: vi.fn(),
      getAgentTaskStatus: vi.fn(),
      resumeAgentTask: vi.fn(),
      cancelAgentTask: vi.fn(),
      releaseAgentTask: vi.fn(),
    };
    const ok = await probeAgentCapabilities(transport, undefined, { buildEnabled: true });
    expect(ok.available).toBe(true);
    if (ok.available) {
      expect(ok.capabilities).toEqual({
        version: 'w28.1',
        prepare: true,
        watch: true,
        max_topics: 6,
      });
    }

    transport.getAgentCapabilities.mockResolvedValueOnce({
      version: 'w28.0',
      prepare: true,
      watch: true,
      max_topics: 6,
    });
    const bad = await probeAgentCapabilities(transport, undefined, { buildEnabled: true });
    expect(bad).toEqual({ available: false, reason: 'mismatch' });
  });
});

describe('M28-FE-001 strict runtime contract validation & recovery mapping', () => {
  it('W28-07-02: validates all 7 OpenAPI response schemas and rejects malformed shapes', () => {
    expect(
      validateCapabilities({ version: 'w28.1', prepare: true, watch: true, max_topics: 6 }),
    ).toBeTruthy();
    expect(() =>
      validateCapabilities({
        version: 'w28.1',
        prepare: true,
        watch: true,
        max_topics: 6,
        extra: true,
      }),
    ).toThrow(AgentContractError);

    expect(
      validateCreated({ task_id: HEX32_A, generation: 1, state: 'RUNNING', snapshot: HEX64 }),
    ).toBeTruthy();
    expect(
      validateSubmitted({ task_id: HEX32_A, generation: 1, state: 'WAITING_INPUT' }),
    ).toBeTruthy();
    expect(
      validateStatus({
        task_id: HEX32_A,
        generation: 1,
        state: 'WAITING_INPUT',
        pause_id: HEX32_B,
        remaining_ms: 120000,
        slots: [1, 2],
      }),
    ).toBeTruthy();
    expect(() =>
      validateStatus({
        task_id: HEX32_A,
        generation: 1,
        state: 'WAITING_INPUT',
        pause_id: HEX32_B,
        remaining_ms: 0,
        slots: [1],
      }),
    ).toThrow(AgentContractError);
    expect(() =>
      validateStatus({
        task_id: HEX32_A,
        generation: 1,
        state: 'DONE',
        pause_id: HEX32_B,
      }),
    ).toThrow(AgentContractError);

    expect(
      validateResumed({ task_id: HEX32_A, generation: 1, state: 'DONE', selected_slots: [1] }),
    ).toBeTruthy();
    expect(() =>
      validateResumed({ task_id: HEX32_A, generation: 1, state: 'DONE', selected_slots: [] }),
    ).toThrow(AgentContractError);
    expect(() =>
      validateResumed({ task_id: HEX32_A, generation: 1, state: 'DONE', selected_slots: [2, 1] }),
    ).toThrow(AgentContractError);
    expect(
      validateResumed({ task_id: HEX32_A, generation: 1, state: 'CANCELLED', selected_slots: [] }),
    ).toBeTruthy();

    expect(
      validateTerminal({ task_id: HEX32_A, generation: 1, state: 'CANCELLED' }),
    ).toBeTruthy();
    expect(validateReleased({ released: true })).toEqual({ released: true });
    expect(() => validateReleased({ released: false })).toThrow(AgentContractError);
  });

  it('W28-07-02: maps error statuses cleanly to recovery actions', () => {
    expect(classifyAgentError(new ApiClientError('x', 401, 'UNAUTHORIZED')).shouldDisable).toBe(true);
    expect(classifyAgentError(new ApiClientError('x', 409, 'AGENT_STALE')).kind).toBe('stale');
    expect(classifyAgentError(new ApiClientError('x', 409, 'AGENT_CONFLICT')).kind).toBe('conflict');
    expect(classifyAgentError(new ApiClientError('x', 410, 'AGENT_EXPIRED')).kind).toBe('expired');
    expect(classifyAgentError(new ApiClientError('x', 413, 'AGENT_TOO_LARGE')).kind).toBe('too_large');
    expect(classifyAgentError(new ApiClientError('x', 422, 'VALIDATION_ERROR')).kind).toBe('validation');
    expect(classifyAgentError(new ApiClientError('x', 429, 'AGENT_CAPACITY')).kind).toBe('capacity');
    expect(classifyAgentError(new ApiClientError('x', 503, 'AGENT_UNAVAILABLE')).shouldDisable).toBe(true);
    expect(classifyAgentError(new ApiClientError('x', 504, 'AGENT_TIMEOUT')).kind).toBe('timeout');
    expect(classifyAgentError(new ApiClientError('x', 0, 'NETWORK_ERROR')).kind).toBe('network');
    expect(classifyAgentError(new AgentContractError()).shouldDisable).toBe(true);
  });
});

describe('M28-FE-001 session controller & LocalCoreApiClient integration', () => {
  it('W28-07-03: mints CSPRNG 32-hex session, increments generation, aborts on timeout & invalidate', () => {
    vi.useFakeTimers();
    try {
      const id = createAgentSessionId();
      expect(id).toMatch(/^[a-f0-9]{32}$/);

      const onTimeout = vi.fn();
      const ctrl = new AgentSessionController({ timeoutMs: 30_000, onTimeout });
      const op1 = ctrl.beginOperation();
      expect(op1.generation).toBe(1);
      expect(op1.isCurrent()).toBe(true);

      const op2 = ctrl.beginOperation();
      expect(op1.signal.aborted).toBe(true);
      expect(op1.isCurrent()).toBe(false);
      expect(op2.generation).toBe(2);
      expect(op2.isCurrent()).toBe(true);

      vi.advanceTimersByTime(30_000);
      expect(op2.signal.aborted).toBe(true);
      expect(onTimeout).toHaveBeenCalledWith(2);

      // Generation wrap rotates session ID cleanly.
      const wrapCtrl = new AgentSessionController({ initialSessionId: HEX32_A });
      (wrapCtrl as unknown as { currentGeneration: number }).currentGeneration = MAX_AGENT_GENERATION;
      const wrapped = wrapCtrl.beginOperation();
      expect(wrapped.generation).toBe(1);
      expect(wrapped.sessionId).not.toBe(HEX32_A);
    } finally {
      vi.useRealTimers();
    }
  });

  it('W28-07-03: LocalCoreApiClient attaches named agent headers & no-store cache', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => ({
      ok: true,
      json: async () => ({ task_id: HEX32_A, generation: 3, state: 'RUNNING' }),
    }));
    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:19999',
      token: 'tok-test',
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await client.getAgentTaskStatus(HEX32_B, HEX32_A, 3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`http://127.0.0.1:19999/api/v1/agent/tasks/${HEX32_A}`);
    expect(init.cache).toBe('no-store');
    const hdrs = init.headers as Record<string, string>;
    expect(hdrs['X-MC-Token']).toBe('tok-test');
    expect(hdrs['X-MC-Agent-Session']).toBe(HEX32_B);
    expect(hdrs['X-MC-Agent-Generation']).toBe('3');
  });

  it('W28-07-04: AgentPrepareWorkspace closes on Escape and restores focus to trigger', () => {
    const triggerRef = createRef<HTMLButtonElement>();
    const onClose = vi.fn();

    render(
      <div>
        <button ref={triggerRef} type="button">
          本场关注准备
        </button>
        <AgentPrepareWorkspace
          capabilities={{ version: 'w28.1', prepare: true, watch: true, max_topics: 6 }}
          triggerRef={triggerRef}
          onClose={onClose}
        />
      </div>,
    );

    const heading = screen.getByRole('heading', { name: '本场关注准备（隔离壳层）' });
    expect(document.activeElement).toBe(heading);

    act(() => {
      fireEvent.keyDown(window, { key: 'Escape' });
    });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(triggerRef.current);
  });
});
