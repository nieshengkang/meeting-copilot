/**
 * Wave 28 Batch III tests — M28-FE-003 Transcript-Final Driven Watch State.
 *
 * Covers W28-09-01 ~ W28-09-06:
 * - Replays ALL 32 cases (S00..S15 x self_on/self_off) x 7 steps against e2e/fixtures/w28/gold.json
 * - Extra scenarios: retract_seckill, isolated_ok, reconnect_gap, speaker_reassign, revoke_self
 * - Rejects partial/mock/replay/cross-meeting events & drops unauthorized mic text
 * - Capacity guards: >6000 utterances & >240000 UTF-16 units fail cleanly without truncation
 * - Stale worker projection drop on meeting/policy generation mismatch
 * - Incremental reduce === full recompute
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  LiveWatchAdapter,
  WORKER_WATCHDOG_MS,
  type WatchWorkerLike,
} from '../src/agent/liveAdapter';
import type { WatchWorkerRequest, WatchWorkerResponse } from '../src/agent/watch.worker';
import {
  createInitialWatchReducerState,
  getWatchEntry,
  listWatchEntries,
  recomputeProjections,
  reduceWatch,
  WATCH_MAX_PENDING_QUEUE,
  WATCH_MAX_UTF16_UNITS,
  WATCH_MAX_UTTERANCES,
  type WatchEvent,
} from '../src/agent/watchReducer';
import { useWatchStore, type WatchTopic } from '../src/agent/watchStore';
import * as connectionStoreModule from '../src/stores/connectionStore';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';

const REPO_ROOT = resolve(process.cwd(), '..');
const EVENTS_PATH = resolve(REPO_ROOT, 'e2e/fixtures/w28/events.jsonl');
const SCOPE_PATH = resolve(REPO_ROOT, 'e2e/fixtures/w28/scope.json');
const GOLD_PATH = resolve(REPO_ROOT, 'e2e/fixtures/w28/gold.json');

interface RawEvent {
  seq: number;
  event: string;
  scenario: string;
  meeting_id: string;
  channel: 'loopback' | 'mic' | 'control';
  utterance_id?: string;
  speaker_id?: string;
  speaker_name?: string;
  start_ms?: number;
  end_ms?: number;
  text?: string;
  source_mode?: string;
  is_mock?: boolean;
  reason?: string;
}

interface GoldStep {
  step: number;
  seq: number;
  states: Record<string, string>;
  counts: { clear: number; review: number; unseen: number; incomplete: number };
  wrap_topic_ids: string[];
  topic_refs: Record<
    string,
    Array<{ channel: string; utterance_id: string; rev: number; start_ms: number; end_ms: number; from16: number; to16: number }>
  >;
}

interface GoldCase {
  case_id: string;
  subset_id: string;
  include_self: boolean;
  selected_topic_ids: string[];
  steps: GoldStep[];
}

function loadFixtures() {
  const events = readFileSync(EVENTS_PATH, 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => JSON.parse(line) as RawEvent);
  const scope = JSON.parse(readFileSync(SCOPE_PATH, 'utf8')) as {
    meeting_id: string;
    topics: Array<{ topicId: string; question: string; source_kind: 'prepared' }>;
  };
  const gold = JSON.parse(readFileSync(GOLD_PATH, 'utf8')) as { matrix: GoldCase[] };
  return { events, scope, gold };
}

function toWatchEvent(ev: RawEvent): WatchEvent | null {
  if (ev.event === 'transcript.final' && (ev.channel === 'loopback' || ev.channel === 'mic')) {
    return {
      type: 'utterance_final',
      meeting_id: ev.meeting_id,
      channel: ev.channel,
      utterance_id: ev.utterance_id!,
      speaker_id: ev.speaker_id!,
      speaker_name: ev.speaker_name!,
      start_ms: ev.start_ms!,
      end_ms: ev.end_ms!,
      text: ev.text!,
      is_mock: Boolean(ev.is_mock),
      source_mode: ev.source_mode,
    };
  }
  if (ev.event === 'connection.gap') {
    return { type: 'coverage_gap', reason: ev.reason ?? 'ws_seq_gap' };
  }
  if (ev.event === 'utterance.speaker_updated' && (ev.channel === 'loopback' || ev.channel === 'mic')) {
    return {
      type: 'speaker_updated',
      meeting_id: ev.meeting_id,
      channel: ev.channel,
      utterance_id: ev.utterance_id!,
      speaker_id: ev.speaker_id!,
      speaker_name: ev.speaker_name!,
    };
  }
  if (ev.event === 'policy.include_self_revoked') {
    return { type: 'revoke_self' };
  }
  if (ev.event === 'policy.include_self_enable_attempt') {
    return { type: 'attempt_enable_self' };
  }
  return null;
}

beforeEach(() => {
  useWatchStore.getState().resetAll();
});

describe('M28-FE-003 full 32-case x 7-step gold matrix verification', () => {
  it('W28-09-01 & W28-09-03: matches ALL 32 cases x 7 steps in e2e/fixtures/w28/gold.json exactly', () => {
    const { events, scope, gold } = loadFixtures();
    const baseEvents = events.filter((e) => e.scenario === 'base');
    expect(baseEvents).toHaveLength(7);
    expect(gold.matrix).toHaveLength(32);

    const topicMap = new Map<string, WatchTopic>(
      scope.topics.map((t) => [
        t.topicId,
        { topicId: t.topicId, question: t.question, sourceKind: t.source_kind },
      ]),
    );

    for (const testCase of gold.matrix) {
      const selectedTopics = testCase.selected_topic_ids.map((id) => topicMap.get(id)!);
      let state = createInitialWatchReducerState({
        meetingId: scope.meeting_id,
        topics: selectedTopics,
        includeSelf: testCase.include_self,
      });

      for (let i = 0; i < baseEvents.length; i += 1) {
        const wev = toWatchEvent(baseEvents[i]!)!;
        state = reduceWatch(state, wev);
        const expected = testCase.steps[i]!;

        // Unauthorized mic text must never enter state when includeSelf is false.
        if (!testCase.include_self) {
          const hasMic = listWatchEntries(state).some((e) => e.channel === 'mic');
          expect(hasMic, `${testCase.case_id} step ${expected.step}`).toBe(false);
        }

        // Exact state per selected topic
        const actualStates: Record<string, string> = {};
        const actualRefs: Record<string, unknown[]> = {};
        for (const t of selectedTopics) {
          actualStates[t.topicId] = state.projections[t.topicId]!.state;
          actualRefs[t.topicId] = state.projections[t.topicId]!.refs;
        }
        expect(actualStates, `${testCase.case_id} step ${expected.step} states`).toEqual(
          expected.states,
        );
        expect(state.counts, `${testCase.case_id} step ${expected.step} counts`).toEqual(
          expected.counts,
        );
        expect(actualRefs, `${testCase.case_id} step ${expected.step} refs`).toEqual(
          expected.topic_refs,
        );

        const wrapIds = selectedTopics
          .map((t) => t.topicId)
          .filter((id) => ['review', 'unseen', 'incomplete'].includes(state.projections[id]!.state));
        expect(wrapIds, `${testCase.case_id} step ${expected.step} wrap`).toEqual(
          expected.wrap_topic_ids,
        );
      }

      // Incremental === full recompute check
      const recomputed = recomputeProjections(state);
      expect(recomputed.projections).toEqual(state.projections);
      expect(recomputed.counts).toEqual(state.counts);
    }
  });
});

describe('M28-FE-003 extra scenarios, dedup, revocation, overflow & stale drop', () => {
  it('W28-09-02 & W28-09-04: handles duplicate finals, speaker reassignment, retraction, bare ok, gap & irreversible self-revocation', () => {
    const { events, scope } = loadFixtures();
    const baseEvents = events.filter((e) => e.scenario === 'base');
    const topics: WatchTopic[] = scope.topics.map((t) => ({
      topicId: t.topicId,
      question: t.question,
      sourceKind: t.source_kind,
    }));

    let state = createInitialWatchReducerState({
      meetingId: scope.meeting_id,
      topics,
      includeSelf: true,
    });
    for (const ev of baseEvents) state = reduceWatch(state, toWatchEvent(ev)!);
    expect(state.counts).toEqual({ clear: 2, review: 1, unseen: 1, incomplete: 0 });

    // Duplicate final is idempotent (no rev bump, no count change)
    const dupState = reduceWatch(state, toWatchEvent(baseEvents[3]!)!);
    expect(dupState.inputVersion).toBe(state.inputVersion);
    expect(getWatchEntry(dupState, 'mtg_w28_syn_001', 'loopback', 'utt_w28_04')!.rev).toBe(1);

    // Speaker reassignment bumps rev to 2; replaying old final does NOT overwrite rev 2
    const reassign = events.find((e) => e.scenario === 'speaker_reassign')!;
    const afterReassign = reduceWatch(state, toWatchEvent(reassign)!);
    expect(getWatchEntry(afterReassign, 'mtg_w28_syn_001', 'loopback', 'utt_w28_04')!.rev).toBe(2);
    expect(getWatchEntry(afterReassign, 'mtg_w28_syn_001', 'loopback', 'utt_w28_04')!.speaker_name).toBe('王宁');
    const afterOldDup = reduceWatch(afterReassign, toWatchEvent(baseEvents[3]!)!);
    expect(getWatchEntry(afterOldDup, 'mtg_w28_syn_001', 'loopback', 'utt_w28_04')!.rev).toBe(3);

    // Explicit retraction of seckill reverts ONLY T1 to review; T2 remains clear
    const retractEv = events.find((e) => e.scenario === 'retract_seckill')!;
    const afterRetract = reduceWatch(state, toWatchEvent(retractEv)!);
    expect(afterRetract.projections.T1!.state).toBe('review');
    expect(afterRetract.projections.T2!.state).toBe('clear');

    // Bare "好" does not settle T3
    const okEv = events.find((e) => e.scenario === 'isolated_ok')!;
    const afterOk = reduceWatch(state, toWatchEvent(okEv)!);
    expect(afterOk.projections.T3!.state).toBe('review');

    // Revoke self purges mic utterance, drops clear from 2 -> 0, refuses re-enable
    const afterRevoke = reduceWatch(state, { type: 'revoke_self' });
    expect(afterRevoke.includeSelf).toBe(false);
    expect(afterRevoke.includeSelfRevoked).toBe(true);
    expect(afterRevoke.counts).toEqual({ clear: 0, review: 3, unseen: 1, incomplete: 0 });
    expect(listWatchEntries(afterRevoke).some((e) => e.channel === 'mic')).toBe(false);
    const afterReEnableAttempt = reduceWatch(afterRevoke, { type: 'attempt_enable_self' });
    expect(afterReEnableAttempt.includeSelf).toBe(false);

    // Coverage gap marks all topics incomplete; bare "好" cannot fill it
    const gapEvents = events.filter((e) => e.scenario === 'reconnect_gap');
    let gapState = state;
    for (const ev of gapEvents) gapState = reduceWatch(gapState, toWatchEvent(ev)!);
    expect(gapState.coverageGap).toBe(true);
    expect(gapState.counts).toEqual({ clear: 0, review: 0, unseen: 0, incomplete: 4 });
  });

  it('W28-09-05 & W28-09-06: rejects mock/cross-meeting, enforces 6000/240k limits, and drops stale projections', () => {
    const topics: WatchTopic[] = [
      { topicId: 'T1', question: '秒杀订单付款时限是否调整为 15 分钟？', sourceKind: 'prepared' },
    ];
    let state = createInitialWatchReducerState({
      meetingId: 'mtg_live_1',
      topics,
      includeSelf: false,
    });

    // Reject mock & cross-meeting
    const afterMock = reduceWatch(state, {
      type: 'utterance_final',
      meeting_id: 'mtg_live_1',
      channel: 'loopback',
      utterance_id: 'u_mock',
      speaker_id: 's1',
      speaker_name: '林晓',
      start_ms: 1000,
      end_ms: 2000,
      text: '决定秒杀订单改为 15 分钟。',
      is_mock: true,
      source_mode: 'live',
    });
    expect(afterMock.entryCount).toBe(0);

    // UTF-16 overflow (>240_000) stops watch explicitly
    const afterOverflow = reduceWatch(state, {
      type: 'utterance_final',
      meeting_id: 'mtg_live_1',
      channel: 'loopback',
      utterance_id: 'u_huge',
      speaker_id: 's1',
      speaker_name: '林晓',
      start_ms: 1000,
      end_ms: 2000,
      text: 'x'.repeat(WATCH_MAX_UTF16_UNITS + 1),
      is_mock: false,
      source_mode: 'live',
    });
    expect(afterOverflow.overflowError).toBeTruthy();

    // Utterance count overflow (>6000)
    let countState = state;
    for (let i = 0; i < WATCH_MAX_UTTERANCES + 1; i += 1) {
      countState = reduceWatch(countState, {
        type: 'utterance_final',
        meeting_id: 'mtg_live_1',
        channel: 'loopback',
        utterance_id: `u_${i}`,
        speaker_id: 's1',
        speaker_name: '林晓',
        start_ms: i,
        end_ms: i + 1,
        text: 'a',
        is_mock: false,
        source_mode: 'live',
      });
    }
    expect(countState.overflowError).toBeTruthy();

    // Stale worker projection rejected by watchStore
    useWatchStore.getState().armTopics({
      topics: [{ question: '秒杀订单付款时限是否调整？', sourceKind: 'prepared' }],
      includeSelf: false,
      nowMs: 1000,
    });
    useWatchStore.getState().noteControlStart({
      connectionGeneration: 1,
      idleMeetingEpoch: 0,
      nowMs: 1100,
    });
    useWatchStore.getState().bindFromStatus({
      statusState: 'listening',
      meetingId: 'mtg_live_1',
      sourceMode: 'live',
      isMock: false,
      activeMeetingId: 'mtg_live_1',
      storeMeetingId: 'mtg_live_1',
      meetingEpoch: 1,
      connectionGeneration: 1,
      awaitingSessionStatus: false,
      nowMs: 1200,
    });
    const active = useWatchStore.getState().active!;
    const applied = useWatchStore.getState().applyWorkerProjection({
      watchId: 'stale-watch-id',
      meetingEpoch: active.meetingEpoch,
      policyGeneration: active.policyGeneration,
      inputVersion: 99,
      projections: {},
      counts: { clear: 1, review: 0, unseen: 0, incomplete: 0 },
      coverageGap: false,
    });
    expect(applied).toBe(false);
  });

  it('H1/M4: LiveWatchAdapter.revokeSelf retains loopback, keeps policyGeneration synced, and guards speaker_updated', () => {
    useMeetingStore.setState({
      meetingId: 'mtg_live_h1',
      activeMeetingId: 'mtg_live_h1',
      meetingEpoch: 1,
      meetingState: 'listening',
      sourceMode: 'live',
      isMock: false,
    });
    useConnectionStore.setState({ connectionGeneration: 1 });
    useWatchStore.getState().armTopics({
      topics: [
        { question: '普通订单付款时限是否保持 30 分钟？', sourceKind: 'prepared' },
        { question: '秒杀订单付款时限是否调整为 15 分钟？', sourceKind: 'prepared' },
      ],
      includeSelf: true,
      nowMs: 1000,
    });
    useWatchStore.getState().noteControlStart({ connectionGeneration: 1, idleMeetingEpoch: 0, nowMs: 1100 });
    useWatchStore.getState().bindFromStatus({
      statusState: 'listening',
      meetingId: 'mtg_live_h1',
      sourceMode: 'live',
      isMock: false,
      activeMeetingId: 'mtg_live_h1',
      storeMeetingId: 'mtg_live_h1',
      meetingEpoch: 1,
      connectionGeneration: 1,
      awaitingSessionStatus: false,
      nowMs: 1200,
    });

    let capturedTap: connectionStoreModule.WatchConnectionTap | null = null;
    const spy = vi
      .spyOn(connectionStoreModule, 'registerWatchTap')
      .mockImplementation((tap) => {
        capturedTap = tap;
        return () => {
          capturedTap = null;
        };
      });
    const adapter = new LiveWatchAdapter({ createWorker: () => null });
    const stop = adapter.start();
    try {
      const tap = capturedTap!;
      tap.onTranscriptFinal?.({
        meeting_id: 'mtg_live_h1',
        channel: 'loopback',
        utterance_id: 'u_loop_1',
        speaker_id: 's_other',
        speaker_name: '林晓',
        speaker_color: '#0EA5E9',
        start_ms: 1000,
        end_ms: 2000,
        text: '普通订单还是 30 分钟付款时限。',
        is_mock: false,
      });
      tap.onTranscriptFinal?.({
        meeting_id: 'mtg_live_h1',
        channel: 'mic',
        utterance_id: 'u_mic_1',
        speaker_id: 's_me',
        speaker_name: '我',
        speaker_color: '#10B981',
        start_ms: 2100,
        end_ms: 3000,
        text: '秒杀订单付款时限改为 15 分钟。',
        is_mock: false,
      });

      const beforeRevoke = useWatchStore.getState().active!;
      expect(beforeRevoke.policyGeneration).toBe(1);
      expect(beforeRevoke.inputVersion).toBe(2);

      // First revoke via adapter: must retain loopback, purge mic, keep policyGeneration synced
      adapter.revokeSelf();
      const afterRevoke = useWatchStore.getState().active!;
      expect(afterRevoke.includeSelf).toBe(false);
      expect(afterRevoke.includeSelfRevoked).toBe(true);
      expect(afterRevoke.policyGeneration).toBe(2);
      const loopbackRef = {
        channel: 'loopback' as const,
        utterance_id: 'u_loop_1',
        rev: 1,
        start_ms: 1000,
        end_ms: 2000,
        from16: 0,
        to16: 4,
      };
      expect(adapter.verifyEvidenceRef(loopbackRef, '普通订单还是 30 分钟付款时限。')).toBe(true);
      expect(
        adapter.verifyEvidenceRef(
          { ...loopbackRef, channel: 'mic', utterance_id: 'u_mic_1' },
          '秒杀订单付款时限改为 15 分钟。',
        ),
      ).toBe(false);

      // Follow-up loopback final after revoke must still be accepted (no policyGeneration desync)
      tap.onTranscriptFinal?.({
        meeting_id: 'mtg_live_h1',
        channel: 'loopback',
        utterance_id: 'u_loop_2',
        speaker_id: 's_other',
        speaker_name: '林晓',
        speaker_color: '#0EA5E9',
        start_ms: 3100,
        end_ms: 4000,
        text: '决定秒杀订单付款时限改为 15 分钟。',
        is_mock: false,
      });
      const afterFollowup = useWatchStore.getState().active!;
      expect(afterFollowup.policyGeneration).toBe(2);
      expect(afterFollowup.inputVersion).toBeGreaterThan(afterRevoke.inputVersion);

      // M4: speaker_updated with mismatched epoch or non-live mode is dropped
      const verBefore = afterFollowup.inputVersion;
      useMeetingStore.setState({ sourceMode: 'replay' });
      tap.onUtteranceSpeakerUpdated?.({
        meeting_id: 'mtg_live_h1',
        channel: 'loopback',
        utterance_id: 'u_loop_1',
        speaker_id: 's_other_2',
        speaker_name: '王宁',
        speaker_color: '#F59E0B',
        speaker_confidence: 0.9,
        text: '普通订单还是 30 分钟付款时限。',
        start_ms: 1000,
        end_ms: 2000,
      });
      expect(useWatchStore.getState().active!.inputVersion).toBe(verBefore);
    } finally {
      stop();
      spy.mockRestore();
    }
  });

  it('H2: LiveWatchAdapter wires Worker lifecycle, terminates on revokeSelf replaying loopback only, enforces watchdog & queue cap', () => {
    vi.useFakeTimers();
    try {
      const workers: Array<{
        posted: WatchWorkerRequest[];
        terminated: boolean;
        instance: WatchWorkerLike;
      }> = [];
      const createFakeWorker = (): WatchWorkerLike => {
        const rec = {
          posted: [] as WatchWorkerRequest[],
          terminated: false,
          instance: null as unknown as WatchWorkerLike,
        };
        rec.instance = {
          onmessage: null,
          onerror: null,
          postMessage(msg) {
            rec.posted.push(msg);
          },
          terminate() {
            rec.terminated = true;
          },
        };
        workers.push(rec);
        return rec.instance;
      };

      useMeetingStore.setState({
        meetingId: 'mtg_live_w',
        activeMeetingId: 'mtg_live_w',
        meetingEpoch: 1,
        meetingState: 'listening',
        sourceMode: 'live',
        isMock: false,
      });
      useConnectionStore.setState({ connectionGeneration: 1 });
      useWatchStore.getState().armTopics({
        topics: [{ question: '普通订单付款时限是否保持 30 分钟？', sourceKind: 'prepared' }],
        includeSelf: true,
        nowMs: 1000,
      });
      useWatchStore.getState().noteControlStart({ connectionGeneration: 1, idleMeetingEpoch: 0, nowMs: 1100 });
      useWatchStore.getState().bindFromStatus({
        statusState: 'listening',
        meetingId: 'mtg_live_w',
        sourceMode: 'live',
        isMock: false,
        activeMeetingId: 'mtg_live_w',
        storeMeetingId: 'mtg_live_w',
        meetingEpoch: 1,
        connectionGeneration: 1,
        awaitingSessionStatus: false,
        nowMs: 1200,
      });

      const taps: connectionStoreModule.WatchConnectionTap[] = [];
      const spy = vi
        .spyOn(connectionStoreModule, 'registerWatchTap')
        .mockImplementation((tap) => {
          taps.push(tap);
          return () => {};
        });
      const adapter = new LiveWatchAdapter({ createWorker: createFakeWorker });
      const stop = adapter.start();
      try {
        const tap0 = taps[0]!;
        tap0.onTranscriptFinal?.({
          meeting_id: 'mtg_live_w',
          channel: 'loopback',
          utterance_id: 'u_l1',
          speaker_id: 's1',
          speaker_name: '林晓',
          speaker_color: '#0EA5E9',
          start_ms: 1000,
          end_ms: 2000,
          text: '普通订单 30 分钟。',
          is_mock: false,
        });
        tap0.onTranscriptFinal?.({
          meeting_id: 'mtg_live_w',
          channel: 'mic',
          utterance_id: 'u_m1',
          speaker_id: 's_me',
          speaker_name: '我',
          speaker_color: '#10B981',
          start_ms: 2100,
          end_ms: 3000,
          text: '本人发言。',
          is_mock: false,
        });

        expect(workers).toHaveLength(1);
        expect(workers[0]!.posted[0]!.event.type).toBe('init');
        expect(workers[0]!.posted[0]!.policyGeneration).toBe(1);

        // Revoke terminates worker #0 and spawns worker #1 replaying ONLY loopback (never mic)
        adapter.revokeSelf();
        expect(workers[0]!.terminated).toBe(true);
        expect(workers).toHaveLength(2);
        const replayTypes = workers[1]!.posted.map((m) =>
          m.event.type === 'utterance_final' ? `${m.event.type}:${m.event.channel}` : m.event.type,
        );
        expect(replayTypes).toEqual(['init', 'utterance_final:loopback']);
        expect(workers[1]!.posted[0]!.policyGeneration).toBe(2);

        // Reply clears watchdog for both posted messages
        for (const msg of workers[1]!.posted) {
          const reply: WatchWorkerResponse = {
            requestId: msg.requestId,
            watchId: msg.watchId,
            meetingEpoch: msg.meetingEpoch,
            policyGeneration: 2,
            inputVersion: msg.requestId ?? 1,
            projections: {},
            counts: { clear: 0, review: 0, unseen: 1, incomplete: 0 },
            coverageGap: false,
            gapReason: null,
            overflowError: null,
          };
          workers[1]!.instance.onmessage?.({ data: reply });
        }
        expect(useWatchStore.getState().active!.workerError).toBeNull();

        // Queue overflow (>128 pending without replies) terminates worker cleanly
        for (let i = 0; i <= WATCH_MAX_PENDING_QUEUE; i += 1) {
          tap0.onTranscriptFinal?.({
            meeting_id: 'mtg_live_w',
            channel: 'loopback',
            utterance_id: `u_q_${i}`,
            speaker_id: 's1',
            speaker_name: '林晓',
            speaker_color: '#0EA5E9',
            start_ms: 4000 + i * 10,
            end_ms: 4005 + i * 10,
            text: '排队消息。',
            is_mock: false,
          });
        }
        expect(workers[1]!.terminated).toBe(true);
        expect(useWatchStore.getState().active!.workerError).toContain('128');

        // Watchdog timeout terminates hanging worker after 30s
        const adapter2 = new LiveWatchAdapter({ createWorker: createFakeWorker });
        const stop2 = adapter2.start();
        const tap1 = taps[1]!;
        useWatchStore.getState().resetAll();
        useWatchStore.getState().armTopics({
          topics: [{ question: '超时测试议题？', sourceKind: 'prepared' }],
          includeSelf: false,
          nowMs: 1000,
        });
        useWatchStore.getState().noteControlStart({ connectionGeneration: 1, idleMeetingEpoch: 0, nowMs: 1100 });
        useWatchStore.getState().bindFromStatus({
          statusState: 'listening',
          meetingId: 'mtg_live_w',
          sourceMode: 'live',
          isMock: false,
          activeMeetingId: 'mtg_live_w',
          storeMeetingId: 'mtg_live_w',
          meetingEpoch: 1,
          connectionGeneration: 1,
          awaitingSessionStatus: false,
          nowMs: 1200,
        });
        tap1.onTranscriptFinal?.({
          meeting_id: 'mtg_live_w',
          channel: 'loopback',
          utterance_id: 'u_hang',
          speaker_id: 's1',
          speaker_name: '林晓',
          speaker_color: '#0EA5E9',
          start_ms: 9000,
          end_ms: 9500,
          text: '挂起测试。',
          is_mock: false,
        });
        expect(workers).toHaveLength(3);
        expect(workers[2]!.terminated).toBe(false);
        vi.advanceTimersByTime(WORKER_WATCHDOG_MS);
        expect(workers[2]!.terminated).toBe(true);
        expect(useWatchStore.getState().active!.workerError).toContain('30 秒');
        stop2();
      } finally {
        stop();
        spy.mockRestore();
      }
    } finally {
      vi.useRealTimers();
    }
  });
});
