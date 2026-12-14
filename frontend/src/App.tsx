import { useCallback, useEffect, useState } from 'react';
import { Moon, Search, Sun } from 'lucide-react';
import { Toaster, toast } from 'sonner';
import s03RibbonHeader from './assets/xiaoqi/s03-ribbon-header.png';
import { BottomStatusBar } from './components/BottomStatusBar';
import { CommandPalette } from './components/CommandPalette';
import { FirstLaunchWelcome } from './components/FirstLaunchWelcome';
import { HelpCenterModal } from './components/help/HelpCenterModal';
import { ProductTourModal } from './components/help/ProductTourModal';
import { FloatingOverlayView } from './components/meeting/FloatingOverlayView';
import { Sidebar, type NavTab } from './components/Sidebar';
import { AppShellBootSkeleton, TooltipProvider, cn } from './components/ui';
import { HistoryPage, type HistoryDetailTab } from './pages/HistoryPage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { MeetingPage } from './pages/MeetingPage';
import { SettingsPage } from './pages/SettingsPage';
import { UsageOverviewPage } from './pages/UsageOverviewPage';
import { getCopilotBridge } from './services/bridgeClient';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from './stores/connectionStore';
import { useKbStore } from './stores/kbStore';
import { formatDurationMs, useMeetingStore } from './stores/meetingStore';
import {
  evaluateLiveStartReadiness,
  isAllDefaultMock,
  useSettingsStore,
} from './stores/settingsStore';
import { shouldAutoShowProductTour, useThemeStore } from './stores/themeStore';
import {
  isFigmaDemoRoute,
  seedFigmaScreenADemo,
  seedFigmaScreenO3Demo,
  seedFigmaScreenODemo,
  seedFigmaScreenP2Demo,
} from './utils/figmaDemoSeed';

export function isFloatingWindowRoute(search?: string): boolean {
  const raw =
    search !== undefined
      ? search
      : typeof window !== 'undefined'
        ? window.location.search
        : '';
  return new URLSearchParams(raw).get('window') === 'floating';
}

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>('meeting');
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [onboardingSessionDismissed, setOnboardingSessionDismissed] =
    useState(false);
  const [appVersion, setAppVersion] = useState<string | null>(null);
  const [helpCenterOpen, setHelpCenterOpen] = useState(false);
  const [manualWelcomeOpen, setManualWelcomeOpen] = useState(false);
  const [demoBootSkeleton, setDemoBootSkeleton] = useState(false);
  const [manualTourOpen, setManualTourOpen] = useState(false);
  const [tourSessionDismissed, setTourSessionDismissed] = useState(false);
  const [historyTarget, setHistoryTarget] = useState<{
    meetingId: string;
    tab: HistoryDetailTab;
  } | null>(null);

  const initialize = useConnectionStore((s) => s.initialize);
  const teardown = useConnectionStore((s) => s.teardown);
  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const apiClient = useConnectionStore((s) => s.apiClient);
  const connection = useConnectionStore((s) => s.connection);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const sendControl = useConnectionStore((s) => s.sendControl);
  const wsState = useConnectionStore((s) => s.wsState);
  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const isProduction = runtimeProfile === 'production';

  const meetingState = useMeetingStore((s) => s.meetingState);
  const elapsedMs = useMeetingStore((s) => s.elapsedMs);
  const meetingLastError = useMeetingStore((s) => s.lastError);

  const settings = useSettingsStore((s) => s.settings);
  const audioDevices = useSettingsStore((s) => s.audioDevices);
  const hasLoadedSettings = useSettingsStore((s) => s.hasLoadedSettings);
  const settingsLoading = useSettingsStore((s) => s.loading);
  const settingsError = useSettingsStore((s) => s.error);
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const kbs = useKbStore((s) => s.kbs);

  const resolvedTheme = useThemeStore((s) => s.resolvedTheme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const onboardingDismissed = useThemeStore((s) => s.onboardingDismissed);
  const setOnboardingDismissed = useThemeStore((s) => s.setOnboardingDismissed);
  const tourSeenVersion = useThemeStore((s) => s.tourSeenVersion);
  const setTourSeenVersion = useThemeStore((s) => s.setTourSeenVersion);
  const initThemeListener = useThemeStore((s) => s.initThemeListener);

  const isFloating = isFloatingWindowRoute();
  const isFigmaDemo = isFigmaDemoRoute();

  useEffect(() => {
    const cleanup = initThemeListener();
    return cleanup;
  }, [initThemeListener]);

  useEffect(() => {
    if (isFigmaDemo) {
      const params =
        typeof window !== 'undefined'
          ? new URLSearchParams(window.location.search)
          : new URLSearchParams();
      const tabParam = params.get('tab');
      if (tabParam === 'welcome') {
        seedFigmaScreenODemo();
        setOnboardingSessionDismissed(false);
        setTourSessionDismissed(true);
        useThemeStore.getState().setOnboardingDismissed(false);
        setManualWelcomeOpen(false);
        setDemoBootSkeleton(false);
      } else if (tabParam === 'readiness') {
        seedFigmaScreenO3Demo();
        setOnboardingSessionDismissed(true);
        setTourSessionDismissed(true);
        useThemeStore.getState().setReadinessChecklistDismissed(false);
        setManualWelcomeOpen(false);
        setDemoBootSkeleton(false);
        setActiveTab('meeting');
      } else if (tabParam === 'p2') {
        seedFigmaScreenP2Demo();
        setOnboardingSessionDismissed(true);
        setTourSessionDismissed(true);
        setManualWelcomeOpen(false);
        setDemoBootSkeleton(false);
        setActiveTab('meeting');
      } else {
        seedFigmaScreenADemo();
        setOnboardingSessionDismissed(true);
        setTourSessionDismissed(true);
        if (tabParam === 'loading') {
          setDemoBootSkeleton(true);
          setManualWelcomeOpen(false);
        } else if (
          tabParam === 'meeting' ||
          tabParam === 'knowledge' ||
          tabParam === 'history' ||
          tabParam === 'usage' ||
          tabParam === 'settings'
        ) {
          if (tabParam !== 'meeting') {
            useMeetingStore.setState({ meetingState: 'idle' });
          }
          setActiveTab(tabParam);
        }
      }
      const themeParam = params.get('theme');
      if (themeParam === 'dark' || themeParam === 'light') {
        useThemeStore.getState().setTheme(themeParam);
      }
    }
  }, [isFigmaDemo]);

  // Keep native Windows titleBarOverlay symbol color & window background synced with active theme
  useEffect(() => {
    if (isFloating) {
      return;
    }
    const bridge = getCopilotBridge();
    if (bridge?.setTitleBarTheme) {
      void bridge.setTitleBarTheme(resolvedTheme).catch(() => undefined);
    }
  }, [isFloating, resolvedTheme]);

  useEffect(() => {
    if (isFloating) {
      return;
    }
    let cancelled = false;
    const bridge = getCopilotBridge();
    if (bridge?.getAppVersion) {
      void bridge
        .getAppVersion()
        .then((ver) => {
          if (!cancelled && typeof ver === 'string' && ver.trim()) {
            setAppVersion(ver.trim());
          }
        })
        .catch(() => {
          if (!cancelled) {
            setAppVersion('1.12.0');
          }
        });
    } else {
      setAppVersion('1.12.0');
    }
    return () => {
      cancelled = true;
    };
  }, [isFloating]);

  useEffect(() => {
    if (isFigmaDemo) {
      return;
    }
    void initialize();
    return () => {
      teardown();
    };
  }, [initialize, teardown, isFigmaDemo]);

  useEffect(() => {
    if (apiClient) {
      void loadSettings(apiClient, getCopilotBridge()).catch(() => undefined);
    }
  }, [apiClient, loadSettings]);

  // Wave 8 P0 (M8-FE-003): Sync live meeting state & errors to Electron System Tray & quit guard
  useEffect(() => {
    if (isFloating) {
      return;
    }
    const bridge = getCopilotBridge();
    if (!bridge?.updateMeetingTrayState) {
      return;
    }
    void bridge
      .updateMeetingTrayState({
        state: meetingState,
        elapsedLabel: formatDurationMs(elapsedMs),
        hasError: (meetingState !== 'idle' && wsState !== 'connected') || Boolean(meetingLastError),
      })
      .catch(() => undefined);
  }, [isFloating, meetingState, elapsedMs, wsState, meetingLastError]);

  // Wave 8 P0 (M8-FE-003 / M8-FE-005): Subscribe to Electron global shortcut & tray actions
  useEffect(() => {
    if (isFloating) {
      return;
    }
    const bridge = getCopilotBridge();
    const unsubs: Array<() => void> = [];

    if (bridge?.onGlobalAction) {
      unsubs.push(
        bridge.onGlobalAction((action) => {
          const store = useMeetingStore.getState();
          if (action === 'toggle-recording') {
            if (store.meetingState === 'idle') {
              const connState = useConnectionStore.getState();
              const settingsState = useSettingsStore.getState();
              const activeProfile = resolveActiveRuntimeProfile(
                connState.serverStatus,
                connState.appStatus,
                connState.connection,
              );
              const readiness = evaluateLiveStartReadiness({
                isConnected: connState.wsState === 'connected',
                runtimeProfile: activeProfile,
                realAudioCapture: connState.serverStatus?.real_audio_capture,
                settings: settingsState.settings,
                audioDevices: settingsState.audioDevices,
                serverAudioBackend: connState.serverStatus?.audio_backend ?? null,
                micEnabled: store.micEnabled,
              });
              if (activeProfile === 'production' && !readiness.ready) {
                toast.error(readiness.reason ?? '尚未满足真实会议启动条件');
                setActiveTab('settings');
                return;
              }
              store.requestStartListening(sendControl, {
                meeting_title: store.meetingTitle.trim() || undefined,
                mic_enabled: store.micEnabled,
                ...(activeProfile === 'production' ? { source_mode: 'live' } : {}),
                ...(store.selectedKbIds.length > 0 ? { kb_ids: store.selectedKbIds } : {}),
              });
            } else if (store.meetingState === 'listening') {
              sendControl('pause');
            } else if (store.meetingState === 'paused') {
              sendControl('resume');
            }
          } else if (action === 'explain-now') {
            void store.triggerExplainNow(apiClient, sendControl).catch(() => undefined);
          } else if (action === 'bookmark-latest') {
            const latestSeg = store.segments[store.segments.length - 1];
            if (latestSeg) {
              const marked = store.toggleBookmarkSegment(latestSeg.segment_id);
              toast.info(
                marked
                  ? `已标疑 #${latestSeg.seq_num}（没听懂/重点）`
                  : `已取消 #${latestSeg.seq_num} 重点标记`,
              );
            }
          } else if (action === 'stop-meeting') {
            setActiveTab('meeting');
          }
        }),
      );
    }

    if (bridge?.onOpenCitationEvent) {
      unsubs.push(
        bridge.onOpenCitationEvent((citation) => {
          setActiveTab('meeting');
          if (apiClient && citation.doc_id) {
            void useMeetingStore
              .getState()
              .openCitationPreview(apiClient, citation)
              .catch(() => undefined);
          }
        }),
      );
    }

    return () => {
      unsubs.forEach((fn) => fn());
    };
  }, [isFloating, apiClient, sendControl]);

  const handleToggleFloatingWindow = useCallback(() => {
    const bridge = getCopilotBridge();
    if (!bridge?.toggleFloatingWindow) {
      toast.info('置顶悬浮窗仅在桌面客户端内可用');
      return;
    }
    void bridge.toggleFloatingWindow().catch((err: unknown) => {
      const msg = err instanceof Error ? err.message : '无法切换置顶悬浮窗';
      toast.error(msg);
    });
  }, []);

  const handleSelectTab = useCallback((tab: NavTab) => {
    if (tab !== 'history') {
      setHistoryTarget(null);
    }
    setManualWelcomeOpen(false);
    setDemoBootSkeleton(false);
    setOnboardingSessionDismissed(true);
    setActiveTab(tab);
  }, []);

  const hasDesktopBridge =
    bridgeAvailable || (typeof window !== 'undefined' && Boolean(getCopilotBridge()));
  const isDesktopBackendBroken =
    appStatus?.backendState === 'error' ||
    appStatus?.backendState === 'stopped' ||
    connection?.state === 'error' ||
    connection?.state === 'stopped';

  const isAppBootLoading =
    !isFloating &&
    (demoBootSkeleton ||
      (!isFigmaDemo &&
        ((Boolean(apiClient) && !hasLoadedSettings && !settingsError) ||
          (hasDesktopBridge &&
            !isDesktopBackendBroken &&
            !hasLoadedSettings &&
            !settingsError &&
            (connection === null || connection.state === 'starting' || settingsLoading)))));

  const showOnboarding =
    !isFloating &&
    !isAppBootLoading &&
    (manualWelcomeOpen ||
      (hasLoadedSettings &&
        isAllDefaultMock(settings) &&
        !onboardingDismissed &&
        !onboardingSessionDismissed));

  // M7-FE-003 AC-5: Setup wizard has priority; product tour auto-shows only after wizard finishes/closes
  const showAutoProductTour =
    !isFloating &&
    !showOnboarding &&
    hasLoadedSettings &&
    !tourSessionDismissed &&
    shouldAutoShowProductTour(appVersion, tourSeenVersion);

  const productTourOpen = manualTourOpen || showAutoProductTour;
  const productTourMode: 'auto' | 'manual' = manualTourOpen ? 'manual' : 'auto';

  useEffect(() => {
    if (isFloating || typeof window === 'undefined') {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.repeat) {
        return;
      }
      const hasModifier = event.ctrlKey || event.metaKey;
      if (!hasModifier) {
        return;
      }
      const key = event.key.toLowerCase();
      if (!event.shiftKey && !event.altKey && key === 'k' && !showOnboarding) {
        event.preventDefault();
        setCommandPaletteOpen((prev) => !prev);
      } else if (!event.shiftKey && !event.altKey && key === '1') {
        event.preventDefault();
        handleSelectTab('meeting');
      } else if (!event.shiftKey && !event.altKey && key === '2') {
        event.preventDefault();
        handleSelectTab('knowledge');
      } else if (!event.shiftKey && !event.altKey && key === '3') {
        event.preventDefault();
        handleSelectTab('history');
      } else if (
        event.shiftKey &&
        !event.altKey &&
        key === 'm' &&
        activeTab !== 'meeting'
      ) {
        // MeetingPage registers its own Ctrl+Shift+M handler to keep local floating state synced
        event.preventDefault();
        handleToggleFloatingWindow();
      }
    };
    const handleGlobalKey = (event: KeyboardEvent) => {
      if (!event.repeat && event.key === 'F1') {
        event.preventDefault();
        setHelpCenterOpen(true);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keydown', handleGlobalKey);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keydown', handleGlobalKey);
    };
  }, [isFloating, activeTab, showOnboarding, handleSelectTab, handleToggleFloatingWindow]);

  if (isFloating) {
    return (
      <TooltipProvider delayDuration={200}>
        <FloatingOverlayView />
        <Toaster
          position="bottom-right"
          richColors
          closeButton
          theme={resolvedTheme}
          style={{ zIndex: 70 }}
        />
      </TooltipProvider>
    );
  }

  const dismissOnboarding = (persist: boolean) => {
    if (manualWelcomeOpen) {
      setManualWelcomeOpen(false);
      return;
    }
    if (persist) {
      setOnboardingDismissed(true);
      // Wave 15 (OD-026 / Decision 18 §2.3): Completing or skipping the first-install
      // welcome landing must NOT chain into the 6-page ProductTourModal; version upgrades
      // still auto-show the tour and Help Center (F1) remains available anytime.
      if (!tourSeenVersion && appVersion) {
        setTourSeenVersion(appVersion);
      }
    }
    setOnboardingSessionDismissed(true);
    setTourSessionDismissed(true);
  };

  const mainContentHidden = isAppBootLoading || showOnboarding;
  const isUsageShell = !mainContentHidden && activeTab === 'usage';
  const showCrossPageRecordingPill =
    activeTab !== 'meeting' && (meetingState === 'listening' || meetingState === 'paused');
  const detectedLoopback = audioDevices?.is_mock ? [] : (audioDevices?.outputs ?? []);
  const totalKbDocCount = kbs.reduce((sum, kb) => sum + (kb.doc_count ?? 0), 0);
  const modelsConfigured = !isAllDefaultMock(settings);

  const renderWin11Controls = () => (
    <div
      aria-hidden="true"
      className="flex items-center gap-[16px] text-[#475569] dark:text-ink-secondary"
    >
      <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center opacity-85">
        <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
          <line x1="1" y1="6" x2="11" y2="6" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      </span>
      <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center opacity-85">
        <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
          <rect x="1.5" y="1.5" width="9" height="9" stroke="currentColor" strokeWidth="1.3" />
        </svg>
      </span>
      <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center opacity-85">
        <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
          <path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      </span>
    </div>
  );

  const renderRecordingPill = () => (
    <button
      type="button"
      data-testid="global-recording-pill"
      onClick={() => handleSelectTab('meeting')}
      className="inline-flex items-center gap-[6px] rounded-full bg-danger-soft px-[10px] py-[2px] text-[11.5px] font-medium leading-[16px] text-status-danger transition-opacity hover:opacity-85"
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-[7px] w-[7px] shrink-0 rounded-full',
          meetingState === 'listening' ? 'bg-[#EF4444]' : 'bg-status-warning',
        )}
      />
      <span>
        {meetingState === 'listening' ? '录音中' : '已暂停'}{' '}
        {formatDurationMs(elapsedMs)} · 返回会议 →
      </span>
    </button>
  );

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex h-full w-full flex-col overflow-hidden bg-canvas text-ink-primary">
        {/* MainSplit: LeftSidebar + RightWorkspace (child slots stay fixed to keep Sidebar & keepalive mounted) */}
        <div className="relative flex min-h-0 flex-1 overflow-hidden bg-[#F4F7FC] dark:bg-canvas">
          {isUsageShell ? (
            <img
              src={s03RibbonHeader}
              alt=""
              aria-hidden="true"
              className="pointer-events-none absolute left-0 top-0 z-0 h-[350px] w-full select-none object-cover object-top dark:opacity-25"
            />
          ) : null}

          <Sidebar
            activeTab={activeTab}
            onSelectTab={handleSelectTab}
            welcomeMode={showOnboarding}
            settingsPending={hasLoadedSettings && !modelsConfigured}
            onOpenHelpCenter={() => setHelpCenterOpen(true)}
            floatingGlass
          />

          <div
            className={cn(
              'relative z-[2] flex min-w-0 flex-1 flex-col',
              isUsageShell ? 'bg-transparent' : 'bg-[#F4F7FC] dark:bg-canvas',
            )}
          >
            {/* Unified Frameless WindowControls across all pages */}
            {showOnboarding ? (
              <header
                data-testid="meeting-window-controls"
                className={cn(
                  'app-drag-region flex h-[58px] shrink-0 items-center justify-between gap-4 bg-transparent pl-[24px]',
                  bridgeAvailable ? 'pr-[152px]' : 'pr-[22px]',
                )}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="select-none text-[18px] font-bold leading-[24px] tracking-[-0.01em] text-[#0F172A] dark:text-ink-primary">
                    欢迎引导
                  </span>
                  <span
                    data-testid="first-launch-titlebar-label"
                    className="sr-only"
                  >
                    首次启动引导 · Meeting Copilot v{appVersion ?? '1.12.0'}
                  </span>
                </div>

                <div className="app-no-drag flex shrink-0 items-center gap-[10px]">
                  <div
                    aria-hidden="true"
                    className="hidden h-[34px] w-[244px] items-center gap-[8px] rounded-full border border-[#DCE5F2] bg-surface px-[13px] text-[12.5px] text-[#64748B] sm:flex dark:border-hairline"
                  >
                    <Search className="h-[15px] w-[15px] shrink-0" />
                  </div>
                  <button
                    type="button"
                    onClick={() => setHelpCenterOpen(true)}
                    className="inline-flex h-[34px] items-center justify-center rounded-[8px] border border-[#D4DEEC] bg-surface px-[14px] text-[12.5px] font-medium text-[#1E293B] transition-colors hover:bg-subtle dark:border-hairline dark:text-ink-primary"
                  >
                    帮助
                  </button>
                  <button
                    type="button"
                    aria-label="切换浅色或深色主题"
                    title="切换主题"
                    onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
                    className="inline-flex h-[34px] w-[34px] items-center justify-center rounded-[8px] text-[#475569] transition-colors hover:bg-subtle hover:text-ink-primary dark:text-ink-secondary"
                  >
                    {resolvedTheme === 'dark' ? (
                      <Moon className="h-[17px] w-[17px]" />
                    ) : (
                      <Sun className="h-[17px] w-[17px]" />
                    )}
                  </button>
                  {!bridgeAvailable ? (
                    <div className="ml-[6px] border-l border-[#E2E8F0] pl-[10px] dark:border-hairline">
                      {renderWin11Controls()}
                    </div>
                  ) : null}
                </div>
              </header>
            ) : (
              <div
                data-testid="meeting-window-controls"
                className={cn(
                  'pointer-events-none absolute right-0 top-0 z-20 flex items-center justify-end gap-[10px] pr-[22px]',
                  activeTab === 'meeting' ? 'h-[52px]' : 'h-[58px]',
                )}
              >
                {showCrossPageRecordingPill ? (
                  <div className="pointer-events-auto">{renderRecordingPill()}</div>
                ) : null}
                {!bridgeAvailable ? (
                  <div
                    className={cn(
                      'pointer-events-auto flex items-center',
                      activeTab !== 'meeting' &&
                        activeTab !== 'usage' &&
                        'ml-[2px] border-l border-[#E2E8F0] pl-[10px] dark:border-hairline',
                    )}
                  >
                    {renderWin11Controls()}
                  </div>
                ) : null}
              </div>
            )}

            <main
              className={cn(
                'flex min-h-0 flex-1 flex-col overflow-y-auto',
                isUsageShell ? 'bg-transparent' : 'bg-canvas',
              )}
            >
              {isAppBootLoading ? (
                <AppShellBootSkeleton
                  message={
                    connection?.state === 'starting'
                      ? '本地语音与检索引擎正在启动，请稍候…'
                      : '正在同步本机配置与知识库列表（已保持三栏等高占位，加载完无跳动）'
                  }
                />
              ) : showOnboarding ? (
                <FirstLaunchWelcome
                  isProduction={isProduction}
                  modelsReady={modelsConfigured}
                  kbDocCount={totalKbDocCount}
                  audioReady={detectedLoopback.length > 0}
                  audioDeviceHint={detectedLoopback[0]?.name}
                  manualPreview={manualWelcomeOpen}
                  onConfigureModels={(persist) => {
                    dismissOnboarding(persist);
                    setActiveTab('settings');
                  }}
                  onImportDocs={(persist) => {
                    dismissOnboarding(persist);
                    setActiveTab('knowledge');
                  }}
                  onCheckAudio={(persist) => {
                    dismissOnboarding(persist);
                    setActiveTab('settings');
                  }}
                  onUseDemoMode={(persist) => {
                    dismissOnboarding(persist);
                  }}
                  onDismiss={(persist) => {
                    dismissOnboarding(persist);
                  }}
                />
              ) : null}

              {/* Wave 8 P0 (M8-FE-002): Keep MeetingPage mounted to preserve scroll/fullscreen/draft state across tab switches */}
              <div
                data-testid="meeting-page-keepalive"
                className={
                  !mainContentHidden && activeTab === 'meeting'
                    ? 'flex min-h-0 flex-1 flex-col'
                    : 'hidden'
                }
                aria-hidden={mainContentHidden || activeTab !== 'meeting' || undefined}
              >
                <MeetingPage
                  isActive={!mainContentHidden && activeTab === 'meeting'}
                  onOpenCommandPalette={() => setCommandPaletteOpen(true)}
                  onNavigateToSettings={() => handleSelectTab('settings')}
                  onNavigateToKnowledge={() => handleSelectTab('knowledge')}
                  onNavigateToHistory={(meetingId, tab = 'summary') => {
                    setHistoryTarget({ meetingId, tab });
                    setActiveTab('history');
                  }}
                />
              </div>

              {!mainContentHidden && activeTab === 'knowledge' ? (
                <KnowledgeBasePage onOpenCommandPalette={() => setCommandPaletteOpen(true)} />
              ) : null}

              {!mainContentHidden && activeTab === 'history' ? (
                <HistoryPage
                  initialMeetingId={historyTarget?.meetingId ?? null}
                  initialTab={historyTarget?.tab ?? 'summary'}
                  onOpenCommandPalette={() => setCommandPaletteOpen(true)}
                />
              ) : null}

              {!mainContentHidden && activeTab === 'usage' ? (
                <UsageOverviewPage
                  onNavigateToSettings={() => handleSelectTab('settings')}
                  onNavigateToMeeting={() => handleSelectTab('meeting')}
                />
              ) : null}

              {!mainContentHidden && activeTab === 'settings' ? (
                <SettingsPage onOpenCommandPalette={() => setCommandPaletteOpen(true)} />
              ) : null}
            </main>
          </div>
        </div>

        {/* Full-Width BottomStatusBar (Figma Screen A/C/D/E/L/O1: 27px flush footer across entire window) */}
        <BottomStatusBar
          activeTab={activeTab}
          onSelectTab={handleSelectTab}
          hotwordCount={showOnboarding ? 0 : isFigmaDemo ? 42 : null}
          welcomeMode={showOnboarding}
          modelsConfigured={modelsConfigured}
        />
      </div>

      <CommandPalette
        open={commandPaletteOpen}
        onOpenChange={setCommandPaletteOpen}
        onSelectTab={handleSelectTab}
        onToggleFloatingWindow={handleToggleFloatingWindow}
        onOpenHelpCenter={() => setHelpCenterOpen(true)}
        onOpenWelcome={() => setManualWelcomeOpen(true)}
      />

      <HelpCenterModal
        open={helpCenterOpen}
        appVersion={appVersion}
        onOpenChange={setHelpCenterOpen}
        onReplayTour={() => setManualTourOpen(true)}
        onOpenWelcome={() => setManualWelcomeOpen(true)}
      />

      <ProductTourModal
        open={productTourOpen}
        appVersion={appVersion}
        mode={productTourMode}
        onComplete={() => {
          if (productTourMode === 'auto') {
            if (appVersion) {
              setTourSeenVersion(appVersion);
            }
            setTourSessionDismissed(true);
          } else {
            setManualTourOpen(false);
          }
        }}
        onSkip={() => {
          if (productTourMode === 'auto') {
            if (appVersion) {
              setTourSeenVersion(appVersion);
            }
            setTourSessionDismissed(true);
          } else {
            setManualTourOpen(false);
          }
        }}
      />

      <Toaster
        position="bottom-right"
        richColors
        closeButton
        theme={resolvedTheme}
        style={{ zIndex: 70 }}
      />
    </TooltipProvider>
  );
}

export default App;
