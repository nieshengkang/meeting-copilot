// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import {
  LAST_KB_SCOPE_STORAGE_KEY,
  readLastKbScope,
  resolveInitialKbScope,
  useMeetingStore,
  writeLastKbScope,
} from '../src/stores/meetingStore';
import type { KnowledgeBaseSummary } from '../src/types/contract';

function makeKb(id: string, enabled = true): KnowledgeBaseSummary {
  return {
    id,
    name: `KB ${id}`,
    description: '',
    enabled,
    doc_count: 1,
    chunk_count: 2,
    embedding_provider: 'mock',
    embedding_model: 'mock-embed',
    embedding_dim: 16,
    needs_reindex: false,
    created_at: '2026-11-24T00:00:00Z',
    updated_at: '2026-11-24T00:00:00Z',
  };
}

describe('M7-FE-001: Meeting KB Scope persistence, restore & mid-meeting sync', () => {
  beforeEach(() => {
    window.localStorage.clear();
    useMeetingStore.getState().reset();
  });

  it('distinguishes unset lastKbScope from explicitly saved empty array', () => {
    expect(readLastKbScope()).toBeNull();
    writeLastKbScope([]);
    expect(readLastKbScope()).toEqual([]);
    expect(window.localStorage.getItem(LAST_KB_SCOPE_STORAGE_KEY)).toBe('[]');
  });

  it('falls back to default -> first enabled -> [] when never set', () => {
    const kbsWithDefault = [makeKb('default', true), makeKb('kb_a', true)];
    expect(resolveInitialKbScope(kbsWithDefault, null)).toEqual({
      kbIds: ['default'],
      notice: null,
    });

    const kbsDefaultDisabled = [makeKb('default', false), makeKb('kb_a', true)];
    expect(resolveInitialKbScope(kbsDefaultDisabled, null)).toEqual({
      kbIds: ['kb_a'],
      notice: null,
    });

    const kbsAllDisabled = [makeKb('default', false), makeKb('kb_a', false)];
    expect(resolveInitialKbScope(kbsAllDisabled, null)).toEqual({
      kbIds: [],
      notice: null,
    });
  });

  it('restores lastKbScope, preserves explicit empty, and filters disabled/deleted KBs', () => {
    const kbs = [makeKb('default', true), makeKb('kb_a', true), makeKb('kb_b', false)];

    // Explicit empty stays empty (all enabled KBs)
    expect(resolveInitialKbScope(kbs, [])).toEqual({ kbIds: [], notice: null });

    // Valid last scope restored verbatim
    expect(resolveInitialKbScope(kbs, ['kb_a'])).toEqual({
      kbIds: ['kb_a'],
      notice: null,
    });

    // Partially stale scope filters out disabled/deleted with notice
    const partial = resolveInitialKbScope(kbs, ['kb_a', 'kb_b', 'kb_deleted']);
    expect(partial.kbIds).toEqual(['kb_a']);
    expect(partial.notice).toBeTruthy();

    // Fully stale scope falls back to default with notice
    const allStale = resolveInitialKbScope(kbs, ['kb_b', 'kb_deleted']);
    expect(allStale.kbIds).toEqual(['default']);
    expect(allStale.notice).toBeTruthy();
  });

  it('keeps existing meeting kb_ids authoritative (including []) during hydrate', async () => {
    writeLastKbScope(['kb_a']);
    const mockApi = {
      getCurrentMeeting: vi.fn().mockResolvedValue({
        meeting: {
          id: 'mtg_existing',
          title: '已有会议',
          kb_ids: [],
          status: 'active',
          source_mode: 'mock',
        },
      }),
      getMeetingUtterances: vi.fn().mockResolvedValue([]),
      getMeetingSegments: vi.fn().mockResolvedValue([]),
      getMeetingQas: vi.fn().mockResolvedValue([]),
    } as unknown as LocalCoreApiClient;

    await useMeetingStore.getState().hydrateCurrentMeeting(mockApi);
    expect(useMeetingStore.getState().selectedKbIds).toEqual([]);
    expect(useMeetingStore.getState().kbScopeInitialized).toBe(true);

    // Calling initKbScopeFromAvailable after hydrate must NOT overwrite meeting scope
    useMeetingStore.getState().initKbScopeFromAvailable([makeKb('default'), makeKb('kb_a')]);
    expect(useMeetingStore.getState().selectedKbIds).toEqual([]);
  });

  it('persists lastKbScope only after meeting actually enters listening (not on privacy cancel)', () => {
    const sendControl = vi.fn();
    useMeetingStore.getState().setSelectedKbIds(['kb_a']);

    // First click opens privacy modal; cancelling must not write lastKbScope
    const startedImmediately = useMeetingStore
      .getState()
      .requestStartListening(sendControl, { kb_ids: ['kb_a'] });
    expect(startedImmediately).toBe(false);
    useMeetingStore.getState().cancelPrivacyConsent();
    expect(readLastKbScope()).toBeNull();

    // Confirm privacy -> send start -> status listening persists scope
    useMeetingStore.getState().requestStartListening(sendControl, { kb_ids: ['kb_a'] });
    useMeetingStore.getState().confirmPrivacyConsent(sendControl);
    expect(readLastKbScope()).toBeNull();

    useMeetingStore.getState().handleStatusEvent({
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
      meeting_id: 'mtg_live_1',
      meeting_title: '测试会议',
    });
    expect(readLastKbScope()).toEqual(['kb_a']);
  });

  it('handles mid-meeting sync success, failure rollback, and out-of-order race safety', async () => {
    useMeetingStore.setState({
      meetingId: 'mtg_race',
      meetingState: 'listening',
      selectedKbIds: ['default'],
      kbScopeSyncedIds: ['default'],
      kbScopeInitialized: true,
    });

    // 1. Out-of-order race: first slow response resolves AFTER second fast response
    let resolveFirst!: (val: { meeting_id: string; kb_ids: string[] }) => void;
    let resolveSecond!: (val: { meeting_id: string; kb_ids: string[] }) => void;

    const updateMeetingKbScope = vi
      .fn()
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFirst = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecond = resolve;
          }),
      );

    const mockApi = { updateMeetingKbScope } as unknown as LocalCoreApiClient;

    const p1 = useMeetingStore.getState().syncMeetingKbScope(mockApi, ['default', 'kb_a']);
    const p2 = useMeetingStore
      .getState()
      .syncMeetingKbScope(mockApi, ['default', 'kb_a', 'kb_b']);

    resolveSecond({ meeting_id: 'mtg_race', kb_ids: ['default', 'kb_a', 'kb_b'] });
    await p2;
    expect(useMeetingStore.getState().selectedKbIds).toEqual(['default', 'kb_a', 'kb_b']);

    // Stale first response arrives late — must NOT overwrite newer state
    resolveFirst({ meeting_id: 'mtg_race', kb_ids: ['default', 'kb_a'] });
    await p1;
    expect(useMeetingStore.getState().selectedKbIds).toEqual(['default', 'kb_a', 'kb_b']);
    expect(readLastKbScope()).toEqual(['default', 'kb_a', 'kb_b']);

    // 2. Failure rollback: restores last synced scope
    const failApi = {
      updateMeetingKbScope: vi.fn().mockRejectedValue(new Error('422 KB disabled')),
    } as unknown as LocalCoreApiClient;

    await expect(
      useMeetingStore.getState().syncMeetingKbScope(failApi, ['kb_disabled']),
    ).rejects.toThrow('422 KB disabled');
    expect(useMeetingStore.getState().selectedKbIds).toEqual(['default', 'kb_a', 'kb_b']);
  });
});
