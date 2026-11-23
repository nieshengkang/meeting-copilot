import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { isFloatingWindowRoute } from '../src/App';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { Sidebar } from '../src/components/Sidebar';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { CopilotBridgeApi } from '../src/types/bridge';

describe('FloatingOverlayView & M4 Milestone Sidebar (AC-5 & AC-6)', () => {
  const originalBridge = window.copilotBridge;

  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
    });
  });

  afterEach(() => {
    window.copilotBridge = originalBridge;
  });

  it('recognizes ?window=floating route query parameter strictly and renders clean enterprise Sidebar without dev milestone tags', () => {
    expect(isFloatingWindowRoute('?window=floating')).toBe(true);
    expect(isFloatingWindowRoute('?tab=meeting&window=floating')).toBe(true);
    expect(isFloatingWindowRoute('?next=window=floating')).toBe(false);
    expect(isFloatingWindowRoute('')).toBe(false);

    render(<Sidebar activeTab="meeting" onSelectTab={() => undefined} />);
    expect(screen.getByTestId('nav-item-meeting')).toHaveTextContent('实时会议');
    expect(screen.getByTestId('nav-item-knowledge')).toHaveTextContent('知识库');
    expect(screen.getByTestId('nav-item-history')).toHaveTextContent('历史纪要');
    expect(screen.getByTestId('nav-item-usage')).toHaveTextContent('用量统计');
    expect(screen.getByTestId('nav-item-settings')).toHaveTextContent('系统设置');
    expect(screen.queryByText(/里程碑/)).not.toBeInTheDocument();
  });

  it('defaults to explain_only mode, toggles transcript_and_explain, adjusts opacity via copilotBridge, switches verbosity and returns to main window', async () => {
    const setFloatingWindowOptionsSpy = vi.fn(async (opts: { open?: boolean; opacity?: number }) => ({
      open: opts.open ?? true,
      opacity: opts.opacity ?? 0.92,
      alwaysOnTop: true,
    }));
    const getFloatingWindowStateSpy = vi.fn(async () => ({
      open: true,
      opacity: 0.9,
      alwaysOnTop: true,
    }));
    const sendControlSpy = vi.fn();

    window.copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(),
      saveSecrets: vi.fn(),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
      setFloatingWindowOptions: setFloatingWindowOptionsSpy,
      getFloatingWindowState: getFloatingWindowStateSpy,
      toggleFloatingWindow: vi.fn(),
    } satisfies CopilotBridgeApi;

    useConnectionStore.setState({ sendControl: sendControlSpy });
    useMeetingStore.setState({
      meetingId: 'mtg_float_1',
      hydratedMeetingId: 'mtg_float_1',
      meetingState: 'listening',
      elapsedMs: 65_000,
      isMock: true,
      utterances: [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_float_1',
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '积分改成滚动12个月失效。',
          start_ms: 1000,
          end_ms: 3000,
          is_mock: true,
        },
      ],
      segments: [
        {
          segment_id: 'seg_1',
          meeting_id: 'mtg_float_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          start_ms: 1000,
          end_ms: 3000,
          raw_text: '积分改成滚动12个月失效。',
          utterance_ids: ['utt_1'],
          is_merged: true,
          status: 'done',
          explanation: {
            segment_id: 'seg_1',
            verbosity: 'standard',
            sections: {
              talk: '每笔积分满12个月过期。',
              logic: '- 独立记录获取与过期时间',
              relation: '对比V2自然年清零为修改。',
              questions: '1. 老积分如何迁移？',
            },
            content_md: '',
            citations: [],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: true,
            latency_ms: 30,
            feedback: 0,
          },
        },
      ],
    });

    const onBackToMainSpy = vi.fn();
    render(<FloatingOverlayView onBackToMain={onBackToMainSpy} />);

    // 1. Default mode is "仅看解释" (explain_only) -> transcript section not shown initially
    expect(screen.getByTestId('floating-overlay-view')).toBeInTheDocument();
    expect(screen.queryByTestId('floating-transcript-section')).not.toBeInTheDocument();
    expect(screen.getByTestId('floating-segment-seg_1')).toHaveTextContent(
      '每笔积分满12个月过期。',
    );
    expect(screen.getByTestId('floating-segment-seg_1')).toHaveTextContent(
      '合并解释',
    );
    expect(screen.getByTestId('floating-segment-seg_1')).toHaveTextContent(
      '备用模型',
    );

    // 2. Switch to "转写+解释" mode -> transcript section appears
    fireEvent.click(screen.getByTestId('floating-mode-both'));
    expect(screen.getByTestId('floating-transcript-section')).toHaveTextContent(
      '积分改成滚动12个月失效。',
    );

    // 3. Switch verbosity to concise -> logic & relation hidden
    fireEvent.click(screen.getByTestId('floating-verbosity-concise'));
    expect(screen.getByTestId('floating-segment-seg_1')).toHaveTextContent(
      '🗣 他在说什么',
    );
    expect(screen.getByTestId('floating-segment-seg_1')).toHaveTextContent(
      '❓ 你可以问',
    );
    expect(screen.getByTestId('floating-segment-seg_1')).not.toHaveTextContent(
      '🧩 业务逻辑',
    );

    // 4. Adjust opacity slider (0.5 ~ 1.0)
    const slider = screen.getByTestId('floating-opacity-slider');
    fireEvent.change(slider, { target: { value: '0.75' } });
    expect(screen.getByTestId('floating-opacity-value')).toHaveTextContent('75%');
    await waitFor(() => {
      expect(setFloatingWindowOptionsSpy).toHaveBeenCalledWith({ opacity: 0.75 });
    });

    // 5. Pause listening button sends pause control
    fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('pause');

    // 6. Click "回到主窗口" button
    fireEvent.click(screen.getByTestId('floating-back-to-main-btn'));
    await waitFor(() => {
      expect(setFloatingWindowOptionsSpy).toHaveBeenCalledWith({ open: false });
    });
    expect(onBackToMainSpy).toHaveBeenCalledTimes(1);
  });
});
