// M21-FE-004 — WebSocket 重连后补齐会议记录（Wave 21 工作组 B）
// 覆盖：连接代次；重连 status 校验后 REST 补拉转写/分段/问答；按 ID 合并防止旧快照覆盖新终态；
// 连续重连只接受最新代次；离线期间切会/停止；补拉失败可见可重试；不重放写命令。
import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { LocalCoreWsClient, type WebSocketLike } from '../src/services/wsClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import {
  mergeReconnectSegments,
  mergeReconnectUtterances,
  useMeetingStore,
} from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type {
  MeetingQaItem,
  MeetingSegment,
  MeetingState,
  MeetingUtterance,
  SegmentExplanation,
  WsStatusPayload,
} from '../src/types/contract';

type ReconnectSyncState = {
  generation: number;
  phase: 'idle' | 'pending' | 'syncing' | 'done' | 'error';
  meetingId: string | null;
  outcome: 'active' | 'ended' | 'no_activity' | 'recent_history' | null;
  error: string | null;
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function statusPayload(
  meetingId: string | null,
  state: MeetingState = 'listening',
  title?: string,
): WsStatusPayload {
  return {
    state,
    backend_ready: true,
    ws_connected: true,
    audio_levels: { loopback: 0, mic: 0 },
    error: null,
    meeting_id: meetingId,
    ...(title ? { meeting_title: title } : {}),
  };
}

function makeUtterance(meetingId: string, id: string, text: string, startMs = 0): MeetingUtterance {
  return {
    utterance_id: id,
    meeting_id: meetingId,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    channel: 'loopback',
    text,
    start_ms: startMs,
    end_ms: startMs + 1000,
  };
}

function makeExplanation(segmentId: string, text = '完成后的解释'): SegmentExplanation {
  return {
    segment_id: segmentId,
    verbosity: 'standard',
    sections: { talk: text, logic: '逻辑', relation: '关系', questions: '问题' },
    content_md: text,
    citations: [],
    model: 'stub-model',
    provider: 'stub',
    is_mock: true,
    used_fallback: false,
    latency_ms: 10,
    feedback: 0,
    error_message: null,
  };
}

function makeSegment(
  meetingId: string,
  id: string,
  seq: number,
  overrides: Partial<MeetingSegment> = {},
): MeetingSegment {
  return {
    segment_id: id,
    meeting_id: meetingId,
    seq_num: seq,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: 0,
    end_ms: 1000,
    raw_text: `段 ${id}`,
    utterance_ids: [],
    is_merged: false,
    status: 'streaming',
    explanation: null,
    ...overrides,
  };
}

function makeQa(meetingId: string, id: string, status: MeetingQaItem['status'] = 'done'): MeetingQaItem {
  return {
    ask_id: id,
    meeting_id: meetingId,
    question: `问题 ${id}`,
    answer_md: status === 'done' ? `答案 ${id}` : '',
    citations: [],
    is_mock: true,
    status,
  };
}

function makeApi(parts: {
  current?: { meeting: Record<string, unknown> | null };
  utterances?: MeetingUtterance[] | Promise<MeetingUtterance[]>;
  segments?: MeetingSegment[] | Promise<MeetingSegment[]>;
  qas?: MeetingQaItem[] | Promise<MeetingQaItem[]>;
} = {}) {
  const getCurrentMeeting = vi.fn(async () => parts.current ?? { meeting: null });
  const getMeetingUtterances = vi.fn(async () => parts.utterances ?? []);
  const getMeetingSegments = vi.fn(async () => parts.segments ?? []);
  const getMeetingQas = vi.fn(async () => parts.qas ?? []);
  const generateMeetingSummary = vi.fn(async () => ({}));
  const listMeetings = vi.fn(async () => ({ items: [], total: 0 }));
  const api = {
    getCurrentMeeting,
    getMeetingUtterances,
    getMeetingSegments,
    getMeetingQas,
    generateMeetingSummary,
    listMeetings,
  } as unknown as LocalCoreApiClient;
  return {
    api,
    getCurrentMeeting,
    getMeetingUtterances,
    getMeetingSegments,
    getMeetingQas,
    generateMeetingSummary,
    listMeetings,
  };
}

/** 场景基线：第 1 代连接（首次连接，不触发重连补拉） + listening 的 mtg。 */
function setupConnectedMeeting(meetingId: string): void {
  useMeetingStore.getState().handleConnectionOpened(1);
  useMeetingStore.getState().handleStatusEvent(statusPayload(meetingId, 'listening'));
  useMeetingStore.setState({ hydratedMeetingId: meetingId });
}

/** 第 2 代连接（成功重连）→ 收到新 status。返回 handleStatusEvent 前的 previous 快照。 */
function openReconnect(meetingId: string, state: MeetingState = 'listening'): {
  payload: WsStatusPayload;
  previous: { meetingId: string | null; meetingState: MeetingState };
} {
  useMeetingStore.getState().handleConnectionOpened(2);
  const previous = {
    meetingId: useMeetingStore.getState().meetingId,
    meetingState: useMeetingStore.getState().meetingState,
  };
  const payload = statusPayload(meetingId, state);
  useMeetingStore.getState().handleStatusEvent(payload);
  return { payload, previous };
}

beforeEach(() => {
  localStorage.clear();
  useSettingsStore.getState().reset();
  useMeetingStore.getState().reset();
  useConnectionStore.setState({
    bridgeAvailable: true,
    wsState: 'connected',
    apiClient: null,
    lastWsError: null,
  });
});

describe('M21-FE-004 WebSocket 重连后补齐会议记录 — 连接代次', () => {
  class MockSocket implements WebSocketLike {
    readyState = 0;
    sent: string[] = [];
    onopen: ((event: unknown) => void) | null = null;
    onmessage: ((event: { data: unknown }) => void) | null = null;
    onerror: ((event: unknown) => void) | null = null;
    onclose: ((event: { code: number; reason?: string }) => void) | null = null;

    constructor(public readonly url: string) {}
    send(data: string): void {
      this.sent.push(data);
    }
    close(): void {
      this.readyState = 3;
    }
    simulateOpen(): void {
      this.readyState = 1;
      this.onopen?.({});
    }
    simulateMessage(data: unknown): void {
      this.onmessage?.({ data: JSON.stringify(data) });
    }
    simulateClose(code = 1006): void {
      this.readyState = 3;
      this.onclose?.({ code, reason: '' });
    }
  }

  it('AC-2 每次成功 onopen 建立新连接代次（1 → 2），并广播 onConnectionOpened(generation, isReconnect)', () => {
    vi.useFakeTimers();
    const sockets: MockSocket[] = [];
    const opened: Array<[number, boolean]> = [];
    const onStatus = vi.fn();
    const client = new LocalCoreWsClient({
      wsUrl: 'ws://127.0.0.1:1/ws/events',
      token: 'tok',
      reconnectBaseDelayMs: 10,
      reconnectMaxDelayMs: 10,
      webSocketFactory: (url) => {
        const sock = new MockSocket(url);
        sockets.push(sock);
        return sock;
      },
      callbacks: {
        onConnectionOpened: (generation, isReconnect) => opened.push([generation, isReconnect]),
        onStatus,
      },
    });

    client.connect();
    sockets[0].simulateOpen();
    expect(opened).toEqual([[1, false]]);
    expect(client.getConnectionGeneration()).toBe(1);

    sockets[0].simulateClose(1006);
    vi.advanceTimersByTime(20);
    expect(sockets).toHaveLength(2);
    sockets[1].simulateOpen();
    expect(opened).toEqual([
      [1, false],
      [2, true],
    ]);
    expect(client.getConnectionGeneration()).toBe(2);

    // seq 只在单连接内有效：新连接从 seq=1 重新开始，仍按连接代次接收（绝不把 seq 当跨连接游标）。
    sockets[1].simulateMessage({
      type: 'status',
      ts_ms: 1,
      seq: 1,
      payload: statusPayload('mtg_seq', 'listening'),
    });
    expect(onStatus).toHaveBeenCalledTimes(1);

    client.disconnect();
    vi.useRealTimers();
  });

  it('connectionStore 的 onConnectionOpened 转发：connectionGeneration 递增并调用 meetingStore.handleConnectionOpened', async () => {
    useConnectionStore.getState().teardown();
    useConnectionStore.setState({ connectionGeneration: 0 });
    useMeetingStore.getState().reset();

    const sockets: Array<{
      onopen: ((event: unknown) => void) | null;
      onmessage: ((event: { data: unknown }) => void) | null;
      onclose: ((event: { code: number; reason?: string }) => void) | null;
    }> = [];
    class FakeWebSocket {
      readyState = 0;
      onopen: ((event: unknown) => void) | null = null;
      onmessage: ((event: { data: unknown }) => void) | null = null;
      onerror: ((event: unknown) => void) | null = null;
      onclose: ((event: { code: number; reason?: string }) => void) | null = null;
      constructor(public url: string) {
        sockets.push(this);
      }
      send(): void {}
      close(): void {}
    }
    vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket);
    const bridge = {
      onBackendStatusChange: () => () => undefined,
      getAppStatus: async () => ({
        backendReady: true,
        backendState: 'ready',
        mode: 'managed',
        version: 'test',
        dataDir: '',
        encryptionAvailable: true,
        lastSecretSyncAt: null,
        lastSecretSyncError: null,
        error: null,
      }),
      getBackendConnection: async () => ({
        state: 'ready',
        baseUrl: 'http://127.0.0.1:9999',
        wsUrl: 'ws://127.0.0.1:9999/ws/events',
        token: 'tok',
        mode: 'managed',
        version: 'test',
        error: null,
      }),
    };

    await useConnectionStore.getState().initialize(bridge as never);
    expect(sockets).toHaveLength(1);
    sockets[0].onopen?.({});
    expect(useConnectionStore.getState().connectionGeneration).toBe(1);
    expect(useMeetingStore.getState().connectionGeneration).toBe(1);

    useConnectionStore.getState().teardown();
    vi.unstubAllGlobals();
  });

  it('AC-2 连接代次只接受最新：旧代次 onopen 被忽略，连续重连重新进入 pending', () => {
    useMeetingStore.getState().handleConnectionOpened(1);
    expect(useMeetingStore.getState().connectionGeneration).toBe(1);
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('idle');

    useMeetingStore.getState().handleConnectionOpened(2);
    const state2 = useMeetingStore.getState().reconnectSync as ReconnectSyncState;
    expect(state2.phase).toBe('pending');
    expect(state2.generation).toBe(2);

    useMeetingStore.getState().handleConnectionOpened(1); // 乱序旧代次
    expect(useMeetingStore.getState().connectionGeneration).toBe(2);
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).generation).toBe(2);

    useMeetingStore.getState().handleConnectionOpened(3);
    const state3 = useMeetingStore.getState().reconnectSync as ReconnectSyncState;
    expect(useMeetingStore.getState().connectionGeneration).toBe(3);
    expect(state3.phase).toBe('pending');
    expect(state3.generation).toBe(3);
  });
});

describe('M21-FE-004 WebSocket 重连后补齐会议记录 — AC-1 补拉', () => {
  it('AC-1 断开期间新增两句、完成解释及追问：重连后最终列表、状态与服务端一致，无重复、无永久生成中', async () => {
    setupConnectedMeeting('mtg_r1');
    useMeetingStore.setState({
      utterances: [makeUtterance('mtg_r1', 'utt_1', '第一句', 0)],
      segments: [makeSegment('mtg_r1', 'seg_1', 1, { status: 'streaming' })],
      qas: [],
    });

    const { payload, previous } = openReconnect('mtg_r1');
    const api = makeApi({
      utterances: [
        makeUtterance('mtg_r1', 'utt_1', '第一句', 0),
        makeUtterance('mtg_r1', 'utt_2', '离线第二句', 1000),
        makeUtterance('mtg_r1', 'utt_3', '离线第三句', 2000),
      ],
      segments: [
        makeSegment('mtg_r1', 'seg_1', 1, {
          status: 'done',
          explanation: makeExplanation('seg_1'),
        }),
        makeSegment('mtg_r1', 'seg_2', 2, { status: 'done', explanation: makeExplanation('seg_2') }),
      ],
      qas: [makeQa('mtg_r1', 'ask_1', 'done'), makeQa('mtg_r1', 'ask_2', 'done')],
    });

    await useMeetingStore.getState().reconcileAfterReconnect(payload, api.api, previous);

    const state = useMeetingStore.getState();
    expect(api.getMeetingUtterances).toHaveBeenCalledWith('mtg_r1');
    expect(api.getMeetingSegments).toHaveBeenCalledWith('mtg_r1');
    expect(api.getMeetingQas).toHaveBeenCalledWith('mtg_r1');
    expect(state.utterances.map((u) => u.utterance_id)).toEqual(['utt_1', 'utt_2', 'utt_3']);
    expect(new Set(state.utterances.map((u) => u.utterance_id)).size).toBe(3);
    expect(state.segments.map((s) => s.segment_id)).toEqual(['seg_1', 'seg_2']);
    expect(state.segments.every((s) => s.status === 'done')).toBe(true);
    expect(state.segments.every((s) => Boolean(s.explanation))).toBe(true);
    expect(state.qas.map((q) => q.ask_id)).toEqual(['ask_1', 'ask_2']);
    expect(state.qas.every((q) => q.status === 'done')).toBe(true);
    expect((state.reconnectSync as ReconnectSyncState).phase).toBe('done');
    expect((state.reconnectSync as ReconnectSyncState).outcome).toBe('active');
    expect(api.generateMeetingSummary).not.toHaveBeenCalled();
  });
});

describe('M21-FE-004 WebSocket 重连后补齐会议记录 — AC-2 乱序 / 旧快照', () => {
  it('AC-2 补拉期间插入实时事件和旧快照：最终不丢字、不倒退（终态不被旧快照覆盖回流式）', async () => {
    setupConnectedMeeting('mtg_r2');
    useMeetingStore.setState({
      utterances: [makeUtterance('mtg_r2', 'utt_a', '旧句子', 0)],
      segments: [makeSegment('mtg_r2', 'seg_live', 1, { status: 'streaming' })],
      qas: [],
    });

    const { payload, previous } = openReconnect('mtg_r2');
    const du = deferred<MeetingUtterance[]>();
    const ds = deferred<MeetingSegment[]>();
    const dq = deferred<MeetingQaItem[]>();
    const api = makeApi({});
    api.getMeetingUtterances.mockReturnValue(du.promise);
    api.getMeetingSegments.mockReturnValue(ds.promise);
    api.getMeetingQas.mockReturnValue(dq.promise);

    const pending = useMeetingStore.getState().reconcileAfterReconnect(payload, api.api, previous);
    await Promise.resolve();
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('syncing');

    // 补拉响应尚未回来：实时事件先到（比快照更新）
    act(() => {
      useMeetingStore.getState().handleTranscriptFinal({
        utterance_id: 'utt_live',
        meeting_id: 'mtg_r2',
        channel: 'loopback',
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        text: '实时新句',
        start_ms: 3000,
        end_ms: 4000,
      });
      useMeetingStore.getState().handleExplainDone({
        segment_id: 'seg_live',
        meeting_id: 'mtg_r2',
        verbosity: 'standard',
        sections: { talk: '实时完成', logic: 'l', relation: 'r', questions: 'q' },
        content_md: '实时完成',
        citations: [],
        model: 'stub-model',
        provider: 'stub',
        is_mock: true,
        used_fallback: false,
        latency_ms: 1,
      });
      useMeetingStore.getState().handleAskDone({
        ask_id: 'ask_live',
        meeting_id: 'mtg_r2',
        question: '实时提问',
        answer_md: '实时回答',
        citations: [],
        model: 'stub',
        provider: 'stub',
        is_mock: true,
        status: 'done',
      });
    });

    // 旧快照（早于实时事件）：没有 utt_live，seg_live 仍是 streaming 无解释。
    du.resolve([makeUtterance('mtg_r2', 'utt_a', '旧句子', 0)]);
    ds.resolve([makeSegment('mtg_r2', 'seg_live', 1, { status: 'streaming', explanation: null })]);
    dq.resolve([]);
    await pending;

    const state = useMeetingStore.getState();
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_live');
    expect(state.utterances.map((u) => u.text)).toContain('实时新句');
    expect(state.segments.find((s) => s.segment_id === 'seg_live')?.status).toBe('done');
    expect(state.segments.find((s) => s.segment_id === 'seg_live')?.explanation?.content_md).toBe(
      '实时完成',
    );
    expect(state.qas.map((q) => q.ask_id)).toContain('ask_live');
    expect(state.qas.find((q) => q.ask_id === 'ask_live')?.status).toBe('done');
    expect(state.utterances.filter((u) => u.utterance_id === 'utt_live')).toHaveLength(1);
  });

  it('AC-2 连续重连只接受最新代次：旧代次迟到的 REST 结果不落盘', async () => {
    setupConnectedMeeting('mtg_r3');
    const { payload: p2, previous: prev2 } = openReconnect('mtg_r3');

    const oldDeferred = deferred<MeetingUtterance[]>();
    const apiOld = makeApi({});
    apiOld.getMeetingUtterances.mockReturnValue(oldDeferred.promise);
    const pendingOld = useMeetingStore
      .getState()
      .reconcileAfterReconnect(p2, apiOld.api, prev2);
    await Promise.resolve();

    // 第 3 代连接在旧请求未返回时到来
    useMeetingStore.getState().handleConnectionOpened(3);
    expect(useMeetingStore.getState().connectionGeneration).toBe(3);
    const p3 = statusPayload('mtg_r3', 'listening');
    useMeetingStore.getState().handleStatusEvent(p3);
    const apiNew = makeApi({
      utterances: [makeUtterance('mtg_r3', 'utt_new', '最新代次句子', 0)],
      segments: [],
      qas: [],
    });
    await useMeetingStore.getState().reconcileAfterReconnect(p3, apiNew.api, prev2);

    oldDeferred.resolve([makeUtterance('mtg_r3', 'utt_old', '旧代次句子', 0)]);
    await pendingOld;

    const state = useMeetingStore.getState();
    expect(state.connectionGeneration).toBe(3);
    expect((state.reconnectSync as ReconnectSyncState).generation).toBe(3);
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_new');
    expect(state.utterances.map((u) => u.utterance_id)).not.toContain('utt_old');
  });

  it('AC-2 同代次旧快照不得覆盖已收到的新终态（终态权重只升不降）', () => {
    const current = [
      makeSegment('mtg', 'seg_x', 1, {
        status: 'done',
        explanation: makeExplanation('seg_x', '新终态解释'),
      }),
    ];
    const oldSnap = [makeSegment('mtg', 'seg_x', 1, { status: 'streaming', explanation: null })];
    const merged = mergeReconnectSegments(current, oldSnap, 'mtg');
    expect(merged).toHaveLength(1);
    expect(merged[0].status).toBe('done');
    expect(merged[0].explanation?.content_md).toBe('新终态解释');
  });
});

describe('M21-FE-004 WebSocket 重连后补齐会议记录 — AC-3 边界', () => {
  it('AC-3 离线期间切换会议：只补拉新会数据，旧数据不进入新会，不重放写命令', async () => {
    setupConnectedMeeting('mtg_a');
    useMeetingStore.setState({
      utterances: [makeUtterance('mtg_a', 'utt_a', 'A 的旧句', 0)],
      segments: [makeSegment('mtg_a', 'seg_a', 1, { status: 'done', explanation: makeExplanation('seg_a') })],
    });

    useMeetingStore.getState().handleConnectionOpened(2);
    const previous = {
      meetingId: useMeetingStore.getState().meetingId,
      meetingState: useMeetingStore.getState().meetingState,
    };
    // 离线期间已切到 B：重连第一个 status 就是 B
    const payloadB = statusPayload('mtg_b', 'listening', 'B 会');
    useMeetingStore.getState().handleStatusEvent(payloadB);
    expect(useMeetingStore.getState().meetingId).toBe('mtg_b');
    expect(useMeetingStore.getState().utterances).toEqual([]);
    // R1-02: 进入新会话清 reconnectSync（旧会议的重连补拉状态不得带进 B）
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('idle');

    const api = makeApi({
      utterances: [makeUtterance('mtg_b', 'utt_b', 'B 的新句', 0)],
      segments: [],
      qas: [],
    });
    await useMeetingStore.getState().hydrateCurrentMeeting(api.api, 'mtg_b');
    await useMeetingStore.getState().reconcileAfterReconnect(payloadB, api.api, previous);
    expect(api.getMeetingUtterances).toHaveBeenCalledWith('mtg_b');

    const state = useMeetingStore.getState();
    expect(state.meetingId).toBe('mtg_b');
    expect(state.utterances.map((u) => u.utterance_id)).toEqual(['utt_b']);
    expect(state.utterances.every((u) => u.meeting_id === 'mtg_b')).toBe(true);
    expect(state.segments.some((s) => s.meeting_id === 'mtg_a')).toBe(false);
    expect(api.generateMeetingSummary).not.toHaveBeenCalled();
  });

  it('AC-3 离线期间会议已结束：对原会议补拉终态，状态 idle，不发 stop 或生成命令', async () => {
    setupConnectedMeeting('mtg_end');
    useMeetingStore.setState({
      utterances: [makeUtterance('mtg_end', 'utt_1', '前句', 0)],
      segments: [makeSegment('mtg_end', 'seg_1', 1, { status: 'streaming' })],
    });

    useMeetingStore.getState().handleConnectionOpened(2);
    const previous = {
      meetingId: useMeetingStore.getState().meetingId,
      meetingState: useMeetingStore.getState().meetingState,
    };
    const idlePayload = statusPayload(null, 'idle');
    useMeetingStore.getState().handleStatusEvent(idlePayload);
    expect(useMeetingStore.getState().meetingState).toBe('idle');

    const api = makeApi({
      utterances: [
        makeUtterance('mtg_end', 'utt_1', '前句', 0),
        makeUtterance('mtg_end', 'utt_last', '末句', 1000),
      ],
      segments: [
        makeSegment('mtg_end', 'seg_1', 1, { status: 'done', explanation: makeExplanation('seg_1') }),
      ],
      qas: [],
    });
    await useMeetingStore.getState().reconcileAfterReconnect(idlePayload, api.api, previous);

    const state = useMeetingStore.getState();
    expect((state.reconnectSync as ReconnectSyncState).outcome).toBe('ended');
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_last');
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_1');
    expect(api.getMeetingUtterances).toHaveBeenCalledWith('mtg_end');
    expect(api.generateMeetingSummary).not.toHaveBeenCalled();
    expect(api.listMeetings).not.toHaveBeenCalled();
  });

  it('AC-3 补拉失败可见且可重试：失败显示 error，retryReconnectSync 成功后 done', async () => {
    setupConnectedMeeting('mtg_fail');
    const { payload, previous } = openReconnect('mtg_fail');
    const apiFail = makeApi({});
    apiFail.getMeetingUtterances.mockRejectedValue(new Error('network boom'));

    await useMeetingStore.getState().reconcileAfterReconnect(payload, apiFail.api, previous);
    let state = useMeetingStore.getState();
    expect((state.reconnectSync as ReconnectSyncState).phase).toBe('error');
    expect((state.reconnectSync as ReconnectSyncState).error).toContain('network boom');
    expect((state.reconnectSync as ReconnectSyncState).meetingId).toBe('mtg_fail');

    const apiOk = makeApi({
      utterances: [makeUtterance('mtg_fail', 'utt_retry', '重试成功', 0)],
      segments: [],
      qas: [],
    });
    await useMeetingStore.getState().retryReconnectSync(apiOk.api);
    state = useMeetingStore.getState();
    expect((state.reconnectSync as ReconnectSyncState).phase).toBe('done');
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_retry');
    expect(apiOk.generateMeetingSummary).not.toHaveBeenCalled();
  });

  it('R1-01 getCurrentMeeting reject 后 meetingId 为 null 仍可重试并重走目标解析', async () => {
    useMeetingStore.getState().handleConnectionOpened(1);
    useMeetingStore.getState().handleConnectionOpened(2);
    const idle = statusPayload(null, 'idle');
    useMeetingStore.getState().handleStatusEvent(idle);

    const apiFail = makeApi({});
    apiFail.getCurrentMeeting.mockRejectedValue(new Error('getCurrentMeeting boom'));
    await useMeetingStore.getState().reconcileAfterReconnect(idle, apiFail.api, {
      meetingId: null,
      meetingState: 'idle',
    });

    let state = useMeetingStore.getState();
    const failedSync = state.reconnectSync as ReconnectSyncState & {
      retryContext?: { statusState: string; statusMeetingId: string | null };
    };
    expect(failedSync.phase).toBe('error');
    expect(failedSync.meetingId).toBeNull();
    expect(failedSync.error).toContain('getCurrentMeeting boom');
    expect(failedSync.retryContext?.statusState).toBe('idle');
    expect(failedSync.retryContext?.statusMeetingId).toBeNull();

    const apiOk = makeApi({
      current: { meeting: { id: 'mtg_recent_ok', title: '重试最近历史', status: 'ended' } },
      utterances: [makeUtterance('mtg_recent_ok', 'utt_recent_ok', '重试后最近历史句', 0)],
    });
    await useMeetingStore.getState().retryReconnectSync(apiOk.api);

    state = useMeetingStore.getState();
    expect((state.reconnectSync as ReconnectSyncState).phase).toBe('done');
    expect((state.reconnectSync as ReconnectSyncState).outcome).toBe('recent_history');
    expect(state.meetingId).toBe('mtg_recent_ok');
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_recent_ok');
    expect(apiOk.getCurrentMeeting).toHaveBeenCalledTimes(1);
    expect(apiOk.getMeetingUtterances).toHaveBeenCalledWith('mtg_recent_ok');
  });

  it('R1-02 失败→切会→重试：进入新会话清 reconnectSync，retry 不得把 A 数据写进 B', async () => {
    setupConnectedMeeting('mtg_a2');
    const { payload, previous } = openReconnect('mtg_a2');
    const apiFail = makeApi({});
    apiFail.getMeetingUtterances.mockRejectedValue(new Error('A 补拉失败'));
    await useMeetingStore.getState().reconcileAfterReconnect(payload, apiFail.api, previous);
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('error');
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).meetingId).toBe('mtg_a2');

    // 切到 B：进入新会话即清掉上一会的 reconnectSync（错误横幅/重试按钮也消失）
    const payloadB = statusPayload('mtg_b2', 'listening', 'B 会');
    useMeetingStore.getState().handleStatusEvent(payloadB);
    expect(useMeetingStore.getState().meetingId).toBe('mtg_b2');
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('idle');

    const apiB = makeApi({
      utterances: [makeUtterance('mtg_b2', 'utt_b2', 'B 的新句', 0)],
    });
    await useMeetingStore.getState().retryReconnectSync(apiB.api);
    expect(apiB.getMeetingUtterances).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().utterances).toEqual([]);

    // 即便残留一条 A 的 error 状态，retry 的 outcome 守卫也必须拒绝写 B
    useMeetingStore.setState({
      reconnectSync: {
        generation: 2,
        phase: 'error',
        meetingId: 'mtg_a2',
        outcome: 'active',
        error: 'stale A',
      } as ReconnectSyncState,
    });
    await useMeetingStore.getState().retryReconnectSync(apiB.api);
    expect(apiB.getMeetingUtterances).not.toHaveBeenCalled();
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).phase).toBe('idle');
  });

  it('R1-05 mergeReconnectUtterances：旧快照的短 text 不覆盖当前长 text，保留当前非空字段', () => {
    const current = [
      {
        ...makeUtterance('mtg_long', 'utt_long', '这是一条当前完整的很长很长的转写文本'),
        speaker_name: '张三',
        speaker_color: '#111111',
        speaker_confidence: 0.9,
      },
    ];
    const shortOld = [
      {
        ...makeUtterance('mtg_long', 'utt_long', '短'),
        speaker_name: '',
        speaker_color: '',
        speaker_confidence: undefined,
      },
    ];
    const merged = mergeReconnectUtterances(current, shortOld, 'mtg_long');
    expect(merged).toHaveLength(1);
    expect(merged[0].text).toBe('这是一条当前完整的很长很长的转写文本');
    expect(merged[0].speaker_name).toBe('张三');
    expect(merged[0].speaker_color).toBe('#111111');
    expect(merged[0].speaker_confidence).toBe(0.9);

    const longerIncoming = mergeReconnectUtterances(current, [
      {
        ...makeUtterance(
          'mtg_long',
          'utt_long',
          '这是服务端更长的最终文本内容，比当前文本还要更长一些，确保长度胜出',
        ),
        speaker_name: '张三',
      },
    ], 'mtg_long');
    expect(longerIncoming[0].text).toBe(
      '这是服务端更长的最终文本内容，比当前文本还要更长一些，确保长度胜出',
    );
  });

  it('区分无活动与最近历史：无记录 → no_activity；getCurrentMeeting 有最近记录 → recent_history 并补齐', async () => {
    useMeetingStore.getState().handleConnectionOpened(1);
    useMeetingStore.getState().handleConnectionOpened(2);
    const idleNull = statusPayload(null, 'idle');
    useMeetingStore.getState().handleStatusEvent(idleNull);
    const apiNull = makeApi({ current: { meeting: null } });
    await useMeetingStore.getState().reconcileAfterReconnect(idleNull, apiNull.api, {
      meetingId: null,
      meetingState: 'idle',
    });
    expect((useMeetingStore.getState().reconnectSync as ReconnectSyncState).outcome).toBe('no_activity');
    expect(apiNull.getMeetingUtterances).not.toHaveBeenCalled();

    useMeetingStore.getState().reset();
    useMeetingStore.getState().handleConnectionOpened(1);
    useMeetingStore.getState().handleConnectionOpened(2);
    const idleRecent = statusPayload(null, 'idle');
    useMeetingStore.getState().handleStatusEvent(idleRecent);
    const apiRecent = makeApi({
      current: { meeting: { id: 'mtg_hist', title: '最近历史', status: 'ended' } },
      utterances: [makeUtterance('mtg_hist', 'utt_hist', '历史句', 0)],
    });
    await useMeetingStore.getState().reconcileAfterReconnect(idleRecent, apiRecent.api, {
      meetingId: null,
      meetingState: 'idle',
    });
    const state = useMeetingStore.getState();
    expect((state.reconnectSync as ReconnectSyncState).outcome).toBe('recent_history');
    expect(state.meetingId).toBe('mtg_hist');
    expect(state.hydratedMeetingId).toBe('mtg_hist');
    expect(state.utterances.map((u) => u.utterance_id)).toContain('utt_hist');
  });
});

describe('M21-FE-004 WebSocket 重连后补齐会议记录 — 主窗与悬浮窗的失败提示', () => {
  it('AC-3 补拉失败在主窗与悬浮窗各自可见，并可点击重试', () => {
    const retrySpy = vi.fn(async () => undefined);
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: makeApi().api,
    });
    useMeetingStore.setState({
      meetingId: 'mtg_ui',
      hydratedMeetingId: 'mtg_ui',
      activeMeetingId: 'mtg_ui',
      meetingState: 'listening',
      reconnectSync: {
        generation: 2,
        phase: 'error',
        meetingId: 'mtg_ui',
        outcome: 'active',
        error: '[NETWORK_ERROR] 连接失败',
      } as ReconnectSyncState,
      retryReconnectSync: retrySpy as never,
    });

    const first = render(<MeetingPage />);
    expect(screen.getByTestId('meeting-reconnect-sync-error')).toHaveTextContent('连接失败');
    fireEvent.click(screen.getByTestId('meeting-reconnect-sync-retry'));
    expect(retrySpy).toHaveBeenCalledTimes(1);
    first.unmount();

    render(<FloatingOverlayView />);
    expect(screen.getByTestId('floating-reconnect-sync-error')).toHaveTextContent('连接失败');
    fireEvent.click(screen.getByTestId('floating-reconnect-sync-retry'));
    expect(retrySpy).toHaveBeenCalledTimes(2);
  });
});
