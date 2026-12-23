// M21-INT-001（Wave 21）结束确认后再生成纪要 — 前端 WS/HTTP 顺序与重复点击保护测试。
// 覆盖：确认后先 stop（不先发 HTTP）→ idle 状态 + 按会议 ID 核验 ended → 才按会议 ID 生成一次；
// 取消不停止 / 取消自动纪要只停止 / 双击去重 / 双窗口领取去重 / A→B 不取错会议 / 超时不报成功。
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import {
  STOP_END_CONFIRM_TIMEOUT_MS,
  STOP_FLOW_CLAIM_STORAGE_KEY,
  useMeetingStore,
} from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { WsStatusPayload } from '../src/types/contract';

function idleStatus(overrides: Partial<WsStatusPayload> = {}): WsStatusPayload {
  return {
    state: 'idle',
    backend_ready: true,
    ws_connected: true,
    audio_levels: { loopback: 0, mic: 0 },
    error: null,
    ...overrides,
  };
}

function endedMeeting(id: string) {
  return {
    id,
    title: 'S1 末句进纪要',
    status: 'ended',
    source_mode: 'mock',
    started_at: '2026-12-22T10:00:00Z',
    ended_at: '2026-12-22T10:01:00Z',
    duration_s: 60,
    speaker_count: 1,
    utterance_count: 2,
    segment_count: 1,
    has_summary: true,
  };
}

function summaryDoc(meetingId: string) {
  return {
    meeting_id: meetingId,
    content_md: '# 会议纪要\n\nFINAL_DECISION',
    model: 'stub',
    provider: 'stub',
    is_mock: true,
    used_map_reduce: false,
    created_at: '2026-12-22T10:01:00Z',
    updated_at: '2026-12-22T10:01:00Z',
  };
}

function makeApi(events: string[], targetId = 'mtg_int_1') {
  const generateMeetingSummary = vi.fn(async (meetingId: string) => {
    events.push('http:generateSummary');
    return summaryDoc(meetingId);
  });
  const listMeetings = vi.fn(async () => {
    events.push('http:listMeetings');
    return { items: [endedMeeting(targetId)], total: 1 };
  });
  const getCurrentMeeting = vi.fn(async () => ({ meeting: null }));
  const api = {
    generateMeetingSummary,
    listMeetings,
    getCurrentMeeting,
    getMeetingSummary: vi.fn(async (id: string) => summaryDoc(id)),
  } as unknown as LocalCoreApiClient;
  return { api, generateMeetingSummary, listMeetings, getCurrentMeeting };
}

function setListeningState(overrides: Record<string, unknown> = {}) {
  useMeetingStore.setState({
    meetingId: 'mtg_int_1',
    hydratedMeetingId: 'mtg_int_1',
    activeMeetingId: 'mtg_int_1',
    meetingTitle: 'S1 末句进纪要',
    meetingState: 'listening',
    elapsedMs: 1000,
    ...overrides,
  });
}

function setConn(api: LocalCoreApiClient | null, sendControl: (action: string, options?: unknown) => void) {
  useConnectionStore.setState({
    bridgeAvailable: true,
    wsState: 'connected',
    serverStatus: {
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
    },
    apiClient: api,
    sendControl: sendControl as never,
    heartbeatLatencyMs: 12,
    lastWsError: null,
    eventLog: [],
  });
}

describe('M21-INT-001 结束确认后再生成纪要', () => {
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

  afterEach(() => {
    vi.useRealTimers();
  });

  it('AC-1 前端顺序：确认后只发 stop，不先发 HTTP；idle + 按会议 ID 核验 ended 后才按 ID 生成一次', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary, listMeetings } = makeApi(events);
    const sendControl = vi.fn((action: string) => {
      events.push(`control:${action}`);
    });
    setConn(api, sendControl);
    setListeningState();

    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));

    expect(sendControl).toHaveBeenCalledWith('stop');
    // 旧代码在此刻就会发 POST /summary；新流程必须先等结束信号
    expect(generateMeetingSummary).not.toHaveBeenCalled();
    expect(events).toEqual(['control:stop']);

    await Promise.resolve();
    expect(generateMeetingSummary).not.toHaveBeenCalled();

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledTimes(1));

    expect(events).toEqual(['control:stop', 'http:listMeetings', 'http:generateSummary']);
    expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_int_1');
    expect(listMeetings).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(screen.getByTestId('background-summary-pill')).toHaveTextContent('纪要已就绪 · 查看'),
    );
  });

  it('AC-2：取消不停止；取消自动纪要只停止不生成；默认勾选自动纪要为 true', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('cancel-stop-meeting-btn'));
    expect(sendControl).not.toHaveBeenCalledWith('stop');
    expect(useMeetingStore.getState().stopFlow.phase).toBe('idle');

    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    const checkbox = screen.getByTestId('auto-summary-checkbox') as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    fireEvent.click(checkbox);
    expect(checkbox.checked).toBe(false);
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControl).toHaveBeenCalledWith('stop');

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('done'));
    expect(generateMeetingSummary).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().backgroundSummary.status).toBe('idle');
  });

  it('AC-2：双击确认只发一次 stop、只生成一次、只通知一次', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events);
    const sendControl = vi.fn();
    const successSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-ok');
    setConn(api, sendControl);
    setListeningState();

    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    // 同一帧内第二次确认（双击）：store 门禁必须拒绝
    const second = useMeetingStore
      .getState()
      .confirmStopMeeting(sendControl, api, { autoGenerateSummary: true });
    expect(second).toBe(false);
    expect(sendControl).toHaveBeenCalledTimes(1);

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(successSpy).toHaveBeenCalledTimes(1));

    // 重复的 idle 状态不再重复生成或通知
    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await Promise.resolve();
    expect(generateMeetingSummary).toHaveBeenCalledTimes(1);
    expect(successSpy).toHaveBeenCalledTimes(1);
    successSpy.mockRestore();
  });

  it('AC-2：双窗口并发——另一个窗口已领取同会议 stop 流程时本窗口不重复发 stop/生成', async () => {
    const events: string[] = [];
    const { api } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();
    localStorage.setItem(
      STOP_FLOW_CLAIM_STORAGE_KEY,
      JSON.stringify({ id: 'other-window', meetingId: 'mtg_int_1', issuedAt: Date.now() }),
    );

    const claimed = useMeetingStore
      .getState()
      .confirmStopMeeting(sendControl, api, { autoGenerateSummary: true });
    expect(claimed).toBe(false);
    expect(sendControl).not.toHaveBeenCalled();
  });

  it('AC-3：A 结束紧接 B 开始——A 的收敛只按 A 的会议 ID 核验与生成，不取错会议', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary, listMeetings } = makeApi(events, 'mtg_a');
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState({ meetingId: 'mtg_a', hydratedMeetingId: 'mtg_a', activeMeetingId: 'mtg_a' });

    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));

    act(() => {
      useMeetingStore.getState().handleStatusEvent({
        ...idleStatus(),
        state: 'listening',
        meeting_id: 'mtg_b',
        meeting_title: 'B 会',
      });
    });
    expect(useMeetingStore.getState().meetingId).toBe('mtg_b');

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledTimes(1));
    expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_a');
    expect(generateMeetingSummary).not.toHaveBeenCalledWith('mtg_b');
    expect(listMeetings).toHaveBeenCalled();
  });

  it('AC-3：停止后迟迟等不到 ended——超时只报错误，不出现成功记录', async () => {
    vi.useFakeTimers();
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    const started = useMeetingStore
      .getState()
      .confirmStopMeeting(sendControl, api, { autoGenerateSummary: true });
    expect(started).toBe(true);

    await act(async () => {
      vi.advanceTimersByTime(STOP_END_CONFIRM_TIMEOUT_MS);
    });
    expect(useMeetingStore.getState().stopFlow.phase).toBe('error');
    expect(generateMeetingSummary).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().backgroundSummary.status).not.toBe('done');
  });

  it('AC-3 回归：idle 在 18s 到达（晚于旧 15s、早于新 25s）仍正常触发一次自动纪要', async () => {
    vi.useFakeTimers();
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    const started = useMeetingStore
      .getState()
      .confirmStopMeeting(sendControl, api, { autoGenerateSummary: true });
    expect(started).toBe(true);

    await act(async () => {
      vi.advanceTimersByTime(18_000);
    });
    expect(useMeetingStore.getState().stopFlow.phase).toBe('stopping');
    expect(generateMeetingSummary).not.toHaveBeenCalled();

    await act(async () => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(generateMeetingSummary).toHaveBeenCalledTimes(1);
    expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_int_1');
  });

  it('AC-2：悬浮窗确认走同一个结束协调入口（stop 一次 → idle 核验 → 生成一次）', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-stop-btn'));
    expect(screen.getByTestId('floating-stop-confirm-bar')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('floating-stop-confirm-btn'));
    expect(sendControl).toHaveBeenCalledWith('stop');
    expect(generateMeetingSummary).not.toHaveBeenCalled();

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledTimes(1));
    expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_int_1');
  });

  it('AC-2：托盘结束入口只在主窗打开同一个确认框（不直接 stop）', async () => {
    const events: string[] = [];
    const { api } = makeApi(events);
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();
    render(<MeetingPage />);

    act(() => {
      useMeetingStore.getState().requestStopMeetingConfirmation();
    });
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();
    expect(sendControl).not.toHaveBeenCalledWith('stop');
  });
});
