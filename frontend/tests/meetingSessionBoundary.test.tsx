// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { requestStartFromMainWindowEntry } from '../src/App';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { useStopMeetingConfirmation } from '../src/hooks/useStopMeetingConfirmation';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { MeetingState } from '../src/types/contract';

const state = useMeetingStore.getState;
const sendControl = vi.fn();

function status(id: string | null, mode: MeetingState = 'listening') {
  state().handleStatusEvent({
    meeting_id: id, meeting_title: id ? '会议' + id : null, state: mode,
    backend_ready: true, ws_connected: true, audio_levels: { mic: 0, loopback: 0 }, error: null,
  });
}

beforeEach(() => {
  localStorage.clear();
  sendControl.mockClear();
  useSettingsStore.getState().reset();
  state().reset();
  useMeetingStore.setState({ kbScopeInitialized: true, selectedKbIds: ['kb1'] });
  useConnectionStore.setState({
    apiClient: null, serverStatus: null, appStatus: null, connection: null,
    wsState: 'connected', lastWsError: null, sendControl,
  });
});

afterEach(() => {
  cleanup();
  state().reset();
});

describe('结束确认仅对打开时的会议生效', () => {
  it.each([
    ['main', 'meeting-stop-btn', 'stop-meeting-confirm-modal'],
    ['floating', 'floating-stop-btn', 'floating-stop-confirm-bar'],
  ] as const)('%s 无目标时禁用，暂停仍可确认，切会或回到 idle 自动关闭', (surface, button, modal) => {
    status(null);
    render(surface === 'main' ? <MeetingPage /> : <FloatingOverlayView />);
    expect(screen.getByTestId(button)).toBeDisabled();
    act(() => status('A'));
    fireEvent.click(screen.getByTestId(button));
    act(() => status('A', 'paused'));
    expect(screen.getByTestId(modal)).toBeInTheDocument();
    act(() => status('B'));
    expect(screen.queryByTestId(modal)).toBeNull();
    fireEvent.click(screen.getByTestId(button));
    expect(screen.getByTestId(modal)).toBeInTheDocument();
    act(() => status('B', 'idle'));
    expect(screen.queryByTestId(modal)).toBeNull();
    expect(sendControl).not.toHaveBeenCalled();
  });

  it.each(['main', 'floating'] as const)('%s 已排队的点击必须重验 ID 和代次，不能关闭新确认', (surface) => {
    status('A');
    const { result } = renderHook(() => useStopMeetingConfirmation(surface));
    act(() => result.current.setStopConfirmOpen(true));
    const staleClick = result.current.confirmStopMeeting;
    act(() => {
      useMeetingStore.setState({ activeMeetingId: 'B', meetingId: 'B' });
      expect(staleClick(sendControl)).toBe(false);
      useMeetingStore.setState({ activeMeetingId: 'A', meetingId: 'A', meetingEpoch: state().meetingEpoch + 1 });
      expect(staleClick(sendControl)).toBe(false);
    });
    expect(result.current.stopConfirmOpen).toBe(false);
    act(() => result.current.setStopConfirmOpen(true));
    act(() => { expect(staleClick(sendControl)).toBe(false); });
    expect(result.current.stopConfirmOpen).toBe(true);
    expect(sendControl).not.toHaveBeenCalled();
    act(() => { expect(result.current.confirmStopMeeting(sendControl)).toBe(true); });
    expect(sendControl).toHaveBeenCalledExactlyOnceWith('stop');
  });

  it.each(['main', 'floating'] as const)('%s 重连后先等权威会议状态，旧确认与托盘不能误停新会', (surface) => {
    state().handleConnectionOpened(1);
    status('A');
    const { result } = renderHook(() => useStopMeetingConfirmation(surface));
    act(() => result.current.setStopConfirmOpen(true));
    const staleClick = result.current.confirmStopMeeting;
    // Automatic reconnect can skip the 'disconnected' state entirely.
    act(() => state().handleConnectionOpened(2));
    expect(result.current.canRequestStop).toBe(false);
    expect(result.current.stopConfirmOpen).toBe(false);
    act(() => {
      expect(staleClick(sendControl)).toBe(false);
      result.current.setStopConfirmOpen(true);
      state().requestStopMeetingConfirmation();
      expect(state().confirmStopMeeting(sendControl)).toBe(false);
    });
    expect(state().stopConfirmation).toBeNull();
    act(() => status('B'));
    expect(result.current.canRequestStop).toBe(true);
    act(() => result.current.setStopConfirmOpen(true));
    act(() => { expect(staleClick(sendControl)).toBe(false); });
    expect(sendControl).not.toHaveBeenCalled();
    expect(result.current.stopConfirmOpen).toBe(true);
    act(() => state().handleConnectionLost());
    expect(result.current.stopConfirmOpen).toBe(false);
    expect(result.current.canRequestStop).toBe(false);
  });

  it('托盘请求在主窗挂载前已绑定会议，同 ID 再次进入也不能继承', () => {
    status('A');
    state().requestStopMeetingConfirmation();
    status(null, 'idle');
    status('A');
    render(<MeetingPage />);
    expect(screen.queryByTestId('stop-meeting-confirm-modal')).toBeNull();
    act(() => state().requestStopMeetingConfirmation());
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControl).toHaveBeenCalledExactlyOnceWith('stop');
  });
});

describe('下场会议主题独立于已结束会议', () => {
  const history = {
    getCurrentMeeting: async () => ({ meeting: { id: 'A', title: '会议A', status: 'ended', kb_ids: ['kb1'] } }),
  } as unknown as LocalCoreApiClient;

  it.each(['main', 'global'] as const)('%s 回读 A 后新会默认不发标题，仍可手动填写', async (entry) => {
    await state().hydrateCurrentMeeting(history);
    render(<MeetingPage />);
    const input = screen.getByLabelText('新会议主题');
    expect(input).toHaveValue('');
    if (entry === 'main') fireEvent.click(screen.getByTestId('meeting-start-btn'));
    else act(() => { expect(requestStartFromMainWindowEntry().allowed).toBe(true); });
    fireEvent.click(screen.getByTestId('confirm-privacy-consent'));
    expect(sendControl).toHaveBeenCalledExactlyOnceWith('start', { kb_ids: ['kb1'], mic_enabled: true });
    expect(state().meetingTitle).toBe('会议A');
  });

  it('悬浮窗结束后主窗留有转写，空闲状态不复用旧标题，显式新标题仅发一次', () => {
    status('A');
    useMeetingStore.setState({ hydratedMeetingId: 'A', privacyConsentAccepted: true, utterances: [{
      utterance_id: 'u', meeting_id: 'A', speaker_id: 's', speaker_name: '甲', speaker_color: '#333',
      channel: 'loopback', text: 'A 的发言', start_ms: 0, end_ms: 20,
    }] });
    status(null, 'idle');
    render(<MeetingPage />);
    expect(screen.getByText('A 的发言')).toBeInTheDocument();
    const input = screen.getByLabelText('新会议主题');
    expect(input).toHaveValue('');
    fireEvent.change(input, { target: { value: '  新会主题  ' } });
    expect(state().meetingTitle).toBe('会议A');
    act(() => { requestStartFromMainWindowEntry(); });
    expect(sendControl).toHaveBeenCalledExactlyOnceWith('start', {
      meeting_title: '新会主题', kb_ids: ['kb1'], mic_enabled: true,
    });
    act(() => { status('B'); state().setMeetingTitle('不得覆盖'); });
    expect(state().meetingTitle).toBe('会议B');
    expect(screen.queryByLabelText('新会议主题')).toBeNull();
    act(() => status('B', 'idle'));
    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    expect(sendControl).toHaveBeenLastCalledWith('start', { kb_ids: ['kb1'], mic_enabled: true });
  });

  it('会前已输入的主题不被稍后返回的历史记录覆盖', async () => {
    render(<MeetingPage />);
    fireEvent.change(screen.getByLabelText(/会议主题/), { target: { value: '新主题' } });
    await act(async () => state().hydrateCurrentMeeting(history));
    expect(screen.getByLabelText('新会议主题')).toHaveValue('新主题');
    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    fireEvent.click(screen.getByTestId('confirm-privacy-consent'));
    expect(sendControl).toHaveBeenCalledExactlyOnceWith('start', {
      meeting_title: '新主题', kb_ids: ['kb1'], mic_enabled: true,
    });
  });
});
