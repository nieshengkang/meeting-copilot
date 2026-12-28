/**
 * In-memory-only Zustand store for Wave 28 watch handoff & active projection (M28-FE-002).
 *
 * Guarantees (LIVE.md §1–§2):
 * - Zero localStorage / sessionStorage / IndexedDB / file persistence.
 * - Topics carry ONLY `{ topicId, question, sourceKind, startFromElapsedMs?, sourceSegmentId? }`
 *   — NEVER prior meeting IDs, raw utterances, summaries, or graph tickets.
 * - `includeSelf` defaults to `false` for every new meeting and can only be revoked mid-meeting.
 * - Binds strictly ONCE to a live non-mock meeting whose `meetingEpoch === idleEpoch + 1`.
 */

import { create } from 'zustand';
import { MAX_WATCH_TOPICS, mergeTopicList, validateTopicQuestion } from './briefAdapter';

export type WatchTopicSourceKind = 'prepared' | 'typed' | 'marked';
export type WatchProjectionState = 'clear' | 'review' | 'unseen' | 'incomplete';

export interface WatchTopic {
  topicId: string;
  question: string;
  sourceKind: WatchTopicSourceKind;
  startFromElapsedMs?: number;
  sourceSegmentId?: string;
}

export interface WatchEvidenceRef {
  channel: 'loopback' | 'mic';
  utterance_id: string;
  rev: number;
  start_ms: number;
  end_ms: number;
  from16: number;
  to16: number;
}

export interface WatchTopicProjection {
  topicId: string;
  state: WatchProjectionState;
  refs: WatchEvidenceRef[];
  note?: string;
}

export interface WatchCounts {
  clear: number;
  review: number;
  unseen: number;
  incomplete: number;
}

export interface ArmedHandoff {
  armId: string;
  selectionGeneration: number;
  topics: WatchTopic[];
  includeSelf: boolean;
  armedAtMs: number;
  expiresAtMs: number;
  awaitingStart: {
    connectionGeneration: number;
    idleMeetingEpoch: number;
    startSeq: number;
    startedAtMs: number;
  } | null;
}

export interface ActiveWatchSession {
  watchId: string;
  meetingId: string;
  meetingEpoch: number;
  connectionGeneration: number;
  policyGeneration: number;
  includeSelf: boolean;
  includeSelfRevoked: boolean;
  inputVersion: number;
  paused: boolean;
  topics: WatchTopic[];
  projections: Record<string, WatchTopicProjection>;
  counts: WatchCounts;
  coverageGap: boolean;
  gapReason: string | null;
  workerError: string | null;
}

export const ARM_TTL_MS = 120_000;
export const START_BIND_TTL_MS = 30_000;

function randomHex16(): string {
  const bytes = new Uint8Array(16);
  if (globalThis.crypto?.getRandomValues) {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  let out = '';
  for (let i = 0; i < bytes.length; i += 1) {
    out += bytes[i]!.toString(16).padStart(2, '0');
  }
  return out;
}

function emptyCounts(): WatchCounts {
  return { clear: 0, review: 0, unseen: 0, incomplete: 0 };
}

export interface WatchStoreState {
  selectionGeneration: number;
  startSeq: number;
  armed: ArmedHandoff | null;
  active: ActiveWatchSession | null;
  lastNotice: string | null;

  armTopics: (input: {
    topics: Array<{ question: string; sourceKind: WatchTopicSourceKind }>;
    includeSelf: boolean;
    nowMs?: number;
  }) => { ok: boolean; message?: string };
  abortArmed: (reason?: string) => void;
  noteControlStart: (input: {
    connectionGeneration: number;
    idleMeetingEpoch: number;
    nowMs?: number;
  }) => number | null;
  bindFromStatus: (input: {
    statusState: string;
    meetingId: string | null;
    sourceMode: string | null;
    isMock: boolean;
    activeMeetingId: string | null;
    storeMeetingId: string | null;
    meetingEpoch: number;
    connectionGeneration: number;
    awaitingSessionStatus: boolean;
    nowMs?: number;
  }) => boolean;
  applyWorkerProjection: (input: {
    watchId: string;
    meetingEpoch: number;
    policyGeneration: number;
    inputVersion: number;
    projections: Record<string, WatchTopicProjection>;
    counts: WatchCounts;
    coverageGap: boolean;
    gapReason?: string | null;
  }) => boolean;
  setPaused: (paused: boolean) => void;
  revokeIncludeSelf: () => void;
  attemptEnableIncludeSelf: () => { allowed: boolean; message?: string };
  setCoverageGap: (reason: string) => void;
  setWorkerError: (message: string) => void;
  addMidMeetingTopic: (input: {
    question: string;
    sourceKind: 'typed' | 'marked';
    sourceSegmentId?: string;
    elapsedMs?: number | null;
  }) => { ok: boolean; message?: string };
  attachPendingStartElapsed: (elapsedMs: number) => void;
  clearActive: (reason?: string) => void;
  resetAll: () => void;
}

export const useWatchStore = create<WatchStoreState>((set, get) => ({
  selectionGeneration: 0,
  startSeq: 0,
  armed: null,
  active: null,
  lastNotice: null,

  armTopics: ({ topics, includeSelf, nowMs = Date.now() }) => {
    const validated: WatchTopic[] = [];
    for (const entry of topics) {
      const check = validateTopicQuestion(entry.question);
      if (!check.ok) {
        return { ok: false, message: check.message };
      }
      validated.push({
        topicId: randomHex16(),
        question: check.value,
        sourceKind: entry.sourceKind,
      });
    }

    const merged = mergeTopicList([], validated);
    if (!merged.ok) {
      return { ok: false, message: merged.message };
    }

    if (merged.items.length === 0) {
      set((s) => ({
        selectionGeneration: s.selectionGeneration + 1,
        armed: null,
        lastNotice: null,
      }));
      return { ok: true };
    }

    const nextGen = get().selectionGeneration + 1;
    set({
      selectionGeneration: nextGen,
      armed: {
        armId: randomHex16(),
        selectionGeneration: nextGen,
        topics: merged.items,
        includeSelf: Boolean(includeSelf),
        armedAtMs: nowMs,
        expiresAtMs: nowMs + ARM_TTL_MS,
        awaitingStart: null,
      },
      lastNotice: null,
    });
    return { ok: true };
  },

  abortArmed: (reason) => {
    set({
      armed: null,
      ...(reason ? { lastNotice: reason } : {}),
    });
  },

  noteControlStart: ({ connectionGeneration, idleMeetingEpoch, nowMs = Date.now() }) => {
    const { armed } = get();
    if (!armed) return null;
    if (nowMs >= armed.expiresAtMs) {
      set({ armed: null, lastNotice: '待带入议题已过期，请重新选择' });
      return null;
    }
    if (armed.awaitingStart !== null) {
      // Competing start invalidates pending armed handoff.
      set({ armed: null, lastNotice: '检测到并发开会请求，已清空待带入议题' });
      return null;
    }
    const nextSeq = get().startSeq + 1;
    set({
      startSeq: nextSeq,
      armed: {
        ...armed,
        awaitingStart: {
          connectionGeneration,
          idleMeetingEpoch,
          startSeq: nextSeq,
          startedAtMs: nowMs,
        },
      },
    });
    return nextSeq;
  },

  bindFromStatus: (input) => {
    const { armed } = get();
    if (!armed || !armed.awaitingStart) return false;

    const nowMs = input.nowMs ?? Date.now();
    const wait = armed.awaitingStart;

    if (nowMs >= armed.expiresAtMs || nowMs - wait.startedAtMs > START_BIND_TTL_MS) {
      set({ armed: null, lastNotice: '等待新会议启动超时，已清空待带入议题' });
      return false;
    }
    if (
      input.connectionGeneration !== wait.connectionGeneration ||
      input.statusState !== 'listening' ||
      !input.meetingId ||
      input.sourceMode !== 'live' ||
      input.isMock !== false ||
      input.awaitingSessionStatus !== false ||
      input.activeMeetingId !== input.meetingId ||
      input.storeMeetingId !== input.meetingId ||
      input.meetingEpoch !== wait.idleMeetingEpoch + 1
    ) {
      if (input.statusState !== 'idle' && input.statusState !== 'listening') {
        set({ armed: null, lastNotice: '会议来源或状态不符合要求，未绑定关注议题' });
      }
      return false;
    }

    const projections: Record<string, WatchTopicProjection> = {};
    for (const topic of armed.topics) {
      projections[topic.topicId] = {
        topicId: topic.topicId,
        state: 'unseen',
        refs: [],
      };
    }

    set({
      armed: null,
      active: {
        watchId: randomHex16(),
        meetingId: input.meetingId,
        meetingEpoch: input.meetingEpoch,
        connectionGeneration: input.connectionGeneration,
        policyGeneration: 1,
        includeSelf: armed.includeSelf,
        includeSelfRevoked: false,
        inputVersion: 0,
        paused: false,
        topics: armed.topics,
        projections,
        counts: { clear: 0, review: 0, unseen: armed.topics.length, incomplete: 0 },
        coverageGap: false,
        gapReason: null,
        workerError: null,
      },
      lastNotice: null,
    });
    return true;
  },

  applyWorkerProjection: (input) => {
    const { active } = get();
    if (!active) return false;
    if (
      active.watchId !== input.watchId ||
      active.meetingEpoch !== input.meetingEpoch ||
      active.policyGeneration !== input.policyGeneration ||
      input.inputVersion < active.inputVersion
    ) {
      return false;
    }
    set({
      active: {
        ...active,
        inputVersion: input.inputVersion,
        projections: input.projections,
        counts: input.counts,
        coverageGap: input.coverageGap,
        gapReason: input.gapReason ?? null,
        workerError: null,
      },
    });
    return true;
  },

  setPaused: (paused) => {
    const { active } = get();
    if (!active || active.paused === paused) return;
    set({ active: { ...active, paused } });
  },

  revokeIncludeSelf: () => {
    const { active } = get();
    if (!active) return;
    const projections: Record<string, WatchTopicProjection> = {};
    for (const topic of active.topics) {
      projections[topic.topicId] = {
        topicId: topic.topicId,
        state: active.coverageGap ? 'incomplete' : 'unseen',
        refs: [],
      };
    }
    set({
      active: {
        ...active,
        includeSelf: false,
        includeSelfRevoked: true,
        policyGeneration: active.policyGeneration + 1,
        inputVersion: 0,
        projections,
        counts: active.coverageGap
          ? { clear: 0, review: 0, unseen: 0, incomplete: active.topics.length }
          : { clear: 0, review: 0, unseen: active.topics.length, incomplete: 0 },
      },
      lastNotice: '已撤销本人发言授权，本场不再重新开启',
    });
  },

  attemptEnableIncludeSelf: () => {
    const { active } = get();
    if (active?.includeSelfRevoked || active) {
      return {
        allowed: false,
        message: '仅可在开会前开启本人发言授权，本场不可重新开启',
      };
    }
    return { allowed: true };
  },

  setCoverageGap: (reason) => {
    const { active } = get();
    if (!active) return;
    const projections: Record<string, WatchTopicProjection> = {};
    for (const topic of active.topics) {
      const prev = active.projections[topic.topicId];
      projections[topic.topicId] = {
        topicId: topic.topicId,
        state: 'incomplete',
        refs: prev?.refs ?? [],
        note: reason,
      };
    }
    set({
      active: {
        ...active,
        coverageGap: true,
        gapReason: reason,
        projections,
        counts: { clear: 0, review: 0, unseen: 0, incomplete: active.topics.length },
      },
    });
  },

  setWorkerError: (message) => {
    const { active } = get();
    if (!active) return;
    set({
      active: {
        ...active,
        workerError: message,
        projections: {},
        counts: emptyCounts(),
      },
    });
  },

  addMidMeetingTopic: ({ question, sourceKind, sourceSegmentId, elapsedMs }) => {
    const { active } = get();
    if (!active) {
      return { ok: false, message: '当前没有进行中的真实会议' };
    }
    const check = validateTopicQuestion(question);
    if (!check.ok) {
      return { ok: false, message: check.message };
    }
    if (sourceSegmentId && active.topics.some((t) => t.sourceSegmentId === sourceSegmentId)) {
      return { ok: true, message: '该标疑已加入本场关注' };
    }
    if (active.topics.some((t) => t.question === check.value)) {
      return { ok: true, message: '已存在相同关注议题' };
    }
    if (active.topics.length >= MAX_WATCH_TOPICS) {
      return { ok: false, message: `最多关注 ${MAX_WATCH_TOPICS} 项，无法继续加入` };
    }

    const topic: WatchTopic = {
      topicId: randomHex16(),
      question: check.value,
      sourceKind,
      ...(sourceSegmentId ? { sourceSegmentId } : {}),
      ...(typeof elapsedMs === 'number' && Number.isSafeInteger(elapsedMs) && elapsedMs >= 0
        ? { startFromElapsedMs: elapsedMs }
        : {}),
    };
    const nextTopics = [...active.topics, topic];
    const nextProjections = {
      ...active.projections,
      [topic.topicId]: {
        topicId: topic.topicId,
        state: (active.coverageGap ? 'incomplete' : 'unseen') as WatchProjectionState,
        refs: [],
        ...(topic.startFromElapsedMs === undefined ? { note: '等待本场进度' } : {}),
      },
    };
    const counts = emptyCounts();
    for (const t of nextTopics) {
      const st = nextProjections[t.topicId]?.state ?? 'unseen';
      counts[st] += 1;
    }
    set({
      active: {
        ...active,
        topics: nextTopics,
        projections: nextProjections,
        counts,
      },
    });
    return { ok: true };
  },

  attachPendingStartElapsed: (elapsedMs) => {
    const { active } = get();
    if (!active || !Number.isSafeInteger(elapsedMs) || elapsedMs < 0) return;
    let changed = false;
    const nextTopics = active.topics.map((t) => {
      if (t.sourceKind !== 'prepared' && t.startFromElapsedMs === undefined) {
        changed = true;
        return { ...t, startFromElapsedMs: elapsedMs };
      }
      return t;
    });
    if (!changed) return;
    const nextProjections = { ...active.projections };
    for (const t of nextTopics) {
      const prev = nextProjections[t.topicId];
      if (prev?.note === '等待本场进度' && t.startFromElapsedMs !== undefined) {
        nextProjections[t.topicId] = { ...prev, note: undefined };
      }
    }
    set({ active: { ...active, topics: nextTopics, projections: nextProjections } });
  },

  clearActive: (reason) => {
    set({
      active: null,
      ...(reason ? { lastNotice: reason } : {}),
    });
  },

  resetAll: () => {
    set({
      selectionGeneration: 0,
      startSeq: 0,
      armed: null,
      active: null,
      lastNotice: null,
    });
  },
}));
