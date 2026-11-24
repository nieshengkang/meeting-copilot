import { useCallback, useEffect, useState } from 'react';
import { Toaster, toast } from 'sonner';
import { BottomStatusBar } from './components/BottomStatusBar';
import { CommandPalette } from './components/CommandPalette';
import { HelpCenterModal } from './components/help/HelpCenterModal';
import { ProductTourModal } from './components/help/ProductTourModal';
import { FloatingOverlayView } from './components/meeting/FloatingOverlayView';
import { OnboardingModal } from './components/OnboardingModal';
import { Sidebar, type NavTab } from './components/Sidebar';
import { TopStatusBar } from './components/TopStatusBar';
import { TooltipProvider } from './components/ui';
import { HistoryPage, type HistoryDetailTab } from './pages/HistoryPage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { MeetingPage } from './pages/MeetingPage';
import { SettingsPage } from './pages/SettingsPage';
import { UsageOverviewPage } from './pages/UsageOverviewPage';
import { getCopilotBridge } from './services/bridgeClient';
import { useConnectionStore } from './stores/connectionStore';
import { isAllDefaultMock, useSettingsStore } from './stores/settingsStore';
import { shouldAutoShowProductTour, useThemeStore } from './stores/themeStore';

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
  const [manualTourOpen, setManualTourOpen] = useState(false);
  const [tourSessionDismissed, setTourSessionDismissed] = useState(false);
  const [historyTarget, setHistoryTarget] = useState<{
    meetingId: string;
    tab: HistoryDetailTab;
  } | null>(null);

  const initialize = useConnectionStore((s) => s.initialize);
  const teardown = useConnectionStore((s) => s.teardown);
  const apiClient = useConnectionStore((s) => s.apiClient);

  const settings = useSettingsStore((s) => s.settings);
  const hasLoadedSettings = useSettingsStore((s) => s.hasLoadedSettings);
  const loadSettings = useSettingsStore((s) => s.loadSettings);

  const resolvedTheme = useThemeStore((s) => s.resolvedTheme);
  const onboardingDismissed = useThemeStore((s) => s.onboardingDismissed);
  const setOnboardingDismissed = useThemeStore((s) => s.setOnboardingDismissed);
  const tourSeenVersion = useThemeStore((s) => s.tourSeenVersion);
  const setTourSeenVersion = useThemeStore((s) => s.setTourSeenVersion);
  const initThemeListener = useThemeStore((s) => s.initThemeListener);

  const isFloating = isFloatingWindowRoute();

  useEffect(() => {
    const cleanup = initThemeListener();
    return cleanup;
  }, [initThemeListener]);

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
            setAppVersion('1.1.5');
          }
        });
    } else {
      setAppVersion('1.1.5');
    }
    return () => {
      cancelled = true;
    };
  }, [isFloating]);

  useEffect(() => {
    void initialize();
    return () => {
      teardown();
    };
  }, [initialize, teardown]);

  useEffect(() => {
    if (apiClient) {
      void loadSettings(apiClient, getCopilotBridge()).catch(() => undefined);
    }
  }, [apiClient, loadSettings]);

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
    setActiveTab(tab);
  }, []);

  const showOnboarding =
    !isFloating &&
    hasLoadedSettings &&
    isAllDefaultMock(settings) &&
    !onboardingDismissed &&
    !onboardingSessionDismissed;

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
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isFloating, activeTab, showOnboarding, handleToggleFloatingWindow]);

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
    if (persist) {
      setOnboardingDismissed(true);
    }
    setOnboardingSessionDismissed(true);
  };

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex h-full w-full overflow-hidden bg-canvas text-ink-primary animate-mc-fade-in">
        <Sidebar activeTab={activeTab} onSelectTab={handleSelectTab} />

        <div className="flex min-w-0 flex-1 flex-col">
          <TopStatusBar
            activeTab={activeTab}
            onOpenCommandPalette={() => setCommandPaletteOpen(true)}
            onOpenHelpCenter={() => setHelpCenterOpen(true)}
            onSelectTab={handleSelectTab}
          />

          <main className="flex-1 overflow-y-auto bg-canvas">
            {activeTab === 'meeting' ? (
              <MeetingPage
                onNavigateToHistory={(meetingId, tab = 'summary') => {
                  setHistoryTarget({ meetingId, tab });
                  setActiveTab('history');
                }}
              />
            ) : null}

            {activeTab === 'knowledge' ? <KnowledgeBasePage /> : null}

            {activeTab === 'history' ? (
              <HistoryPage
                initialMeetingId={historyTarget?.meetingId ?? null}
                initialTab={historyTarget?.tab ?? 'summary'}
              />
            ) : null}

            {activeTab === 'usage' ? (
              <UsageOverviewPage
                onNavigateToSettings={() => handleSelectTab('settings')}
              />
            ) : null}

            {activeTab === 'settings' ? <SettingsPage /> : null}
          </main>

          <BottomStatusBar onSelectTab={handleSelectTab} />
        </div>
      </div>

      <CommandPalette
        open={commandPaletteOpen}
        onOpenChange={setCommandPaletteOpen}
        onSelectTab={handleSelectTab}
        onToggleFloatingWindow={handleToggleFloatingWindow}
      />

      <OnboardingModal
        open={showOnboarding}
        onConfigureModels={(persist) => {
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

      <HelpCenterModal
        open={helpCenterOpen}
        appVersion={appVersion}
        onOpenChange={setHelpCenterOpen}
        onReplayTour={() => setManualTourOpen(true)}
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
