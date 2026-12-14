import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient, type FetchImpl } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

const TOKEN = 'tok-wave18';

interface Harness {
  apiClient: LocalCoreApiClient;
  fetchMock: ReturnType<typeof vi.fn>;
  openLogsDirectory: ReturnType<typeof vi.fn>;
  downloads: string[];
  restoreDownloadStubs: () => void;
}

function setupHarness(
  diagnosticsResponse: () => Response | Promise<Response>,
  options: { appVersion?: string | null } = {},
): Harness {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith('/api/v1/diagnostics/export')) {
      return diagnosticsResponse();
    }
    return new Response('not found', { status: 404 });
  });

  const apiClient = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:41234',
    token: TOKEN,
    fetchFn: fetchMock as unknown as FetchImpl,
  });
  vi.spyOn(apiClient, 'getSettings').mockResolvedValue(structuredClone(DEFAULT_APP_SETTINGS));
  vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
    backend: 'mock',
    is_mock: true,
    outputs: [],
    inputs: [],
  });

  const openLogsDirectory = vi.fn(async () => ({
    opened: true,
    path: 'C:\\mock\\data\\logs',
  }));
  (window as { copilotBridge?: unknown }).copilotBridge = {
    getBackendConnection: vi.fn(),
    getAppStatus: vi.fn(),
    getAppVersion:
      options.appVersion === null
        ? undefined
        : vi.fn(async () => options.appVersion ?? '1.11.0'),
    getSecretStatus: vi.fn().mockResolvedValue({
      encryptionAvailable: true,
      asrConfigured: false,
      llmKeyProfileIds: [],
      embeddingConfigured: false,
    }),
    saveSecrets: vi.fn(),
    clearSecret: vi.fn(),
    restartBackend: vi.fn(),
    onBackendStatusChange: vi.fn(() => () => undefined),
    openLogsDirectory,
  };

  // jsdom has no blob URL support: stub it and capture the suggested download filename
  const downloads: string[] = [];
  const originalCreate = (URL as { createObjectURL?: unknown }).createObjectURL;
  const originalRevoke = (URL as { revokeObjectURL?: unknown }).revokeObjectURL;
  const originalClick = HTMLAnchorElement.prototype.click;
  Object.defineProperty(URL, 'createObjectURL', {
    value: vi.fn(() => 'blob:mock-diagnostics'),
    configurable: true,
    writable: true,
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    value: vi.fn(),
    configurable: true,
    writable: true,
  });
  HTMLAnchorElement.prototype.click = function click(this: HTMLAnchorElement) {
    downloads.push(this.download);
  };

  useConnectionStore.setState({ apiClient, bridgeAvailable: true });

  return {
    apiClient,
    fetchMock,
    openLogsDirectory,
    downloads,
    restoreDownloadStubs: () => {
      HTMLAnchorElement.prototype.click = originalClick;
      Object.defineProperty(URL, 'createObjectURL', {
        value: originalCreate,
        configurable: true,
        writable: true,
      });
      Object.defineProperty(URL, 'revokeObjectURL', {
        value: originalRevoke,
        configurable: true,
        writable: true,
      });
    },
  };
}

function zipResponse(headers: Record<string, string>): Response {
  return new Response(new Uint8Array([0x50, 0x4b, 0x03, 0x04]), {
    status: 200,
    headers: { 'Content-Type': 'application/zip', ...headers },
  });
}

function jsonError(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ error: { code, message } }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Wave 18 diagnostics export & logs UI (M18-FE-001)', () => {
  let harness: Harness | null = null;

  beforeEach(() => {
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ apiClient: null, bridgeAvailable: false });
  });

  afterEach(() => {
    cleanup();
    harness?.restoreDownloadStubs();
    harness = null;
    vi.restoreAllMocks();
    delete (window as { copilotBridge?: unknown }).copilotBridge;
  });

  it('downloads the diagnostics zip with the auth token and shows filename + client version', async () => {
    harness = setupHarness(() =>
      zipResponse({
        'Content-Disposition':
          'attachment; filename="meeting-copilot-diagnostics-2026-12-14.zip"',
      }),
    );

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent(
        'meeting-copilot-diagnostics-2026-12-14.zip',
      );
    });
    expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent('客户端 v1.11.0');

    // Downloaded through the authenticated apiClient (not a raw fetch)
    const call = harness.fetchMock.mock.calls.find((c) =>
      String(c[0]).endsWith('/api/v1/diagnostics/export'),
    );
    expect(call).toBeDefined();
    const init = call?.[1] as RequestInit;
    expect((init.headers as Record<string, string>)['X-MC-Token']).toBe(TOKEN);
    expect(init.method).toBe('GET');
    expect(harness.downloads).toEqual(['meeting-copilot-diagnostics-2026-12-14.zip']);
  });

  it('falls back to a local-date filename when Content-Disposition is absent', async () => {
    harness = setupHarness(() => zipResponse({}));

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));

    const now = new Date();
    const expected = `meeting-copilot-diagnostics-${now.getFullYear()}-${String(
      now.getMonth() + 1,
    ).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}.zip`;
    await waitFor(() => {
      expect(harness?.downloads).toEqual([expected]);
    });
    expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent(expected);
  });

  it('shows a readable error on 401 and downloads nothing', async () => {
    harness = setupHarness(() =>
      jsonError(401, 'UNAUTHORIZED', 'Invalid or missing auth token'),
    );

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent('鉴权未通过');
    });
    expect(screen.getByTestId('export-diagnostics-status')).not.toHaveTextContent(
      'Invalid or missing auth token',
    );
    expect(harness.downloads).toEqual([]);
  });

  it('shows a readable error on 404 / 500 / network failure', async () => {
    harness = setupHarness(() => jsonError(404, 'NOT_FOUND', 'Not Found'));
    const { unmount } = render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent(
        '尚未提供诊断包导出接口',
      );
    });
    unmount();

    harness.restoreDownloadStubs();
    harness = setupHarness(() => jsonError(500, 'INTERNAL_ERROR', 'Internal server error'));
    const second = render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent(
        '导出诊断包失败：Internal server error',
      );
    });
    second.unmount();

    harness.restoreDownloadStubs();
    harness = setupHarness(() => {
      throw new TypeError('fetch failed');
    });
    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('export-diagnostics-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('export-diagnostics-status')).toHaveTextContent(
        '未能连接本地引擎',
      );
    });
    expect(harness.downloads).toEqual([]);
  });

  it('opens the real logs directory through the desktop bridge', async () => {
    harness = setupHarness(() => zipResponse({}));

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    fireEvent.click(screen.getByTestId('open-logs-dir-btn'));

    await waitFor(() => {
      expect(harness?.openLogsDirectory).toHaveBeenCalledTimes(1);
    });
  });

  it('disables the export button until the local engine is ready', () => {
    harness = setupHarness(() => zipResponse({}));
    useConnectionStore.setState({ apiClient: null, bridgeAvailable: true });

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));

    expect(screen.getByTestId('export-diagnostics-btn')).toBeDisabled();
  });
});
