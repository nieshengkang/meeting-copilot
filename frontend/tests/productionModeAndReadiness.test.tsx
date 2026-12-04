import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { BackendManager } from '../electron/backendManager';
import { OnboardingModal } from '../src/components/OnboardingModal';
import { TopStatusBar } from '../src/components/TopStatusBar';
import { HistoryPage } from '../src/pages/HistoryPage';
import { MeetingPage } from '../src/pages/MeetingPage';
import { SettingsPage } from '../src/pages/SettingsPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import {
  classifyMockStatus,
  evaluateLiveStartReadiness,
  useSettingsStore,
} from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS, type AppSettings } from '../src/types/contract';

function buildRealConfiguredSettings(): AppSettings {
  return {
    audio: {
      output_device_id: 'wasapi-loopback-16',
      input_device_id: 'wasapi-mic-15',
      mic_enabled: true,
      remote_diarization_enabled: true,
      diarization_match_threshold: 0.54,
      asr_max_sentence_silence_ms: 500,
    },
    asr: {
      provider: 'dashscope',
      app_id: '',
      engine: 'paraformer-realtime-v2',
      hotwords_enabled: true,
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
      provider: 'qwen',
      base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
      model: 'text-embedding-v4',
      has_api_key: true,
    },
    explain: {
      verbosity: 'standard',
      explain_self: false,
      pause_seconds: 2.0,
      max_chars: 150,
      max_seconds: 45,
    },
    network: { ...DEFAULT_APP_SETTINGS.network },
  };
}

describe('Production mode UI guards, pre-start readiness & granular mock badges', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      appStatus: {
        backendReady: true,
        backendState: 'ready',
        mode: 'managed',
        runtimeProfile: 'production',
        version: '1.2.1',
        dataDir: 'C:\\AppData\\Meeting Copilot\\data',
        encryptionAvailable: true,
        lastSecretSyncAt: Date.now(),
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
        asr_provider: 'dashscope',
        output_device_id: 'wasapi-loopback-16',
        output_device_name: '扬声器 (Realtek Audio) [Loopback]',
        source_mode: 'live',
        is_mock: false,
        audio_levels: { loopback: 0.36, mic: 0.12 },
        asr_status: { loopback: 'idle', mic: 'idle' },
        error: null,
      },
      lastWsError: null,
      apiClient: null,
    });
  });

  it('propagates runtimeProfile=production from BackendManager to connection info', () => {
    const manager = new BackendManager({
      dataDir: 'C:\\temp\\mc-prod',
      runtimeProfile: 'production',
    });
    expect(manager.getConnectionInfo().runtimeProfile).toBe('production');
  });

  it('hides demo preset & mock provider options in SettingsPage and OnboardingModal under production', () => {
    useSettingsStore.setState({
      settings: buildRealConfiguredSettings(),
      hasLoadedSettings: true,
    });

    render(<SettingsPage />);

    // Provider Hub: Tencent+DeepSeek and Ollama presets exist, but Mock preset is hidden
    expect(screen.getByTestId('provider-preset-tencent-deepseek')).toBeInTheDocument();
    expect(screen.getByTestId('provider-preset-ollama')).toBeInTheDocument();
    expect(screen.queryByTestId('provider-preset-mock')).not.toBeInTheDocument();

    // Switch to Advanced mode -> no "+ Mock（模拟）" button & DashScope engine is constrained select
    fireEvent.click(screen.getByTestId('settings-advanced-mode-toggle'));
    expect(screen.queryByRole('button', { name: /Mock（模拟）/ })).not.toBeInTheDocument();

    const engineSelect = document.getElementById('asr-engine') as HTMLSelectElement;
    expect(engineSelect.tagName).toBe('SELECT');
    const optionValues = Array.from(engineSelect.options).map((o) => o.value);
    expect(optionValues).toEqual([
      'paraformer-realtime-v2',
      'fun-asr-realtime',
      'qwen3-asr-flash-realtime',
    ]);

    // OnboardingModal hides "先用演示模式体验" when isProduction=true
    render(
      <OnboardingModal
        open
        isProduction
        onConfigureModels={vi.fn()}
        onUseDemoMode={vi.fn()}
        onDismiss={vi.fn()}
      />,
    );
    expect(screen.queryByTestId('onboarding-demo-btn')).not.toBeInTheDocument();
    expect(screen.getByTestId('onboarding-later-btn')).toBeInTheDocument();
  });

  it('distinguishes meeting_mock, asr_mock, and llm_or_embed_mock instead of a single ambiguous badge', () => {
    const real = buildRealConfiguredSettings();

    // 1. All real & live -> none
    expect(
      classifyMockStatus({
        settings: real,
        meetingId: 'mtg_live',
        meetingState: 'listening',
        meetingSourceMode: 'live',
        meetingIsMock: false,
        runtimeProfile: 'production',
      }).kind,
    ).toBe('none');

    // 2. Historical mock meeting -> meeting_mock ("演示模式数据")
    const mtgMock = classifyMockStatus({
      settings: real,
      meetingId: 'mtg_old_demo',
      meetingState: 'idle',
      meetingSourceMode: 'mock',
      meetingIsMock: true,
      runtimeProfile: 'production',
    });
    expect(mtgMock.kind).toBe('meeting_mock');
    expect(mtgMock.label).toBe('演示模式数据');

    // 3. ASR mock -> asr_mock
    const asrMock = classifyMockStatus({
      settings: DEFAULT_APP_SETTINGS,
      runtimeProfile: 'production',
    });
    expect(asrMock.kind).toBe('asr_mock');
    expect(asrMock.label).toBe('语音识别待配置');

    // 4. Real ASR, only Embedding is mock -> llm_or_embed_mock
    const partialSettings: AppSettings = {
      ...real,
      embedding: { provider: 'mock', base_url: '', model: 'mock-embed', has_api_key: false },
    };
    const partial = classifyMockStatus({
      settings: partialSettings,
      runtimeProfile: 'development',
    });
    expect(partial.kind).toBe('llm_or_embed_mock');
    expect(partial.label).toBe('部分模拟（仅向量）');

    // TopStatusBar hides badge completely when all providers are real and meeting is live
    useSettingsStore.setState({ settings: real });
    useMeetingStore.setState({
      meetingId: null,
      sourceMode: 'live',
      isMock: false,
    });
    render(<TopStatusBar activeTab="meeting" />);
    expect(screen.queryByTestId('top-mock-badge')).not.toBeInTheDocument();
  });

  it('disables start button with actionable reason when pre-checks fail, and sends source_mode="live" when ready', () => {
    const sendControlSpy = vi.fn();
    useConnectionStore.setState({ sendControl: sendControlSpy });

    // Unconfigured default settings in production -> Start disabled + banner displayed
    useSettingsStore.setState({
      settings: DEFAULT_APP_SETTINGS,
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

    const { unmount } = render(<MeetingPage onNavigateToSettings={vi.fn()} />);
    expect(screen.getByTestId('meeting-start-btn')).toBeDisabled();
    expect(screen.getByTestId('meeting-start-readiness-banner')).toHaveTextContent(
      '尚未配置真实语音识别服务',
    );
    expect(screen.getByTestId('telemetry-audio-backend')).toHaveTextContent('WASAPI');
    unmount();

    // Disconnected output device check
    const badDeviceCheck = evaluateLiveStartReadiness({
      isConnected: true,
      runtimeProfile: 'production',
      realAudioCapture: true,
      settings: {
        ...buildRealConfiguredSettings(),
        audio: {
          output_device_id: 'wasapi-loopback-missing',
          input_device_id: 'wasapi-mic-15',
          mic_enabled: true,
          remote_diarization_enabled: true,
          diarization_match_threshold: 0.54,
          asr_max_sentence_silence_ms: 500,
        },
      },
      audioDevices: useSettingsStore.getState().audioDevices,
      serverAudioBackend: 'wasapi',
      micEnabled: true,
    });
    expect(badDeviceCheck.ready).toBe(false);
    expect(badDeviceCheck.code).toBe('AUDIO_DEVICE_UNAVAILABLE');

    // Fully configured real providers + valid WASAPI devices -> enabled & sends source_mode: 'live'
    useSettingsStore.setState({ settings: buildRealConfiguredSettings() });
    useMeetingStore.setState({
      privacyConsentAccepted: true,
      audioLevels: { loopback: 0.42, mic: 0.1 },
      asrStatus: { loopback: 'connected', mic: 'connected' },
    });

    render(<MeetingPage />);
    const startBtn = screen.getByTestId('meeting-start-btn');
    expect(startBtn).not.toBeDisabled();
    expect(screen.getByTestId('telemetry-asr-provider')).toHaveTextContent(
      '百炼 (paraformer-realtime-v2)',
    );
    expect(screen.getByTestId('telemetry-output-device')).toHaveTextContent(
      '扬声器 (Realtek Audio) [Loopback]',
    );
    expect(screen.getByTestId('telemetry-loopback-level')).toHaveTextContent('42%');
    expect(screen.getByTestId('telemetry-asr-status')).toHaveTextContent(
      '他人 已连接 / 我 已连接',
    );

    fireEvent.click(startBtn);
    expect(sendControlSpy).toHaveBeenCalledWith(
      'start',
      expect.objectContaining({
        source_mode: 'live',
        mic_enabled: true,
      }),
    );
  });

  it('retains historical mock meetings in HistoryPage and explicitly labels them 演示模式数据', async () => {
    const fakeApi = {
      listMeetings: vi.fn(async () => ({
        total: 1,
        items: [
          {
            id: 'mtg_hist_mock_1',
            title: '早期演示评审记录',
            status: 'ended',
            source_mode: 'mock',
            started_at: '2026-11-24T10:00:00Z',
            ended_at: '2026-11-24T10:15:00Z',
            duration_s: 900,
            speaker_count: 2,
            utterance_count: 6,
            has_summary: false,
          },
        ],
      })),
      getMeetingUtterances: vi.fn(async () => []),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: vi.fn(async () => {
        throw new Error('404');
      }),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: fakeApi });
    render(<HistoryPage initialMeetingId="mtg_hist_mock_1" />);

    await waitFor(() => {
      expect(screen.getByTestId('history-mock-badge-mtg_hist_mock_1')).toHaveTextContent(
        '演示模式数据',
      );
    });
  });
});
