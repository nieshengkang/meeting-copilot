import { within } from '@testing-library/react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';

describe('MeetingPage (M3 three-column realtime transcript & controls)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0.0, mic: 0.0 },
        error: null,
      },
      heartbeatLatencyMs: 12,
      lastWsError: null,
      eventLog: [],
      apiClient: null,
    });
  });

  it('only prompts for an empty real output inventory after a user check, and refreshes without recording', async () => {
    const onCheckAudio = vi.fn();
    const sendControl = vi.fn();
    const empty = { outputs: [], inputs: [], backend: 'wasapi', is_mock: false };
    const getAudioDevices = vi.fn().mockResolvedValue({
      ...empty, outputs: [{ id: 'speaker', name: '扬声器', is_default: true }],
    });
    useSettingsStore.setState({ hasLoadedSettings: true, audioDevices: empty });
    useConnectionStore.setState({ sendControl, apiClient: { getAudioDevices } as unknown as LocalCoreApiClient });
    render(<MeetingPage onCheckAudio={onCheckAudio} />);
    expect(screen.queryByTestId('meeting-audio-check-modal')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('readiness-check-output-btn'));
    expect(screen.getByTestId('meeting-audio-check-modal')).toHaveTextContent('未检测到系统输出设备');
    fireEvent.click(screen.getByTestId('meeting-audio-recheck-btn'));
    await waitFor(() => expect(screen.queryByTestId('meeting-audio-check-modal')).not.toBeInTheDocument());
    expect(getAudioDevices).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTestId('readiness-check-output-btn'));
    expect(onCheckAudio).toHaveBeenCalledTimes(1);
    expect(sendControl).not.toHaveBeenCalled();
  });

  it('shows preparation before the three-column layout and gates first start behind privacy compliance modal', () => {
    const sendControlSpy = vi.fn();
    useConnectionStore.setState({ sendControl: sendControlSpy });

    render(<MeetingPage />);

    // Keep the workspace out of the preparation flow until start succeeds.
    expect(screen.getByTestId('meeting-state-value')).toHaveTextContent('idle');
    expect(screen.getByTestId('meeting-timer')).toHaveTextContent('00:00:00');
    expect(screen.getByText('准备开会了吗？')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '会前选项' }));
    expect(screen.queryByTestId('meeting-resizable-group')).not.toBeInTheDocument();

    // Enter meeting topic and click top-bar Start -> privacy modal appears, start NOT yet sent
    fireEvent.change(screen.getByLabelText(/主题/), {
      target: { value: '会员积分 V3 评审' },
    });
    fireEvent.click(screen.getByTestId('meeting-start-btn'));

    expect(screen.getByTestId('privacy-consent-modal')).toBeInTheDocument();
    expect(screen.getByTestId('privacy-consent-data-scope')).toBeInTheDocument();
    expect(screen.getByText(/本地保存不等于本地处理/)).toBeInTheDocument();
    expect(within(screen.getByTestId('privacy-consent-modal')).getByText(/默认不保存原始音频/)).toBeInTheDocument();
    expect(sendControlSpy).not.toHaveBeenCalled();

    // Confirm privacy modal -> emits start with topic & mic_enabled
    fireEvent.click(screen.getByTestId('confirm-privacy-consent'));
    expect(screen.queryByTestId('privacy-consent-modal')).not.toBeInTheDocument();
    expect(sendControlSpy).toHaveBeenCalledWith('start', {
      meeting_title: '会员积分 V3 评审',
      mic_enabled: true,
    });
  });

  it('supports pause, resume, stop confirm, toggle_mic and disables controls when WS is disconnected', () => {
    const sendControlSpy = vi.fn();
    useConnectionStore.setState({ sendControl: sendControlSpy });
    useMeetingStore.setState({
      meetingState: 'listening',
      meetingId: 'mtg_controls',
      activeMeetingId: 'mtg_controls',
      micEnabled: true,
      elapsedMs: 12_000,
    });

    const { rerender } = render(<MeetingPage />);

    expect(screen.getByTestId('m4-explain-placeholder')).toBeInTheDocument();
    expect(screen.getByTestId('m4-ask-placeholder')).toBeInTheDocument();
    expect(screen.getByTestId('bottom-ask-placeholder')).toBeInTheDocument();
    expect(screen.getByTestId('meeting-state-value')).toHaveTextContent('listening');
    fireEvent.click(screen.getByTestId('meeting-mic-toggle-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('toggle_mic', { mic_enabled: false });

    fireEvent.click(screen.getByTestId('meeting-pause-resume-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('pause');

    // Switch to paused -> resume & stop visible directly in top bar
    act(() => {
      useMeetingStore.setState({ meetingState: 'paused' });
    });
    rerender(<MeetingPage />);
    fireEvent.click(screen.getByTestId('meeting-pause-resume-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('resume');

    // Stop requires confirmation (does NOT stop until confirmed)
    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();
    expect(sendControlSpy).not.toHaveBeenCalledWith('stop');
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('stop');

    // Disconnected WS disables lifecycle buttons
    act(() => {
      useConnectionStore.setState({ wsState: 'disconnected' });
      useMeetingStore.setState({ meetingState: 'idle' });
    });
    rerender(<MeetingPage />);
    expect(screen.getByTestId('meeting-start-btn')).toBeDisabled();
  });

  it('renders dual-channel audio meters, 60s silence warning banner, and MockModeBadge', () => {
    useMeetingStore.setState({
      meetingState: 'listening',
      elapsedMs: 201_000,
      audioLevels: { loopback: 0.68, mic: 0.25 },
      micEnabled: true,
      silenceWarning: true,
      isMock: true,
      sourceMode: 'mock',
    });

    render(<MeetingPage />);

    expect(screen.getByTestId('audio-level-loopback')).toHaveAttribute(
      'aria-valuenow',
      '68',
    );
    expect(screen.getByTestId('audio-level-mic')).toHaveAttribute('aria-valuenow', '25');
    expect(screen.getByTestId('silence-warning-banner')).toHaveTextContent(
      '未检测到声音，请确认腾讯会议的扬声器是否为当前设备',
    );
    expect(screen.getByTestId('mock-mode-badge')).toBeInTheDocument();
  });

  it('renders final & partial transcripts, supports inline speaker rename, and shows scroll-to-latest on manual scroll up', async () => {
    const renameSpeakerSpy = vi.fn(async () => ({
      id: 'spk_other',
      name: '产品-张三',
      color: '#2563eb',
    }));
    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      renameSpeaker: renameSpeakerSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });
    useMeetingStore.setState({
      meetingId: 'mtg_live_1',
      meetingState: 'listening',
      utterances: [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_live_1',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '这次积分过期改成滚动12个月。',
          start_ms: 201_000,
          end_ms: 205_000,
          is_mock: true,
        },
      ],
      partialsByChannel: {
        loopback: {
          meeting_id: 'mtg_live_1',
          channel: 'loopback',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          text: '商城那边抵扣口径不变',
          start_ms: 206_000,
          is_mock: true,
        },
      },
    });

    render(<MeetingPage />);

    // Final transcript formatted cleanly as MM:SS (Figma Screen A)
    expect(screen.getByText('03:21')).toBeInTheDocument();
    expect(screen.getByText('这次积分过期改成滚动12个月。')).toBeInTheDocument();

    // Gray italic partial transcript
    const partialEl = screen.getByTestId('transcript-partial-loopback');
    expect(partialEl).toHaveTextContent('商城那边抵扣口径不变');

    // Inline speaker rename
    fireEvent.click(screen.getByRole('button', { name: /他人：/ }));
    const renameInput = screen.getByTestId('speaker-rename-input');
    fireEvent.change(renameInput, { target: { value: '产品-张三' } });
    fireEvent.click(screen.getByTestId('speaker-rename-save'));

    await waitFor(() => {
      expect(renameSpeakerSpy).toHaveBeenCalledWith('spk_other', '产品-张三');
    });
    expect(screen.getByRole('button', { name: /产品-张三：/ })).toBeInTheDocument();

    // Manual scroll-up pauses auto-scroll and shows "回到最新" floating button
    const scrollContainer = screen.getByTestId('transcript-scroll-container');
    Object.defineProperty(scrollContainer, 'scrollHeight', {
      configurable: true,
      value: 1000,
    });
    Object.defineProperty(scrollContainer, 'clientHeight', {
      configurable: true,
      value: 300,
    });
    Object.defineProperty(scrollContainer, 'scrollTop', {
      configurable: true,
      writable: true,
      value: 200,
    });

    fireEvent.scroll(scrollContainer);
    const jumpBtn = screen.getByTestId('scroll-to-latest-btn');
    expect(jumpBtn).toHaveTextContent('回到最新');

    fireEvent.click(jumpBtn);
    expect(scrollContainer.scrollTop).toBe(1000);
    expect(screen.queryByTestId('scroll-to-latest-btn')).not.toBeInTheDocument();
  });

  it('uploads .json/.wav file via mock meeting replay modal and emits sonner toast notice + MockModeBadge', async () => {
    const toastSuccessSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-1');
    const startReplaySpy = vi.fn(async () => ({
      meeting_id: 'mtg_replay_42',
      source_mode: 'replay',
      is_mock: true,
      frame_count: 60,
      duration_ms: 2400,
    }));
    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      startReplayMeeting: startReplaySpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });
    // Set non-mock ASR provider to prove replay's is_mock triggers MockModeBadge
    useSettingsStore.getState().updateAsr({ provider: 'tencent' });

    render(<MeetingPage />);

    // Open replay modal from start split popover (demoted debug/demo entry)
    fireEvent.click(screen.getByTestId('meeting-start-more-btn'));
    fireEvent.click(await screen.findByTestId('meeting-replay-menu-item'));
    expect(screen.getByTestId('replay-upload-modal')).toBeInTheDocument();

    const fileInput = screen.getByTestId('replay-file-input');
    const mockScript = new File(['[{"text":"hello"}]'], 'review_demo.json', {
      type: 'application/json',
    });
    fireEvent.change(fileInput, { target: { files: [mockScript] } });
    fireEvent.click(screen.getByTestId('submit-replay-btn'));

    await waitFor(() => {
      expect(startReplaySpy).toHaveBeenCalledTimes(1);
    });

    await waitFor(() => {
      expect(toastSuccessSpy).toHaveBeenCalledWith(expect.stringContaining('mtg_replay_42'));
    });
    expect(screen.queryByTestId('replay-notice-banner')).not.toBeInTheDocument();
    expect(screen.getByTestId('mock-mode-badge')).toBeInTheDocument();
    toastSuccessSpy.mockRestore();
  });
});
