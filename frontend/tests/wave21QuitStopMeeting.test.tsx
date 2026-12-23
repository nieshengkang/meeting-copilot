// M21-FE-002 — 托盘结束会议与退出清理（前端退出停会桥）
// 覆盖：主进程退出确认后调用的 requestQuitStopMeeting 复用同一结束协调流程（stop 一次 → idle 核验 ended → done），
// 退出停会不触发纪要生成（D1 未裁决按现行行为）；空闲直接返回 idle；超时返回 timeout；已有 stopFlow 不重复发 stop。
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  installQuitStopWindowBridge,
  requestQuitStopMeeting,
} from '../src/App';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { WsStatusPayload } from '../src/types/contract';

declare global {
  interface Window {
    __mcQuitStopMeeting?: () => Promise<unknown>;
  }
}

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
    title: '退出清理测试会',
    status: 'ended',
    source_mode: 'mock',
    started_at: '2026-12-22T10:00:00Z',
    ended_at: '2026-12-22T10:01:00Z',
    duration_s: 60,
    speaker_count: 1,
    utterance_count: 1,
    segment_count: 1,
    has_summary: false,
  };
}

function makeApi(targetId = 'mtg_quit_1') {
  const generateMeetingSummary = vi.fn(async () => ({}));
  const listMeetings = vi.fn(async () => ({ items: [endedMeeting(targetId)], total: 1 }));
  const getCurrentMeeting = vi.fn(async () => ({ meeting: null }));
  const api = {
    generateMeetingSummary,
    listMeetings,
    getCurrentMeeting,
  } as unknown as LocalCoreApiClient;
  return { api, generateMeetingSummary, listMeetings, getCurrentMeeting };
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

function setListeningState(overrides: Record<string, unknown> = {}) {
  useMeetingStore.setState({
    meetingId: 'mtg_quit_1',
    hydratedMeetingId: 'mtg_quit_1',
    activeMeetingId: 'mtg_quit_1',
    meetingTitle: '退出清理测试会',
    meetingState: 'listening',
    elapsedMs: 1000,
    ...overrides,
  });
}

describe('M21-FE-002 退出停会桥', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ bridgeAvailable: true, wsState: 'connected', apiClient: null });
  });

  afterEach(() => {
    vi.useRealTimers();
    delete window.__mcQuitStopMeeting;
  });

  it('AC-1 退出确认：只发一次 stop，status idle + 按会议 ID 核验 ended 后 resolve done，不生成纪要', async () => {
    const { api, generateMeetingSummary, listMeetings } = makeApi();
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    const flow = requestQuitStopMeeting(1000);
    expect(sendControl).toHaveBeenCalledTimes(1);
    expect(sendControl).toHaveBeenCalledWith('stop');
    expect(useMeetingStore.getState().stopFlow.phase).toBe('stopping');
    expect(generateMeetingSummary).not.toHaveBeenCalled();

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await expect(flow).resolves.toBe('done');
    expect(listMeetings).toHaveBeenCalled();
    expect(generateMeetingSummary).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().backgroundSummary.status).toBe('idle');
  });

  it('AC-1 空闲退出：requestQuitStopMeeting 返回 idle，不发 stop', async () => {
    const { api } = makeApi();
    const sendControl = vi.fn();
    setConn(api, sendControl);
    useMeetingStore.setState({ meetingState: 'idle' });

    await expect(requestQuitStopMeeting(1000)).resolves.toBe('idle');
    expect(sendControl).not.toHaveBeenCalled();
  });

  it('AC-2 确认超时：stopFlow 超过等待窗口只返回 timeout，不伪报成功', async () => {
    const { api, generateMeetingSummary } = makeApi();
    setConn(api, vi.fn());
    setListeningState();

    await expect(requestQuitStopMeeting(30)).resolves.toBe('timeout');
    expect(generateMeetingSummary).not.toHaveBeenCalled();
  });

  it('AC-1 已有 stopFlow 在途：不重复发 stop，沿用并等它完成', async () => {
    const { api } = makeApi();
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();

    expect(
      useMeetingStore.getState().confirmStopMeeting(sendControl, api, { autoGenerateSummary: true }),
    ).toBe(true);
    expect(sendControl).toHaveBeenCalledTimes(1);

    const flow = requestQuitStopMeeting(1000);
    expect(sendControl).toHaveBeenCalledTimes(1);
    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus());
    });
    await expect(flow).resolves.toBe('done');
  });

  it('AC-2 主进程调用桥：window.__mcQuitStopMeeting 可安装与清理', () => {
    const cleanup = installQuitStopWindowBridge();
    expect(typeof window.__mcQuitStopMeeting).toBe('function');
    cleanup();
    expect(window.__mcQuitStopMeeting).toBeUndefined();
  });

  it('AC-2 托盘结束：同一结束确认框，取消继续记录，确认只停会', async () => {
    const { api } = makeApi();
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState();
    render(<MeetingPage />);

    act(() => {
      useMeetingStore.getState().requestStopMeetingConfirmation();
    });
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('cancel-stop-meeting-btn'));
    expect(sendControl).not.toHaveBeenCalledWith('stop');
    expect(useMeetingStore.getState().meetingState).toBe('listening');

    act(() => {
      useMeetingStore.getState().requestStopMeetingConfirmation();
    });
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControl).toHaveBeenCalledWith('stop');
    await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('stopping'));
  });
});
