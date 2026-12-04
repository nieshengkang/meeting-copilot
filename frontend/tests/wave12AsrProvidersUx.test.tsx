import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MeetingPage } from '../src/pages/MeetingPage';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { evaluateLiveStartReadiness, useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS, type AppSettings } from '../src/types/contract';

describe('Wave 12 Frontend UX: Volcengine Seed-ASR & DashScope Qwen3 Realtime (M12-FE-001)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ apiClient: null, bridgeAvailable: false });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    delete (window as { copilotBridge?: unknown }).copilotBridge;
  });

  it('configures Volcengine Seed-ASR APP ID, 3 engine tiers, and DPAPI Access Token via copilotBridge', async () => {
    let savedSettings: AppSettings = structuredClone(DEFAULT_APP_SETTINGS);
    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:41234',
      token: 'tok-w12',
    });

    vi.spyOn(apiClient, 'getSettings').mockImplementation(async () => structuredClone(savedSettings));
    vi.spyOn(apiClient, 'updateSettings').mockImplementation(async (next) => {
      savedSettings = {
        ...next,
        asr: { ...next.asr, has_credentials: savedSettings.asr.has_credentials },
        embedding: { ...next.embedding, has_api_key: savedSettings.embedding.has_api_key },
        llm: {
          ...next.llm,
          profiles: next.llm.profiles.map((p) => ({ ...p, has_api_key: true })),
        },
      };
      return structuredClone(savedSettings);
    });
    vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
      backend: 'wasapi',
      is_mock: false,
      outputs: [],
      inputs: [],
    });

    const saveSecretsMock = vi.fn().mockImplementation(async () => {
      savedSettings.asr.has_credentials = true;
      return {
        saved: true,
        synced: true,
        asr_configured: true,
        llm_key_count: 0,
        embedding_configured: false,
        proxy_configured: false,
      };
    });

    (window as { copilotBridge?: unknown }).copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn().mockResolvedValue({
        encryptionAvailable: true,
        asrConfigured: false,
        llmKeyProfileIds: [],
        embeddingConfigured: false,
        proxyPasswordConfigured: false,
      }),
      saveSecrets: saveSecretsMock,
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    useConnectionStore.setState({ apiClient, bridgeAvailable: true });
    render(<SettingsPage />);
    await waitFor(() => expect(apiClient.getSettings).toHaveBeenCalled());

    // Click quick Volcengine preset card -> switches to advanced mode + volcengine + seedasr_twopass
    fireEvent.click(screen.getByText('切换至豆包流式 ASR'));

    const engineSelect = await screen.findByTestId('asr-volcengine-engine-select') as HTMLSelectElement;
    expect(engineSelect.value).toBe('seedasr_twopass');
    expect(Array.from(engineSelect.options).map((o) => o.value)).toEqual([
      'seedasr_twopass',
      'seedasr_streaming',
      'bigmodel_twopass',
    ]);

    // New Doubao Speech console single-key mode: APP ID left empty + API Key saved -> ready in production
    const tokenInput = screen.getByTestId('asr-volcengine-token-input');
    fireEvent.change(tokenInput, { target: { value: 'volc-new-api-key-001' } });
    fireEvent.click(screen.getByRole('button', { name: '加密保存并同步' }));

    await waitFor(() =>
      expect(saveSecretsMock).toHaveBeenCalledWith({
        asr: {
          secret_id: '__volcengine_access_token__',
          secret_key: 'volc-new-api-key-001',
        },
      }),
    );

    // Legacy console dual-field mode: APP ID filled + Access Token saved
    const appIdInput = screen.getByTestId('asr-app-id-input') as HTMLInputElement;
    fireEvent.change(appIdInput, { target: { value: '2489012345' } });
    fireEvent.change(tokenInput, { target: { value: 'volc-access-token-xyz' } });
    fireEvent.click(screen.getByRole('button', { name: '加密保存并同步' }));

    await waitFor(() =>
      expect(saveSecretsMock).toHaveBeenCalledWith({
        asr: {
          secret_id: '2489012345',
          secret_key: 'volc-access-token-xyz',
        },
      }),
    );

    // Switch to DashScope and verify qwen3-asr-flash-realtime is selectable
    const providerSelect = screen.getByLabelText('ASR 服务商') as HTMLSelectElement;
    fireEvent.change(providerSelect, { target: { value: 'dashscope' } });
    const dashEngineSelect = screen.getByLabelText('识别引擎模型') as HTMLSelectElement;
    fireEvent.change(dashEngineSelect, { target: { value: 'qwen3-asr-flash-realtime' } });
    expect(dashEngineSelect.value).toBe('qwen3-asr-flash-realtime');
  }, 15000);

  it('allows Volcengine new-console X-Api-Key mode without APP ID in production readiness and displays telemetry badge', () => {
    const baseSettings: AppSettings = {
      ...structuredClone(DEFAULT_APP_SETTINGS),
      asr: {
        provider: 'volcengine',
        app_id: '',
        engine: 'seedasr_twopass',
        hotwords_enabled: true,
        has_credentials: false,
      },
      llm: {
        primary_profile_id: 'qwen-1',
        fallback_profile_id: null,
        profiles: [
          {
            id: 'qwen-1',
            name: '通义千问',
            provider: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-plus',
            has_api_key: true,
          },
        ],
      },
    };

    const missingCreds = evaluateLiveStartReadiness({
      isConnected: true,
      runtimeProfile: 'production',
      realAudioCapture: true,
      settings: baseSettings,
      audioDevices: { backend: 'wasapi', is_mock: false, outputs: [], inputs: [] },
      serverAudioBackend: 'wasapi',
      micEnabled: false,
    });
    expect(missingCreds.ready).toBe(false);
    expect(missingCreds.reason).toContain('尚未保存语音识别密钥');

    // New console X-Api-Key mode (app_id="" + has_credentials=true) is ready without APP ID
    baseSettings.asr.has_credentials = true;
    const readyNewConsole = evaluateLiveStartReadiness({
      isConnected: true,
      runtimeProfile: 'production',
      realAudioCapture: true,
      settings: baseSettings,
      audioDevices: { backend: 'wasapi', is_mock: false, outputs: [], inputs: [] },
      serverAudioBackend: 'wasapi',
      micEnabled: false,
    });
    expect(readyNewConsole.ready).toBe(true);

    // Legacy console dual-field mode (app_id non-empty + has_credentials=true) is also ready
    baseSettings.asr.app_id = '2489012345';
    const readyLegacy = evaluateLiveStartReadiness({
      isConnected: true,
      runtimeProfile: 'production',
      realAudioCapture: true,
      settings: baseSettings,
      audioDevices: { backend: 'wasapi', is_mock: false, outputs: [], inputs: [] },
      serverAudioBackend: 'wasapi',
      micEnabled: false,
    });
    expect(readyLegacy.ready).toBe(true);

    useSettingsStore.setState({ settings: baseSettings, hasLoadedSettings: true });
    useConnectionStore.setState({
      wsState: 'connected',
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        runtime_profile: 'production',
        real_audio_capture: true,
        audio_backend: 'wasapi',
        asr_provider: 'volcengine',
        output_device_id: 'default',
        output_device_name: 'Realtek Loopback',
        source_mode: 'live',
        is_mock: false,
        audio_levels: { loopback: 0, mic: 0 },
        asr_status: { loopback: 'idle', mic: 'idle' },
        error: null,
      },
    });
    render(<MeetingPage />);
    expect(screen.getByText(/火山豆包 \(seedasr_twopass\)/)).toBeInTheDocument();
  });
});
