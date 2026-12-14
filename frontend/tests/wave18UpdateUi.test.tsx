import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

interface UpdateState {
  phase:
    | 'disabled'
    | 'idle'
    | 'checking'
    | 'available'
    | 'not-available'
    | 'downloading'
    | 'downloaded'
    | 'error';
  configured: boolean;
  feedUrl: string | null;
  currentVersion: string;
  availableVersion: string | null;
  progressPercent: number | null;
  message: string;
  error: string | null;
  checkedAt: number | null;
  installDeferred: boolean;
  installOnQuit: boolean;
}

function updateState(partial: Partial<UpdateState>): UpdateState {
  return {
    phase: 'idle',
    configured: true,
    feedUrl: 'https://updates.example.com/win',
    currentVersion: '1.11.0',
    availableVersion: null,
    progressPercent: null,
    message: '尚未检查更新',
    error: null,
    checkedAt: null,
    installDeferred: false,
    installOnQuit: false,
    ...partial,
  };
}

interface Harness {
  checkForUpdates: ReturnType<typeof vi.fn>;
  installUpdateNow: ReturnType<typeof vi.fn>;
  deferUpdateInstall: ReturnType<typeof vi.fn>;
  push: (state: UpdateState) => void;
}

function setup(initial: UpdateState, options: { withBridge?: boolean } = {}): Harness {
  const apiClient = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:41234',
    token: 'tok-wave18',
  });
  vi.spyOn(apiClient, 'getSettings').mockResolvedValue(structuredClone(DEFAULT_APP_SETTINGS));
  vi.spyOn(apiClient, 'getAudioDevices').mockResolvedValue({
    backend: 'mock',
    is_mock: true,
    outputs: [],
    inputs: [],
  });

  const checkForUpdates = vi.fn(async () => updateState({ phase: 'checking', message: '正在检查更新…' }));
  const installUpdateNow = vi.fn(async () => true);
  const deferUpdateInstall = vi.fn(async () => true);
  let listener: ((state: UpdateState) => void) | null = null;

  if (options.withBridge !== false) {
    (window as { copilotBridge?: unknown }).copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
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
      getUpdateState: vi.fn(async () => initial),
      checkForUpdates,
      installUpdateNow,
      deferUpdateInstall,
      onUpdateStateChange: vi.fn((cb: (state: UpdateState) => void) => {
        listener = cb;
        return () => {
          listener = null;
        };
      }),
    };
  }

  useConnectionStore.setState({ apiClient, bridgeAvailable: options.withBridge !== false });

  return {
    checkForUpdates,
    installUpdateNow,
    deferUpdateInstall,
    push: (state) => {
      act(() => {
        listener?.(state);
      });
    },
  };
}

describe('Wave 18 update status UI (M18-FE-003)', () => {
  async function settle(): Promise<void> {
    // Let the initial settings / update-state loads resolve inside act()
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
  }

  beforeEach(() => {
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({ apiClient: null, bridgeAvailable: false });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    delete (window as { copilotBridge?: unknown }).copilotBridge;
  });

  it('shows the unconfigured state and never asks the backend when no feed is configured', async () => {
    const harness = setup(
      updateState({
        phase: 'disabled',
        configured: false,
        feedUrl: null,
        message: '未配置更新源，自动更新已关闭',
      }),
    );

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));

    await waitFor(() => {
      expect(screen.getByTestId('update-status-text')).toHaveTextContent(
        '未配置更新源，自动更新已关闭',
      );
    });

    // The manual button only goes through the main-process bridge
    fireEvent.click(screen.getByTestId('check-update-btn'));
    await waitFor(() => {
      expect(harness.checkForUpdates).toHaveBeenCalledTimes(1);
    });
  });

  it('shows 已是最新 after a manual check', async () => {
    const harness = setup(updateState({ phase: 'idle' }));
    harness.checkForUpdates.mockResolvedValue(
      updateState({
        phase: 'not-available',
        message: '已是最新（v1.11.0）',
        checkedAt: 1_700_000_000_000,
      }),
    );

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await waitFor(() => {
      expect(screen.getByTestId('update-status-text')).toHaveTextContent('尚未检查更新');
    });

    fireEvent.click(screen.getByTestId('check-update-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('update-status-text')).toHaveTextContent('已是最新（v1.11.0）');
    });
  });

  it('follows main-process state pushes: 发现新版本 → 下载中 xx% → 下载完成 with install choices', async () => {
    const harness = setup(updateState({ phase: 'idle' }));

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await waitFor(() => {
      expect(screen.getByTestId('check-update-btn')).toBeInTheDocument();
    });

    harness.push(
      updateState({
        phase: 'available',
        availableVersion: '1.12.0',
        message: '发现新版本 v1.12.0，正在后台下载',
      }),
    );
    expect(screen.getByTestId('update-status-text')).toHaveTextContent('发现新版本 v1.12.0');

    harness.push(
      updateState({
        phase: 'downloading',
        availableVersion: '1.12.0',
        progressPercent: 42,
        message: '下载中 42%',
      }),
    );
    expect(screen.getByTestId('update-status-text')).toHaveTextContent('下载中 42%');
    expect(screen.getByTestId('update-download-progress')).toHaveAttribute('aria-valuenow', '42');
    expect(screen.getByTestId('check-update-btn')).toBeDisabled();

    harness.push(
      updateState({
        phase: 'downloaded',
        availableVersion: '1.12.0',
        progressPercent: 100,
        message: '下载完成：v1.12.0',
      }),
    );
    expect(screen.getByTestId('update-status-text')).toHaveTextContent('下载完成：v1.12.0');

    fireEvent.click(screen.getByTestId('install-update-now-btn'));
    await waitFor(() => {
      expect(harness.installUpdateNow).toHaveBeenCalledTimes(1);
    });

    fireEvent.click(screen.getByTestId('install-update-later-btn'));
    await waitFor(() => {
      expect(harness.deferUpdateInstall).toHaveBeenCalledTimes(1);
    });
  });

  it('shows 检查失败 for an error state', async () => {
    const harness = setup(updateState({ phase: 'idle' }));

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await settle();

    harness.push(
      updateState({
        phase: 'error',
        error: '连接更新源失败，请检查网络或代理设置',
        message: '检查失败：连接更新源失败，请检查网络或代理设置',
      }),
    );

    expect(screen.getByTestId('update-status-text')).toHaveTextContent('检查失败');
    expect(screen.queryByTestId('install-update-now-btn')).toBeNull();
  });

  it('does not offer an immediate restart while a meeting is in progress', async () => {
    const harness = setup(updateState({ phase: 'idle' }));

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await settle();

    harness.push(
      updateState({
        phase: 'downloaded',
        availableVersion: '1.12.0',
        progressPercent: 100,
        installDeferred: true,
        message: '下载完成：v1.12.0',
      }),
    );

    expect(screen.getByTestId('update-install-deferred')).toHaveTextContent('会议进行中');
    expect(screen.getByTestId('install-update-now-btn')).toBeDisabled();
  });

  it('disables the check button outside the desktop client', async () => {
    setup(updateState({ phase: 'idle' }), { withBridge: false });

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await settle();

    expect(screen.getByTestId('check-update-btn')).toBeDisabled();
    expect(screen.getByTestId('update-status-text')).toHaveTextContent(
      '检查更新仅在桌面客户端中可用',
    );
  });
});
