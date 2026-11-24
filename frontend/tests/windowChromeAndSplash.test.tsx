import fs from 'node:fs';
import path from 'node:path';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  getTitleBarThemeConfig,
  normalizeWindowTheme,
  SplashHandoffCoordinator,
  SplashStateBuffer,
  TITLE_BAR_OVERLAY_HEIGHT,
} from '../electron/windowChrome';
import { App } from '../src/App';
import { DocumentPreviewDrawer } from '../src/components/kb/DocumentPreviewDrawer';
import { TopStatusBar } from '../src/components/TopStatusBar';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useThemeStore } from '../src/stores/themeStore';

describe('Frameless Desktop Chrome & Startup Splash Animation', () => {
  beforeEach(() => {
    localStorage.clear();
    useThemeStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      wsState: 'disconnected',
      apiClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    delete window.copilotBridge;
  });

  it('computes transparent theme-aware Windows titleBarOverlay configs matching 52px TopStatusBar', () => {
    const light = getTitleBarThemeConfig('light');
    expect(light.backgroundColor).toBe('#F5F6F8');
    expect(light.overlay).toEqual({
      color: 'rgba(0, 0, 0, 0)',
      symbolColor: '#1F2329',
      height: TITLE_BAR_OVERLAY_HEIGHT,
    });
    expect(TITLE_BAR_OVERLAY_HEIGHT).toBe(51);

    const dark = getTitleBarThemeConfig('dark');
    expect(dark.backgroundColor).toBe('#14161A');
    expect(dark.overlay).toEqual({
      color: 'rgba(0, 0, 0, 0)',
      symbolColor: '#F3F4F6',
      height: 51,
    });

    expect(normalizeWindowTheme('dark')).toBe('dark');
    expect(normalizeWindowTheme('light')).toBe('light');
    expect(normalizeWindowTheme('invalid')).toBe('light');
  });

  it('SplashHandoffCoordinator honors minimum display time on fast boots and never flickers', () => {
    vi.useFakeTimers();
    let clock = 1000;
    const onHandoff = vi.fn();

    const coordinator = new SplashHandoffCoordinator({
      minDisplayMs: 1000,
      maxWaitMs: 5000,
      now: () => clock,
      onHandoff,
    });

    coordinator.markSplashShown();
    clock += 200;
    coordinator.markMainReady();
    expect(onHandoff).not.toHaveBeenCalled();

    clock += 100;
    coordinator.markBackendSettled();
    // Only 300ms elapsed since splash shown; must wait remaining 700ms
    expect(onHandoff).not.toHaveBeenCalled();

    vi.advanceTimersByTime(699);
    expect(onHandoff).not.toHaveBeenCalled();

    vi.advanceTimersByTime(1);
    expect(onHandoff).toHaveBeenCalledTimes(1);
    expect(onHandoff).toHaveBeenCalledWith('ready');
    expect(coordinator.hasHandedOff()).toBe(true);
    coordinator.dispose();
  });

  it('SplashHandoffCoordinator hands off immediately when elapsed >= minDisplayMs', () => {
    vi.useFakeTimers();
    let clock = 0;
    const onHandoff = vi.fn();

    const coordinator = new SplashHandoffCoordinator({
      minDisplayMs: 1000,
      maxWaitMs: 5000,
      now: () => clock,
      onHandoff,
    });

    coordinator.markSplashShown();
    clock = 1400;
    coordinator.markMainReady();
    coordinator.markBackendSettled();

    expect(onHandoff).toHaveBeenCalledTimes(1);
    expect(onHandoff).toHaveBeenCalledWith('ready');
    coordinator.dispose();
  });

  it('SplashHandoffCoordinator enforces unconditional maxWaitMs timeout and clean dispose', () => {
    vi.useFakeTimers();
    const onTimeout = vi.fn();

    // Even if markSplashShown() and markBackendSettled() never fire, maxWaitMs guarantees reveal
    const stalled = new SplashHandoffCoordinator({
      minDisplayMs: 1000,
      maxWaitMs: 4000,
      onHandoff: onTimeout,
    });
    vi.advanceTimersByTime(4000);
    expect(onTimeout).toHaveBeenCalledTimes(1);
    expect(onTimeout).toHaveBeenCalledWith('timeout');
    stalled.dispose();

    // Disposing before timeout prevents any late handoff callback
    const onDisposed = vi.fn();
    const cancelled = new SplashHandoffCoordinator({
      minDisplayMs: 1000,
      maxWaitMs: 4000,
      onHandoff: onDisposed,
    });
    cancelled.dispose();
    vi.advanceTimersByTime(10_000);
    expect(onDisposed).not.toHaveBeenCalled();
  });

  it('TopStatusBar enables drag region and reserves right inset for Windows caption buttons only in desktop mode', () => {
    const { rerender } = render(<TopStatusBar activeTab="meeting" />);
    const header = screen.getByTestId('top-status-bar');
    expect(header.className).toContain('app-drag-region');
    expect(header.className).toContain('pr-5');
    expect(header.className).not.toContain('pr-[152px]');
    expect(screen.getByTestId('command-palette-trigger').className).toContain('app-no-drag');

    act(() => {
      useConnectionStore.setState({ bridgeAvailable: true });
    });
    rerender(<TopStatusBar activeTab="meeting" />);
    expect(screen.getByTestId('top-status-bar').className).toContain('pr-[152px]');
  });

  it('SplashStateBuffer retains pre-dom-ready updates, flushes once on dom-ready, and never regresses progress', () => {
    const buffer = new SplashStateBuffer({
      theme: 'dark',
      version: '1.1.4',
      status: '正在初始化桌面工作区…',
      progress: 24,
    });

    // Before dom-ready, early updates are buffered (not dropped!) and return null
    expect(
      buffer.merge({ status: '正在启动本地语音与检索推理引擎…', progress: 56 }),
    ).toBeNull();
    // Stale lower progress must not overwrite newer stage
    expect(buffer.merge({ status: '旧阶段', progress: 24 })).toBeNull();

    // Flushing on dom-ready delivers full merged snapshot (theme + version + 56% + latest caption)
    const flushed = buffer.markDomReady();
    expect(flushed).toEqual({
      theme: 'dark',
      version: '1.1.4',
      status: '正在启动本地语音与检索推理引擎…',
      progress: 56,
    });

    // Post-dom-ready updates emit immediately while staying strictly monotonic
    expect(buffer.merge({ status: '回退测试', progress: 40 })).toEqual({
      theme: 'dark',
      version: '1.1.4',
      status: '正在启动本地语音与检索推理引擎…',
      progress: 56,
    });
    expect(buffer.merge({ status: '准备就绪', progress: 100, exiting: true })).toEqual({
      theme: 'dark',
      version: '1.1.4',
      status: '准备就绪',
      progress: 100,
      exiting: true,
    });
  });

  it('App syncs resolvedTheme to desktop bridge setTitleBarTheme on mount and theme change', async () => {
    const setTitleBarTheme = vi.fn(async () => undefined);
    const initSpy = vi
      .spyOn(useConnectionStore.getState(), 'initialize')
      .mockResolvedValue(undefined);
    window.copilotBridge = {
      getBackendConnection: vi.fn(async () => ({
        baseUrl: 'http://127.0.0.1:50000',
        wsUrl: 'ws://127.0.0.1:50000/ws/v1/live',
        token: 't'.repeat(64),
        mode: 'managed' as const,
        state: 'ready' as const,
        version: '1.1.3',
        error: null,
      })),
      getAppStatus: vi.fn(async () => ({
        backendReady: true,
        backendState: 'ready' as const,
        mode: 'managed' as const,
        version: '1.1.3',
        dataDir: 'C:/tmp',
        encryptionAvailable: true,
        lastSecretSyncAt: null,
        lastSecretSyncError: null,
        error: null,
      })),
      getSecretStatus: vi.fn(async () => ({
        encryptionAvailable: true,
        asrConfigured: false,
        llmKeyProfileIds: [],
        embeddingConfigured: false,
      })),
      saveSecrets: vi.fn(),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
      setTitleBarTheme,
    };

    useThemeStore.getState().setTheme('dark');
    render(<App />);
    await waitFor(() => {
      expect(setTitleBarTheme).toHaveBeenCalledWith('dark');
    });

    act(() => {
      useThemeStore.getState().setTheme('light');
    });
    await waitFor(() => {
      expect(setTitleBarTheme).toHaveBeenCalledWith('light');
    });
    expect(initSpy).toHaveBeenCalled();
  });

  it('DocumentPreviewDrawer clears the 52px integrated titlebar so close button never collides with OS controls', () => {
    render(
      <DocumentPreviewDrawer
        open
        loading={false}
        data={null}
        highlightChunkId={null}
        error={null}
        onClose={vi.fn()}
      />,
    );

    const drawer = screen.getByTestId('document-preview-drawer');
    expect(drawer.className).toContain('top-[52px]');
    expect(drawer.className).toContain('h-[calc(100%-52px)]');
    expect(drawer.className).toContain('sm:w-[65vw]');
  });

  it('public/splash.html enforces strict script-none CSP and provides all required splash DOM hooks', () => {
    const splashPath = path.resolve(__dirname, '..', 'public', 'splash.html');
    const html = fs.readFileSync(splashPath, 'utf-8');

    expect(html).toContain("default-src 'none'; style-src 'unsafe-inline';");
    expect(html).not.toContain('<script');
    expect(html).toContain('id="splash-card"');
    expect(html).toContain('id="splash-status"');
    expect(html).toContain('id="splash-bar-fill"');
    expect(html).toContain('id="splash-version"');
    expect(html).toContain('prefers-reduced-motion');
  });
});
