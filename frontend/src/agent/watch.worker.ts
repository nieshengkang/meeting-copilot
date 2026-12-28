/**
 * Sequential Web Worker wrapping `watchReducer` (M28-FE-003).
 *
 * Processes messages strictly in order and echoes `watchId`, `meetingEpoch`,
 * `policyGeneration`, and `inputVersion` so the main window drops stale outputs.
 */

import {
  createInitialWatchReducerState,
  reduceWatch,
  type WatchEvent,
  type WatchReducerState,
} from './watchReducer';
import type { WatchTopic } from './watchStore';

export interface WatchWorkerRequest {
  watchId: string;
  meetingEpoch: number;
  policyGeneration: number;
  event:
    | {
        type: 'init';
        meetingId: string;
        topics: WatchTopic[];
        includeSelf: boolean;
      }
    | Exclude<WatchEvent, { type: 'init' }>;
}

export interface WatchWorkerResponse {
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

self.onmessage = (ev: MessageEvent<WatchWorkerRequest>) => {
  const msg = ev.data;
  if (!msg || typeof msg !== 'object') return;

  if (msg.event.type === 'init') {
    state = createInitialWatchReducerState({
      meetingId: msg.event.meetingId,
      topics: msg.event.topics,
      includeSelf: msg.event.includeSelf,
    });
  } else if (state !== null) {
    state = reduceWatch(state, msg.event);
  } else {
    return;
  }

  const reply: WatchWorkerResponse = {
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
