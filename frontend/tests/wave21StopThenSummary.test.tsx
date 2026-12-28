// M21-INT-001（Wave 21）结束确认后再生成纪要 — 前端 WS/HTTP 顺序与重复点击保护测试。
// 覆盖：确认后先 stop（不先发 HTTP）→ idle 状态 + 按会议 ID 核验 ended → 才按会议 ID 生成一次；
// 取消不停止 / 取消自动纪要只停止 / 双击去重 / 双窗口领取去重 / A→B 不取错会议 / 超时不报成功。
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { App } from '../src/App';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import {
  STOP_END_CONFIRM_TIMEOUT_MS,
  STOP_FLOW_CLAIM_STORAGE_KEY,
  useMeetingStore,
} from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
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
    useThemeStore.getState().reset();
    useKbStore.getState().reset();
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
      expect(screen.getByTestId('background-summary-pill')).toHaveTextContent('会议纪要已生成 · 立即查看'),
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

  it('结束后生成纪要成功立即恢复默认页（保留纪要通知条与偏好），再开始新会议不混入旧内容', async () => {
    let resolveSummary!: (value: ReturnType<typeof summaryDoc>) => void;
    const summaryPromise = new Promise<ReturnType<typeof summaryDoc>>((resolve) => {
      resolveSummary = resolve;
    });
    const generateMeetingSummary = vi.fn(() => summaryPromise);
    const listMeetings = vi.fn(async () => ({ items: [endedMeeting('mtg_old')], total: 1 }));
    const getCurrentMeeting = vi.fn(async () => ({ meeting: endedMeeting('mtg_old') }));
    const api = {
      generateMeetingSummary,
      listMeetings,
      getCurrentMeeting,
      getMeetingUtterances: vi.fn(async () => []),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
    } as unknown as LocalCoreApiClient;
    const sendControl = vi.fn();
    setConn(api, sendControl);

    // 模拟三项会前准备均已就绪
    const baseSettings = useSettingsStore.getState().settings;
    useSettingsStore.setState({
      settings: {
        ...baseSettings,
        asr: { ...baseSettings.asr, provider: 'volcengine' },
      },
      hasLoadedSettings: true,
      audioDevices: {
        backend: 'wasapi',
        is_mock: false,
        outputs: [
          {
            id: 'out_1',
            name: '扬声器 (Realtek Audio)',
            is_default: true,
            is_loopback: true,
            sample_rate: 48000,
            channels: 2,
          },
        ],
        inputs: [],
      },
    });
    useKbStore.setState({
      kbs: [
        {
          id: 'kb_keep',
          name: '项目PRD库',
          description: '',
          enabled: true,
          doc_count: 2,
          chunk_count: 10,
          embedding_provider: 'dashscope',
          embedding_model: 'text-embedding-v3',
          embedding_dim: 1024,
          needs_reindex: false,
          created_at: '2026-12-25T00:00:00Z',
          updated_at: '2026-12-25T00:00:00Z',
        },
      ],
    });

    setListeningState({
      meetingId: 'mtg_old',
      hydratedMeetingId: 'mtg_old',
      activeMeetingId: 'mtg_old',
      meetingTitle: '上一次评审会',
      elapsedMs: 125_000,
      selectedKbIds: ['kb_keep'],
      kbScopeInitialized: true,
      bookmarkedSegmentIds: { seg_old: true },
      rightDrawerTab: 'preview',
      askDraft: { question: '旧草稿', selectedText: '旧片段', segmentId: 'seg_old' },
      utterances: [
        {
          utterance_id: 'utt_old',
          meeting_id: 'mtg_old',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '这是上一次会议的转写内容',
          start_ms: 1000,
          end_ms: 2500,
        },
      ],
      segments: [
        {
          segment_id: 'seg_old',
          meeting_id: 'mtg_old',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 1000,
          end_ms: 2500,
          raw_text: '这是上一次会议的原文段落',
          utterance_ids: ['utt_old'],
          is_merged: false,
          status: 'done',
          explanation: {
            segment_id: 'seg_old',
            verbosity: 'standard',
            sections: {
              talk: '这是上一次会议的人话解释',
              logic: '旧逻辑',
              relation: '知识库中未找到相关内容',
              questions: '旧问题？',
            },
            content_md: '这是上一次会议的人话解释',
            citations: [],
            model: 'stub',
            provider: 'stub',
            is_mock: true,
            used_fallback: false,
            latency_ms: 10,
            feedback: 0,
            error_message: null,
          },
        },
      ],
      qas: [
        {
          ask_id: 'ask_old',
          meeting_id: 'mtg_old',
          question: '旧追问',
          answer_md: '旧回答',
          citations: [],
          is_mock: true,
          status: 'done',
        },
      ],
    });

    render(<MeetingPage />);
    expect(screen.getByText('这是上一次会议的转写内容')).toBeInTheDocument();
    expect(screen.getByText('这是上一次会议的人话解释')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus({ meeting_id: null }));
    });
    await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_old'));

    // 纪要仍在生成中：先保留当前内容，不提前清屏
    expect(useMeetingStore.getState().stopFlow.phase).toBe('generating');
    expect(screen.getByText('这是上一次会议的转写内容')).toBeInTheDocument();
    expect(screen.getByTestId('background-summary-pill')).toHaveTextContent('正在整理会议纪要…');

    // 纪要生成成功：立即恢复默认页，且不因 getCurrentMeeting 返回旧会议而重新拉回
    await act(async () => {
      resolveSummary(summaryDoc('mtg_old'));
      await summaryPromise;
    });
    await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('done'));

    const resetState = useMeetingStore.getState();
    expect(resetState.meetingId).toBeNull();
    expect(resetState.hydratedMeetingId).toBe('__idle_checked__');
    expect(resetState.meetingTitle).toBe('');
    expect(resetState.elapsedMs).toBe(0);
    expect(resetState.utterances).toEqual([]);
    expect(resetState.segments).toEqual([]);
    expect(resetState.qas).toEqual([]);
    expect(resetState.rightDrawerTab).toBe('ask');
    expect(resetState.askDraft).toEqual({ question: '', selectedText: null, segmentId: null });
    expect(resetState.selectedKbIds).toEqual(['kb_keep']);
    expect(resetState.bookmarkedSegmentIds).toEqual({ seg_old: true });

    expect(screen.queryByText('这是上一次会议的转写内容')).not.toBeInTheDocument();
    expect(screen.queryByText('这是上一次会议的人话解释')).not.toBeInTheDocument();
    expect(screen.getByTestId('meeting-timer')).toHaveTextContent('00:00:00');
    expect(screen.getByTestId('meeting-state-value')).toHaveTextContent('idle');
    expect(screen.getByTestId('background-summary-pill')).toHaveTextContent('会议纪要已生成 · 立即查看');
    expect(getCurrentMeeting).not.toHaveBeenCalled();

    // 重置后开始新会议：从空白开始，只显示新会议内容
    act(() => {
      useMeetingStore.getState().handleStatusEvent({
        ...idleStatus(),
        state: 'listening',
        meeting_id: 'mtg_new',
        meeting_title: '新评审会',
      });
      useMeetingStore.getState().handleTranscriptFinal({
        utterance_id: 'utt_new',
        meeting_id: 'mtg_new',
        channel: 'loopback',
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        text: '这是新会议的第一句发言',
        start_ms: 0,
        end_ms: 1500,
      });
    });

    expect(screen.queryByText('这是上一次会议的转写内容')).not.toBeInTheDocument();
    expect(screen.getByText('这是新会议的第一句发言')).toBeInTheDocument();
    expect(useMeetingStore.getState().meetingId).toBe('mtg_new');
    expect(useMeetingStore.getState().meetingTitle).toBe('新评审会');
  });

  it('取消自动纪要并在核验结束后同样恢复默认页，且空闲重连不重新拉回旧会议', async () => {
    const events: string[] = [];
    const { api, generateMeetingSummary, getCurrentMeeting } = makeApi(events, 'mtg_no_sum');
    (getCurrentMeeting as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
      meeting: endedMeeting('mtg_no_sum'),
    });
    const sendControl = vi.fn();
    setConn(api, sendControl);
    setListeningState({
      meetingId: 'mtg_no_sum',
      hydratedMeetingId: 'mtg_no_sum',
      activeMeetingId: 'mtg_no_sum',
      meetingTitle: '无纪要会议',
      utterances: [
        {
          utterance_id: 'utt_ns',
          meeting_id: 'mtg_no_sum',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '无纪要会议残留文本',
          start_ms: 0,
          end_ms: 1000,
        },
      ],
    });

    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    fireEvent.click(screen.getByTestId('auto-summary-checkbox'));
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));

    act(() => {
      useMeetingStore.getState().handleStatusEvent(idleStatus({ meeting_id: null }));
    });
    await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('done'));

    expect(generateMeetingSummary).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().meetingId).toBeNull();
    expect(useMeetingStore.getState().hydratedMeetingId).toBe('__idle_checked__');
    expect(useMeetingStore.getState().utterances).toEqual([]);
    expect(screen.queryByText('无纪要会议残留文本')).not.toBeInTheDocument();

    // 结束后若 WS 断线重连且仍为 idle，不应把刚才结束的会议重新拉回实时页
    await act(async () => {
      useMeetingStore.getState().handleConnectionOpened(1);
      useMeetingStore.getState().handleConnectionOpened(2);
      await useMeetingStore
        .getState()
        .reconcileAfterReconnect(idleStatus({ meeting_id: null }), api, {
          meetingId: null,
          meetingState: 'idle',
        });
    });
    expect(useMeetingStore.getState().reconnectSync.outcome).toBe('no_activity');
    expect(useMeetingStore.getState().meetingId).toBeNull();
    expect(useMeetingStore.getState().utterances).toEqual([]);
    expect(getCurrentMeeting).not.toHaveBeenCalled();
  });

  it('App：会议结束并生成纪要后自动回到首次欢迎页，返回工作台为空态且开新会自动收起欢迎页', async () => {
    const initSpy = vi.spyOn(useConnectionStore.getState(), 'initialize').mockResolvedValue(undefined);
    const events: string[] = [];
    const { api, generateMeetingSummary } = makeApi(events, 'mtg_welcome_1');
    const sendControl = vi.fn();
    setConn(api, sendControl);

    useThemeStore.getState().setOnboardingDismissed(true);
    useThemeStore.getState().setTourSeenVersion('1.15.3');
    const baseSettings = useSettingsStore.getState().settings;
    useSettingsStore.setState({
      settings: {
        ...baseSettings,
        asr: { ...baseSettings.asr, provider: 'volcengine' },
      },
      hasLoadedSettings: true,
      loading: false,
    });
    setListeningState({
      meetingId: 'mtg_welcome_1',
      hydratedMeetingId: 'mtg_welcome_1',
      activeMeetingId: 'mtg_welcome_1',
      meetingTitle: '欢迎页回归会',
      utterances: [
        {
          utterance_id: 'utt_w1',
          meeting_id: 'mtg_welcome_1',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '旧会议内容不应留在工作台',
          start_ms: 0,
          end_ms: 1000,
        },
      ],
    });

    try {
      render(<App />);
      // Active meeting automatically suppresses the startup welcome page
      expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      expect(screen.getByText('旧会议内容不应留在工作台')).toBeInTheDocument();

      fireEvent.click(screen.getByTestId('meeting-stop-btn'));
      fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
      act(() => {
        useMeetingStore.getState().handleStatusEvent(idleStatus({ meeting_id: null }));
      });
      await waitFor(() => expect(generateMeetingSummary).toHaveBeenCalledWith('mtg_welcome_1'));
      await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('done'));

      // 自动展示首次欢迎页（manualPreview 模式：不改写已持久化标记）
      expect(await screen.findByTestId('first-launch-welcome')).toBeInTheDocument();
      expect(screen.getByTestId('onboarding-later-btn')).toHaveTextContent('返回工作台');
      expect(useThemeStore.getState().onboardingDismissed).toBe(true);
      expect(useThemeStore.getState().tourSeenVersion).toBe('1.15.3');

      // 点击「返回工作台」看到干净的空会议页，不残留旧会议内容
      fireEvent.click(screen.getByTestId('onboarding-later-btn'));
      expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      expect(screen.queryByText('旧会议内容不应留在工作台')).not.toBeInTheDocument();
      expect(screen.getByTestId('meeting-timer')).toHaveTextContent('00:00:00');
      expect(screen.getByTestId('meeting-state-value')).toHaveTextContent('idle');

      // 再次结束（无自动纪要）回到欢迎页后，直接开始新会议会自动收起欢迎页
      const { api: api2 } = makeApi([], 'mtg_welcome_2');
      useConnectionStore.setState({ apiClient: api2 });
      act(() => {
        useMeetingStore.getState().handleStatusEvent({
          ...idleStatus(),
          state: 'listening',
          meeting_id: 'mtg_welcome_2',
          meeting_title: '新会议 2',
        });
      });
      fireEvent.click(screen.getByTestId('meeting-stop-btn'));
      fireEvent.click(screen.getByTestId('auto-summary-checkbox'));
      fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
      act(() => {
        useMeetingStore.getState().handleStatusEvent(idleStatus({ meeting_id: null }));
      });
      await waitFor(() => expect(useMeetingStore.getState().stopFlow.phase).toBe('done'));
      expect(await screen.findByTestId('first-launch-welcome')).toBeInTheDocument();

      act(() => {
        useMeetingStore.getState().handleStatusEvent({
          ...idleStatus(),
          state: 'listening',
          meeting_id: 'mtg_welcome_3',
          meeting_title: '新会议 3',
        });
      });
      expect(screen.queryByTestId('first-launch-welcome')).not.toBeInTheDocument();
      expect(useMeetingStore.getState().meetingId).toBe('mtg_welcome_3');
    } finally {
      initSpy.mockRestore();
    }
  });
});
