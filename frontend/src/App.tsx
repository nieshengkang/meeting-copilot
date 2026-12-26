import { useCallback, useEffect, useRef, useState } from 'react';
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
import {
  START_INTENT_STORAGE_KEY,
  formatDurationMs,
  readStartIntent,
  useMeetingStore,
  writeStartIntentAck,
} from './stores/meetingStore';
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

export interface MainWindowStartEntryResult {
  allowed: boolean;
  reason: string | null;
}

/**
 * M21-FE-001：主窗口统一开始入口（托盘 / 全局快捷键 / 悬浮窗转交都收敛到这里）。
 * 只读主窗口的当前选择、设备、运行模式与同意状态——其它窗口自己的独立 store 不参与。
 * 不新增 IPC、不持久化同意；没有就绪/没有初始化都在这里被拒绝并提示。
 */
export function requestStartFromMainWindowEntry(): MainWindowStartEntryResult {
  const connState = useConnectionStore.getState();
  const settingsState = useSettingsStore.getState();
  const store = useMeetingStore.getState();

  if (store.meetingState !== 'idle') {
    return { allowed: false, reason: null };
  }
  if (!store.kbScopeInitialized && store.selectedKbIds.length === 0) {
    // 未初始化不等于“明确清空为全部启用库”：不能从这里悄悄落进全库语义。
    return { allowed: false, reason: '知识库范围尚未初始化，请稍候重试' };
  }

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
  if (!readiness.ready) {
    return { allowed: false, reason: readiness.reason ?? '尚未满足真实会议启动条件' };
  }

  store.requestStartListening(connState.sendControl, {
    meeting_title: store.meetingTitle.trim() || undefined,
    mic_enabled: store.micEnabled,
    ...(activeProfile === 'production' ? { source_mode: 'live' } : {}),
    ...(store.selectedKbIds.length > 0 ? { kb_ids: store.selectedKbIds } : {}),
  });
  return { allowed: true, reason: null };
}

/**
 * M21-FE-001：主窗口接收悬浮窗通过同源 localStorage `storage` 事件转交的一次性开始意图。
 * 消费后立刻删除；回写 ack 让悬浮窗区分“已转交主窗口确认”与“主窗口不可达”。
 */
export function handleStartIntentFromMainWindow(
  raw: string | null,
): MainWindowStartEntryResult {
  try {
    window.localStorage.removeItem(START_INTENT_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
  const intent = readStartIntent(raw);
  if (!intent) {
    return { allowed: false, reason: null };
  }
  const result = requestStartFromMainWindowEntry();
  writeStartIntentAck({ id: intent.id, handled: result.allowed, reason: result.reason });
  return result;
}

export type QuitStopMeetingResult = 'done' | 'error' | 'timeout' | 'idle' | 'busy';
export const QUIT_STOP_WAIT_TIMEOUT_MS = 20_000;

/**
 * M21-FE-002：主进程退出确认后的「先停会」桥。
 * 主进程用 webContents.executeJavaScript 调 window.__mcQuitStopMeeting，复用
 * meetingStore 的同一结束协调流程（confirmStopMeeting）——stop 只发一次，
 * status idle 且按会议 ID 核验 ended 后才 resolve done。
 * 退出停会不进入纪要生成（autoGenerateSummary: false）：D1「退出期间纪要策略」未裁决，
 * 按现行行为不新增状态/字段，不做任何「完整」宣称。
 */
export function requestQuitStopMeeting(
  timeoutMs: number = QUIT_STOP_WAIT_TIMEOUT_MS,
): Promise<QuitStopMeetingResult> {
  const initial = useMeetingStore.getState();
  if (initial.meetingState === 'idle') {
    return Promise.resolve('idle');
  }
  const targetMeetingId = initial.activeMeetingId ?? initial.meetingId ?? null;
  // R2: only treat an in-flight stopping/verifying flow for THIS target meeting as active;
  // a previous meeting's generating summary must never skip stopping the current meeting.
  const activeFlowForTarget =
    initial.stopFlow.meetingId === targetMeetingId &&
    (initial.stopFlow.phase === 'stopping' || initial.stopFlow.phase === 'verifying');
  if (!activeFlowForTarget) {
    const conn = useConnectionStore.getState();
    const started = initial.confirmStopMeeting(conn.sendControl, conn.apiClient, {
      autoGenerateSummary: false,
    });
    if (!started) {
      const after = useMeetingStore.getState();
      if (after.meetingState === 'idle') return Promise.resolve('idle');
      if (after.stopFlow.meetingId === targetMeetingId && after.stopFlow.phase === 'error') {
        return Promise.resolve('error');
      }
      return Promise.resolve('busy');
    }
  }
  const watched = useMeetingStore.getState().stopFlow;
  const watchedFlowId = watched.flowId;
  const watchedMeetingId = watched.meetingId;
  return new Promise<QuitStopMeetingResult>((resolve) => {
    let settled = false;
    let unsubscribe: (() => void) | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const finish = (result: QuitStopMeetingResult) => {
      if (settled) return;
      settled = true;
      if (timer !== null) clearTimeout(timer);
      unsubscribe?.();
      resolve(result);
    };
    const check = () => {
      const state = useMeetingStore.getState();
      if (state.stopFlow.flowId === watchedFlowId && state.stopFlow.meetingId === watchedMeetingId) {
        // F5: `generating` only starts AFTER verifyMeetingEndedById confirmed the meeting is ended;
        // quit does not wait for background summary generation (consistent with D1 & App.tsx:134).
        if (state.stopFlow.phase === 'done' || state.stopFlow.phase === 'generating') finish('done');
        else if (state.stopFlow.phase === 'error') finish('error');
      } else if (state.stopFlow.flowId !== watchedFlowId) {
        if (state.meetingState === 'idle' && state.activeMeetingId === null) {
          finish('idle');
        } else {
          // Another meeting's stop flow replaced the watched flow while a session is still active.
          finish('busy');
        }
      }
    };
    unsubscribe = useMeetingStore.subscribe(check);
    timer = setTimeout(() => finish('timeout'), timeoutMs);
    check();
  });
}

/** 安装主进程退出停会桥到 window；返回清理函数（App 的 useEffect 调用）。 */
export function installQuitStopWindowBridge(): () => void {
  if (typeof window === 'undefined') {
    return () => undefined;
  }
  const host = window as Window & {
    __mcQuitStopMeeting?: () => Promise<QuitStopMeetingResult>;
  };
  host.__mcQuitStopMeeting = () => requestQuitStopMeeting();
  return () => {
    if (host.__mcQuitStopMeeting) {
      delete host.__mcQuitStopMeeting;
    }
  };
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

  const meetingId = useMeetingStore((s) => s.meetingId);
  const meetingState = useMeetingStore((s) => s.meetingState);
  const privacyModalOpen = useMeetingStore((s) => s.privacyModalOpen);
  const elapsedMs = useMeetingStore((s) => s.elapsedMs);
  const meetingLastError = useMeetingStore((s) => s.lastError);
  const prevMeetingIdRef = useRef<string | null>(meetingId);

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

  // After an ended meeting resets back to idle default, reopen FirstLaunchWelcome (manualPreview)
  // without mutating persisted onboarding/tour flags. Close it automatically when a new meeting starts.
  useEffect(() => {
    const prevId = prevMeetingIdRef.current;
    prevMeetingIdRef.current = meetingId;
    if (isFloating || isFigmaDemo) {
      return;
    }
    if (
      prevId !== null &&
      meetingId === null &&
      meetingState === 'idle' &&
      activeTab === 'meeting'
    ) {
      setManualWelcomeOpen(true);
    } else if (meetingState !== 'idle' && (manualWelcomeOpen || !onboardingSessionDismissed)) {
      setManualWelcomeOpen(false);
      setOnboardingSessionDismissed(true);
    }
  }, [
    isFloating,
    isFigmaDemo,
    meetingId,
    meetingState,
    activeTab,
    manualWelcomeOpen,
    onboardingSessionDismissed,
  ]);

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
            setAppVersion('1.14.1');
          }
        });
    } else {
      setAppVersion('1.14.1');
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
              const result = requestStartFromMainWindowEntry();
              if (result.allowed) {
                setManualWelcomeOpen(false);
                setOnboardingSessionDismissed(true);
                setActiveTab('meeting');
              } else if (result.reason) {
                toast.error(result.reason);
                const connState = useConnectionStore.getState();
                if (
                  resolveActiveRuntimeProfile(
                    connState.serverStatus,
                    connState.appStatus,
                    connState.connection,
                  ) === 'production'
                ) {
                  setActiveTab('settings');
                }
              }
            } else if (store.meetingState === 'listening') {
              sendControl('pause');
            } else if (store.meetingState === 'paused') {
              sendControl('resume');
            }
          } else if (action === 'explain-now') {
            void store.triggerExplainNow(apiClient, sendControl).catch((err) => {
              const code =
                typeof err === 'object' && err !== null && 'code' in err
                  ? (err as { code?: string }).code
                  : undefined;
              if (code === 'NO_UTTERANCE_TO_EXPLAIN') {
                toast.info(err instanceof Error && err.message ? err.message : '暂无新内容可解释');
              }
            });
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
            // M21-INT-001：托盘「结束当前会议」也走主窗同一个结束确认框，不跳过确认。
            if (store.meetingState !== 'idle') {
              store.requestStopMeetingConfirmation();
            }
          }
        }),
      );
    }

    if (bridge?.onOpenCitationEvent) {
      unsubs.push(
        bridge.onOpenCitationEvent((citation) => {
          setActiveTab('meeting');
          if (apiClient && citation?.doc_id) {
            void useMeetingStore
              .getState()
              .openCitationPreview(apiClient, citation, 'overlay')
              .catch(() => undefined);
          }
        }),
      );
    }

    return () => {
      unsubs.forEach((fn) => fn());
    };
  }, [isFloating, apiClient, sendControl]);

  // M21-FE-001：悬浮窗通过同源 localStorage storage 事件转交开始意图 → 主窗口统一确认。
  // 不新增 IPC、不写同意状态；只消费带 TTL 的一次性意图并回写 ack。
  useEffect(() => {
    if (isFloating || typeof window === 'undefined') {
      return;
    }
    const consume = (raw: string | null) => {
      if (!raw) {
        return;
      }
      const result = handleStartIntentFromMainWindow(raw);
      if (result.allowed) {
        setManualWelcomeOpen(false);
        setOnboardingSessionDismissed(true);
        setActiveTab('meeting');
      } else if (result.reason) {
        toast.error(result.reason);
      }
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key !== START_INTENT_STORAGE_KEY || !event.newValue) {
        return;
      }
      consume(event.newValue);
    };
    window.addEventListener('storage', onStorage);
    // 监听挂载前已写入（极短窗口）的同源意图也要消费
    try {
      consume(window.localStorage.getItem(START_INTENT_STORAGE_KEY));
    } catch {
      // ignore storage errors
    }
    return () => window.removeEventListener('storage', onStorage);
  }, [isFloating]);

  // M21-FE-002：主进程退出确认后（executeJavaScript）调用的停会桥，复用同一结束协调流程。
  // 不新增 IPC / preload 通道；主窗口挂载时安装，卸载/切悬浮窗时清理。
  useEffect(() => {
    if (isFloating) {
      return;
    }
    return installQuitStopWindowBridge();
  }, [isFloating]);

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

  const isConfiguredWelcome =
    manualWelcomeOpen || onboardingDismissed || !isAllDefaultMock(settings);

  // Show FirstLaunchWelcome on every startup while idle (until dismissed for the current session
  // or a meeting starts), as well as when manually reopened or after an ended meeting resets.
  const showOnboarding =
    !isFloating &&
    !isAppBootLoading &&
    (manualWelcomeOpen ||
      (hasLoadedSettings && meetingState === 'idle' && !onboardingSessionDismissed));

  // M7-FE-003 AC-5: Setup wizard has priority; product tour auto-shows only after wizard finishes/closes
  // and never interrupts an active/paused meeting or the privacy consent modal.
  const showAutoProductTour =
    !isFloating &&
    !showOnboarding &&
    hasLoadedSettings &&
    meetingState === 'idle' &&
    !tourSessionDismissed &&
    shouldAutoShowProductTour(appVersion, tourSeenVersion);

  const productTourOpen = !privacyModalOpen && (manualTourOpen || showAutoProductTour);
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
      if (
        !event.shiftKey &&
        !event.altKey &&
        key === 'k' &&
        (!showOnboarding || isConfiguredWelcome)
      ) {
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
  }, [
    isFloating,
    activeTab,
    showOnboarding,
    isConfiguredWelcome,
    handleSelectTab,
    handleToggleFloatingWindow,
  ]);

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
    if (manualWelcomeOpen || isConfiguredWelcome) {
      setManualWelcomeOpen(false);
      setOnboardingSessionDismissed(true);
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
                    首次启动引导 · Meeting Copilot v{appVersion ?? '1.14.1'}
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
                  manualPreview={isConfiguredWelcome}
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
                  onNavigateToHistory={(historyMeetingId, tab = 'summary') => {
                    setManualWelcomeOpen(false);
                    setOnboardingSessionDismissed(true);
                    setHistoryTarget({ meetingId: historyMeetingId, tab });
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
