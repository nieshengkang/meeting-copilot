// M21-FE-001 — 所有实时监听入口统一授权（Wave 21 工作组 B）
// 覆盖：四入口首次触发的统一同意门、取消/关闭、未就绪、主窗口不可达、并发去重、
// 不持久化同意、主窗选择/麦克风/标题一致、未初始化与明确清空的区分。
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import {
  handleStartIntentFromMainWindow,
  requestStartFromMainWindowEntry,
} from '../src/App';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { MeetingPage } from '../src/pages/MeetingPage';
import { useConnectionStore } from '../src/stores/connectionStore';
import {
  START_INTENT_STORAGE_KEY,
  issueStartIntent,
  useMeetingStore,
} from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS, type AppSettings } from '../src/types/contract';
import type { CopilotBridgeApi } from '../src/types/bridge';

const originalBridge = window.copilotBridge;

function setMeetingDefaults(overrides: Record<string, unknown> = {}) {
  const { meetingTitle = '季度评审会', ...rest } = overrides;
  useMeetingStore.setState({
    meetingState: 'idle',
    micEnabled: true,
    selectedKbIds: ['kb_a'],
    kbScopeInitialized: true,
    privacyConsentAccepted: false,
    privacyModalOpen: false,
    pendingStartOptions: null,
    startRequestPending: false,
    ...rest,
  });
  // Simulate the preparation page input, independently of any restored meeting title.
  useMeetingStore.getState().setMeetingTitle(String(meetingTitle));
}

function installFloatingBridge() {
  const setFloatingWindowOptions = vi.fn(async () => ({
    open: false,
    opacity: 0.92,
    alwaysOnTop: true,
  }));
  window.copilotBridge = {
    setFloatingWindowOptions,
  } as unknown as CopilotBridgeApi;
  return setFloatingWindowOptions;
}

function buildRealSettings(): AppSettings {
  return {
    ...DEFAULT_APP_SETTINGS,
    audio: {
      ...DEFAULT_APP_SETTINGS.audio,
      output_device_id: 'wasapi-loopback-16',
      input_device_id: 'wasapi-mic-15',
      mic_enabled: true,
    },
    asr: {
      ...DEFAULT_APP_SETTINGS.asr,
      provider: 'dashscope',
      engine: 'paraformer-realtime-v2',
      has_credentials: true,
    },
    llm: {
      primary_profile_id: 'qwen-1',
      fallback_profile_id: null,
      profiles: [
        {
          id: 'qwen-1',
          name: '通义千问 Plus',
          provider: 'qwen',
          base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
          model: 'qwen-plus',
          has_api_key: true,
        },
      ],
    },
    embedding: {
      ...DEFAULT_APP_SETTINGS.embedding,
      provider: 'qwen',
      has_api_key: true,
    },
  };
}

function setProductionReady() {
  useConnectionStore.setState({
    wsState: 'connected',
    appStatus: {
      backendReady: true,
      backendState: 'ready',
      mode: 'managed',
      runtimeProfile: 'production',
      version: '1.12.2',
      dataDir: 'C:\\data',
      encryptionAvailable: true,
      lastSecretSyncAt: null,
      lastSecretSyncError: null,
      error: null,
    },
    serverStatus: {
      state: 'idle',
      backend_ready: true,
      ws_connected: true,
      runtime_profile: 'production',
      real_audio_capture: true,
      audio_backend: 'wasapi',
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
    },
  });
  useSettingsStore.setState({
    settings: buildRealSettings(),
    audioDevices: {
      backend: 'wasapi',
      is_mock: false,
      outputs: [
        {
          id: 'wasapi-loopback-16',
          name: '扬声器 (Realtek Audio) [Loopback]',
          is_default: false,
          is_loopback: true,
          sample_rate: 48000,
          channels: 2,
        },
      ],
      inputs: [
        {
          id: 'wasapi-mic-15',
          name: '麦克风 (Realtek Audio)',
          is_default: false,
          is_loopback: false,
          sample_rate: 48000,
          channels: 2,
        },
      ],
    },
  });
}

beforeEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
  useSettingsStore.getState().reset();
  useMeetingStore.getState().reset();
  useConnectionStore.setState({
    bridgeAvailable: true,
    wsState: 'connected',
    serverStatus: null,
    appStatus: null,
    connection: null,
    lastWsError: null,
    eventLog: [],
    apiClient: null,
    sendControl: vi.fn(),
  });
  setMeetingDefaults();
});

afterEach(() => {
  window.copilotBridge = originalBridge;
  vi.useRealTimers();
});

describe('M21-FE-001 所有实时监听入口统一授权', () => {
  it.each(['main', 'floating', 'tray', 'shortcut'] as const)(
    'AC-1 首次从 %s 入口触发：确认前 start=0，确认后只发一次 start',
    (entry) => {
      const sendControl = vi.fn();
      useConnectionStore.setState({ sendControl });

      if (entry === 'main') {
        render(<MeetingPage />);
        fireEvent.click(screen.getByTestId('meeting-start-btn'));
      } else if (entry === 'floating') {
        installFloatingBridge();
        render(<FloatingOverlayView />);
        fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
        expect(sendControl).not.toHaveBeenCalled();
        const raw = localStorage.getItem(START_INTENT_STORAGE_KEY);
        expect(raw).toBeTruthy();
        act(() => {
          handleStartIntentFromMainWindow(raw);
        });
      } else {
        // tray 菜单与全局快捷键在 Electron 主进程都走 sendGlobalActionToRenderers
        // ('toggle-recording') → App 的同一主窗口入口 requestStartFromMainWindowEntry。
        act(() => {
          const result = requestStartFromMainWindowEntry();
          expect(result.allowed).toBe(true);
        });
      }

      expect(sendControl).not.toHaveBeenCalled();
      expect(useMeetingStore.getState().privacyModalOpen).toBe(true);

      if (entry === 'main') {
        fireEvent.click(screen.getByTestId('confirm-privacy-consent'));
      } else if (entry === 'floating') {
        act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
      } else {
        act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
      }
      expect(sendControl).toHaveBeenCalledTimes(1);
      expect(sendControl).toHaveBeenCalledWith('start', {
        meeting_title: '季度评审会',
        mic_enabled: true,
        kb_ids: ['kb_a'],
      });
    },
  );

  it('AC-1 取消 / 关闭隐私弹窗：start=0 且同意不落状态', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    const modal = screen.getByTestId('privacy-consent-modal');
    fireEvent.click(within(modal).getByRole('button', { name: '取消' }));
    expect(screen.queryByTestId('privacy-consent-modal')).not.toBeInTheDocument();
    expect(sendControl).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().privacyConsentAccepted).toBe(false);
    expect(useMeetingStore.getState().pendingStartOptions).toBeNull();

    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    const modal2 = screen.getByTestId('privacy-consent-modal');
    fireEvent.click(within(modal2).getByLabelText('关闭弹窗'));
    expect(screen.queryByTestId('privacy-consent-modal')).not.toBeInTheDocument();
    expect(sendControl).not.toHaveBeenCalled();

    // Esc 同样只是取消，不会 start
    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('privacy-consent-modal')).not.toBeInTheDocument();
    expect(sendControl).not.toHaveBeenCalled();
  });

  it('AC-1 未就绪（WS 断线）：主窗按钮禁用、统一入口拒绝、start=0', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl, wsState: 'disconnected' });
    render(<MeetingPage />);
    const btn = screen.getByTestId('meeting-start-btn');
    expect(btn).toBeDisabled();
    fireEvent.click(btn);
    expect(sendControl).not.toHaveBeenCalled();

    const result = requestStartFromMainWindowEntry();
    expect(result.allowed).toBe(false);
    expect(result.reason).toContain('正在连接');
    expect(useMeetingStore.getState().privacyModalOpen).toBe(false);
    expect(sendControl).not.toHaveBeenCalled();
  });

  it('AC-1 主窗口不可达：悬浮窗拒绝并提示，不发出 start', async () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    const errSpy = vi.spyOn(toast, 'error').mockImplementation(() => '' as never);
    delete (window as unknown as { copilotBridge?: CopilotBridgeApi }).copilotBridge;
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
    expect(errSpy).toHaveBeenCalled();
    expect(sendControl).not.toHaveBeenCalled();
    expect(localStorage.getItem(START_INTENT_STORAGE_KEY)).toBeNull();

    // setFloatingWindowOptions 抛错也走拒绝提示并清理一次性意图
    window.copilotBridge = {
      setFloatingWindowOptions: vi.fn(async () => {
        throw new Error('主窗口已销毁');
      }),
    } as unknown as CopilotBridgeApi;
    fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
    expect(sendControl).not.toHaveBeenCalled();
    await waitFor(() => {
      expect(localStorage.getItem(START_INTENT_STORAGE_KEY)).toBeNull();
    });
  });

  it('AC-2 同一会话双击 / 两个窗口同时申请：最多确认一次、只发一次 start', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    render(<MeetingPage />);

    // 双击开始：只弹一个确认框
    const startBtn = screen.getByTestId('meeting-start-btn');
    fireEvent.click(startBtn);
    fireEvent.click(startBtn);
    expect(screen.getAllByTestId('privacy-consent-modal')).toHaveLength(1);
    expect(sendControl).not.toHaveBeenCalled();

    // 同时另一个窗口（悬浮窗）的申请到达：不得覆盖 pending、不得加开第二个确认
    const intent = issueStartIntent('floating');
    expect(intent).not.toBeNull();
    act(() => {
      handleStartIntentFromMainWindow(JSON.stringify(intent));
    });
    expect(screen.getAllByTestId('privacy-consent-modal')).toHaveLength(1);

    // 双击确认：只发一次 start（第二次 confirm 在 modal 已关时被忽略）
    const confirmBtn = screen.getByTestId('confirm-privacy-consent');
    fireEvent.click(confirmBtn);
    act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
    expect(sendControl).toHaveBeenCalledTimes(1);
  });

  it('AC-2 生产不降级：production 就绪时仍显式 source_mode=live；未就绪则拒绝', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    useMeetingStore.setState({ privacyConsentAccepted: true });

    setProductionReady();
    const ok = requestStartFromMainWindowEntry();
    expect(ok.allowed).toBe(true);
    expect(sendControl).toHaveBeenCalledWith(
      'start',
      expect.objectContaining({ source_mode: 'live', mic_enabled: true }),
    );
    expect(sendControl).toHaveBeenCalledTimes(1);

    // production 未就绪（关掉真实音频采集）→ 拒绝，不放过 start
    useMeetingStore.setState({ privacyConsentAccepted: false });
    useConnectionStore.setState({
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        runtime_profile: 'production',
        real_audio_capture: false,
        audio_backend: 'wasapi',
        audio_levels: { loopback: 0, mic: 0 },
        error: null,
      },
    });
    const blocked = requestStartFromMainWindowEntry();
    expect(blocked.allowed).toBe(false);
    expect(blocked.reason).toContain('REAL_CAPTURE_DISABLED');
    expect(sendControl).toHaveBeenCalledTimes(1);
    expect(useMeetingStore.getState().privacyModalOpen).toBe(false);
  });

  it('AC-2 重启不继承同意：内存同意 reset 后回到首次弹窗', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    setMeetingDefaults();
    useMeetingStore.getState().requestStartListening(sendControl);
    act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
    expect(useMeetingStore.getState().privacyConsentAccepted).toBe(true);
    expect(sendControl).toHaveBeenCalledTimes(1);

    // simulated restart: store reset (new app session), localStorage remains
    useMeetingStore.getState().reset();
    setMeetingDefaults();
    expect(useMeetingStore.getState().privacyConsentAccepted).toBe(false);
    const again = useMeetingStore.getState().requestStartListening(sendControl);
    expect(again).toBe(false);
    expect(useMeetingStore.getState().privacyModalOpen).toBe(true);
    expect(sendControl).toHaveBeenCalledTimes(1);
    expect(JSON.stringify(localStorage)).not.toContain('privacyConsent');
  });

  it('AC-3 主窗仅选库 A：悬浮窗入口也只用 A；麦克风、标题保持一致', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    setMeetingDefaults({
      selectedKbIds: ['kb_a'],
      kbScopeInitialized: true,
      meetingTitle: '价格评审',
      micEnabled: false,
    });
    installFloatingBridge();
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
    const raw = localStorage.getItem(START_INTENT_STORAGE_KEY);
    act(() => {
      handleStartIntentFromMainWindow(raw);
    });
    expect(useMeetingStore.getState().privacyModalOpen).toBe(true);
    act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
    expect(sendControl).toHaveBeenCalledWith('start', {
      meeting_title: '价格评审',
      mic_enabled: false,
      kb_ids: ['kb_a'],
    });
  });

  it('AC-3 明确清空才按全部启用库；未初始化被拒绝（不冒充全库）', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });

    // 明确清空：kbScopeInitialized=true + selectedKbIds=[] → 合法全库语义（不带 kb_ids）
    setMeetingDefaults({ selectedKbIds: [], kbScopeInitialized: true });
    useMeetingStore.getState().requestStartListening(sendControl);
    act(() => {
          useMeetingStore.getState().confirmPrivacyConsent(sendControl);
        });
    expect(sendControl).toHaveBeenCalledTimes(1);
    expect(sendControl.mock.calls[0][1]).not.toHaveProperty('kb_ids');

    // 未初始化：kbScopeInitialized=false + [] → 拒绝，不进入全库语义
    useMeetingStore.getState().reset();
    setMeetingDefaults({ selectedKbIds: [], kbScopeInitialized: false });
    const blocked = requestStartFromMainWindowEntry();
    expect(blocked.allowed).toBe(false);
    expect(blocked.reason).toContain('未初始化');
    expect(useMeetingStore.getState().privacyModalOpen).toBe(false);
    expect(sendControl).toHaveBeenCalledTimes(1);
  });

  it('主窗隐藏 / 焦点恢复：悬浮窗先调用现有窗口动作 open:false 唤回主窗再转交确认', () => {
    const sendControl = vi.fn();
    useConnectionStore.setState({ sendControl });
    const setFloatingWindowOptions = installFloatingBridge();
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-toggle-listen-btn'));
    // main.ts 的 setFloatingWindowOptions({open:false}) 内建 focusMainWindow()（现有窗口动作）
    expect(setFloatingWindowOptions).toHaveBeenCalledWith({ open: false });
    expect(sendControl).not.toHaveBeenCalled();
    const raw = localStorage.getItem(START_INTENT_STORAGE_KEY);
    act(() => {
      handleStartIntentFromMainWindow(raw);
    });
    expect(useMeetingStore.getState().privacyModalOpen).toBe(true);
  });
});
