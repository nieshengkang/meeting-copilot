import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import {
  connectivityKey,
  isAnyMockActive,
  useSettingsStore,
} from '../src/stores/settingsStore';
import type { CopilotBridgeApi } from '../src/types/bridge';
import { DEFAULT_APP_SETTINGS, LLM_PROFILE_PRESETS } from '../src/types/contract';
import { toPortableAppSettings } from '../src/components/settings/SettingsTransferModals';

describe('settingsStore & Mock Mode indicator', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      apiClient: null,
      wsClient: null,
    });
  });

  it('includes DeepSeek, 通义千问, Gemini, Ollama, and Mock LLM presets and manages primary/fallback switching', () => {
    const presetKeys = LLM_PROFILE_PRESETS.map((p) => p.templateKey);
    expect(presetKeys).toEqual(['deepseek', 'qwen', 'gemini', 'ollama', 'mock']);

    const store = useSettingsStore.getState();
    const deepseek = store.addLlmProfileFromPreset('deepseek');
    const qwen = store.addLlmProfileFromPreset('qwen');

    expect(deepseek.provider).toBe('deepseek');
    expect(deepseek.base_url).toContain('deepseek');
    expect(qwen.provider).toBe('qwen');

    useSettingsStore.getState().setPrimaryLlmProfile(deepseek.id);
    useSettingsStore.getState().setFallbackLlmProfile(qwen.id);
    expect(useSettingsStore.getState().settings.llm.primary_profile_id).toBe(deepseek.id);
    expect(useSettingsStore.getState().settings.llm.fallback_profile_id).toBe(qwen.id);

    // Switching primary to current fallback automatically clears fallback
    useSettingsStore.getState().setPrimaryLlmProfile(qwen.id);
    expect(useSettingsStore.getState().settings.llm.primary_profile_id).toBe(qwen.id);
    expect(useSettingsStore.getState().settings.llm.fallback_profile_id).toBeNull();

    // Removing active primary promotes another existing profile
    useSettingsStore.getState().removeLlmProfile(qwen.id);
    expect(useSettingsStore.getState().settings.llm.primary_profile_id).toBe('default-mock');
  });

  it('saves secrets via copilotBridge without ever writing to localStorage', async () => {
    const mockBridge: CopilotBridgeApi = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: true,
        llmKeyProfileIds: ['default-mock'],
        embeddingConfigured: false,
      })),
      saveSecrets: vi.fn(async () => ({
        saved: true,
        synced: true,
        asr_configured: true,
        llm_key_count: 1,
        embedding_configured: false,
      })),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    const res = await useSettingsStore.getState().saveSecrets(mockBridge, {
      asr: { secret_id: 'id-123', secret_key: 'secret-456' },
      llm_keys: { 'default-mock': 'sk-never-in-localstorage' },
    });

    expect(res.synced).toBe(true);
    expect(useSettingsStore.getState().settings.asr.has_credentials).toBe(true);
    expect(localStorage.length).toBe(0);
  });

  it('detects mock mode when connectivity test returns is_mock: true and renders prominent badge in SettingsPage', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/v1/connectivity/test')) {
        return new Response(
          JSON.stringify({
            target: 'llm',
            provider: 'mock',
            ok: true,
            latency_ms: 9,
            message: 'Mock LLM provider ready (not real remote API)',
            is_mock: true,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify(DEFAULT_APP_SETTINGS), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });

    // Switch settings to non-mock providers first so is_mock test result alone proves detection
    const deepseek = useSettingsStore.getState().addLlmProfileFromPreset('deepseek');
    useSettingsStore.getState().setPrimaryLlmProfile(deepseek.id);
    useSettingsStore.getState().updateAsr({ provider: 'tencent' });
    useSettingsStore.getState().updateEmbedding({ provider: 'openai_compatible' });

    expect(
      isAnyMockActive(
        useSettingsStore.getState().settings,
        useSettingsStore.getState().connectivityResults,
      ),
    ).toBe(false);

    const testResult = await useSettingsStore.getState().runConnectivityTest(apiClient, {
      target: 'llm',
      profile_id: deepseek.id,
    });

    expect(testResult.is_mock).toBe(true);
    expect(
      useSettingsStore.getState().connectivityResults[connectivityKey('llm', deepseek.id)]?.is_mock,
    ).toBe(true);
    expect(
      isAnyMockActive(
        useSettingsStore.getState().settings,
        useSettingsStore.getState().connectivityResults,
      ),
    ).toBe(true);

    // Render SettingsPage and confirm prominent MockModeBadge is displayed
    render(<SettingsPage />);
    const badges = screen.getAllByTestId('mock-mode-badge');
    expect(badges.length).toBeGreaterThan(0);
    expect(screen.getAllByText('模拟模式（非真实云端）').length).toBeGreaterThan(0);
  });

  it('preserves unsaved dirty form edits and newly added profiles when saving or clearing secrets', async () => {
    const getSettingsSpy = vi.fn(async () => DEFAULT_APP_SETTINGS);
    const apiClient = {
      getSettings: getSettingsSpy,
    } as unknown as LocalCoreApiClient;

    const mockBridge: CopilotBridgeApi = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi
        .fn()
        .mockResolvedValueOnce({
          encryptionAvailable: true,
          asrConfigured: false,
          llmKeyProfileIds: ['deepseek-1'],
          embeddingConfigured: false,
        })
        .mockResolvedValue({
          encryptionAvailable: true,
          asrConfigured: false,
          llmKeyProfileIds: [],
          embeddingConfigured: false,
        }),
      saveSecrets: vi.fn(async () => ({
        saved: true,
        synced: true,
        asr_configured: false,
        llm_key_count: 1,
        embedding_configured: false,
      })),
      clearSecret: vi.fn(async () => ({
        saved: true,
        synced: true,
        asr_configured: false,
        llm_key_count: 0,
        embedding_configured: false,
      })),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    // User adds a new DeepSeek profile & edits pause_seconds without clicking "Save Settings"
    const newProfile = useSettingsStore.getState().addLlmProfileFromPreset('deepseek');
    useSettingsStore.getState().updateExplain({ pause_seconds: 3.5 });
    expect(useSettingsStore.getState().dirty).toBe(true);

    // Save API key for the unsaved new profile
    await useSettingsStore
      .getState()
      .saveSecrets(mockBridge, { llm_keys: { [newProfile.id]: 'sk-unsaved-profile-key' } }, apiClient);

    // Must NOT call getSettings() or overwrite unsaved local profile/edits
    expect(getSettingsSpy).not.toHaveBeenCalled();
    expect(useSettingsStore.getState().dirty).toBe(true);
    expect(useSettingsStore.getState().settings.explain.pause_seconds).toBe(3.5);
    const savedProfile = useSettingsStore
      .getState()
      .settings.llm.profiles.find((p) => p.id === newProfile.id);
    expect(savedProfile).toBeDefined();
    expect(savedProfile?.has_api_key).toBe(true);

    // Clear secret while still dirty -> still preserves unsaved profile & edits
    await useSettingsStore
      .getState()
      .clearSecret(mockBridge, { scope: 'llm', profileId: newProfile.id }, apiClient);
    expect(getSettingsSpy).not.toHaveBeenCalled();
    expect(useSettingsStore.getState().dirty).toBe(true);
    expect(useSettingsStore.getState().settings.explain.pause_seconds).toBe(3.5);
    expect(
      useSettingsStore
        .getState()
        .settings.llm.profiles.find((p) => p.id === newProfile.id)?.has_api_key,
    ).toBe(false);

    // Navigating back to SettingsPage calls loadSettings() without force -> preserves dirty edits
    await useSettingsStore.getState().loadSettings(apiClient, mockBridge);
    expect(getSettingsSpy).not.toHaveBeenCalled();
    expect(useSettingsStore.getState().settings.explain.pause_seconds).toBe(3.5);

    // Explicit refresh ({ force: true }) reloads from backend
    await useSettingsStore.getState().loadSettings(apiClient, mockBridge, { force: true });
    expect(getSettingsSpy).toHaveBeenCalledTimes(1);
    expect(useSettingsStore.getState().dirty).toBe(false);
    expect(useSettingsStore.getState().settings.explain.pause_seconds).toBe(2.0);
  });

  it('imports model settings while preserving target machine audio IDs and network policy', async () => {
    const targetSettings = {
      ...DEFAULT_APP_SETTINGS,
      audio: {
        output_device_id: 'target-loopback-42',
        input_device_id: 'target-mic-43',
        mic_enabled: true,
        remote_diarization_enabled: true,
        diarization_match_threshold: 0.54,
        asr_max_sentence_silence_ms: 500,
      },
      network: {
        mode: 'custom' as const,
        proxy_url: 'http://proxy.target.local:7890',
        proxy_username: 'target-user',
        no_proxy: 'localhost,127.0.0.1,.target.internal',
        has_proxy_password: true,
      },
    };
    useSettingsStore.setState({
      settings: targetSettings,
      hasLoadedSettings: true,
      dirty: false,
    });

    const updateSettings = vi.fn(async (payload: typeof targetSettings) => payload);
    const apiClient = {
      updateSettings,
      getSettings: vi.fn(),
    } as unknown as LocalCoreApiClient;

    const imported = {
      audio: { mic_enabled: false },
      asr: {
        provider: 'dashscope',
        app_id: '',
        engine: 'paraformer-realtime-v2',
        hotwords_enabled: true,
      },
      llm: {
        primary_profile_id: 'imported-qwen',
        fallback_profile_id: null,
        profiles: [
          {
            id: 'imported-qwen',
            name: 'Imported Qwen',
            provider: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-plus',
          },
        ],
      },
      embedding: {
        provider: 'qwen',
        base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model: 'text-embedding-v4',
      },
      explain: { ...DEFAULT_APP_SETTINGS.explain },
    };

    await useSettingsStore.getState().applyImportedSettings(apiClient, imported, null);
    expect(updateSettings).toHaveBeenCalledTimes(1);
    const payload = updateSettings.mock.calls[0][0];
    expect(payload.audio.output_device_id).toBe('target-loopback-42');
    expect(payload.audio.input_device_id).toBe('target-mic-43');
    expect(payload.audio.mic_enabled).toBe(false);
    expect(payload.network).toEqual(targetSettings.network);
    expect(payload.llm.primary_profile_id).toBe('imported-qwen');

    expect(toPortableAppSettings(targetSettings)).not.toHaveProperty('network');
  });
});
