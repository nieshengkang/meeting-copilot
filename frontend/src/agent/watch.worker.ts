/**
 * Sequential Web Worker wrapping `watchReducer` (M28-FE-003).
 *
 * Processes messages strictly in order and echoes `watchId`, `meetingEpoch`,
 * `policyGeneration`, `inputVersion`, and `requestId` so the main window drops
 * stale outputs and enforces watchdog timeouts accurately.
 */

import {
  createInitialWatchReducerState,
  reduceWatch,
  type WatchEvent,
  type WatchReducerState,
} from './watchReducer';
import type { WatchTopic } from './watchStore';

export interface WatchWorkerRequest {
  requestId?: number;
  watchId: string;
  meetingEpoch: number;
  policyGeneration: number;
  event:
    | {
        type: 'init';
        meetingId: string;
        topics: WatchTopic[];
        includeSelf: boolean;
        includeSelfRevoked?: boolean;
        policyGeneration?: number;
      }
    | Exclude<WatchEvent, { type: 'init' }>;
}

export interface WatchWorkerResponse {
  requestId?: number;
  watchId: string;
  meetingEpoch: number;
  policyGeneration: number;
  inputVersion: number;
  projections: WatchReducerState['projections'];
  counts: WatchReducerState['counts'];
  coverageGap: boolean;
  gapReason: string | null;
  overflowError: string | null;
}

let state: WatchReducerState | null = null;
let activeWatchId: string | null = null;
let activeMeetingEpoch: number | null = null;

self.onmessage = (ev: MessageEvent<WatchWorkerRequest>) => {
  const msg = ev.data;
  if (!msg || typeof msg !== 'object' || !msg.event) return;

  if (msg.event.type === 'init') {
    activeWatchId = msg.watchId;
    activeMeetingEpoch = msg.meetingEpoch;
    state = createInitialWatchReducerState({
      meetingId: msg.event.meetingId,
      topics: msg.event.topics,
      includeSelf: msg.event.includeSelf,
      includeSelfRevoked: msg.event.includeSelfRevoked,
      policyGeneration: msg.event.policyGeneration ?? msg.policyGeneration,
    });
  } else if (
    state !== null &&
    activeWatchId === msg.watchId &&
    activeMeetingEpoch === msg.meetingEpoch
  ) {
    state = reduceWatch(state, msg.event);
  } else {
    return;
  }

  const reply: WatchWorkerResponse = {
    ...(typeof msg.requestId === 'number' ? { requestId: msg.requestId } : {}),
    watchId: msg.watchId,
    meetingEpoch: msg.meetingEpoch,
    policyGeneration: state.policyGeneration,
    inputVersion: state.inputVersion,
    projections: state.projections,
    counts: state.counts,
    coverageGap: state.coverageGap,
    gapReason: state.gapReason,
    overflowError: state.overflowError,
  };
  self.postMessage(reply);
};
