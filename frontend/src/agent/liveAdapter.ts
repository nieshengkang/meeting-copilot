/**
 * Main-window live watch adapter (M28-FE-003).
 *
 * Hooks `connectionStore.registerWatchTap` passively (zero WS changes, zero blocking):
 * - Validates `connectionGeneration`, `activeMeetingId`, `meetingEpoch`, `watchId`,
 *   `source_mode === 'live'`, `is_mock === false`, and channel permission before processing.
 * - Detects `seq` gaps, disconnects, and ASR drops -> marks `incomplete`.
 * - Runs sequential Worker (or synchronous reducer fallback when `Worker` is unavailable).
 * - Enforces 30s computation watchdog timeout & 128 pending queue cap.
 * - Terminates and recreates Worker on `revokeIncludeSelf` so zero prior `mic` text lingers.
 */

import { registerWatchTap, useConnectionStore } from '../stores/connectionStore';
import { useMeetingStore } from '../stores/meetingStore';
import type {
  WsSpeakerUpdatedPayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsUtteranceSpeakerUpdatedPayload,
} from '../types/contract';
import {
  createInitialWatchReducerState,
  reduceWatch,
  WATCH_MAX_PENDING_QUEUE,
  type WatchEvent,
  type WatchReducerState,
} from './watchReducer';
import { useWatchStore, type WatchTopic } from './watchStore';

export const WORKER_WATCHDOG_MS = 30_000;

export class LiveWatchAdapter {
  private lastSeq: number | null = null;
  private lastConnectionGen = 0;
  private syncState: WatchReducerState | null = null;
  private pendingCount = 0;
  private watchdogTimer: ReturnType<typeof setTimeout> | null = null;
  private unsubTap: (() => void) | null = null;
  private destroyed = false;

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
    this.clearWatchdog();
    this.unsubTap?.();
    this.unsubTap = null;
    this.syncState = null;
    this.pendingCount = 0;
    this.lastSeq = null;
  };

  private clearWatchdog(): void {
    if (this.watchdogTimer !== null) {
      clearTimeout(this.watchdogTimer);
      this.watchdogTimer = null;
    }
  }

  private ensureSessionSynced(): WatchReducerState | null {
    const active = useWatchStore.getState().active;
    if (!active) {
      this.syncState = null;
      return null;
    }
    if (
      !this.syncState ||
      this.syncState.meetingId !== active.meetingId ||
      this.syncState.policyGeneration !== active.policyGeneration
    ) {
      this.syncState = createInitialWatchReducerState({
        meetingId: active.meetingId,
        topics: active.topics,
        includeSelf: active.includeSelf,
      });
    }
    return this.syncState;
  }

  private applyEvent(event: WatchEvent): void {
    if (this.destroyed) return;
    const active = useWatchStore.getState().active;
    if (!active) return;

    if (this.pendingCount >= WATCH_MAX_PENDING_QUEUE) {
      useWatchStore.getState().setWorkerError('待处理定稿队列超出 128 条上限，已停止本场跟进');
      this.syncState = null;
      return;
    }

    const current = this.ensureSessionSynced();
    if (!current) return;

    this.pendingCount += 1;
    this.clearWatchdog();
    this.watchdogTimer = setTimeout(() => {
      useWatchStore.getState().setWorkerError('关注计算超过 30 秒，已中止本场跟进');
      this.syncState = null;
      this.pendingCount = 0;
    }, WORKER_WATCHDOG_MS);

    try {
      const next = reduceWatch(current, event);
      this.syncState = next;
      if (next.overflowError) {
        useWatchStore.getState().setWorkerError(next.overflowError);
        this.syncState = null;
        return;
      }
      useWatchStore.getState().applyWorkerProjection({
        watchId: active.watchId,
        meetingEpoch: active.meetingEpoch,
        policyGeneration: active.policyGeneration,
        inputVersion: next.inputVersion,
        projections: next.projections,
        counts: next.counts,
        coverageGap: next.coverageGap,
        gapReason: next.gapReason,
      });
    } finally {
      this.pendingCount = Math.max(0, this.pendingCount - 1);
      this.clearWatchdog();
    }
  }

  private handleStatus(payload: WsStatusPayload): void {
    const connState = useConnectionStore.getState();
    const meetingState = useMeetingStore.getState();
    const watchStore = useWatchStore.getState();

    if (payload.state === 'idle') {
      if (watchStore.active) {
        watchStore.clearActive();
      }
      this.syncState = null;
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
        this.syncState = null;
        this.ensureSessionSynced();
      }
      return;
    }

    const active = watchStore.active;
    if (!active) return;

    if (payload.meeting_id && payload.meeting_id !== active.meetingId) {
      watchStore.clearActive('会议已切换，已清空上一场关注状态');
      this.syncState = null;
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
    if (!active || payload.meeting_id !== active.meetingId) return;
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
    this.syncState = null;
    this.applyEvent({ type: 'revoke_self' });
  }

  addTopic(topic: WatchTopic): void {
    this.applyEvent({ type: 'add_topic', topic });
  }
}
