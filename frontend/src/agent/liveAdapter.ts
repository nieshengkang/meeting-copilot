/**
 * Main-window live watch adapter (M28-FE-003).
 *
 * Hooks `connectionStore.registerWatchTap` passively (zero WS changes, zero blocking):
 * - Validates `connectionGeneration`, `activeMeetingId`, `meetingEpoch`, `watchId`,
 *   `source_mode === 'live'`, `is_mock === false`, and channel permission before processing.
 * - Detects `seq` gaps, disconnects, and ASR drops -> marks `incomplete`.
 * - Runs sequential Web Worker (`watch.worker.ts`) when `Worker` is available, with a
 *   deterministic synchronous reducer fallback when `Worker` is unavailable (e.g. jsdom/Node).
 * - Enforces 30s computation watchdog timeout & 128 pending queue cap.
 * - On `revokeIncludeSelf`, preserves retained `loopback` entries, purges `mic` entries
 *   immediately, keeps `policyGeneration` synchronized, and terminates/recreates the Worker
 *   heap so zero prior `mic` text lingers.
 */

import { registerWatchTap, useConnectionStore } from '../stores/connectionStore';
import { useMeetingStore } from '../stores/meetingStore';
import type {
  WsSpeakerUpdatedPayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsUtteranceSpeakerUpdatedPayload,
} from '../types/contract';
import type { WatchWorkerRequest, WatchWorkerResponse } from './watch.worker';
import {
  createInitialWatchReducerState,
  listWatchEntries,
  reduceWatch,
  WATCH_MAX_PENDING_QUEUE,
  type WatchEvent,
  type WatchReducerState,
} from './watchReducer';
import {
  useWatchStore,
  type ActiveWatchSession,
  type WatchEvidenceRef,
  type WatchTopic,
} from './watchStore';

export const WORKER_WATCHDOG_MS = 30_000;

export interface WatchWorkerLike {
  onmessage: ((ev: { data: WatchWorkerResponse }) => void) | null;
  onerror: ((ev: { message?: string }) => void) | null;
  postMessage(msg: WatchWorkerRequest): void;
  terminate(): void;
}

export interface LiveWatchAdapterOptions {
  createWorker?: () => WatchWorkerLike | null;
}

function defaultCreateWorker(): WatchWorkerLike | null {
  if (typeof Worker === 'undefined') return null;
  try {
    return new Worker(new URL('./watch.worker.ts', import.meta.url), {
      type: 'module',
    }) as unknown as WatchWorkerLike;
  } catch {
    return null;
  }
}

function evidenceKey(channel: 'loopback' | 'mic', utteranceId: string): string {
  return `${channel}:${utteranceId}`;
}

export class LiveWatchAdapter {
  private lastSeq: number | null = null;
  private lastConnectionGen = 0;
  private worker: WatchWorkerLike | null = null;
  private usingWorker = false;
  private syncState: WatchReducerState | null = null;
  private sessionWatchId: string | null = null;
  private sessionMeetingId: string | null = null;
  private sessionMeetingEpoch: number | null = null;
  private sessionPolicyGen: number | null = null;
  private knownTopicIds = new Set<string>();
  private retainedLoopbackEvents: WatchEvent[] = [];
  private evidenceSnapshots = new Map<string, { rev: number; text: string; speaker_id: string; speaker_name: string }>();
  private pendingCount = 0;
  private nextRequestId = 1;
  private watchdogTimer: ReturnType<typeof setTimeout> | null = null;
  private unsubTap: (() => void) | null = null;
  private destroyed = false;
  private failed = false;
  private readonly createWorkerFn: () => WatchWorkerLike | null;

  constructor(options?: LiveWatchAdapterOptions) {
    this.createWorkerFn = options?.createWorker ?? defaultCreateWorker;
  }

  start(): () => void {
    if (this.unsubTap) return this.stop;
    this.destroyed = false;
    this.unsubTap = registerWatchTap({
      onConnectionStateChange: (wsState) => {
        if (wsState === 'disconnected' || wsState === 'reconnecting') {
          this.handleGap('connection_lost');
        }
      },
      onConnectionOpened: (connGen) => {
        if (this.lastConnectionGen !== 0 && connGen !== this.lastConnectionGen) {
          this.lastSeq = null;
          this.handleGap('reconnected');
        }
        this.lastConnectionGen = connGen;
      },
      onMessageMeta: ({ seq }) => {
        const active = useWatchStore.getState().active;
        if (!active) {
          this.lastSeq = seq;
          return;
        }
        if (typeof seq === 'number' && Number.isSafeInteger(seq)) {
          if (this.lastSeq !== null && seq > this.lastSeq + 1) {
            this.handleGap('ws_seq_gap');
          }
          this.lastSeq = seq;
        }
      },
      onControlSent: (action, connectionGeneration) => {
        if (action === 'start') {
          const meetingEpoch = useMeetingStore.getState().meetingEpoch;
          useWatchStore.getState().noteControlStart({
            connectionGeneration,
            idleMeetingEpoch: meetingEpoch,
          });
        }
      },
      onStatus: (payload) => this.handleStatus(payload),
      onTranscriptFinal: (payload) => this.handleTranscriptFinal(payload),
      onUtteranceSpeakerUpdated: (payload) => this.handleSpeakerUpdated(payload),
      onSpeakerUpdated: (payload) => this.handleSpeakerRenamed(payload),
    });
    return this.stop;
  }

  stop = (): void => {
    this.destroyed = true;
    this.resetRuntimeState();
    this.unsubTap?.();
    this.unsubTap = null;
    this.lastSeq = null;
  };

  /**
   * Verifies that `utterance.text` matches the exact text snapshot & revision
   * indexed when `ref` was produced (prevents mis-highlighting after mutations).
   */
  verifyEvidenceRef(ref: WatchEvidenceRef, currentText: string): boolean {
    if (this.syncState) {
      const target = listWatchEntries(this.syncState).find(
        (entry) => entry.channel === ref.channel && entry.utterance_id === ref.utterance_id,
      );
      if (!target) return false;
      return target.rev === ref.rev && target.text === currentText;
    }
    const snap = this.evidenceSnapshots.get(evidenceKey(ref.channel, ref.utterance_id));
    if (!snap) return false;
    return snap.rev === ref.rev && snap.text === currentText;
  }

  private clearWatchdog(): void {
    if (this.watchdogTimer !== null) {
      clearTimeout(this.watchdogTimer);
      this.watchdogTimer = null;
    }
  }

  private armWatchdog(): void {
    this.clearWatchdog();
    this.watchdogTimer = setTimeout(() => {
      this.watchdogTimer = null;
      this.failSession('关注计算超过 30 秒，已中止本场跟进');
    }, WORKER_WATCHDOG_MS);
  }

  private terminateWorker(): void {
    if (this.worker) {
      this.worker.onmessage = null;
      this.worker.onerror = null;
      try {
        this.worker.terminate();
      } catch {
        // Ignore termination errors on already-dead workers.
      }
      this.worker = null;
    }
    this.usingWorker = false;
  }

  private resetRuntimeState(): void {
    this.clearWatchdog();
    this.terminateWorker();
    this.syncState = null;
    this.sessionWatchId = null;
    this.sessionMeetingId = null;
    this.sessionMeetingEpoch = null;
    this.sessionPolicyGen = null;
    this.knownTopicIds.clear();
    this.retainedLoopbackEvents = [];
    this.evidenceSnapshots.clear();
    this.pendingCount = 0;
    this.failed = false;
  }

  private failSession(message: string): void {
    this.failed = true;
    this.clearWatchdog();
    this.terminateWorker();
    this.syncState = null;
    this.pendingCount = 0;
    useWatchStore.getState().setWorkerError(message);
  }

  private purgeMicEvidence(): void {
    for (const key of this.evidenceSnapshots.keys()) {
      if (key.startsWith('mic:')) {
        this.evidenceSnapshots.delete(key);
      }
    }
  }

  private initWorker(active: ActiveWatchSession, replayLoopback: boolean): boolean {
    const worker = this.createWorkerFn();
    if (!worker) return false;
    this.terminateWorker();
    this.worker = worker;
    this.usingWorker = true;
    this.pendingCount = 0;

    worker.onmessage = (ev) => this.handleWorkerMessage(ev.data);
    worker.onerror = () => {
      this.failSession('关注分析 Worker 异常退出，已停止本场跟进');
    };

    this.postToWorker(active, {
      type: 'init',
      meetingId: active.meetingId,
      topics: active.topics,
      includeSelf: active.includeSelf,
      includeSelfRevoked: active.includeSelfRevoked,
      policyGeneration: active.policyGeneration,
    });

    if (replayLoopback) {
      for (const loopbackEv of this.retainedLoopbackEvents) {
        this.postToWorker(active, loopbackEv);
      }
    }
    return true;
  }

  private postToWorker(
    active: ActiveWatchSession,
    event: WatchWorkerRequest['event'],
  ): void {
    if (!this.worker || this.destroyed || this.failed) return;
    if (this.pendingCount >= WATCH_MAX_PENDING_QUEUE) {
      this.failSession('待处理定稿队列超出 128 条上限，已停止本场跟进');
      return;
    }
    this.pendingCount += 1;
    if (this.watchdogTimer === null) {
      this.armWatchdog();
    }
    this.worker.postMessage({
      requestId: this.nextRequestId++,
      watchId: active.watchId,
      meetingEpoch: active.meetingEpoch,
      policyGeneration: active.policyGeneration,
      event,
    });
  }

  private handleWorkerMessage(msg: WatchWorkerResponse): void {
    if (this.destroyed || this.failed) return;
    const active = useWatchStore.getState().active;
    if (
      !active ||
      msg.watchId !== active.watchId ||
      msg.meetingEpoch !== active.meetingEpoch ||
      msg.policyGeneration !== active.policyGeneration
    ) {
      return;
    }

    this.pendingCount = Math.max(0, this.pendingCount - 1);
    if (this.pendingCount === 0) {
      this.clearWatchdog();
    } else {
      this.armWatchdog();
    }

    if (msg.overflowError) {
      this.failSession(msg.overflowError);
      return;
    }

    useWatchStore.getState().applyWorkerProjection({
      watchId: msg.watchId,
      meetingEpoch: msg.meetingEpoch,
      policyGeneration: msg.policyGeneration,
      inputVersion: msg.inputVersion,
      projections: msg.projections,
      counts: msg.counts,
      coverageGap: msg.coverageGap,
      gapReason: msg.gapReason,
    });
  }

  private ensureSessionSynced(): ActiveWatchSession | null {
    const active = useWatchStore.getState().active;
    if (!active) {
      this.resetRuntimeState();
      return null;
    }
    if (this.failed) return null;

    const isNewSession =
      this.sessionWatchId !== active.watchId ||
      this.sessionMeetingId !== active.meetingId ||
      this.sessionMeetingEpoch !== active.meetingEpoch;

    if (isNewSession) {
      this.resetRuntimeState();
      this.sessionWatchId = active.watchId;
      this.sessionMeetingId = active.meetingId;
      this.sessionMeetingEpoch = active.meetingEpoch;
      this.sessionPolicyGen = active.policyGeneration;
      this.knownTopicIds = new Set(active.topics.map((t) => t.topicId));

      if (!this.initWorker(active, false)) {
        this.syncState = createInitialWatchReducerState({
          meetingId: active.meetingId,
          topics: active.topics,
          includeSelf: active.includeSelf,
          includeSelfRevoked: active.includeSelfRevoked,
          policyGeneration: active.policyGeneration,
        });
      }
      return active;
    }

    // Reconcile external revokeIncludeSelf() invoked directly on useWatchStore.
    if (this.sessionPolicyGen !== active.policyGeneration) {
      this.sessionPolicyGen = active.policyGeneration;
      this.purgeMicEvidence();
      if (this.usingWorker) {
        this.initWorker(active, true);
      } else if (this.syncState) {
        const revoked = reduceWatch(this.syncState, { type: 'revoke_self' });
        this.syncState = {
          ...revoked,
          includeSelf: active.includeSelf,
          includeSelfRevoked: active.includeSelfRevoked,
          policyGeneration: active.policyGeneration,
        };
        useWatchStore.getState().applyWorkerProjection({
          watchId: active.watchId,
          meetingEpoch: active.meetingEpoch,
          policyGeneration: active.policyGeneration,
          inputVersion: this.syncState.inputVersion,
          projections: this.syncState.projections,
          counts: this.syncState.counts,
          coverageGap: this.syncState.coverageGap,
          gapReason: this.syncState.gapReason,
        });
      } else {
        this.syncState = createInitialWatchReducerState({
          meetingId: active.meetingId,
          topics: active.topics,
          includeSelf: active.includeSelf,
          includeSelfRevoked: active.includeSelfRevoked,
          policyGeneration: active.policyGeneration,
        });
      }
    }

    // Reconcile topics added directly on useWatchStore without calling adapter.addTopic().
    for (const topic of active.topics) {
      if (!this.knownTopicIds.has(topic.topicId)) {
        this.knownTopicIds.add(topic.topicId);
        this.dispatchEvent(active, { type: 'add_topic', topic });
      }
    }

    return active;
  }

  private recordRetainedAndEvidence(event: WatchEvent): void {
    if (event.type === 'utterance_final') {
      const key = evidenceKey(event.channel, event.utterance_id);
      const prev = this.evidenceSnapshots.get(key);
      const changed =
        !prev ||
        prev.text !== event.text ||
        prev.speaker_id !== event.speaker_id ||
        prev.speaker_name !== event.speaker_name;
      const rev = prev ? (changed ? prev.rev + 1 : prev.rev) : 1;
      this.evidenceSnapshots.set(key, {
        rev,
        text: event.text,
        speaker_id: event.speaker_id,
        speaker_name: event.speaker_name,
      });
      if (event.channel === 'loopback') {
        this.retainedLoopbackEvents.push(event);
      }
    } else if (event.type === 'speaker_updated') {
      const key = evidenceKey(event.channel, event.utterance_id);
      const prev = this.evidenceSnapshots.get(key);
      if (prev && (prev.speaker_id !== event.speaker_id || prev.speaker_name !== event.speaker_name)) {
        this.evidenceSnapshots.set(key, {
          ...prev,
          speaker_id: event.speaker_id,
          speaker_name: event.speaker_name,
          rev: prev.rev + 1,
        });
      }
      if (event.channel === 'loopback') {
        this.retainedLoopbackEvents.push(event);
      }
    } else if (event.type === 'speaker_renamed') {
      for (const [k, snap] of this.evidenceSnapshots.entries()) {
        if (snap.speaker_id === event.speaker_id && snap.speaker_name !== event.speaker_name) {
          this.evidenceSnapshots.set(k, {
            ...snap,
            speaker_name: event.speaker_name,
            rev: snap.rev + 1,
          });
        }
      }
      this.retainedLoopbackEvents.push(event);
    } else if (event.type === 'coverage_gap') {
      this.retainedLoopbackEvents.push(event);
    }
  }

  private dispatchEvent(active: ActiveWatchSession, event: WatchEvent): void {
    if (this.destroyed || this.failed) return;

    if (this.usingWorker && this.worker) {
      this.postToWorker(active, event);
      return;
    }

    if (!this.syncState) return;
    if (this.pendingCount >= WATCH_MAX_PENDING_QUEUE) {
      this.failSession('待处理定稿队列超出 128 条上限，已停止本场跟进');
      return;
    }
    this.pendingCount += 1;
    this.armWatchdog();
    try {
      const next = reduceWatch(this.syncState, event);
      this.syncState = next;
      if (next.overflowError) {
        this.failSession(next.overflowError);
        return;
      }
      useWatchStore.getState().applyWorkerProjection({
        watchId: active.watchId,
        meetingEpoch: active.meetingEpoch,
        policyGeneration: next.policyGeneration,
        inputVersion: next.inputVersion,
        projections: next.projections,
        counts: next.counts,
        coverageGap: next.coverageGap,
        gapReason: next.gapReason,
      });
    } finally {
      this.pendingCount = Math.max(0, this.pendingCount - 1);
      if (this.pendingCount === 0) {
        this.clearWatchdog();
      }
    }
  }

  private applyEvent(event: WatchEvent): void {
    if (this.destroyed || this.failed) return;
    const active = this.ensureSessionSynced();
    if (!active) return;
    this.recordRetainedAndEvidence(event);
    this.dispatchEvent(active, event);
  }

  private handleStatus(payload: WsStatusPayload): void {
    const connState = useConnectionStore.getState();
    const meetingState = useMeetingStore.getState();
    const watchStore = useWatchStore.getState();

    if (payload.state === 'idle') {
      if (watchStore.active) {
        watchStore.clearActive();
      }
      this.resetRuntimeState();
      this.lastSeq = null;
      return;
    }

    if (watchStore.armed?.awaitingStart) {
      const bound = watchStore.bindFromStatus({
        statusState: payload.state,
        meetingId: payload.meeting_id ?? null,
        sourceMode: payload.source_mode ?? null,
        isMock: Boolean(payload.is_mock),
        activeMeetingId: meetingState.activeMeetingId,
        storeMeetingId: meetingState.meetingId,
        meetingEpoch: meetingState.meetingEpoch,
        connectionGeneration: connState.connectionGeneration,
        awaitingSessionStatus: meetingState.awaitingSessionStatus,
      });
      if (bound) {
        this.resetRuntimeState();
        this.ensureSessionSynced();
      }
      return;
    }

    const active = watchStore.active;
    if (!active) return;

    if (payload.meeting_id && payload.meeting_id !== active.meetingId) {
      watchStore.clearActive('会议已切换，已清空上一场关注状态');
      this.resetRuntimeState();
      return;
    }

    watchStore.setPaused(payload.state === 'paused');
    if (typeof payload.elapsed_ms === 'number' && Number.isSafeInteger(payload.elapsed_ms)) {
      watchStore.attachPendingStartElapsed(payload.elapsed_ms);
    }
  }

  private handleTranscriptFinal(payload: WsTranscriptFinalPayload): void {
    const active = useWatchStore.getState().active;
    const meeting = useMeetingStore.getState();
    if (!active) return;
    if (
      payload.meeting_id !== active.meetingId ||
      meeting.activeMeetingId !== active.meetingId ||
      meeting.meetingEpoch !== active.meetingEpoch ||
      payload.is_mock === true ||
      meeting.sourceMode !== 'live'
    ) {
      return;
    }
    if (payload.channel !== 'loopback' && payload.channel !== 'mic') return;
    if (payload.channel === 'mic' && !active.includeSelf) return;

    this.applyEvent({
      type: 'utterance_final',
      meeting_id: payload.meeting_id,
      channel: payload.channel,
      utterance_id: payload.utterance_id,
      speaker_id: payload.speaker_id,
      speaker_name: payload.speaker_name,
      start_ms: payload.start_ms,
      end_ms: payload.end_ms,
      text: payload.text,
      is_mock: Boolean(payload.is_mock),
      source_mode: meeting.sourceMode,
    });
  }

  private handleSpeakerUpdated(payload: WsUtteranceSpeakerUpdatedPayload): void {
    const active = useWatchStore.getState().active;
    const meeting = useMeetingStore.getState();
    if (!active) return;
    if (
      payload.meeting_id !== active.meetingId ||
      meeting.activeMeetingId !== active.meetingId ||
      meeting.meetingEpoch !== active.meetingEpoch ||
      meeting.sourceMode !== 'live'
    ) {
      return;
    }
    if (payload.channel !== 'loopback' && payload.channel !== 'mic') return;
    if (payload.channel === 'mic' && !active.includeSelf) return;

    this.applyEvent({
      type: 'speaker_updated',
      meeting_id: payload.meeting_id,
      channel: payload.channel,
      utterance_id: payload.utterance_id,
      speaker_id: payload.speaker_id,
      speaker_name: payload.speaker_name,
    });
  }

  private handleSpeakerRenamed(payload: WsSpeakerUpdatedPayload): void {
    const active = useWatchStore.getState().active;
    if (!active || !payload.speaker_id || !payload.speaker_name) return;
    this.applyEvent({
      type: 'speaker_renamed',
      speaker_id: payload.speaker_id,
      speaker_name: payload.speaker_name,
    });
  }

  private handleGap(reason: string): void {
    const active = useWatchStore.getState().active;
    if (!active) return;
    useWatchStore.getState().setCoverageGap(reason);
    this.applyEvent({ type: 'coverage_gap', reason });
  }

  revokeSelf(): void {
    useWatchStore.getState().revokeIncludeSelf();
    const active = useWatchStore.getState().active;
    if (!active) {
      this.resetRuntimeState();
      return;
    }
    // Ensure session state is updated with retained loopback entries and synced policyGeneration.
    this.ensureSessionSynced();
  }

  addTopic(topic: WatchTopic): void {
    const active = this.ensureSessionSynced();
    if (!active) return;
    if (this.knownTopicIds.has(topic.topicId)) return;
    this.knownTopicIds.add(topic.topicId);
    this.dispatchEvent(active, { type: 'add_topic', topic });
  }
}
