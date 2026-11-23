import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS, type AppSettings, type UsageSummaryResponse } from '../src/types/contract';

describe('V1.0.1 SettingsPage UX & DashScope ASR', () => {
  beforeEach(() => {
    useSettingsStore.getState().reset();
    useConnectionStore.setState({ apiClient: null, bridgeAvailable: false });
    useMeetingStore.getState().reset();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    delete (window as { copilotBridge?: unknown }).copilotBridge;
  });

  it('auto-saves dirty settings before connectivity test and supports DashScope ASR single-key input', async () => {
    let savedSettings: AppSettings = structuredClone(DEFAULT_APP_SETTINGS);
    const callOrder: string[] = [];

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:41234',
      token: 'tok-v101',
    });

    vi.spyOn(apiClient, 'getSettings').mockImplementation(async () => structuredClone(savedSettings));
    vi.spyOn(apiClient, 'updateSettings').mockImplementation(async (next) => {
      callOrder.push(`PUT:${next.asr.provider}:${next.asr.engine}`);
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
      backend: 'mock',
      is_mock: true,
      outputs: [],
      inputs: [],
    });
    vi.spyOn(apiClient, 'getUsageSummary').mockResolvedValue({
      meeting: null,
      total: {
        meeting_count: 0,
        asr_duration_s: 0,
        llm_input_tokens: 0,
        llm_output_tokens: 0,
        embedding_tokens: 0,
        estimated_cost_cny: 0,
        has_mock_usage: true,
      },
    });
    vi.spyOn(apiClient, 'testConnectivity').mockImplementation(async (req) => {
      callOrder.push(`TEST:${req.target}:${savedSettings.asr.provider}`);
      return {
        target: req.target,
        provider: savedSettings.asr.provider,
        ok: true,
        latency_ms: 42,
        message: 'Connected to Alibaba Cloud DashScope ASR (paraformer-realtime-v2)',
        is_mock: false,
      };
    });

    const saveSecretsMock = vi.fn().mockResolvedValue({
      synced: true,
      asr_configured: true,
      llm_key_count: 0,
      embedding_configured: false,
      error: null,
    });
    (window as { copilotBridge?: unknown }).copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn().mockResolvedValue({
        encryptionAvailable: true,
        asrConfigured: false,
        llmProfileIds: [],
        embeddingConfigured: false,
      }),
      saveSecrets: saveSecretsMock,
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
    };

    useConnectionStore.setState({ apiClient, bridgeAvailable: true });

    render(<SettingsPage />);
    await waitFor(() => expect(apiClient.getSettings).toHaveBeenCalled());

    // Switch to Advanced Mix-and-Match mode to configure ASR independently
    fireEvent.click(screen.getByTestId('settings-advanced-mode-toggle'));

    // Switch ASR provider to DashScope -> engine auto-switches to paraformer-realtime-v2
    const providerSelect = screen.getByLabelText('ASR 服务商') as HTMLSelectElement;
    fireEvent.change(providerSelect, { target: { value: 'dashscope' } });

    const engineInput = screen.getByLabelText('识别引擎模型') as HTMLInputElement;
    expect(engineInput.value).toBe('paraformer-realtime-v2');

    // Single DashScope API key input is shown & saves with sentinel secret_id
    const keyInput = screen.getByTestId('asr-dashscope-key-input');
    fireEvent.change(keyInput, { target: { value: 'sk-aliyun-test-key' } });
    fireEvent.click(screen.getByRole('button', { name: '加密保存并同步' }));

    await waitFor(() =>
      expect(saveSecretsMock).toHaveBeenCalledWith({
        asr: {
          secret_id: '__dashscope_api_key__',
          secret_key: 'sk-aliyun-test-key',
        },
      }),
    );

    // Change engine again without clicking top Save, then click "测试 ASR 连接"
    fireEvent.change(engineInput, { target: { value: 'fun-asr-realtime' } });
    fireEvent.click(screen.getByRole('button', { name: '测试 ASR 连接' }));

    await waitFor(() =>
      expect(callOrder).toContain('PUT:dashscope:fun-asr-realtime'),
    );
    await waitFor(() =>
      expect(callOrder).toContain('TEST:asr:dashscope'),
    );
    expect(callOrder.indexOf('PUT:dashscope:fun-asr-realtime')).toBeLessThan(
      callOrder.indexOf('TEST:asr:dashscope'),
    );
  });

  it('falls back to total usage summary when active meeting_id returns 404 MEETING_NOT_FOUND', async () => {
    const fallbackSummary: UsageSummaryResponse = {
      meeting: null,
      total: {
        meeting_count: 1,
        asr_duration_s: 120,
        llm_input_tokens: 500,
        llm_output_tokens: 300,
        embedding_tokens: 1000,
        estimated_cost_cny: 0,
        has_mock_usage: true,
      },
    };

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:41234',
      token: 'tok-v101',
    });
    vi.spyOn(apiClient, 'getSettings').mockResolvedValue(structuredClone(DEFAULT_APP_SETTINGS));
    vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
      backend: 'mock',
      is_mock: true,
      outputs: [],
      inputs: [],
    });
    const usageSpy = vi
      .spyOn(apiClient, 'getUsageSummary')
      .mockImplementation(async (meetingId?: string | null) => {
        if (meetingId) {
          throw new ApiClientError('Meeting deleted', 404, 'MEETING_NOT_FOUND');
        }
        return fallbackSummary;
      });

    useMeetingStore.setState({ meetingId: 'mtg_deleted_999' });
    useConnectionStore.setState({ apiClient, bridgeAvailable: false });

    render(<UsageOverviewPage />);

    await waitFor(() => expect(usageSpy).toHaveBeenCalledWith('mtg_deleted_999'));
    await waitFor(() => expect(usageSpy).toHaveBeenCalledWith());
    expect(screen.queryByText(/Meeting deleted/)).toBeNull();
  });
});
