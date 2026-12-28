import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { useThemeStore } from '../src/stores/themeStore';
import type { CopilotBridgeApi, SecretUpdatePayload } from '../src/types/bridge';
import { DEFAULT_APP_SETTINGS, type AppSettings } from '../src/types/contract';

describe('M6-UI-002 Phase 2 — Master-Detail Settings Center & Alibaba DashScope One-Stop Provider Hub', () => {
  const originalBridge = window.copilotBridge;

  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
    useThemeStore.getState().reset();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      apiClient: null,
      wsClient: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    window.copilotBridge = originalBridge;
  });

  it('keeps credential inputs and bulk provider changes behind the preset control', () => {
    render(<SettingsPage />);
    const toggle = screen.getByRole('button', { name: '凭据与快速预设' });
    const key = screen.getByTestId('hub-volc-key-input');
    const apply = screen.getByTestId('hub-dashscope-apply-btn');
    expect(key).not.toBeVisible();
    expect(apply).not.toBeVisible();
    expect(screen.getByLabelText('实时解释与纪要模型')).toBeVisible();
    fireEvent.click(toggle);
    expect(key).toBeVisible();
    expect(apply).toBeVisible();
    fireEvent.click(screen.getByLabelText('显示豆包 API Key'));
    expect(key).toHaveAttribute('type', 'text');
    fireEvent.click(toggle);
    expect(key).toHaveAttribute('type', 'password');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
  });

  it('navigates all 5 Master-Detail categories, keeps DPAPI/safeStorage jargon out of normal tabs, and wires Appearance theme/sidebar controls', () => {
    render(<SettingsPage />);

    // Default tab is 'providers' in Provider Hub mode (zero safeStorage/DPAPI jargon!)
    expect(screen.getByTestId('settings-panel-providers')).toBeInTheDocument();
    expect(screen.getByTestId('provider-hub-dashscope')).toBeInTheDocument();
    expect(screen.queryByText(/DPAPI/)).not.toBeInTheDocument();
    expect(screen.queryByText(/safeStorage/)).not.toBeInTheDocument();

    // Switch to 'audio'
    fireEvent.click(screen.getByTestId('settings-nav-audio'));
    expect(screen.getByTestId('settings-panel-audio')).toBeInTheDocument();

    // Switch to 'explain'
    fireEvent.click(screen.getByTestId('settings-nav-explain'));
    expect(screen.getByTestId('settings-panel-explain')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('默认解释详略档位'), { target: { value: 'concise' } });
    expect(useSettingsStore.getState().settings.explain.verbosity).toBe('concise');
    fireEvent.change(screen.getByLabelText('停顿切分阈值'), { target: { value: '4.5' } });
    expect(useSettingsStore.getState().settings.explain.pause_seconds).toBe(4.5);
    expect(screen.getByText('单段最大字数')).not.toBeVisible();
    fireEvent.click(screen.getByText(/更多分段设置/));
    expect(screen.getByText('单段最大字数')).toBeVisible();

    // Switch to 'appearance' -> switch theme to dark & expand the compact sidebar + verify shortcuts table
    fireEvent.click(screen.getByTestId('settings-nav-appearance'));
    const appearancePanel = screen.getByTestId('settings-panel-appearance');
    expect(appearancePanel).toBeInTheDocument();
    expect(appearancePanel).toHaveTextContent('Ctrl');
    expect(appearancePanel).toHaveTextContent('Shift');

    fireEvent.click(screen.getByTestId('settings-theme-dark'));
    expect(useThemeStore.getState().theme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);

    fireEvent.click(screen.getByText('侧栏与应用内快捷键'));
    const sidebarSwitch = screen.getByTestId('settings-sidebar-collapse-switch');
    expect(sidebarSwitch).toBeVisible();
    expect(sidebarSwitch).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(sidebarSwitch);
    expect(useThemeStore.getState().sidebarCollapsed).toBe(false);
    fireEvent.click(sidebarSwitch);
    expect(useThemeStore.getState().sidebarCollapsed).toBe(true);

    // Switch to 'diagnostics' -> technical DPAPI/safeStorage details live cleanly here
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    const diagPanel = screen.getByTestId('settings-panel-diagnostics');
    expect(diagPanel).toBeInTheDocument();
    expect(diagPanel).toHaveTextContent('safeStorage');
    expect(diagPanel).toHaveTextContent('DPAPI');
    expect(screen.getByTestId('open-logs-dir-btn')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '查看详情' }));
    expect(screen.getByTestId('settings-data-send-scope')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '返回运行与安全' }));
    fireEvent.click(screen.getByRole('button', { name: '查看更新' }));
    expect(screen.getByTestId('update-card')).toBeVisible();
  });

  it('saves all 3 DashScope secrets in ONE bridge.saveSecrets call, updates settings, and runs 3 connectivity checks in parallel', async () => {
    let persistedSettings: AppSettings = structuredClone(DEFAULT_APP_SETTINGS);
    const testedTargets: string[] = [];

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
    });

    vi.spyOn(apiClient, 'getSettings').mockImplementation(async () =>
      structuredClone(persistedSettings),
    );
    vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
      backend: 'mock',
      is_mock: true,
      outputs: [],
      inputs: [],
    });
    const updateSettingsSpy = vi
      .spyOn(apiClient, 'updateSettings')
      .mockImplementation(async (next) => {
        persistedSettings = {
          ...structuredClone(next),
          asr: { ...next.asr, has_credentials: true },
          embedding: { ...next.embedding, has_api_key: true },
          llm: {
            ...next.llm,
            profiles: next.llm.profiles.map((p) =>
              p.provider === 'qwen' ? { ...p, has_api_key: true } : p,
            ),
          },
        };
        return structuredClone(persistedSettings);
      });
    const testConnectivitySpy = vi
      .spyOn(apiClient, 'testConnectivity')
      .mockImplementation(async (req) => {
        testedTargets.push(req.target);
        return {
          target: req.target,
          provider: req.target === 'asr' ? 'dashscope' : 'qwen',
          ok: true,
          latency_ms: 35,
          message: `OK ${req.target}`,
          is_mock: false,
        };
      });

    const saveSecretsSpy = vi.fn(async (_patch: SecretUpdatePayload) => ({
      saved: true,
      synced: true,
      asr_configured: true,
      llm_key_count: 1,
      embedding_configured: true,
    }));

    const mockBridge: CopilotBridgeApi = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: true,
        llmKeyProfileIds: ['qwen-1'],
        embeddingConfigured: true,
      })),
      saveSecrets: saveSecretsSpy,
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    window.copilotBridge = mockBridge;
    useConnectionStore.setState({ apiClient, bridgeAvailable: true });

    render(<SettingsPage />);
    await waitFor(() => expect(apiClient.getSettings).toHaveBeenCalled());

    // Enter ONE Alibaba DashScope API Key and pick models
    fireEvent.change(screen.getByTestId('hub-dashscope-key-input'), {
      target: { value: 'sk-aliyun-unified-key-999' },
    });
    fireEvent.change(screen.getByTestId('hub-dashscope-asr-model'), {
      target: { value: 'paraformer-realtime-v2' },
    });
    fireEvent.change(screen.getByTestId('hub-dashscope-llm-model'), {
      target: { value: 'qwen-max' },
    });
    fireEvent.change(screen.getByTestId('hub-dashscope-embed-model'), {
      target: { value: 'text-embedding-v4' },
    });

    // Click "保存并一键测通三路服务"
    fireEvent.click(screen.getByTestId('hub-dashscope-apply-btn'));

    // 1. Exactly ONE saveSecrets call carrying ASR sentinel + Qwen LLM profile + Embedding key
    await waitFor(() => {
      expect(saveSecretsSpy).toHaveBeenCalledTimes(1);
    });
    const secretPatch = saveSecretsSpy.mock.calls[0][0];
    expect(secretPatch.asr).toEqual({
      secret_id: '__dashscope_api_key__',
      secret_key: 'sk-aliyun-unified-key-999',
    });
    expect(Object.values(secretPatch.llm_keys ?? {})).toEqual(['sk-aliyun-unified-key-999']);
    expect(secretPatch.embedding_api_key).toBe('sk-aliyun-unified-key-999');

    // 2. Non-sensitive settings saved with DashScope ASR + Qwen Primary LLM + Qwen Embedding
    await waitFor(() => {
      expect(updateSettingsSpy).toHaveBeenCalledTimes(1);
    });
    expect(persistedSettings.asr.provider).toBe('dashscope');
    expect(persistedSettings.asr.engine).toBe('paraformer-realtime-v2');
    expect(persistedSettings.embedding.provider).toBe('qwen');
    expect(persistedSettings.embedding.model).toBe('text-embedding-v4');
    const primaryLlm = persistedSettings.llm.profiles.find(
      (p) => p.id === persistedSettings.llm.primary_profile_id,
    );
    expect(primaryLlm?.provider).toBe('qwen');
    expect(primaryLlm?.model).toBe('qwen-max');

    // 3. All 3 connectivity tests ran in parallel & updated per-service status pills
    await waitFor(() => {
      expect(testConnectivitySpy).toHaveBeenCalledTimes(3);
    });
    expect(new Set(testedTargets)).toEqual(new Set(['asr', 'llm', 'embedding']));
    expect(screen.getByTestId('hub-service-status-asr')).toHaveTextContent('已连通 35ms');
    expect(screen.getByTestId('hub-service-status-llm')).toHaveTextContent('已连通 35ms');
    expect(screen.getByTestId('hub-service-status-embedding')).toHaveTextContent('已连通 35ms');

    // 4. Secret key was NEVER written to localStorage and draft input was cleared
    expect(localStorage.length).toBe(0);
    expect((screen.getByTestId('hub-dashscope-key-input') as HTMLInputElement).value).toBe('');
  });

  it('toggles between Provider Hub and Advanced Mix-and-Match mode and supports clearing all secrets in Diagnostics tab', async () => {
    const clearSecretSpy = vi.fn(async () => ({
      saved: true,
      synced: true,
      asr_configured: false,
      llm_key_count: 0,
      embedding_configured: false,
    }));
    const restartBackendSpy = vi.fn(async () => undefined);

    window.copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: true,
        llmKeyProfileIds: ['default-mock'],
        embeddingConfigured: true,
      })),
      saveSecrets: vi.fn(),
      clearSecret: clearSecretSpy,
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    useConnectionStore.setState({
      bridgeAvailable: true,
      restartBackend: restartBackendSpy,
    });
    useSettingsStore.setState({
      secretStatus: {
        encryptionAvailable: true,
        asrConfigured: true,
        llmKeyProfileIds: ['default-mock'],
        embeddingConfigured: true,
      },
    });

    render(<SettingsPage />);

    // Toggle to Advanced mode and back to Hub mode
    expect(screen.getByTestId('provider-hub-view')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('settings-advanced-mode-toggle'));
    expect(screen.getByTestId('provider-advanced-view')).toBeInTheDocument();
    expect(screen.getByLabelText('ASR 服务商')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('settings-advanced-mode-toggle'));
    expect(screen.getByTestId('provider-hub-view')).toBeInTheDocument();

    // Diagnostics tab: clear all secrets (with confirmation) & restart backend
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByText('密钥管理与数据目录'));
    expect(screen.getByTestId('clear-all-secrets-btn')).toBeVisible();
    fireEvent.click(screen.getByTestId('clear-all-secrets-btn'));
    fireEvent.click(screen.getByTestId('confirm-clear-all-secrets-btn'));

    await waitFor(() => {
      expect(clearSecretSpy).toHaveBeenCalledWith({ scope: 'asr' });
      expect(clearSecretSpy).toHaveBeenCalledWith({ scope: 'embedding' });
      expect(clearSecretSpy).toHaveBeenCalledWith({
        scope: 'llm',
        profileId: 'default-mock',
      });
    });

    fireEvent.click(screen.getByTestId('settings-restart-backend-btn'));
    await waitFor(() => {
      expect(restartBackendSpy).toHaveBeenCalledTimes(1);
    });
  });

  // =========================================================================
  // Reviewer Regressions: H-1 (no infinite retry loop), H-2 (concurrent edit + unmount flush), Low #6 (empty key guard)
  // =========================================================================
  it('breaks infinite 900ms auto-save retry loop when PUT /api/v1/settings fails and only retries on a new edit (H-1)', async () => {
    vi.useFakeTimers();
    try {
      const apiClient = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
      });
      vi.spyOn(apiClient, 'getSettings').mockResolvedValue(
        structuredClone(DEFAULT_APP_SETTINGS),
      );
      vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
        backend: 'mock',
        is_mock: true,
        outputs: [],
        inputs: [],
      });
      const updateSpy = vi
        .spyOn(apiClient, 'updateSettings')
        .mockRejectedValue(new Error('backend offline'));

      useConnectionStore.setState({ apiClient, bridgeAvailable: false });
      render(<SettingsPage />);

      // Let initial mount loadSettings settle
      await act(async () => {
        await Promise.resolve();
      });

      // Trigger a non-sensitive edit in 'explain' tab
      fireEvent.click(screen.getByTestId('settings-nav-explain'));
      fireEvent.change(screen.getByLabelText('默认解释详略档位'), { target: { value: 'concise' } });

      // Advance past 900ms debounce -> fires once and fails
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(updateSpy).toHaveBeenCalledTimes(1);

      // Advance another 5000ms -> MUST NOT retry in an infinite 900ms loop!
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });
      expect(updateSpy).toHaveBeenCalledTimes(1);

      // Making a NEW edit schedules a fresh save attempt
      fireEvent.change(screen.getByLabelText('默认解释详略档位'), { target: { value: 'detailed' } });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(updateSpy).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('preserves concurrent local edits during in-flight saveSettings and flushes pending debounced edit on unmount (H-2)', async () => {
    // 1. Store-level concurrency guard: newer local edit while PUT is in-flight MUST NOT be clobbered
    let resolveFirstPut!: (val: AppSettings) => void;
    const firstPutPromise = new Promise<AppSettings>((resolve) => {
      resolveFirstPut = resolve;
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
    });
    const updateSpy = vi
      .spyOn(apiClient, 'updateSettings')
      .mockImplementationOnce(() => firstPutPromise)
      .mockImplementation(async (next) => structuredClone(next));
    vi.spyOn(apiClient, 'getSettings').mockResolvedValue(
      structuredClone(DEFAULT_APP_SETTINGS),
    );
    vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
      backend: 'mock',
      is_mock: true,
      outputs: [],
      inputs: [],
    });

    useSettingsStore.getState().updateAsr({ app_id: 'first-edit' });
    const savePromise = useSettingsStore.getState().saveSettings(apiClient);

    // Concurrent edit while first PUT is still in-flight
    useSettingsStore.getState().updateAsr({ app_id: 'second-concurrent-edit' });

    // First PUT resolves with stale payload
    resolveFirstPut({
      ...structuredClone(DEFAULT_APP_SETTINGS),
      asr: { ...DEFAULT_APP_SETTINGS.asr, app_id: 'first-edit' },
    });
    await savePromise;

    // Newer local edit MUST survive and dirty MUST remain true!
    expect(useSettingsStore.getState().settings.asr.app_id).toBe(
      'second-concurrent-edit',
    );
    expect(useSettingsStore.getState().dirty).toBe(true);
    expect(useSettingsStore.getState().saving).toBe(false);

    // 2. Unmount flush: pending debounced edit in SettingsPage flushes immediately on unmount
    useSettingsStore.getState().reset();
    updateSpy.mockClear();
    useConnectionStore.setState({ apiClient, bridgeAvailable: false });

    const { unmount } = render(<SettingsPage />);
    await waitFor(() => expect(apiClient.getSettings).toHaveBeenCalled());

    fireEvent.click(screen.getByTestId('settings-nav-explain'));
    fireEvent.change(screen.getByLabelText('默认解释详略档位'), { target: { value: 'detailed' } });
    expect(updateSpy).not.toHaveBeenCalled();

    // Unmount before 900ms debounce expires -> immediately flushes!
    unmount();
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledTimes(1);
    });
    expect(updateSpy.mock.calls[0][0].explain.verbosity).toBe('detailed');
  });

  it('guards DashScope Hub apply when API key is empty and no existing DashScope secrets exist (Low #6)', async () => {
    const warnSpy = vi.spyOn(toast, 'warning').mockImplementation(() => 'warn-1');
    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
    });
    vi.spyOn(apiClient, 'getSettings').mockResolvedValue(
      structuredClone(DEFAULT_APP_SETTINGS),
    );
    vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
      backend: 'mock',
      is_mock: true,
      outputs: [],
      inputs: [],
    });
    const updateSpy = vi.spyOn(apiClient, 'updateSettings');
    const testSpy = vi.spyOn(apiClient, 'testConnectivity');

    useConnectionStore.setState({ apiClient, bridgeAvailable: true });
    render(<SettingsPage />);
    await waitFor(() => expect(apiClient.getSettings).toHaveBeenCalled());

    // Leave API key empty and click "保存并一键测通三路服务"
    fireEvent.click(screen.getByTestId('hub-dashscope-apply-btn'));

    expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining('API Key'));
    expect(updateSpy).not.toHaveBeenCalled();
    expect(testSpy).not.toHaveBeenCalled();
    // Providers must remain untouched ('mock') instead of switching to broken unconfigured dashscope
    expect(useSettingsStore.getState().settings.asr.provider).toBe('mock');
    warnSpy.mockRestore();
  });
});
