import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
import type { CopilotBridgeApi, PortableAppSettings } from '../src/types/bridge';
import { DEFAULT_APP_SETTINGS, type AppSettings } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('SettingsPage One-Click Import & Export Flow', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useThemeStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    delete window.copilotBridge;
  });

  function setupDesktopMocks(overrides: Partial<CopilotBridgeApi> = {}) {
    let serverSettings: AppSettings = {
      ...DEFAULT_APP_SETTINGS,
      audio: {
        output_device_id: 'target_pc_speaker_wasapi_42',
        input_device_id: 'target_pc_mic_wasapi_7',
        mic_enabled: true,
        remote_diarization_enabled: true,
        diarization_match_threshold: 0.54,
        asr_max_sentence_silence_ms: 500,
      },
      asr: {
        ...DEFAULT_APP_SETTINGS.asr,
        provider: 'dashscope',
        engine: 'paraformer-realtime-v2',
        has_credentials: true,
      },
      network: {
        mode: 'system',
        proxy_url: '',
        proxy_username: '',
        no_proxy: 'localhost,127.0.0.1,.target.internal',
        has_proxy_password: true,
      },
    };

    const putPayloads: AppSettings[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({ outputs: [], inputs: [], backend: 'wasapi', is_mock: false });
      }
      if (url.endsWith('/api/v1/settings') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as AppSettings;
        putPayloads.push(body);
        serverSettings = {
          ...body,
          asr: { ...body.asr, has_credentials: true },
          embedding: { ...body.embedding, has_api_key: true },
          llm: {
            ...body.llm,
            profiles: body.llm.profiles.map((p) => ({ ...p, has_api_key: true })),
          },
        };
        return jsonRes(serverSettings);
      }
      return jsonRes(serverSettings);
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });

    const bridge: CopilotBridgeApi = {
      getBackendConnection: vi.fn(async () => ({
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/ws/v1/live',
        token: 't'.repeat(64),
        mode: 'managed' as const,
        state: 'ready' as const,
        version: '1.1.4',
        error: null,
      })),
      getAppStatus: vi.fn(async () => ({
        backendReady: true,
        backendState: 'ready' as const,
        mode: 'managed' as const,
        version: '1.1.4',
        dataDir: 'C:/tmp',
        encryptionAvailable: true,
        lastSecretSyncAt: null,
        lastSecretSyncError: null,
        error: null,
      })),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: true,
        llmKeyProfileIds: ['qwen_default'],
        embeddingConfigured: true,
      })),
      saveSecrets: vi.fn(),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
      exportSettingsBundle: vi.fn(async () => ({
        canceled: false,
        filePath: 'C:/Users/Test/Documents/meeting-copilot-settings.mc-settings.json',
        includedSecrets: true,
        secretCount: 3,
      })),
      pickSettingsImportBundle: vi.fn(async () => ({ canceled: true })),
      applySettingsImportBundle: vi.fn(),
      ...overrides,
    };

    window.copilotBridge = bridge;
    useConnectionStore.setState({ bridgeAvailable: true, apiClient });
    return { bridge, putPayloads };
  }

  it('validates export passphrase rules and invokes exportSettingsBundle without machine audio IDs', async () => {
    const { bridge } = setupDesktopMocks();
    render(<SettingsPage />);

    const exportBtn = await screen.findByTestId('settings-export-btn');
    await waitFor(() => expect(exportBtn).not.toBeDisabled());
    fireEvent.click(exportBtn);

    expect(await screen.findByTestId('settings-export-dialog')).toBeInTheDocument();

    // Short passphrase rejected inline before IPC call
    fireEvent.change(screen.getByTestId('export-passphrase-input'), {
      target: { value: '123' },
    });
    fireEvent.change(screen.getByTestId('export-passphrase-confirm-input'), {
      target: { value: '123' },
    });
    fireEvent.click(screen.getByTestId('export-confirm-btn'));
    expect(await screen.findByTestId('export-error-alert')).toHaveTextContent('至少需要 6 个字符');
    expect(bridge.exportSettingsBundle).not.toHaveBeenCalled();

    // Mismatched confirm passphrase rejected inline
    fireEvent.change(screen.getByTestId('export-passphrase-input'), {
      target: { value: 'SecretPass123' },
    });
    fireEvent.change(screen.getByTestId('export-passphrase-confirm-input'), {
      target: { value: 'SecretPass999' },
    });
    fireEvent.click(screen.getByTestId('export-confirm-btn'));
    expect(await screen.findByTestId('export-error-alert')).toHaveTextContent('两次输入的迁移口令不一致');
    expect(bridge.exportSettingsBundle).not.toHaveBeenCalled();

    // Matching passphrase invokes bridge export cleanly without machine audio IDs
    fireEvent.change(screen.getByTestId('export-passphrase-confirm-input'), {
      target: { value: 'SecretPass123' },
    });
    fireEvent.click(screen.getByTestId('export-confirm-btn'));

    await waitFor(() => {
      expect(bridge.exportSettingsBundle).toHaveBeenCalledTimes(1);
    });
    const exportReq = vi.mocked(bridge.exportSettingsBundle!).mock.calls[0][0];
    expect(exportReq.includeSecrets).toBe(true);
    expect(exportReq.passphrase).toBe('SecretPass123');
    expect('output_device_id' in exportReq.settings.audio).toBe(false);
    expect('input_device_id' in exportReq.settings.audio).toBe(false);
  });

  it('handles wrong passphrase retry on import, preserves target PC hardware audio IDs, and applies theme + sidebar', async () => {
    const importedSettings: PortableAppSettings = {
      audio: { mic_enabled: false },
      asr: {
        provider: 'dashscope',
        app_id: '',
        engine: 'fun-asr-realtime',
        hotwords_enabled: true,
      },
      llm: {
        primary_profile_id: 'qwen_custom',
        fallback_profile_id: null,
        profiles: [
          {
            id: 'qwen_custom',
            name: '通义千问 Max',
            provider: 'qwen',
            base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
            model: 'qwen-max',
          },
        ],
      },
      embedding: {
        provider: 'qwen',
        base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model: 'text-embedding-v4',
      },
      explain: {
        verbosity: 'detailed',
        explain_self: true,
        pause_seconds: 3.0,
        max_chars: 300,
        max_seconds: 40,
      },
    };

    const applyMock = vi
      .fn()
      .mockRejectedValueOnce(
        new Error(
          "Error invoking remote method 'copilot:apply-settings-import-bundle': Error: 迁移口令不正确或配置文件已损坏，未修改当前设置",
        ),
      )
      .mockResolvedValueOnce({
        settings: importedSettings,
        uiPreferences: { theme: 'dark' as const, sidebar_collapsed: true },
        secretsImported: true,
        secretCount: 3,
        secretSyncResult: {
          saved: true,
          synced: true,
          asr_configured: true,
          llm_key_count: 1,
          embedding_configured: true,
        },
      });

    const { putPayloads } = setupDesktopMocks({
      pickSettingsImportBundle: vi.fn(async () => ({
        canceled: false,
        importToken: 'tok_abc_123',
        fileName: 'office-pc.mc-settings.json',
        preview: {
          appVersion: '1.1.4',
          exportedAt: '2026-11-24T06:00:00.000Z',
          includesSecrets: true,
          asrProvider: 'dashscope',
          asrEngine: 'fun-asr-realtime',
          primaryLlmName: '通义千问 Max',
          primaryLlmModel: 'qwen-max',
          llmProfileCount: 1,
          embeddingProvider: 'qwen',
          embeddingModel: 'text-embedding-v4',
          verbosity: 'detailed' as const,
          theme: 'dark' as const,
        },
      })),
      applySettingsImportBundle: applyMock,
    });

    render(<SettingsPage />);

    const importBtn = await screen.findByTestId('settings-import-btn');
    await waitFor(() => expect(importBtn).not.toBeDisabled());
    fireEvent.click(importBtn);

    expect(await screen.findByTestId('settings-import-dialog')).toBeInTheDocument();
    expect(screen.getByTestId('import-secrets-badge')).toHaveTextContent('含加密 API 密钥');

    // First attempt with wrong passphrase -> stays open with stripped Chinese error
    fireEvent.change(screen.getByTestId('import-passphrase-input'), {
      target: { value: 'wrong-pass' },
    });
    fireEvent.click(screen.getByTestId('import-confirm-btn'));
    expect(await screen.findByTestId('import-error-alert')).toHaveTextContent(
      '迁移口令不正确或配置文件已损坏，未修改当前设置',
    );
    expect(screen.getByTestId('import-error-alert')).not.toHaveTextContent(
      'Error invoking remote method',
    );

    // Retry with correct passphrase -> applies settings while keeping local WASAPI audio device IDs
    fireEvent.change(screen.getByTestId('import-passphrase-input'), {
      target: { value: 'right-pass' },
    });
    fireEvent.click(screen.getByTestId('import-confirm-btn'));

    await waitFor(() => {
      expect(putPayloads.length).toBe(1);
    });
    expect(putPayloads[0].audio).toEqual({
      output_device_id: 'target_pc_speaker_wasapi_42',
      input_device_id: 'target_pc_mic_wasapi_7',
      mic_enabled: false,
      remote_diarization_enabled: true,
      diarization_match_threshold: 0.54,
      asr_max_sentence_silence_ms: 500,
    });
    expect(putPayloads[0].asr.engine).toBe('fun-asr-realtime');
    expect(putPayloads[0].llm.primary_profile_id).toBe('qwen_custom');
    expect(putPayloads[0].network).toEqual({
      mode: 'system',
      proxy_url: '',
      proxy_username: '',
      no_proxy: 'localhost,127.0.0.1,.target.internal',
      has_proxy_password: true,
    });
    expect(useThemeStore.getState().theme).toBe('dark');
    expect(useThemeStore.getState().sidebarCollapsed).toBe(true);
  });

  it('disables import and export buttons gracefully in browser preview mode and when settings failed to load', async () => {
    delete window.copilotBridge;
    useConnectionStore.setState({ bridgeAvailable: false, apiClient: null });
    const { unmount } = render(<SettingsPage />);

    expect(screen.getByTestId('settings-import-btn')).toBeDisabled();
    expect(screen.getByTestId('settings-export-btn')).toBeDisabled();
    unmount();

    // Even with bridge + apiClient present, if initial GET /api/v1/settings failed
    // (hasLoadedSettings === false), Import/Export must stay disabled so defaults never overwrite real audio IDs
    const failingClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: vi.fn(async () => jsonRes({ error: { code: 'INTERNAL_ERROR', message: 'db locked' } }, 500)),
    });
    setupDesktopMocks();
    useConnectionStore.setState({ bridgeAvailable: true, apiClient: failingClient });
    useSettingsStore.setState({ hasLoadedSettings: false });
    render(<SettingsPage />);

    await waitFor(() => {
      expect(useSettingsStore.getState().loading).toBe(false);
    });
    expect(screen.getByTestId('settings-import-btn')).toBeDisabled();
    expect(screen.getByTestId('settings-export-btn')).toBeDisabled();
  });

  it('supports sanitized non-secret export and non-secret atomic import via appliedSettings without passphrase', async () => {
    const importedApplied: AppSettings = {
      ...DEFAULT_APP_SETTINGS,
      audio: {
        output_device_id: 'target_pc_speaker_wasapi_42',
        input_device_id: 'target_pc_mic_wasapi_7',
        mic_enabled: false,
        remote_diarization_enabled: true,
        diarization_match_threshold: 0.54,
        asr_max_sentence_silence_ms: 500,
      },
      asr: {
        ...DEFAULT_APP_SETTINGS.asr,
        provider: 'dashscope',
        engine: 'paraformer-realtime-v2',
        has_credentials: true,
      },
      explain: {
        verbosity: 'concise',
        explain_self: true,
        pause_seconds: 1.5,
        max_chars: 180,
        max_seconds: 25,
      },
    };

    const { bridge, putPayloads } = setupDesktopMocks({
      exportSettingsBundle: vi.fn(async () => ({
        canceled: false,
        filePath: 'C:/Users/Test/Documents/sanitized.mc-settings.json',
        includedSecrets: false,
        secretCount: 0,
      })),
      pickSettingsImportBundle: vi.fn(async () => ({
        canceled: false,
        importToken: 'tok_nosecret_1',
        fileName: 'team-defaults.mc-settings.json',
        preview: {
          appVersion: '1.1.4',
          exportedAt: '2026-11-24T06:00:00.000Z',
          includesSecrets: false,
          asrProvider: 'dashscope',
          asrEngine: 'paraformer-realtime-v2',
          primaryLlmName: '默认模拟模型',
          primaryLlmModel: 'mock-llm',
          llmProfileCount: 1,
          embeddingProvider: 'mock',
          embeddingModel: 'mock-embed',
          verbosity: 'concise' as const,
          theme: 'light' as const,
        },
      })),
      applySettingsImportBundle: vi.fn(async () => ({
        settings: {
          audio: { mic_enabled: false },
          asr: {
            provider: 'dashscope',
            app_id: '',
            engine: 'paraformer-realtime-v2',
            hotwords_enabled: false,
          },
          llm: {
            primary_profile_id: DEFAULT_APP_SETTINGS.llm.primary_profile_id,
            fallback_profile_id: null,
            profiles: DEFAULT_APP_SETTINGS.llm.profiles.map((p) => ({
              id: p.id,
              name: p.name,
              provider: p.provider,
              base_url: p.base_url,
              model: p.model,
            })),
          },
          embedding: {
            provider: 'mock',
            base_url: '',
            model: 'mock-embed',
          },
          explain: importedApplied.explain,
        },
        appliedSettings: importedApplied,
        uiPreferences: { theme: 'light' as const, sidebar_collapsed: false },
        secretsImported: false,
        secretCount: 0,
      })),
    });

    render(<SettingsPage />);

    const exportBtn = await screen.findByTestId('settings-export-btn');
    await waitFor(() => expect(exportBtn).not.toBeDisabled());
    fireEvent.click(exportBtn);

    // Toggle off includeSecrets -> no passphrase inputs required
    fireEvent.click(screen.getByTestId('export-include-secrets-switch'));
    expect(screen.queryByTestId('export-passphrase-input')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('export-confirm-btn'));

    await waitFor(() => expect(bridge.exportSettingsBundle).toHaveBeenCalledTimes(1));
    expect(vi.mocked(bridge.exportSettingsBundle!).mock.calls[0][0].includeSecrets).toBe(false);

    // Import non-secret file -> no passphrase input shown, commits main-process appliedSettings without extra PUT
    fireEvent.click(screen.getByTestId('settings-import-btn'));
    expect(await screen.findByTestId('settings-import-dialog')).toBeInTheDocument();
    expect(screen.queryByTestId('import-passphrase-input')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('import-confirm-btn'));

    await waitFor(() => {
      expect(useSettingsStore.getState().settings.explain.verbosity).toBe('concise');
    });
    expect(putPayloads.length).toBe(0);
    expect(useSettingsStore.getState().settings.audio.output_device_id).toBe(
      'target_pc_speaker_wasapi_42',
    );
  });
});
