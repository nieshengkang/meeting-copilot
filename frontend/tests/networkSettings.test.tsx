import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { CopilotBridgeApi } from '../src/types/bridge';
import { DEFAULT_APP_SETTINGS, type NetworkDiagnoseResponse } from '../src/types/contract';

const DIAGNOSTICS: NetworkDiagnoseResponse = {
  mode: 'custom',
  proxy: {
    configured: true,
    source: 'custom',
    url: 'http://127.0.0.1:7890',
    has_credentials: false,
  },
  ok: false,
  checks: [
    {
      id: 'llm_dns',
      service: 'llm',
      stage: 'dns',
      status: 'failed',
      latency_ms: 21,
      code: 'NETWORK_DNS_FAILED',
      message: 'LLM 域名解析失败',
      advice: '检查本机网络与 DNS',
      via: 'direct',
    },
    {
      id: 'llm_https',
      service: 'llm',
      stage: 'https',
      status: 'ok',
      latency_ms: 120,
      code: null,
      message: 'Connected to LLM provider',
      advice: '',
      via: 'proxy',
    },
  ],
};

describe('Settings network policy and diagnostics UI', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      apiClient: null,
      wsClient: null,
    });
  });

  it('configures custom proxy and renders actionable LLM/DNS diagnostics', async () => {
    const apiClient = {
      getSettings: vi.fn(async () => ({
        ...DEFAULT_APP_SETTINGS,
        audio: {
          ...DEFAULT_APP_SETTINGS.audio,
          output_device_id: 'wasapi-loopback-1',
          input_device_id: 'wasapi-mic-2',
        },
      })),
      getAudioDevices: vi.fn(async () => ({
        outputs: [],
        inputs: [],
        backend: 'wasapi',
        is_mock: false,
      })),
      diagnoseNetwork: vi.fn(async () => DIAGNOSTICS),
      updateSettings: vi.fn(async (payload) => payload),
    } as unknown as LocalCoreApiClient;

    const bridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: false,
        llmKeyProfileIds: [],
        embeddingConfigured: false,
        proxyPasswordConfigured: false,
      })),
      saveSecrets: vi.fn(),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
      getSystemProxyInfo: vi.fn(async () => ({
        state: 'proxy' as const,
        proxyUrl: 'http://127.0.0.1:7890',
        raw: 'PROXY 127.0.0.1:7890',
        source: 'windows' as const,
        message: '已解析 Windows 系统代理：http://127.0.0.1:7890',
      })),
    } satisfies CopilotBridgeApi;
    window.copilotBridge = bridge;
    useConnectionStore.setState({ apiClient });

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-network'));
    expect(await screen.findByTestId('settings-panel-network')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('网络连接方式'), { target: { value: 'system' } });
    fireEvent.click(screen.getByTestId('settings-network-refresh-system-proxy'));
    await waitFor(() =>
      expect(screen.getAllByText(/已解析 Windows 系统代理/).length).toBeGreaterThan(0),
    );

    fireEvent.change(screen.getByLabelText('网络连接方式'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByTestId('settings-network-proxy-host'), {
      target: { value: '127.0.0.1' },
    });
    fireEvent.change(screen.getByTestId('settings-network-proxy-port'), {
      target: { value: '7890' },
    });
    expect(useSettingsStore.getState().settings.network.proxy_url).toBe(
      'http://127.0.0.1:7890',
    );

    fireEvent.change(screen.getByTestId('settings-network-no-proxy'), {
      target: { value: 'localhost,127.0.0.1,.corp.internal' },
    });
    expect(useSettingsStore.getState().settings.network.no_proxy).toContain('.corp.internal');

    fireEvent.click(screen.getByTestId('settings-network-diagnose-btn'));
    expect(await screen.findByTestId('settings-network-diagnostics-list')).toBeInTheDocument();
    expect(screen.getByText(/NETWORK_DNS_FAILED/)).toBeInTheDocument();
    expect(screen.getByText(/检查本机网络与 DNS/)).toBeInTheDocument();
    expect(apiClient.diagnoseNetwork).toHaveBeenCalledWith({ timeout_ms: 5000 });
  });
});
