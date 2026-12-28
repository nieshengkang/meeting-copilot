import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { BottomStatusBar } from '../src/components/BottomStatusBar';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import {
  Badge,
  Button,
  EmptyState,
  Input,
  Switch,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '../src/components/ui';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { UI_PREF_KEYS, syncSidebarLayout, useThemeStore } from '../src/stores/themeStore';
import type { CopilotBridgeApi } from '../src/types/bridge';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function mockMatchMedia(prefersDark: boolean) {
  let dark = prefersDark;
  const listeners = new Set<(e: MediaQueryListEvent) => void>();
  const mql = {
    get matches() {
      return dark;
    },
    media: '(prefers-color-scheme: dark)',
    onchange: null,
    addEventListener: vi.fn((_event: string, cb: (e: MediaQueryListEvent) => void) => {
      listeners.add(cb);
    }),
    removeEventListener: vi.fn((_event: string, cb: (e: MediaQueryListEvent) => void) => {
      listeners.delete(cb);
    }),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  };

  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn(() => mql),
  });

  return {
    setPrefersDark(next: boolean) {
      dark = next;
      const evt = { matches: next, media: mql.media } as MediaQueryListEvent;
      listeners.forEach((cb) => cb(evt));
    },
  };
}

describe('M6-UI-001 Phase 1 — Enterprise Shell, Theme, Diagnostics, Command Palette & Onboarding', () => {
  const originalBridge = window.copilotBridge;
  const originalMatchMedia = window.matchMedia;

  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
    delete document.documentElement.dataset.theme;

    useThemeStore.getState().reset();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useKbStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      heartbeatLatencyMs: null,
      lastWsError: null,
      apiClient: null,
      wsClient: null,
      unsubscribeBridge: null,
    });
  });

  afterEach(() => {
    window.copilotBridge = originalBridge;
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: originalMatchMedia,
    });
  });

  it('adapts a fresh wide workspace to recording without overwriting a pinned sidebar', () => {
    const width = window.innerWidth;
    try {
      window.innerWidth = 1440;
      syncSidebarLayout(false);
      expect(useThemeStore.getState().sidebarCollapsed).toBe(false);
      syncSidebarLayout(true);
      expect(useThemeStore.getState().sidebarCollapsed).toBe(true);
      expect(localStorage.getItem(UI_PREF_KEYS.sidebarCollapsed)).toBeNull();
      useThemeStore.getState().setSidebarCollapsed(false);
      syncSidebarLayout(true);
      expect(useThemeStore.getState().sidebarCollapsed).toBe(false);
    } finally {
      window.innerWidth = width;
    }
  });

  it('lands on meeting tab by default, removes dev/milestone badges, and collapses/expands sidebar with persistence', () => {
    render(<App />);

    // Default active tab is 'meeting' with frameless window controls (Figma Screen A)
    const meetingNav = screen.getByTestId('nav-item-meeting');
    expect(meetingNav).toHaveAttribute('aria-current', 'page');
    expect(screen.getByTestId('meeting-window-controls')).toBeInTheDocument();

    // Zero developer/milestone badges in Sidebar
    const sidebar = screen.getByTestId('app-sidebar');
    expect(sidebar).not.toHaveTextContent('V1');
    expect(sidebar).not.toHaveTextContent('M5');
    expect(sidebar).not.toHaveTextContent('里程碑');
    expect(sidebar).not.toHaveTextContent('127.0.0.1');

    // Fresh installs use the compact rail. Both states persist across launches.
    expect(sidebar).toHaveAttribute('data-collapsed', 'true');
    expect(sidebar.className).toContain('w-[70px]');

    fireEvent.click(screen.getByTestId('sidebar-collapse-toggle'));
    expect(sidebar).toHaveAttribute('data-collapsed', 'false');
    expect(sidebar.className).toContain('w-[214px]');
    expect(localStorage.getItem(UI_PREF_KEYS.sidebarCollapsed)).toBe('0');

    fireEvent.click(screen.getByTestId('sidebar-collapse-toggle'));
    expect(sidebar).toHaveAttribute('data-collapsed', 'true');
    expect(localStorage.getItem(UI_PREF_KEYS.sidebarCollapsed)).toBe('1');
  });

  it('switches light -> dark -> system theme and synchronizes .dark class on documentElement', async () => {
    const mediaCtrl = mockMatchMedia(true);

    render(<App />);

    // Default theme is light
    expect(useThemeStore.getState().theme).toBe('light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);

    // Switch to dark via Ctrl+K Command Palette (Screen K unified frameless shell)
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    const darkOption = await screen.findByTestId('cmd-theme-dark');
    fireEvent.click(darkOption);

    await waitFor(() => {
      expect(useThemeStore.getState().theme).toBe('dark');
      expect(useThemeStore.getState().resolvedTheme).toBe('dark');
      expect(document.documentElement.classList.contains('dark')).toBe(true);
      expect(localStorage.getItem(UI_PREF_KEYS.theme)).toBe('dark');
    });

    // Switch to system (OS prefers dark => stays dark, then OS flips to light => removes .dark)
    act(() => {
      useThemeStore.getState().setTheme('system');
    });
    expect(useThemeStore.getState().resolvedTheme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);

    act(() => {
      mediaCtrl.setPrefersDark(false);
    });
    await waitFor(() => {
      expect(useThemeStore.getState().resolvedTheme).toBe('light');
      expect(document.documentElement.classList.contains('dark')).toBe(false);
    });

    // Switch back to light explicitly
    act(() => {
      useThemeStore.getState().setTheme('light');
    });
    expect(document.documentElement.classList.contains('dark')).toBe(false);
  });

  it('shows engine readiness in BottomStatusBar, opens diagnostic Popover with WS/latency/restart, and surfaces honest mock badge', async () => {
    const restartSpy = vi.fn(async () => undefined);
    const onSelectTabSpy = vi.fn();

    useConnectionStore.setState({
      bridgeAvailable: true,
      connection: {
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/api/v1/ws',
        token: 't'.repeat(64),
        mode: 'managed',
        state: 'ready',
        version: '0.1.0',
        error: null,
      },
      wsState: 'connected',
      heartbeatLatencyMs: 14,
      restartBackend: restartSpy,
    });

    render(<BottomStatusBar onSelectTab={onSelectTabSpy} />);

    // Friendly status label + encryption note + honest demo badge (Figma Screen A copy)
    expect(screen.getByTestId('engine-diagnostic-trigger')).toHaveTextContent(
      '本地引擎就绪',
    );
    expect(screen.getByTestId('bottom-status-bar')).toHaveTextContent(
      '本机加密存储',
    );
    expect(screen.getByTestId('bottom-model-summary')).toHaveTextContent(
      '识别：演示识别',
    );

    const mockBadge = screen.getByTestId('bottom-mock-badge');
    expect(mockBadge).toHaveTextContent('演示模式');
    fireEvent.click(mockBadge);
    expect(onSelectTabSpy).toHaveBeenCalledWith('settings');

    // Open diagnostic Popover
    fireEvent.click(screen.getByTestId('engine-diagnostic-trigger'));
    const popover = await screen.findByTestId('engine-diagnostic-popover');
    expect(popover).toHaveTextContent('系统健康与连接诊断');
    expect(popover).toHaveTextContent('http://127.0.0.1:54321');
    expect(popover).toHaveTextContent('v0.1.0');
    expect(popover).toHaveTextContent('已连接');
    expect(popover).toHaveTextContent('14 ms');
    expect(popover).toHaveTextContent('本地托管');

    // Trigger 1-click engine restart
    fireEvent.click(screen.getByTestId('diagnostic-restart-btn'));
    await waitFor(() => {
      expect(restartSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('opens Command Palette on Ctrl+K, navigates to settings and usage, and switches theme', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: null,
          total: {
            meeting_count: 2,
            asr_duration_s: 90,
            llm_input_tokens: 1200,
            llm_output_tokens: 400,
            embedding_tokens: 300,
            estimated_cost_cny: 0,
            has_mock_usage: true,
          },
        });
      }
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({ outputs: [], inputs: [], backend: 'mock', is_mock: true });
      }
      return jsonRes(DEFAULT_APP_SETTINGS);
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });
    useConnectionStore.setState({ apiClient });
    // Dismiss onboarding so command palette test focuses on palette flows
    useThemeStore.getState().setOnboardingDismissed(true);

    render(<App />);

    // Open via Ctrl+K keyboard shortcut
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(
      await screen.findByTestId('command-palette-dialog'),
    ).toBeInTheDocument();

    // Switch theme to dark via Command Palette
    fireEvent.click(screen.getByTestId('cmd-theme-dark'));
    await waitFor(() => {
      expect(document.documentElement.classList.contains('dark')).toBe(true);
    });
    expect(
      screen.queryByTestId('command-palette-dialog'),
    ).not.toBeInTheDocument();

    // Re-open Command Palette via Ctrl+K and navigate to settings
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(
      await screen.findByTestId('command-palette-dialog'),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('cmd-nav-settings'));
    await waitFor(() => {
      expect(screen.getByTestId('nav-item-settings')).toHaveAttribute(
        'aria-current',
        'page',
      );
      expect(screen.getByTestId('settings-page')).toHaveTextContent('系统设置');
    });

    // Navigate to Usage tab via Sidebar and verify UsageOverviewPage loads data
    fireEvent.click(screen.getByTestId('nav-item-usage'));
    expect(
      await screen.findByTestId('usage-overview-page'),
    ).toBeInTheDocument();
    expect(
      await screen.findByTestId('usage-overview-total-cost'),
    ).toHaveTextContent('¥0.00（演示模式）');
  });

  it('shows first-run welcome page when all providers are default mock after settings load, and dismisses cleanly', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/v1/settings')) {
        return jsonRes(DEFAULT_APP_SETTINGS);
      }
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({ outputs: [], inputs: [], backend: 'mock', is_mock: true });
      }
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: null,
          total: {
            meeting_count: 0,
            asr_duration_s: 0,
            llm_input_tokens: 0,
            llm_output_tokens: 0,
            embedding_tokens: 0,
            estimated_cost_cny: 0,
            has_mock_usage: false,
          },
        });
      }
      return jsonRes({ items: [], active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true } });
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });

    const mockBridge: CopilotBridgeApi = {
      getBackendConnection: vi.fn(async () => ({
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/api/v1/ws',
        token: 't'.repeat(64),
        mode: 'managed' as const,
        state: 'ready' as const,
        version: '0.1.0',
        error: null,
      })),
      getAppStatus: vi.fn(async () => ({
        backendReady: true,
        backendState: 'ready' as const,
        mode: 'managed' as const,
        version: '0.1.0',
        dataDir: 'C:\\mock',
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
    };
    window.copilotBridge = mockBridge;

    // Pre-wire apiClient and simulate loadSettings completing with all-mock settings
    useConnectionStore.setState({ apiClient, initialize: vi.fn(async () => undefined) });

    render(<App />);

    // First-launch welcome appears after loadSettings completes
    const modal = await screen.findByTestId('onboarding-modal');
    expect(modal).toHaveAccessibleName('欢迎使用 Meeting Copilot');
    expect(modal).toHaveTextContent('你好，我是小聆');
    expect(screen.getByTestId('first-launch-step1-btn')).toHaveAttribute('title', expect.stringContaining('豆包 Seed-ASR'));
    expect(screen.getByTestId('onboarding-configure-btn')).toHaveTextContent('配置模型');
    expect(screen.getByTestId('onboarding-demo-btn')).toHaveTextContent('进入演示工作台');

    // Clicking "立即配置云端模型" navigates to settings and persists dismissal
    fireEvent.click(screen.getByTestId('onboarding-configure-btn'));

    await waitFor(() => {
      expect(screen.queryByTestId('onboarding-modal')).not.toBeInTheDocument();
      expect(screen.getByTestId('nav-item-settings')).toHaveAttribute(
        'aria-current',
        'page',
      );
      expect(useThemeStore.getState().onboardingDismissed).toBe(true);
      expect(localStorage.getItem(UI_PREF_KEYS.onboardingDismissed)).toBe('1');
    });
  });

  it('allows choosing demo mode in first-launch welcome to stay on meeting page without navigating away', async () => {
    useSettingsStore.setState({
      settings: DEFAULT_APP_SETTINGS,
      hasLoadedSettings: true,
    });
    useConnectionStore.setState({ initialize: vi.fn(async () => undefined) });

    render(<App />);

    const modal = await screen.findByTestId('onboarding-modal');
    expect(modal).toBeInTheDocument();

    // Uncheck "下次不再提示" -> dismissing only closes for current session
    fireEvent.click(screen.getByTestId('onboarding-dont-show-checkbox'));
    fireEvent.click(screen.getByTestId('onboarding-demo-btn'));

    await waitFor(() => {
      expect(screen.queryByTestId('onboarding-modal')).not.toBeInTheDocument();
      expect(screen.getByTestId('nav-item-meeting')).toHaveAttribute(
        'aria-current',
        'page',
      );
      expect(useThemeStore.getState().onboardingDismissed).toBe(false);
    });
  });

  it('does not show first-launch welcome when a real cloud provider is already configured, and supports Ctrl+Shift+M floating shortcut', async () => {
    const toggleFloatingSpy = vi.fn(async () => ({
      open: true,
      opacity: 0.92,
      alwaysOnTop: true,
    }));
    window.copilotBridge = {
      getBackendConnection: vi.fn(),
      getAppStatus: vi.fn(),
      getSecretStatus: vi.fn(),
      saveSecrets: vi.fn(),
      clearSecret: vi.fn(),
      restartBackend: vi.fn(),
      onBackendStatusChange: vi.fn(() => () => undefined),
      toggleFloatingWindow: toggleFloatingSpy,
    };

    useSettingsStore.setState({
      settings: {
        ...DEFAULT_APP_SETTINGS,
        asr: { ...DEFAULT_APP_SETTINGS.asr, provider: 'dashscope' },
      },
      hasLoadedSettings: true,
    });
    useConnectionStore.setState({ initialize: vi.fn(async () => undefined) });

    render(<App />);

    // Already-configured users see the welcome page in manualPreview mode ("返回工作台")
    // without mutating persisted onboardingDismissed state.
    expect(screen.getByTestId('onboarding-modal')).toBeInTheDocument();
    expect(screen.getByTestId('onboarding-later-btn')).toHaveTextContent('返回工作台');
    fireEvent.click(screen.getByTestId('onboarding-later-btn'));
    expect(screen.queryByTestId('onboarding-modal')).not.toBeInTheDocument();
    expect(useThemeStore.getState().onboardingDismissed).toBe(false);

    fireEvent.keyDown(window, { key: 'M', ctrlKey: true, shiftKey: true });
    await waitFor(() => {
      expect(toggleFloatingSpy).toHaveBeenCalledTimes(1);
    });

    // Switch away from meeting tab -> App-level global Ctrl+Shift+M handler still fires once
    fireEvent.click(screen.getByTestId('nav-item-usage'));
    fireEvent.keyDown(window, { key: 'M', ctrlKey: true, shiftKey: true });
    await waitFor(() => {
      expect(toggleFloatingSpy).toHaveBeenCalledTimes(2);
    });
  });

  it('renders reusable Phase 1 UI primitives (Button, Input, Badge, Switch, Tabs, EmptyState)', () => {
    const onCheckedChange = vi.fn();
    render(
      <div>
        <Button variant="primary">主操作</Button>
        <Input placeholder="输入关键字" />
        <Badge variant="brand">企业版</Badge>
        <Switch aria-label="自动保存" onCheckedChange={onCheckedChange} />
        <Tabs defaultValue="tab1">
          <TabsList>
            <TabsTrigger value="tab1">概览</TabsTrigger>
            <TabsTrigger value="tab2">明细</TabsTrigger>
          </TabsList>
          <TabsContent value="tab1">概览内容</TabsContent>
          <TabsContent value="tab2">明细内容</TabsContent>
        </Tabs>
        <EmptyState title="暂无数据" description="请先导入文档" />
      </div>,
    );

    expect(screen.getByRole('button', { name: '主操作' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText('输入关键字')).toBeInTheDocument();
    expect(screen.getByText('企业版')).toBeInTheDocument();
    expect(screen.getByText('概览内容')).toBeInTheDocument();
    expect(screen.getByText('暂无数据')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('switch', { name: '自动保存' }));
    expect(onCheckedChange).toHaveBeenCalledWith(true);
  });

  it('UsageOverviewPage falls back to total usage on 404 MEETING_NOT_FOUND and renders retry error copy on failure', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('meeting_id=mtg_deleted')) {
        return jsonRes(
          { error: { code: 'MEETING_NOT_FOUND', message: 'Meeting not found' } },
          404,
        );
      }
      if (url.endsWith('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: null,
          total: {
            meeting_count: 5,
            asr_duration_s: 240,
            llm_input_tokens: 3000,
            llm_output_tokens: 900,
            embedding_tokens: 500,
            estimated_cost_cny: 0.1234,
            has_mock_usage: false,
          },
        });
      }
      return jsonRes({});
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });
    useConnectionStore.setState({ apiClient });
    useMeetingStore.setState({ meetingId: 'mtg_deleted' });

    const { unmount } = render(<UsageOverviewPage />);

    expect(
      await screen.findByTestId('usage-overview-total-cost'),
    ).toHaveTextContent('¥0.1234');
    expect(screen.getByTestId('usage-overview-page')).toHaveTextContent(
      '共 5 场会议',
    );
    const summaryCalls = fetchMock.mock.calls.filter((c) =>
      String(c[0]).includes('/api/v1/usage/summary'),
    );
    expect(summaryCalls).toHaveLength(2);
    unmount();

    // Now test hard failure -> should NOT stay stuck on "正在加载本机累计统计..."
    const failFetch = vi.fn(async () =>
      jsonRes({ error: { code: 'INTERNAL_ERROR', message: 'db offline' } }, 500),
    );
    const failClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: failFetch,
    });
    useConnectionStore.setState({ apiClient: failClient });
    useMeetingStore.setState({ meetingId: null });

    render(<UsageOverviewPage />);
    expect(
      await screen.findByTestId('usage-overview-cumulative-placeholder'),
    ).toHaveTextContent('暂无法加载本机累计统计，请点击右上角刷新重试。');
  });

  it('suppresses Ctrl+K while first-launch welcome is open and ignores repeated Ctrl+K keydown events', async () => {
    useSettingsStore.setState({
      settings: DEFAULT_APP_SETTINGS,
      hasLoadedSettings: true,
    });
    useConnectionStore.setState({ initialize: vi.fn(async () => undefined) });

    render(<App />);

    // First-launch welcome is visible -> Ctrl+K must NOT open CommandPalette on top of it
    expect(await screen.findByTestId('onboarding-modal')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(
      screen.queryByTestId('command-palette-dialog'),
    ).not.toBeInTheDocument();

    // Dismiss onboarding
    fireEvent.click(screen.getByTestId('onboarding-demo-btn'));
    await waitFor(() => {
      expect(screen.queryByTestId('onboarding-modal')).not.toBeInTheDocument();
    });

    // Key-repeat Ctrl+K must be ignored
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true, repeat: true });
    expect(
      screen.queryByTestId('command-palette-dialog'),
    ).not.toBeInTheDocument();

    // Normal non-repeat Ctrl+K opens CommandPalette
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true, repeat: false });
    expect(
      await screen.findByTestId('command-palette-dialog'),
    ).toBeInTheDocument();
  });

  it('shows amber encryption warning in BottomStatusBar when appStatus.encryptionAvailable is false and syncs theme on storage event', async () => {
    useConnectionStore.setState({
      bridgeAvailable: true,
      appStatus: {
        backendReady: true,
        backendState: 'ready',
        mode: 'managed',
        version: '0.1.0',
        dataDir: 'C:\\mock',
        encryptionAvailable: false,
        lastSecretSyncAt: null,
        lastSecretSyncError: null,
        error: null,
      },
    });

    render(<BottomStatusBar />);

    const encStatus = screen.getByTestId('bottom-encryption-status');
    expect(encStatus).toHaveTextContent('系统加密不可用');
    expect(encStatus).not.toHaveTextContent('本机加密保护');

    // Cross-window storage event sync for floating window parity
    const cleanup = useThemeStore.getState().initThemeListener();
    localStorage.setItem(UI_PREF_KEYS.theme, 'dark');
    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: UI_PREF_KEYS.theme,
          newValue: 'dark',
        }),
      );
    });
    expect(useThemeStore.getState().theme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    cleanup();
  });
});
