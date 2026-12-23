// Wave 21-R2 独立反例正式回归测试（R2, R3, R7）。
// 编号严格对应 Wave21_Independent_Review.md（R1–R10）。
import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { requestQuitStopMeeting } from '../src/App';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type {
  MeetingQaItem,
  MeetingSegment,
  MeetingState,
  MeetingUtterance,
  WsStatusPayload,
} from '../src/types/contract';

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

function makeApi(
  parts: {
    current?: { meeting: Record<string, unknown> | null };
    utterances?: MeetingUtterance[] | Promise<MeetingUtterance[]>;
    segments?: MeetingSegment[] | Promise<MeetingSegment[]>;
    qas?: MeetingQaItem[] | Promise<MeetingQaItem[]>;
  } = {},
) {
  const getCurrentMeeting = vi.fn(async () => parts.current ?? { meeting: null });
  const getMeetingUtterances = vi.fn(async () => parts.utterances ?? []);
  const getMeetingSegments = vi.fn(async () => parts.segments ?? []);
  const getMeetingQas = vi.fn(async () => parts.qas ?? []);
  const generateMeetingSummary = vi.fn(async (_meetingId: string) => ({}) as Record<string, unknown>);
  const listMeetings = vi.fn(
    async () => ({ items: [] as Array<Record<string, unknown>>, total: 0 }),
  );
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

describe('Wave 21-R2 独立反例回归（R2 / R3 / R7）', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      connectionGeneration: 0,
      lastWsError: null,
    });
  });

  // -------------------------------------------------------------------------
  // R2 [P0]: 上一场在生成纪要时，下一场必须能正常结束与退出
  // -------------------------------------------------------------------------

  it('review R2：A 生成纪要挂起时，B 仍可调用 confirmStopMeeting 并发送 stop', () => {
    const s = useMeetingStore.getState;
    useMeetingStore.setState({
      stopFlow: { ...s().stopFlow, phase: 'generating', meetingId: 'A', flowId: 1 },
    });
    s().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    const send = vi.fn();
    expect(s().confirmStopMeeting(send)).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith('stop');
    expect(s().stopFlow.meetingId).toBe('B');
    expect(s().stopFlow.phase).toBe('stopping');
  });

  it('R2 相邻：A 的 generateMeetingSummary 永久挂起后，B 仍可完成 stop→idle→ended→done', async () => {
    const summaryGateA = deferred<Record<string, unknown>>();
    const { api, listMeetings, generateMeetingSummary } = makeApi();
    generateMeetingSummary.mockImplementation((meetingId: string) =>
      meetingId === 'A' ? (summaryGateA.promise as never) : Promise.resolve({} as never),
    );
    listMeetings.mockImplementation(async () => ({
      items: [
        { id: 'A', title: '会议A', status: 'ended' },
        { id: 'B', title: '会议B', status: 'ended' },
      ],
      total: 2,
    }));
    const send = vi.fn();
    useConnectionStore.setState({ apiClient: api, sendControl: send as never });

    // Start & stop A, hold A in generating
    useMeetingStore.getState().handleStatusEvent(statusPayload('A', 'listening', '会议A'));
    expect(useMeetingStore.getState().confirmStopMeeting(send, api, { autoGenerateSummary: true })).toBe(true);
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload(null, 'idle'));
    });
    await vi.waitFor(() => {
      expect(useMeetingStore.getState().stopFlow.phase).toBe('generating');
      expect(useMeetingStore.getState().stopFlow.meetingId).toBe('A');
    });

    // B begins while A summary is still hanging
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    });
    expect(
      useMeetingStore.getState().confirmStopMeeting(send, api, { autoGenerateSummary: false }),
    ).toBe(true);
    expect(send).toHaveBeenCalledTimes(2);
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload(null, 'idle'));
    });
    await vi.waitFor(() => {
      expect(useMeetingStore.getState().stopFlow.meetingId).toBe('B');
      expect(useMeetingStore.getState().stopFlow.phase).toBe('done');
    });

    // Late A summary resolution must NOT clobber B's done stopFlow
    await act(async () => {
      summaryGateA.resolve({});
      await Promise.resolve();
    });
    expect(useMeetingStore.getState().stopFlow.meetingId).toBe('B');
    expect(useMeetingStore.getState().stopFlow.phase).toBe('done');
  });

  it('R2 相邻：退出桥 requestQuitStopMeeting 在 A 生成中时仍停止 B 并等待 B 核验 ended', async () => {
    const summaryGateA = deferred<Record<string, unknown>>();
    const { api, listMeetings, generateMeetingSummary } = makeApi();
    generateMeetingSummary.mockReturnValue(summaryGateA.promise as never);
    listMeetings.mockResolvedValue({
      items: [
        { id: 'A', title: '会议A', status: 'ended' },
        { id: 'B', title: '会议B', status: 'ended' },
      ],
      total: 2,
    } as never);
    const send = vi.fn();
    useConnectionStore.setState({ apiClient: api, sendControl: send as never });

    useMeetingStore.setState({
      stopFlow: {
        phase: 'generating',
        flowId: 1,
        meetingId: 'A',
        meetingTitle: '会议A',
        autoGenerateSummary: true,
        error: null,
      },
    });
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    });

    const quitPromise = requestQuitStopMeeting(1000);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith('stop');

    // A finishes while B is still waiting for idle: quit MUST NOT resolve done yet!
    act(() => {
      summaryGateA.resolve({});
    });
    await Promise.resolve();
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload(null, 'idle'));
    });
    await expect(quitPromise).resolves.toBe('done');
    expect(useMeetingStore.getState().stopFlow.meetingId).toBe('B');
  });

  // -------------------------------------------------------------------------
  // R3 [P0]: 断线恢复的历史请求不得覆盖同连接内新开始的会议 B
  // -------------------------------------------------------------------------

  it('review R3：同一连接内开始 B 后，挂起的 A getCurrentMeeting 返回不得污染 B', async () => {
    const s = useMeetingStore.getState;
    s().handleConnectionOpened(1);
    s().handleConnectionOpened(2);
    const idle = statusPayload(null, 'idle');
    s().handleStatusEvent(idle);
    const a = makeApi({ utterances: [makeUtterance('A', 'ua', 'A', 0)] });
    const wait = deferred<any>();
    a.getCurrentMeeting.mockReturnValueOnce(wait.promise);
    const p = s().reconcileAfterReconnect(idle, a.api, { meetingId: null, meetingState: 'idle' });
    s().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    useMeetingStore.setState({ utterances: [makeUtterance('B', 'ub', 'B', 0)] });
    wait.resolve({ meeting: { id: 'A', title: 'A', status: 'ended' } });
    await p;
    expect([s().activeMeetingId, s().meetingId, s().utterances.map((x) => x.text)]).toEqual([
      'B',
      'B',
      ['B'],
    ]);
    expect(s().meetingTitle).toBe('会议B');
    expect(s().reconnectSync.meetingId).toBeNull();
  });

  it('R3 相邻：getCurrentMeeting 失败分支晚于切会 B 返回不得污染 B 的 reconnectSync', async () => {
    const s = useMeetingStore.getState;
    s().handleConnectionOpened(1);
    s().handleConnectionOpened(2);
    const idle = statusPayload(null, 'idle');
    s().handleStatusEvent(idle);
    const a = makeApi();
    const wait = deferred<any>();
    a.getCurrentMeeting.mockReturnValueOnce(wait.promise);
    const p = s().reconcileAfterReconnect(idle, a.api, { meetingId: null, meetingState: 'idle' });
    s().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    wait.reject(new Error('network boom'));
    await p;
    expect(s().activeMeetingId).toBe('B');
    expect(s().reconnectSync.phase).toBe('idle');
    expect(s().reconnectSync.error).toBeNull();
  });

  it('R3 相邻：部分响应与悬浮窗在切会 B 后不展示任何 A 内容', async () => {
    const s = useMeetingStore.getState;
    s().handleConnectionOpened(1);
    s().handleConnectionOpened(2);
    const idle = statusPayload(null, 'idle');
    s().handleStatusEvent(idle);
    const uttGate = deferred<MeetingUtterance[]>();
    const segGate = deferred<MeetingSegment[]>();
    const qaGate = deferred<MeetingQaItem[]>();
    const a = makeApi({
      current: { meeting: { id: 'A', title: '旧会议A', status: 'ended' } },
      utterances: uttGate.promise,
      segments: segGate.promise,
      qas: qaGate.promise,
    });
    const p = s().reconcileAfterReconnect(idle, a.api, { meetingId: null, meetingState: 'idle' });
    // Let getCurrentMeeting resolve while Promise.all is still pending
    await Promise.resolve();
    s().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    useMeetingStore.setState({
      utterances: [makeUtterance('B', 'ub', '这是B的发言', 0)],
    });
    uttGate.resolve([makeUtterance('A', 'ua', '这是A的发言', 0)]);
    segGate.reject(new Error('partial fail'));
    qaGate.resolve([]);
    await p;

    expect(s().activeMeetingId).toBe('B');
    expect(s().meetingId).toBe('B');
    expect(s().utterances.map((u) => u.text)).toEqual(['这是B的发言']);
    expect(s().reconnectSync.phase).toBe('idle');

    render(<FloatingOverlayView />);
    expect(screen.queryByText(/这是A的发言/)).toBeNull();
  });

  // -------------------------------------------------------------------------
  // R7 [P1]: 启动失败 / 失联后必须释放锁并允许直接重试，无关错误不得解锁
  // -------------------------------------------------------------------------

  it('review R7：收到 AUDIO_DEVICE_UNAVAILABLE 后同一窗口可直接再次启动', () => {
    const s = useMeetingStore.getState;
    useMeetingStore.setState({
      privacyConsentAccepted: true,
      meetingState: 'idle',
      startRequestPending: false,
    });
    const send = vi.fn();
    expect(s().requestStartListening(send)).toBe(true);
    s().handleWsError({ code: 'AUDIO_DEVICE_UNAVAILABLE', message: 'unavailable' } as any);
    expect(s().startRequestPending).toBe(false);
    expect(s().pendingStartKbIds).toBeNull();
    expect(s().requestStartListening(send)).toBe(true);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('R7 相邻：迟到的无关错误（带 segment_id / ask_id / 非启动码）不得解锁进行中的 start', () => {
    const s = useMeetingStore.getState;
    useMeetingStore.setState({
      privacyConsentAccepted: true,
      meetingState: 'idle',
      startRequestPending: false,
    });
    const send = vi.fn();
    expect(s().requestStartListening(send, { kb_ids: ['kb_1'] })).toBe(true);

    s().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: 'late explain error',
    } as any);
    expect(s().startRequestPending).toBe(true);
    expect(s().requestStartListening(send)).toBe(false);

    s().handleWsError({
      code: 'PROVIDER_TIMEOUT',
      message: 'late segment error',
      segment_id: 'seg_old',
    } as any);
    expect(s().startRequestPending).toBe(true);

    s().handleWsError({
      code: 'PROVIDER_TIMEOUT',
      message: 'late ask error',
      ask_id: 'ask_old',
    } as any);
    expect(s().startRequestPending).toBe(true);

    // Real start error still releases the lock.
    s().handleWsError({
      code: 'PROVIDER_NOT_CONFIGURED',
      message: 'no key',
    } as any);
    expect(s().startRequestPending).toBe(false);
    expect(s().pendingStartKbIds).toBeNull();
    expect(s().requestStartListening(send)).toBe(true);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('R7 相邻：WS 失联后释放未确认 start 锁并清理 pendingStartKbIds，重连后可重试', () => {
    const s = useMeetingStore.getState;
    useMeetingStore.setState({
      privacyConsentAccepted: true,
      meetingState: 'idle',
      startRequestPending: false,
    });
    const send = vi.fn();
    expect(s().requestStartListening(send, { kb_ids: ['kb_2'] })).toBe(true);
    expect(s().startRequestPending).toBe(true);

    // Direct disconnect release (handleConnectionLost) clears lock and pendingStartKbIds.
    s().handleConnectionLost();
    expect(s().startRequestPending).toBe(false);
    expect(s().pendingStartKbIds).toBeNull();
    expect(s().requestStartListening(send, { kb_ids: ['kb_3'] })).toBe(true);

    // Reconnect opened while idle & pending also releases stale lock.
    s().handleConnectionOpened(1);
    s().handleConnectionOpened(2);
    expect(s().startRequestPending).toBe(false);
    expect(s().pendingStartKbIds).toBeNull();
    expect(s().requestStartListening(send)).toBe(true);
    expect(send).toHaveBeenCalledTimes(3);
  });

  it('R7 F1/F8：鉴权与网络错误码及同步抛错均释放 startRequestPending 与 pendingStartKbIds', () => {
    const s = useMeetingStore.getState;
    const codes = [
      'PROVIDER_AUTH_FAILED',
      'NETWORK_DNS_FAILED',
      'NETWORK_PROXY_FAILED',
      'NETWORK_TLS_FAILED',
    ];
    for (const code of codes) {
      useMeetingStore.setState({
        privacyConsentAccepted: true,
        meetingState: 'idle',
        startRequestPending: false,
        pendingStartKbIds: null,
      });
      const send = vi.fn();
      expect(s().requestStartListening(send, { kb_ids: ['kb_net'] })).toBe(true);
      s().handleWsError({ code, message: `${code} failure` } as any);
      expect(s().startRequestPending).toBe(false);
      expect(s().pendingStartKbIds).toBeNull();
      expect(s().requestStartListening(send)).toBe(true);
      expect(send).toHaveBeenCalledTimes(2);
    }

    // Synchronous throw in sendControl('start') must also clear pendingStartKbIds.
    useMeetingStore.setState({
      privacyConsentAccepted: true,
      meetingState: 'idle',
      startRequestPending: false,
      pendingStartKbIds: null,
    });
    const throwingSend = vi.fn(() => {
      throw new Error('socket closed');
    });
    expect(() => s().requestStartListening(throwingSend, { kb_ids: ['kb_throw'] })).toThrow(
      'socket closed',
    );
    expect(s().startRequestPending).toBe(false);
    expect(s().pendingStartKbIds).toBeNull();
  });

  it('R2 F5：退出桥在 A 转入 generating 后直接返回 done 不等待纪要，且 B 接管时立即返回 busy', async () => {
    const summaryGateA = deferred<Record<string, unknown>>();
    const { api, listMeetings, generateMeetingSummary } = makeApi();
    generateMeetingSummary.mockReturnValue(summaryGateA.promise as never);
    listMeetings.mockResolvedValue({
      items: [{ id: 'A', title: '会议A', status: 'ended' }],
      total: 1,
    } as never);
    const send = vi.fn();
    useConnectionStore.setState({ apiClient: api, sendControl: send as never });

    // Case 1: manual stop with autoGenerateSummary: true, quit triggered during stopping;
    // once A is confirmed ended and moves to generating, quit returns done without waiting for summary.
    useMeetingStore.getState().handleStatusEvent(statusPayload('A', 'listening', '会议A'));
    expect(
      useMeetingStore.getState().confirmStopMeeting(send, api, { autoGenerateSummary: true }),
    ).toBe(true);
    const quitPromise = requestQuitStopMeeting(1000);
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload(null, 'idle'));
    });
    await expect(quitPromise).resolves.toBe('done');
    expect(generateMeetingSummary).toHaveBeenCalledTimes(1);

    // Case 2: quit watching B is replaced by active meeting C -> returns busy immediately instead of hanging.
    useMeetingStore.setState({ stopFlow: { ...useMeetingStore.getState().stopFlow, phase: 'idle', meetingId: null } });
    useMeetingStore.getState().handleStatusEvent(statusPayload('B', 'listening', '会议B'));
    const quitB = requestQuitStopMeeting(5000);
    act(() => {
      useMeetingStore.getState().handleStatusEvent(statusPayload('C', 'listening', '会议C'));
      useMeetingStore.getState().confirmStopMeeting(send, api, { autoGenerateSummary: false });
    });
    await expect(quitB).resolves.toBe('busy');
  });
});
