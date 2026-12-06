import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  FileAudio,
  Loader2,
  Play,
  Quote,
  X,
} from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { toast } from 'sonner';
import iconMic from '../assets/figma/icon-mic.svg';
import iconSend from '../assets/figma/icon-send.svg';
import recDot from '../assets/figma/rec-dot.svg';
import { AudioLevelMeter } from '../components/meeting/AudioLevelMeter';
import { ExplainCardStream } from '../components/meeting/ExplainCardStream';
import { PrivacyConsentModal } from '../components/meeting/PrivacyConsentModal';
import { ReplayUploadModal } from '../components/meeting/ReplayUploadModal';
import {
  PrdPreviewBody,
  RightContextPanel,
} from '../components/meeting/RightContextPanel';
import { TranscriptPanel } from '../components/meeting/TranscriptPanel';
import { MockModeBadge } from '../components/MockModeBadge';
import {
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
  cn,
} from '../components/ui';
import { getCopilotBridge } from '../services/bridgeClient';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  PRESET_QUICK_QUESTIONS,
  formatDurationMs,
  useMeetingStore,
} from '../stores/meetingStore';
import {
  classifyMockStatus,
  evaluateLiveStartReadiness,
  isAllDefaultMock,
  useSettingsStore,
} from '../stores/settingsStore';
import { useThemeStore } from '../stores/themeStore';
import type {
  CitationItem,
  ControlAction,
  ExplainVerbosity,
  ExplanationFeedback,
  KbTermItem,
  MeetingSegment,
  MeetingState,
  ReplayMeetingOptions,
  SpeakerInfo,
} from '../types/contract';

export type MeetingFullscreenModule = 'transcript' | 'explain' | 'context';

export interface MeetingPageProps {
  isActive?: boolean;
  onNavigateToSettings?: () => void;
  onNavigateToKnowledge?: () => void;
  onNavigateToHistory?: (
    meetingId: string,
    tab?: 'transcript' | 'explain' | 'qa' | 'summary',
  ) => void;
}

const ASR_CHANNEL_STATUS_LABELS: Record<string, string> = {
  idle: '待命',
  connecting: '握手中',
  connected: '已连接',
  reconnecting: '重连中',
  paused: '已暂停',
  disabled: '已关闭',
  closed: '已关闭',
  error: '异常',
};

function formatAsrChannelStatus(status: string | undefined): string {
  if (!status) {
    return '待命';
  }
  return ASR_CHANNEL_STATUS_LABELS[status] ?? status;
}

function formatAsrProviderTelemetry(provider: string, engine: string): string {
  const norm = (provider || 'mock').trim().toLowerCase();
  if (norm === 'mock') {
    return 'Mock 模拟';
  }
  if (norm === 'volcengine' || norm === 'doubao' || norm === 'bytedance') {
    return engine ? `火山豆包 (${engine})` : '火山豆包 ASR';
  }
  if (norm === 'dashscope' || norm === 'aliyun' || norm === 'alibaba') {
    return engine ? `百炼 (${engine})` : '阿里云百炼';
  }
  if (norm === 'tencent') {
    return engine ? `腾讯云 (${engine})` : '腾讯云 ASR';
  }
  return engine ? `${provider} (${engine})` : provider;
}

function formatDiarizationTelemetry(backend: string | undefined): string {
  if (backend === 'sherpa_onnx') {
    return 'CAM++ 已启用';
  }
  if (backend === 'disabled') {
    return '已关闭';
  }
  if (backend === 'unavailable') {
    return '模型未就绪';
  }
  return backend || '待命';
}

const MEETING_STATE_META: Record<
  MeetingState,
  { label: string; dotClass: string; badgeClass: string }
> = {
  idle: {
    label: '待命中',
    dotClass: 'bg-ink-muted',
    badgeClass: 'bg-subtle text-ink-secondary',
  },
  listening: {
    label: '录音中',
    dotClass: 'bg-status-danger',
    badgeClass: 'bg-danger-soft text-status-danger',
  },
  paused: {
    label: '已暂停',
    dotClass: 'bg-status-warning',
    badgeClass: 'bg-status-warning/10 text-amber-800 dark:text-amber-300',
  },
};

function formatControlBarTimer(ms: number, state: MeetingState): string {
  if (state === 'idle' && ms <= 0) {
    return '00:00:00';
  }
  const safeMs = Number.isFinite(ms) && ms > 0 ? Math.floor(ms) : 0;
  const totalSeconds = Math.floor(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  if (hours > 0) {
    return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
  }
  return `${pad(minutes)}:${pad(seconds)}`;
}

function readIsCompactViewport(): boolean {
  if (typeof window === 'undefined') {
    return false;
  }
  if (typeof window.matchMedia === 'function') {
    try {
      return window.matchMedia('(max-width: 767px)').matches;
    } catch {
      // Fallback to innerWidth check
    }
  }
  return window.innerWidth > 0 && window.innerWidth < 768;
}

export function MeetingPage({
  isActive = true,
  onNavigateToSettings,
  onNavigateToKnowledge,
  onNavigateToHistory,
}: MeetingPageProps = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const connection = useConnectionStore((s) => s.connection);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const wsState = useConnectionStore((s) => s.wsState);
  const lastWsError = useConnectionStore((s) => s.lastWsError);
  const sendControl = useConnectionStore((s) => s.sendControl);

  const settings = useSettingsStore((s) => s.settings);
  const hasLoadedSettings = useSettingsStore((s) => s.hasLoadedSettings);
  const audioDevices = useSettingsStore((s) => s.audioDevices);
  const connectivityResults = useSettingsStore((s) => s.connectivityResults);
  const loadAudioDevices = useSettingsStore((s) => s.loadAudioDevices);
  const verbosity = settings.explain.verbosity;
  const updateExplain = useSettingsStore((s) => s.updateExplain);
  const saveSettings = useSettingsStore((s) => s.saveSettings);

  const readinessChecklistDismissed = useThemeStore(
    (s) => s.readinessChecklistDismissed,
  );
  const setReadinessChecklistDismissed = useThemeStore(
    (s) => s.setReadinessChecklistDismissed,
  );

  const kbs = useKbStore((s) => s.kbs);
  const loadKnowledgeBases = useKbStore((s) => s.loadKnowledgeBases);

  const {
    meetingId,
    hydratedMeetingId,
    meetingTitle,
    selectedKbIds,
    meetingState,
    elapsedMs,
    lastStatusAtMs,
    sourceMode,
    isMock,
    micEnabled,
    silenceWarning,
    audioLevels,
    asrStatus,
    partialsByChannel,
    utterances,
    segments,
    qas,
    loadingHistory,
    renamingSpeakerId,
    explainingNow,
    regeneratingSegmentIds,
    feedbackSubmittingIds,
    askingQuestion,
    askDraft,
    rightDrawerTab,
    rightPreview,
    privacyModalOpen,
    replaying,
    replayNotice,
    replayError,
    lastError,
    setMeetingTitle,
    setSelectedKbIds,
    toggleSelectedKbId,
    initKbScopeFromAvailable,
    syncMeetingKbScope,
    clearKbScopeNotice,
    kbScopeInitialized,
    kbScopeNotice,
    setRightDrawerTab,
    setAskDraftQuestion,
    setAskContext,
    clearAskContext,
    clearError,
    clearReplayFeedback,
    hydrateCurrentMeeting,
    renameSpeaker,
    reassignUtteranceSpeaker,
    triggerExplainNow,
    regenerateSegment,
    submitSegmentFeedback,
    askQuestion,
    openCitationPreview,
    requestStartListening,
    confirmPrivacyConsent,
    cancelPrivacyConsent,
    toggleMic,
    startReplay,
    bookmarkedSegmentIds,
    toggleBookmarkSegment,
    syncBookmarksFromStorage,
    backgroundSummary,
    startBackgroundSummary,
    clearBackgroundSummary,
  } = useMeetingStore();

  const [replayModalOpen, setReplayModalOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [tickNowMs, setTickNowMs] = useState<number>(() => Date.now());
  const [selectedTextCandidate, setSelectedTextCandidate] = useState<string | null>(
    null,
  );
  const [floatingOpen, setFloatingOpen] = useState<boolean>(false);
  const [activeTerms, setActiveTerms] = useState<KbTermItem[]>([]);
  const [speakerOptions, setSpeakerOptions] = useState<SpeakerInfo[]>([]);

  // Phase 2 AC-2: Independent fullscreen state & citation sheet for 'explain' fullscreen
  const [fullscreenModule, setFullscreenModule] =
    useState<MeetingFullscreenModule | null>(null);
  const [citationSheetOpen, setCitationSheetOpen] = useState(false);
  const [isCompactViewport, setIsCompactViewport] = useState<boolean>(() =>
    readIsCompactViewport(),
  );

  // Wave 8 P0 (M8-FE-001): Stop confirmation modal (does NOT stop recording until confirmed)
  const [stopConfirmOpen, setStopConfirmOpen] = useState(false);
  const [autoGenerateSummaryOnStop, setAutoGenerateSummaryOnStop] = useState(true);
  const cancelStopBtnRef = useRef<HTMLButtonElement | null>(null);

  const askInputRef = useRef<HTMLInputElement | null>(null);
  const transcriptScrollRef = useRef<HTMLDivElement | null>(null);
  const explainScrollRef = useRef<HTMLDivElement | null>(null);
  const contextScrollRef = useRef<HTMLDivElement | null>(null);
  const savedScrollTopsRef = useRef<{
    transcript: number;
    explain: number;
    contextAsk: number;
    contextPreview: number;
  }>({
    transcript: 0,
    explain: 0,
    contextAsk: 0,
    contextPreview: 0,
  });
  const prevFullscreenModuleRef = useRef<MeetingFullscreenModule | null>(null);
  const latestRightDrawerTabRef = useRef<'ask' | 'preview'>(rightDrawerTab);
  latestRightDrawerTabRef.current = rightDrawerTab;
  const lastToastedReplayRef = useRef<string | null>(null);
  const kbScopeDebounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const enabledKbs = kbs.filter((kb) => kb.enabled);
  const hasLoadedKbs = kbs.length > 0;
  const noEnabledKbsWarning = hasLoadedKbs && enabledKbs.length === 0;

  const isConnected = wsState === 'connected';
  const canTriggerExplain = Boolean((apiClient && meetingId) || isConnected);
  const stateMeta = MEETING_STATE_META[meetingState] ?? MEETING_STATE_META.idle;
  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const isProduction = runtimeProfile === 'production';
  const startReadiness = evaluateLiveStartReadiness({
    isConnected,
    runtimeProfile,
    realAudioCapture: serverStatus?.real_audio_capture,
    settings,
    audioDevices,
    serverAudioBackend: serverStatus?.audio_backend ?? null,
    micEnabled,
  });
  const mockStatus = classifyMockStatus({
    settings,
    connectivityResults,
    meetingId,
    meetingState,
    meetingSourceMode: sourceMode,
    meetingIsMock: isMock,
    runtimeProfile,
  });
  const resolvedAudioBackend =
    serverStatus?.audio_backend ?? audioDevices?.backend ?? 'wasapi';
  const selectedOutputDevice = audioDevices?.outputs.find(
    (d) => d.id === settings.audio.output_device_id,
  );
  const resolvedOutputDeviceName =
    selectedOutputDevice?.name ??
    serverStatus?.output_device_name ??
    (settings.audio.output_device_id === 'default'
      ? '跟随系统默认输出设备'
      : settings.audio.output_device_id);
  const loopbackLevelPercent = Math.round(
    Math.min(1, Math.max(0, audioLevels.loopback)) * 100,
  );

  // Responsive viewport listener (<768px falls back from resizable split panes to stacked layout)
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const updateViewport = () => {
      setIsCompactViewport(readIsCompactViewport());
    };
    window.addEventListener('resize', updateViewport);
    return () => window.removeEventListener('resize', updateViewport);
  }, []);

  // AC-1: Replace jumping green replayNotice banner with sonner Toast
  useEffect(() => {
    if (replayNotice && replayNotice !== lastToastedReplayRef.current) {
      lastToastedReplayRef.current = replayNotice;
      toast.success(replayNotice);
    } else if (!replayNotice) {
      lastToastedReplayRef.current = null;
    }
  }, [replayNotice]);

  // Load knowledge bases & audio device inventory for pre-start checks & telemetry
  useEffect(() => {
    if (!apiClient) {
      return;
    }
    if (typeof apiClient.listKnowledgeBases === 'function' && kbs.length === 0) {
      void loadKnowledgeBases(apiClient).catch(() => undefined);
    }
    if (typeof apiClient.getAudioDevices === 'function' && audioDevices === null) {
      void loadAudioDevices(apiClient).catch(() => undefined);
    }
  }, [apiClient, kbs.length, loadKnowledgeBases, audioDevices, loadAudioDevices]);

  // M7-FE-001 AC-1/AC-2: Initialize new meeting KB scope from lastKbScope -> default -> first enabled -> []
  useEffect(() => {
    if (!hasLoadedKbs || kbScopeInitialized || meetingId !== null || meetingState !== 'idle') {
      return;
    }
    initKbScopeFromAvailable(kbs);
  }, [hasLoadedKbs, kbScopeInitialized, meetingId, meetingState, kbs, initKbScopeFromAvailable]);

  // Surface fallback/filter notice once via Toast
  useEffect(() => {
    if (kbScopeNotice) {
      toast.info(kbScopeNotice);
      clearKbScopeNotice();
    }
  }, [kbScopeNotice, clearKbScopeNotice]);

  // Clean up debounce timer on unmount
  useEffect(() => {
    return () => {
      if (kbScopeDebounceTimerRef.current !== null) {
        clearTimeout(kbScopeDebounceTimerRef.current);
      }
    };
  }, []);

  const scheduleMidMeetingKbScopeSync = useCallback(
    (nextIds: string[]) => {
      if (!meetingId || !apiClient || typeof apiClient.updateMeetingKbScope !== 'function') {
        return;
      }
      if (kbScopeDebounceTimerRef.current !== null) {
        clearTimeout(kbScopeDebounceTimerRef.current);
      }
      kbScopeDebounceTimerRef.current = setTimeout(() => {
        kbScopeDebounceTimerRef.current = null;
        void syncMeetingKbScope(apiClient, nextIds)
          .then((res) => {
            if (res) {
              toast.success(
                res.kb_ids.length > 0
                  ? `知识库范围已更新（${res.kb_ids.length} 个），将用于后续解释与追问`
                  : '知识库范围已更新为「全部启用知识库」，将用于后续解释与追问',
              );
            }
          })
          .catch((err) => {
            toast.error(
              `更新会议知识库范围失败，已回滚：${err instanceof Error ? err.message : String(err)}`,
            );
          });
      }, 300);
    },
    [meetingId, apiClient, syncMeetingKbScope],
  );

  const handleToggleKbOption = useCallback(
    (kbId: string) => {
      const exists = selectedKbIds.includes(kbId);
      const nextIds = exists
        ? selectedKbIds.filter((id) => id !== kbId)
        : [...selectedKbIds, kbId];
      toggleSelectedKbId(kbId);
      scheduleMidMeetingKbScopeSync(nextIds);
    },
    [selectedKbIds, toggleSelectedKbId, scheduleMidMeetingKbScopeSync],
  );

  const handleClearKbSelection = useCallback(() => {
    setSelectedKbIds([]);
    scheduleMidMeetingKbScopeSync([]);
  }, [setSelectedKbIds, scheduleMidMeetingKbScopeSync]);

  // Load active glossary terms for in-meeting real-time term highlighting
  useEffect(() => {
    if (!apiClient || typeof apiClient.getActiveTerms !== 'function') {
      return;
    }
    let cancelled = false;
    void apiClient
      .getActiveTerms(selectedKbIds.length > 0 ? selectedKbIds : undefined)
      .then((res) => {
        if (!cancelled && res && Array.isArray(res.items)) {
          setActiveTerms(res.items);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [apiClient, selectedKbIds]);

  // Restore active/latest meeting utterances, segments & QAs guarded by hydratedMeetingId
  useEffect(() => {
    if (!apiClient) {
      return;
    }
    if (!meetingId && hydratedMeetingId === null) {
      void hydrateCurrentMeeting(apiClient);
    } else if (meetingId && hydratedMeetingId !== meetingId) {
      void hydrateCurrentMeeting(apiClient, meetingId);
    }
  }, [apiClient, meetingId, hydratedMeetingId, hydrateCurrentMeeting]);

  const utteranceSpeakerKey = useMemo(
    () =>
      Array.from(new Set(utterances.map((u) => `${u.speaker_id}:${u.speaker_name}`)))
        .sort()
        .join('|'),
    [utterances],
  );

  const refreshSpeakerOptions = useCallback(async () => {
    if (!apiClient || !meetingId || typeof apiClient.listSpeakers !== 'function') {
      setSpeakerOptions([]);
      return;
    }
    try {
      const items = await apiClient.listSpeakers({ meetingId });
      setSpeakerOptions(items);
    } catch {
      setSpeakerOptions([]);
    }
  }, [apiClient, meetingId]);

  useEffect(() => {
    void refreshSpeakerOptions();
  }, [refreshSpeakerOptions, utteranceSpeakerKey]);

  const effectiveSpeakerOptions = useMemo(() => {
    const byId = new Map<string, SpeakerInfo>();
    for (const spk of speakerOptions) {
      byId.set(spk.id, spk);
    }
    for (const utt of utterances) {
      if (!byId.has(utt.speaker_id)) {
        byId.set(utt.speaker_id, {
          id: utt.speaker_id,
          name: utt.speaker_name,
          role: utt.channel === 'mic' ? 'self' : 'other',
          color: utt.speaker_color,
          created_at: '',
          updated_at: '',
        });
      }
    }
    return Array.from(byId.values());
  }, [speakerOptions, utterances]);

  // Sync initial floating window state from bridge
  useEffect(() => {
    const bridge = getCopilotBridge();
    if (bridge?.getFloatingWindowState) {
      void bridge
        .getFloatingWindowState()
        .then((st) => {
          if (st) {
            setFloatingOpen(Boolean(st.open));
          }
        })
        .catch(() => undefined);
    }
  }, []);

  const enterFullscreen = useCallback((mod: MeetingFullscreenModule) => {
    const activeContextTab = latestRightDrawerTabRef.current;
    savedScrollTopsRef.current = {
      transcript: transcriptScrollRef.current?.scrollTop ?? 0,
      explain: explainScrollRef.current?.scrollTop ?? 0,
      contextAsk:
        activeContextTab === 'ask'
          ? (contextScrollRef.current?.scrollTop ?? savedScrollTopsRef.current.contextAsk)
          : savedScrollTopsRef.current.contextAsk,
      contextPreview:
        activeContextTab === 'preview'
          ? (contextScrollRef.current?.scrollTop ??
            savedScrollTopsRef.current.contextPreview)
          : savedScrollTopsRef.current.contextPreview,
    };
    setCitationSheetOpen(false);
    setFullscreenModule(mod);
  }, []);

  const exitFullscreen = useCallback(() => {
    setCitationSheetOpen(false);
    setFullscreenModule(null);
  }, []);

  // Restore cached scrollTop after React commits the exited fullscreen layout (Low #7)
  useEffect(() => {
    const prev = prevFullscreenModuleRef.current;
    prevFullscreenModuleRef.current = fullscreenModule;
    if (prev !== null && fullscreenModule === null) {
      const snapshot = { ...savedScrollTopsRef.current };
      if (
        typeof window !== 'undefined' &&
        typeof window.requestAnimationFrame === 'function'
      ) {
        const rafId = window.requestAnimationFrame(() => {
          if (transcriptScrollRef.current) {
            transcriptScrollRef.current.scrollTop = snapshot.transcript;
          }
          if (explainScrollRef.current) {
            explainScrollRef.current.scrollTop = snapshot.explain;
          }
          if (contextScrollRef.current) {
            contextScrollRef.current.scrollTop =
              latestRightDrawerTabRef.current === 'ask'
                ? snapshot.contextAsk
                : snapshot.contextPreview;
          }
        });
        return () => window.cancelAnimationFrame?.(rafId);
      }
    }
    return undefined;
  }, [fullscreenModule]);

  const handleToggleFloatingWindow = useCallback(async () => {
    const bridge = getCopilotBridge();
    if (!bridge?.toggleFloatingWindow) {
      setFloatingOpen((prev) => !prev);
      return;
    }
    try {
      const state = await bridge.toggleFloatingWindow();
      setFloatingOpen(Boolean(state?.open));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  // Keyboard shortcuts: Ctrl+Shift+Q focuses ask input; Ctrl+Shift+M toggles floating; Layered Esc
  useEffect(() => {
    if (!isActive) {
      return;
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey) {
        const key = e.key.toUpperCase();
        if (key === 'Q') {
          e.preventDefault();
          askInputRef.current?.focus();
          return;
        }
        if (key === 'M') {
          e.preventDefault();
          void handleToggleFloatingWindow();
          return;
        }
      }

      if (e.key === 'Escape' && !e.defaultPrevented) {
        if (stopConfirmOpen) {
          e.preventDefault();
          setStopConfirmOpen(false);
          return;
        }
        if (replayModalOpen) {
          e.preventDefault();
          setReplayModalOpen(false);
          return;
        }
        if (privacyModalOpen) {
          e.preventDefault();
          cancelPrivacyConsent();
          return;
        }
        if (citationSheetOpen) {
          e.preventDefault();
          setCitationSheetOpen(false);
          return;
        }
        if (fullscreenModule !== null) {
          e.preventDefault();
          exitFullscreen();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    isActive,
    stopConfirmOpen,
    replayModalOpen,
    privacyModalOpen,
    citationSheetOpen,
    fullscreenModule,
    cancelPrivacyConsent,
    exitFullscreen,
    handleToggleFloatingWindow,
  ]);

  // Keep bookmarks synced across Main Window & Floating Overlay via storage events
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const onStorage = (e: StorageEvent) => {
      if (e.key === null || e.key === BOOKMARKED_SEGMENTS_STORAGE_KEY) {
        syncBookmarksFromStorage();
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [syncBookmarksFromStorage]);

  // Focus "继续记录" button by default when StopConfirmDialog opens to prevent accidental Enter stop
  useEffect(() => {
    if (stopConfirmOpen) {
      cancelStopBtnRef.current?.focus();
    }
  }, [stopConfirmOpen]);

  // Smooth local 1s timer display while actively listening
  useEffect(() => {
    if (meetingState !== 'listening') {
      return;
    }
    setTickNowMs(Date.now());
    const timer = setInterval(() => {
      setTickNowMs(Date.now());
    }, 1000);
    return () => clearInterval(timer);
  }, [meetingState, elapsedMs, lastStatusAtMs]);

  const displayedElapsedMs =
    meetingState === 'listening' && lastStatusAtMs !== null
      ? elapsedMs + Math.max(0, tickNowMs - lastStatusAtMs)
      : elapsedMs;

  const handleStartClick = () => {
    setActionError(null);
    if (isProduction && !startReadiness.ready) {
      setActionError(startReadiness.reason ?? '当前未满足真实实时会议启动条件');
      return;
    }
    try {
      requestStartListening(sendControl, {
        meeting_title: meetingTitle.trim() || undefined,
        mic_enabled: micEnabled,
        ...(isProduction ? { source_mode: 'live' } : {}),
        ...(selectedKbIds.length > 0 ? { kb_ids: selectedKbIds } : {}),
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleConfirmPrivacy = () => {
    setActionError(null);
    try {
      confirmPrivacyConsent(sendControl);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSimpleControl = (action: ControlAction) => {
    setActionError(null);
    try {
      sendControl(action);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  // Wave 8 P0 (M8-FE-001): Open stop confirmation modal WITHOUT stopping recording yet
  const handleRequestStopMeeting = () => {
    setStopConfirmOpen(true);
  };

  const handleConfirmStopMeeting = () => {
    const targetId = meetingId;
    const targetTitle = meetingTitle.trim() || '当前会议';
    const shouldSummarize = autoGenerateSummaryOnStop;
    setStopConfirmOpen(false);
    handleSimpleControl('stop');

    if (shouldSummarize && apiClient && targetId) {
      toast.info(`会议已结束，正在后台生成「${targetTitle}」的会议纪要…`);
      void startBackgroundSummary(apiClient, targetId, targetTitle)
        .then(() => {
          toast.success(`「${targetTitle}」纪要已生成`, {
            action: {
              label: '立即查看',
              onClick: () => {
                clearBackgroundSummary();
                onNavigateToHistory?.(targetId, 'summary');
              },
            },
          });
          const bridge = getCopilotBridge();
          if (bridge?.showNotification) {
            void bridge
              .showNotification({
                title: '会议纪要已生成',
                body: `《${targetTitle}》结构化纪要已就绪，点击查看。`,
              })
              .catch(() => undefined);
          }
        })
        .catch((err) => {
          toast.error(
            `后台生成纪要失败：${err instanceof Error ? err.message : String(err)}`,
          );
        });
    }
  };

  const handleOpenBackgroundSummary = () => {
    const targetId = backgroundSummary.meetingId;
    if (targetId) {
      clearBackgroundSummary();
      onNavigateToHistory?.(targetId, 'summary');
    }
  };

  const handleToggleMic = () => {
    setActionError(null);
    try {
      toggleMic(isConnected ? sendControl : null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRenameSpeaker = async (speakerId: string, newName: string) => {
    if (!apiClient) {
      return;
    }
    await renameSpeaker(apiClient, speakerId, newName);
    void refreshSpeakerOptions();
  };

  const handleReassignUtterance = async (
    utteranceId: string,
    options: {
      targetSpeakerId?: string;
      newSpeakerName?: string;
      rebindVoiceprint?: boolean;
    },
  ) => {
    if (!apiClient) {
      throw new Error('本地后端尚未就绪，无法修改说话人');
    }
    await reassignUtteranceSpeaker(apiClient, utteranceId, options);
    void refreshSpeakerOptions();
  };

  const handleReplaySubmit = async (file: File, options: ReplayMeetingOptions) => {
    if (!apiClient) {
      throw new Error('本地后端尚未就绪，无法启动模拟回放');
    }
    await startReplay(apiClient, file, options);
  };

  const handleChangeVerbosity = (nextVerbosity: ExplainVerbosity) => {
    updateExplain({ verbosity: nextVerbosity });
    if (apiClient && typeof apiClient.updateSettings === 'function') {
      void saveSettings(apiClient).catch(() => undefined);
    }
  };

  const handleExplainNow = () => {
    setActionError(null);
    void triggerExplainNow(apiClient, isConnected ? sendControl : null).catch(() => {
      // Error surfaced via store.lastError
    });
  };

  const handleRegenerateSegment = (segmentId: string) => {
    if (!apiClient) {
      return;
    }
    setActionError(null);
    void regenerateSegment(apiClient, segmentId, verbosity).catch(() => undefined);
  };

  const handleFeedbackSegment = (
    segmentId: string,
    feedback: ExplanationFeedback,
  ) => {
    if (!apiClient) {
      return;
    }
    setActionError(null);
    void submitSegmentFeedback(apiClient, segmentId, feedback).catch(() => undefined);
  };

  const handleAskSegment = (segment: MeetingSegment) => {
    setAskContext({
      segmentId: segment.segment_id,
      selectedText: segment.raw_text.slice(0, 120),
    });
    if (fullscreenModule === 'explain') {
      exitFullscreen();
    }
    window.requestAnimationFrame(() => {
      askInputRef.current?.focus();
    });
  };

  const handleClickCitation = (citation: CitationItem) => {
    if (!apiClient) {
      return;
    }
    void openCitationPreview(apiClient, citation);
    // In 'explain' fullscreen, open PRD citation in Radix right-side Sheet without exiting fullscreen
    if (fullscreenModule === 'explain') {
      setCitationSheetOpen(true);
    }
  };

  const handleTextSelectionMouseUp = () => {
    if (typeof window === 'undefined' || typeof window.getSelection !== 'function') {
      return;
    }
    const sel = window.getSelection()?.toString().trim() ?? '';
    if (sel.length >= 2) {
      setSelectedTextCandidate(sel.slice(0, 200));
    }
  };

  const handleUseSelectedTextForAsk = () => {
    if (!selectedTextCandidate) {
      return;
    }
    setAskContext({ selectedText: selectedTextCandidate });
    setSelectedTextCandidate(null);
    askInputRef.current?.focus();
  };

  const handleSubmitAsk = async (questionOverride?: string) => {
    const q = (questionOverride ?? askDraft.question).trim();
    if (!q) {
      return;
    }
    if (!apiClient) {
      setActionError('本地后端尚未就绪，无法发起追问');
      return;
    }
    setActionError(null);
    try {
      await askQuestion(apiClient, q);
    } catch {
      // Error surfaced via store.lastError
    }
  };

  const handleQuickCapsuleClick = (presetQuestion: string) => {
    if (apiClient && meetingId) {
      void handleSubmitAsk(presetQuestion);
    } else {
      setAskDraftQuestion(presetQuestion);
      askInputRef.current?.focus();
    }
  };

  const kbDisplayCount =
    selectedKbIds.length > 0 ? selectedKbIds.length : enabledKbs.length;

  const combinedError =
    actionError ??
    lastError ??
    (lastWsError ? `[${lastWsError.code}] ${lastWsError.message}` : null);

  const renderAskBarContent = (showQuickCapsules = false) => (
    <div className="flex flex-col gap-2">
      {/* Active Context Banner + Preset Quick Question Capsules (revealed when targeting a segment/selection or in context fullscreen so resting state matches Figma 1:1) */}
      {askDraft.selectedText || askDraft.segmentId || showQuickCapsules ? (
        <div className="flex flex-col gap-1.5">
          {askDraft.selectedText || askDraft.segmentId ? (
            <div
              data-testid="ask-active-context-pill"
              className="inline-flex w-full items-center justify-between gap-1.5 rounded-[8px] border border-status-warning/30 bg-status-warning/10 px-2.5 py-1 text-[11px] text-amber-800 dark:text-amber-200"
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <Quote className="h-3 w-3 shrink-0 text-status-warning" />
                <span className="truncate">
                  {askDraft.selectedText
                    ? `针对：「${askDraft.selectedText}」`
                    : `关联段落：${askDraft.segmentId}`}
                </span>
              </span>
              <button
                type="button"
                data-testid="clear-ask-context-btn"
                onClick={clearAskContext}
                className="rounded-full p-0.5 hover:bg-status-warning/20"
                aria-label="清除追问上下文"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-1.5">
            {PRESET_QUICK_QUESTIONS.map((preset, idx) => (
              <button
                key={preset}
                type="button"
                data-testid={`quick-ask-capsule-${idx}`}
                disabled={askingQuestion}
                onClick={() => handleQuickCapsuleClick(preset)}
                className="rounded-full border border-hairline bg-subtle px-2.5 py-0.5 text-[11px] font-normal text-ink-primary transition-colors hover:border-callout-border hover:bg-brand-soft hover:text-brand disabled:opacity-50 dark:hover:text-brand-hover"
              >
                {preset}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {/* Figma Screen A AskInputComposer: rounded-12px white card, border-soft, Alt+Shift+Q + 30x30 blue SendButton */}
      <div className="flex w-full flex-col gap-[12px] rounded-[12px] border border-border-soft bg-surface pb-[10px] pl-[14px] pr-[10px] pt-[12px] transition-all focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/15">
        <input
          ref={askInputRef}
          type="text"
          data-testid="bottom-ask-input"
          value={askDraft.question}
          onChange={(e) => setAskDraftQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void handleSubmitAsk();
            }
          }}
          aria-label="会中追问输入框"
          placeholder="针对本场会议或知识库提问..."
          className="w-full bg-transparent text-[13px] font-normal leading-[19px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
        />

        <div className="flex w-full items-center justify-between">
          <span className="inline-flex items-center rounded-[6px] bg-subtle px-[7px] py-[2px] text-[11px] font-normal leading-[16px] text-ink-muted">
            Alt+Shift+Q
          </span>

          <button
            type="button"
            data-testid="bottom-ask-submit-btn"
            aria-label="发送追问"
            title="发送追问 (Enter)"
            disabled={
              askingQuestion ||
              !askDraft.question.trim() ||
              !apiClient ||
              !meetingId
            }
            onClick={() => void handleSubmitAsk()}
            className="inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[8px] bg-brand transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-90"
          >
            {askingQuestion ? (
              <Loader2 className="h-[14px] w-[14px] animate-spin text-white" />
            ) : (
              <img src={iconSend} alt="" width={14} height={14} />
            )}
          </button>
        </div>
      </div>
    </div>
  );

  const getModuleSlotProps = (mod: MeetingFullscreenModule) => {
    const isActiveFullscreen = fullscreenModule === mod;
    const isHiddenByFullscreen = fullscreenModule !== null && !isActiveFullscreen;

    return {
      isActiveFullscreen,
      isHiddenByFullscreen,
      outerClassName: isActiveFullscreen
        ? 'fixed inset-0 z-50 flex h-[100dvh] w-screen flex-col overflow-hidden bg-canvas pt-14 pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] md:px-6 md:pb-6 md:pt-14'
        : isHiddenByFullscreen
          ? 'hidden'
          : 'flex h-full min-h-0 flex-1 flex-col',
      innerClassName: isActiveFullscreen
        ? 'mx-auto flex h-full min-h-0 w-full flex-col overflow-hidden md:max-w-4xl'
        : 'flex h-full min-h-0 flex-1 flex-col',
    };
  };

  const transcriptSlot = getModuleSlotProps('transcript');
  const explainSlot = getModuleSlotProps('explain');
  const contextSlot = getModuleSlotProps('context');

  const transcriptNode = (
    <div
      data-testid={
        transcriptSlot.isActiveFullscreen
          ? 'fullscreen-container-transcript'
          : 'meeting-module-transcript'
      }
      data-fullscreen={transcriptSlot.isActiveFullscreen ? 'true' : 'false'}
      data-hidden-by-fullscreen={transcriptSlot.isHiddenByFullscreen ? 'true' : 'false'}
      aria-hidden={transcriptSlot.isHiddenByFullscreen || undefined}
      className={transcriptSlot.outerClassName}
    >
      <div className={transcriptSlot.innerClassName}>
        <TranscriptPanel
          utterances={utterances}
          partialsByChannel={partialsByChannel}
          asrStatus={asrStatus}
          loadingHistory={loadingHistory}
          renamingSpeakerId={renamingSpeakerId}
          canRenameSpeaker={Boolean(apiClient)}
          onRenameSpeaker={handleRenameSpeaker}
          speakerOptions={effectiveSpeakerOptions}
          onReassignUtterance={handleReassignUtterance}
          activeTerms={activeTerms}
          scrollContainerRef={transcriptScrollRef}
          isFullscreen={transcriptSlot.isActiveFullscreen}
          onEnterFullscreen={() => enterFullscreen('transcript')}
          onExitFullscreen={exitFullscreen}
          wsDisconnected={!isConnected}
        />
      </div>
    </div>
  );

  // Wave 15 (Screen O3): Gentle, dismissible pre-meeting readiness checklist when idle & empty.
  // Strictly non-blocking (Decision 11 §1.3: empty KB never blocks starting a meeting).
  const modelReady = !isAllDefaultMock(settings);
  const docsReady = kbs.some((kb) => kb.enabled && (kb.doc_count ?? 0) > 0);
  const detectedOutputs = audioDevices?.is_mock ? [] : (audioDevices?.outputs ?? []);
  const loopbackReady = detectedOutputs.length > 0;
  const readinessCompletedCount =
    Number(modelReady) + Number(docsReady) + Number(loopbackReady);
  const showReadinessChecklist =
    hasLoadedSettings &&
    meetingState === 'idle' &&
    segments.length === 0 &&
    !readinessChecklistDismissed &&
    readinessCompletedCount < 3;

  const readinessChecklistNode = showReadinessChecklist ? (
    <section
      data-testid="meeting-readiness-checklist"
      aria-label="开会前准备清单"
      className="flex flex-col gap-[12px] rounded-[14px] border border-hairline bg-surface px-[20px] pb-[16px] pt-[18px] shadow-card"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-[8px]">
          <h3 className="text-[14.5px] font-bold leading-[21px] text-ink-primary">
            开会前准备清单
          </h3>
          <span className="tabular-nums-strict rounded-full bg-brand-soft px-[8px] py-[2px] text-[11px] font-medium leading-[16px] text-brand dark:text-brand-hover">
            已完成 {readinessCompletedCount} / 3
          </span>
        </div>
        <button
          type="button"
          data-testid="meeting-readiness-dismiss-btn"
          onClick={() => setReadinessChecklistDismissed(true)}
          className="inline-flex items-center gap-1 rounded-[6px] px-1.5 py-0.5 text-[11.5px] leading-[17px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
        >
          <span>收起 ×</span>
        </button>
      </div>

      <div className="flex flex-col gap-[12px]">
        <div
          className={cn(
            'flex min-h-[56px] items-center justify-between gap-3 rounded-[10px] border border-hairline px-[14px] py-[12px]',
            modelReady ? 'bg-canvas' : 'bg-surface',
          )}
        >
          <div className="flex min-w-0 items-center gap-[10px]">
            <span
              className={cn(
                'inline-flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-[8px] text-[11px] font-bold leading-[16px]',
                modelReady
                  ? 'bg-success-soft text-status-success'
                  : 'bg-brand-soft text-brand dark:text-brand-hover',
              )}
            >
              {modelReady ? <Check className="h-3.5 w-3.5" /> : '01'}
            </span>
            <div className="min-w-0">
              <div
                className={cn(
                  'text-[13px] font-medium leading-[19px]',
                  modelReady ? 'text-ink-secondary' : 'text-ink-primary',
                )}
              >
                接入豆包 / 百炼模型密钥
              </div>
              <p
                className={cn(
                  'text-[11px] leading-[16px]',
                  modelReady ? 'text-ink-muted' : 'text-ink-secondary',
                )}
              >
                密钥仅由 Windows DPAPI 本机加密保护
              </p>
            </div>
          </div>
          {modelReady ? (
            <span className="shrink-0 rounded-[6px] bg-success-soft px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-status-success">
              ✓ 已配置
            </span>
          ) : (
            <button
              type="button"
              data-testid="readiness-go-settings-btn"
              onClick={() => onNavigateToSettings?.()}
              className="shrink-0 rounded-[6px] bg-brand-soft px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-brand transition-colors hover:bg-brand/15 dark:text-brand-hover"
            >
              去配置 →
            </button>
          )}
        </div>

        <div
          className={cn(
            'flex items-center justify-between gap-3 rounded-[10px] border border-hairline px-[14px] py-[11px]',
            docsReady ? 'bg-canvas' : 'bg-surface',
          )}
        >
          <div className="flex min-w-0 items-center gap-[10px]">
            <span
              className={cn(
                'inline-flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-[8px] text-[11px] font-bold leading-[16px]',
                docsReady
                  ? 'bg-success-soft text-status-success'
                  : 'bg-subtle text-ink-secondary',
              )}
            >
              {docsReady ? <Check className="h-3.5 w-3.5" /> : '02'}
            </span>
            <div className="min-w-0">
              <div
                className={cn(
                  'text-[12.5px] font-medium leading-[19px]',
                  docsReady ? 'text-ink-secondary' : 'text-ink-primary',
                )}
              >
                导入项目 PRD / Excel 文档（可选）
              </div>
              <p className="text-[11px] leading-[16px] text-ink-muted">
                未导入亦可正常开会，历史关系区块将诚实提示未找到相关内容
              </p>
            </div>
          </div>
          {docsReady ? (
            <span className="shrink-0 rounded-[6px] bg-success-soft px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-status-success">
              ✓ 已导入
            </span>
          ) : (
            <button
              type="button"
              data-testid="readiness-go-kb-btn"
              onClick={() => onNavigateToKnowledge?.()}
              className="shrink-0 rounded-[6px] bg-subtle px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-ink-primary transition-colors hover:bg-border-hairline"
            >
              去导入 →
            </button>
          )}
        </div>

        <div
          className={cn(
            'flex items-center justify-between gap-3 rounded-[10px] border border-hairline px-[14px] py-[11px]',
            loopbackReady ? 'bg-canvas' : 'bg-surface',
          )}
        >
          <div className="flex min-w-0 items-center gap-[10px]">
            <span
              className={cn(
                'inline-flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-[8px] text-[11px] font-bold leading-[16px]',
                loopbackReady
                  ? 'bg-success-soft text-status-success'
                  : 'bg-subtle text-ink-secondary',
              )}
            >
              {loopbackReady ? <Check className="h-3.5 w-3.5" /> : '03'}
            </span>
            <div className="min-w-0">
              <div
                className={cn(
                  'text-[12.5px] font-medium leading-[19px]',
                  loopbackReady ? 'text-ink-secondary' : 'text-ink-primary',
                )}
              >
                Windows WASAPI 声卡回环探测
              </div>
              <p className="text-[11px] leading-[16px] text-ink-muted">
                {loopbackReady
                  ? `已检测到 ${detectedOutputs[0]?.name ?? '系统扬声器回环设备'}`
                  : '可在系统设置中检测本机扬声器回环与麦克风设备'}
              </p>
            </div>
          </div>
          {loopbackReady ? (
            <span className="shrink-0 rounded-[6px] bg-success-soft px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-status-success">
              ✓ 已就绪
            </span>
          ) : (
            <button
              type="button"
              onClick={() => onNavigateToSettings?.()}
              className="shrink-0 rounded-[6px] bg-subtle px-[10px] py-[5px] text-[11.5px] font-medium leading-[17px] text-ink-primary transition-colors hover:bg-border-hairline"
            >
              去检测 →
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 pt-[4px] text-[11px] leading-[16px] text-ink-muted">
        <p>提示：点击顶部「开始会议」或按 Alt+Shift+R 随时启动实时转写</p>
        {!isProduction ? (
          <button
            type="button"
            data-testid="readiness-try-demo-btn"
            onClick={() => {
              clearReplayFeedback();
              setReplayModalOpen(true);
            }}
            className="shrink-0 font-medium text-brand transition-opacity hover:opacity-80 dark:text-brand-hover"
          >
            试听模拟会议（DEV）
          </button>
        ) : null}
      </div>
    </section>
  ) : null;

  const explainNode = (
    <div
      data-testid={
        explainSlot.isActiveFullscreen
          ? 'fullscreen-container-explain'
          : 'meeting-module-explain'
      }
      data-fullscreen={explainSlot.isActiveFullscreen ? 'true' : 'false'}
      data-hidden-by-fullscreen={explainSlot.isHiddenByFullscreen ? 'true' : 'false'}
      aria-hidden={explainSlot.isHiddenByFullscreen || undefined}
      className={explainSlot.outerClassName}
    >
      <div className={explainSlot.innerClassName}>
        <ExplainCardStream
          segments={segments}
          utterances={utterances}
          verbosity={verbosity}
          explainingNow={explainingNow}
          regeneratingSegmentIds={regeneratingSegmentIds}
          feedbackSubmittingIds={feedbackSubmittingIds}
          canTriggerExplain={Boolean((apiClient && meetingId) || isConnected)}
          activeTerms={activeTerms}
          bookmarkedSegmentIds={bookmarkedSegmentIds}
          onToggleBookmark={(segId) => {
            const marked = toggleBookmarkSegment(segId);
            toast.info(marked ? '已标记为没听懂/重点' : '已取消重点标记');
          }}
          onChangeVerbosity={handleChangeVerbosity}
          onExplainNow={handleExplainNow}
          onRegenerate={handleRegenerateSegment}
          onFeedback={handleFeedbackSegment}
          onAskSegment={handleAskSegment}
          onAskSuggestedQuestion={(question, segment) => {
            setAskContext({
              segmentId: segment.segment_id,
              selectedText: segment.raw_text.slice(0, 120),
            });
            handleQuickCapsuleClick(question);
          }}
          onClickCitation={handleClickCitation}
          scrollContainerRef={explainScrollRef}
          isFullscreen={explainSlot.isActiveFullscreen}
          onEnterFullscreen={() => enterFullscreen('explain')}
          onExitFullscreen={exitFullscreen}
          wsDisconnected={!isConnected}
          emptyHeaderSlot={readinessChecklistNode}
        />
      </div>
    </div>
  );

  const contextNode = (
    <div
      data-testid={
        contextSlot.isActiveFullscreen
          ? 'fullscreen-container-context'
          : 'meeting-module-context'
      }
      data-fullscreen={contextSlot.isActiveFullscreen ? 'true' : 'false'}
      data-hidden-by-fullscreen={contextSlot.isHiddenByFullscreen ? 'true' : 'false'}
      aria-hidden={contextSlot.isHiddenByFullscreen || undefined}
      className={contextSlot.outerClassName}
    >
      <div className={contextSlot.innerClassName}>
        <RightContextPanel
          activeTab={rightDrawerTab}
          qas={qas}
          preview={rightPreview}
          onChangeTab={setRightDrawerTab}
          onClickCitation={handleClickCitation}
          scrollContainerRef={contextScrollRef}
          isFullscreen={contextSlot.isActiveFullscreen}
          onEnterFullscreen={() => enterFullscreen('context')}
          onExitFullscreen={exitFullscreen}
          wsDisconnected={!isConnected}
          footerSlot={renderAskBarContent(contextSlot.isActiveFullscreen)}
        />
      </div>
    </div>
  );

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-full min-h-0 flex-1 flex-col bg-surface">
        {/* Figma Screen A: Flush 54px MeetingControlBar */}
        <header
          data-testid="meeting-top-bar"
          className="flex h-[54px] shrink-0 flex-nowrap items-center justify-between gap-3 border-b border-hairline bg-surface px-[20px]"
        >
          {/* Left: RecordingPill + AudioLevelMeter (clickable mic toggle) + KbScopeSelector */}
          <div className="flex shrink-0 items-center gap-[10px]">
            <div
              className={cn(
                'inline-flex shrink-0 items-center gap-[7px] rounded-full px-[12px] py-[5px] text-[13px] font-medium leading-[18px]',
                stateMeta.badgeClass,
              )}
            >
              {meetingState === 'listening' ? (
                <span className="inline-flex h-[8px] w-[8px] shrink-0 items-center justify-center">
                  <img src={recDot} alt="" width={8} height={8} />
                </span>
              ) : (
                <span className={cn('h-[8px] w-[8px] shrink-0 rounded-full', stateMeta.dotClass)} />
              )}
              <span className="whitespace-nowrap">{stateMeta.label}</span>
              <span data-testid="meeting-state-value" className="sr-only">
                {meetingState}
              </span>
              <span
                data-testid="meeting-timer"
                className="tabular-nums-strict whitespace-nowrap text-[13px] font-medium leading-[18px]"
              >
                {formatControlBarTimer(displayedElapsedMs, meetingState)}
              </span>
            </div>

            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  data-testid="meeting-mic-toggle-btn"
                  aria-label={micEnabled ? '关闭麦克风' : '开启麦克风'}
                  aria-pressed={micEnabled}
                  onClick={handleToggleMic}
                  className="inline-flex shrink-0 items-center rounded-[6px] px-1 py-0.5 transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <AudioLevelMeter
                    loopbackLevel={audioLevels.loopback}
                    micLevel={audioLevels.mic}
                    micEnabled={micEnabled}
                    compact
                  />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">
                {micEnabled ? '麦克风已开启（点击静音）' : '麦克风已静音（点击开启）'}
              </TooltipContent>
            </Tooltip>

            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  data-testid="meeting-kb-selector"
                  aria-label="关联知识库选择"
                  className={cn(
                    'inline-flex shrink-0 items-center gap-[6px] rounded-[8px] border py-[5px] pl-[10px] pr-[12px] text-[13px] font-medium leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                    noEnabledKbsWarning
                      ? 'border-status-warning/50 bg-status-warning/10 text-amber-800 dark:text-amber-200'
                      : 'border-hairline bg-canvas text-ink-primary hover:bg-subtle',
                  )}
                >
                  <span className="inline-flex h-[14px] w-[14px] shrink-0 items-center justify-center">
                    <img src={iconMic} alt="" width={14} height={14} />
                  </span>
                  <span className="tabular-nums-strict whitespace-nowrap">
                    知识库 ({kbDisplayCount})
                  </span>
                </button>
              </PopoverTrigger>

              <PopoverContent
                align="start"
                data-testid="meeting-kb-popover"
                className="w-72 p-3"
              >
                <div className="flex items-center justify-between gap-2 border-b border-hairline pb-2">
                  <div>
                    <div className="text-xs font-semibold text-ink-primary">
                      关联会议知识库
                    </div>
                    <p className="mt-0.5 text-[11px] text-ink-muted">
                      {selectedKbIds.length > 0
                        ? `已指定 ${selectedKbIds.length} 个知识库参与检索`
                        : '未单独勾选时默认检索全部已启用知识库'}
                    </p>
                  </div>
                  {selectedKbIds.length > 0 ? (
                    <button
                      type="button"
                      data-testid="meeting-kb-clear-btn"
                      onClick={handleClearKbSelection}
                      className="shrink-0 rounded-md px-2 py-0.5 text-[11px] font-medium text-brand hover:bg-brand-soft dark:text-brand-hover"
                    >
                      全部启用
                    </button>
                  ) : null}
                </div>

                <div className="mt-2 max-h-56 space-y-1 overflow-y-auto">
                  {enabledKbs.length === 0 ? (
                    <div
                      data-testid="meeting-kb-empty-warning"
                      className="rounded-lg border border-status-warning/30 bg-status-warning/10 p-3 text-center text-xs text-amber-800 dark:text-amber-200"
                    >
                      当前没有启用中的知识库，解释将显示知识库中未找到相关内容
                    </div>
                  ) : (
                    enabledKbs.map((kb) => {
                      const selected = selectedKbIds.includes(kb.id);
                      return (
                        <button
                          key={kb.id}
                          type="button"
                          data-testid={`meeting-kb-option-${kb.id}`}
                          aria-pressed={selected}
                          onClick={() => handleToggleKbOption(kb.id)}
                          className={cn(
                            'flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors',
                            selected
                              ? 'bg-brand-soft/80 text-brand dark:text-brand-hover'
                              : 'text-ink-primary hover:bg-subtle',
                          )}
                        >
                          <span className="flex min-w-0 items-center gap-2">
                            <span
                              className={cn(
                                'flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors',
                                selected
                                  ? 'border-brand bg-brand text-white'
                                  : 'border-border-soft bg-surface',
                              )}
                            >
                              {selected ? <Check className="h-3 w-3" /> : null}
                            </span>
                            <span className="truncate font-medium">{kb.name}</span>
                          </span>
                          <Badge
                            variant="default"
                            size="sm"
                            shape="pill"
                            className="tabular-nums-strict shrink-0"
                          >
                            {kb.doc_count} 篇
                          </Badge>
                        </button>
                      );
                    })
                  )}
                </div>
              </PopoverContent>
            </Popover>
          </div>

          {/* Center: Inline Editable Meeting Title (Figma Screen A: 16px Bold centered) */}
          <div className="flex min-w-0 flex-1 items-center justify-center px-2">
            <label htmlFor="meeting-title-input" className="sr-only">
              会议主题
            </label>
            <input
              id="meeting-title-input"
              type="text"
              value={meetingTitle}
              onChange={(e) => setMeetingTitle(e.target.value)}
              placeholder="点击输入会议主题（如：风控引擎 V2.3 需求评审）"
              className="h-8 w-full max-w-md truncate rounded-[8px] border border-transparent bg-transparent px-2.5 text-center text-[16px] font-bold leading-[22px] text-ink-primary placeholder:font-normal placeholder:text-ink-muted transition-colors hover:bg-subtle/65 focus:border-brand focus:bg-surface focus:text-left focus:outline-none focus:ring-2 focus:ring-brand/20"
            />
          </div>

          {/* Right: Figma Screen A ControlRight ToolbarButtons */}
          <div className="flex shrink-0 items-center gap-[8px]">
            {backgroundSummary.status === 'generating' ? (
              <div
                data-testid="background-summary-pill"
                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-brand/25 bg-brand-soft px-2.5 text-[11px] font-medium text-brand dark:text-brand-hover"
              >
                <Loader2 className="h-3 w-3 animate-spin" />
                <span>后台生成纪要中…</span>
              </div>
            ) : backgroundSummary.status === 'done' ? (
              <button
                type="button"
                data-testid="background-summary-pill"
                onClick={handleOpenBackgroundSummary}
                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-status-success/35 bg-status-success/10 px-2.5 text-[11px] font-medium text-emerald-700 transition-colors hover:bg-status-success/20 dark:text-emerald-300"
              >
                <CheckCircle2 className="h-3 w-3 text-status-success" />
                <span>纪要已就绪 · 查看</span>
              </button>
            ) : null}

            {Boolean(meetingId) && sourceMode === 'replay' ? (
              <MockModeBadge compact label="模拟回放" />
            ) : mockStatus.kind !== 'none' ? (
              <MockModeBadge compact label={mockStatus.label} />
            ) : null}

            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  data-testid="explain-now-btn"
                  aria-busy={explainingNow || undefined}
                  disabled={!canTriggerExplain || explainingNow}
                  onClick={() => void handleExplainNow()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {explainingNow ? <Loader2 className="h-3.5 w-3.5 animate-spin text-brand dark:text-brand-hover" /> : null}
                  <span className="whitespace-nowrap">
                    {explainingNow ? '解释中…' : '⚡ 立即解释'}
                  </span>
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">立即解释当前段 (Alt+Shift+E)</TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  data-testid="meeting-floating-btn"
                  aria-label="切换置顶悬浮窗"
                  aria-pressed={floatingOpen}
                  onClick={() => void handleToggleFloatingWindow()}
                  className={cn(
                    'inline-flex shrink-0 items-center rounded-[8px] border px-[12px] py-[6px] text-[13px] font-medium leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                    floatingOpen
                      ? 'border-brand/35 bg-brand-soft text-brand dark:text-brand-hover'
                      : 'border-border-soft bg-surface text-ink-primary hover:bg-subtle',
                  )}
                >
                  <span className="whitespace-nowrap">⧉ 悬浮窗</span>
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">
                {floatingOpen ? '隐藏悬浮窗 (Alt+Shift+M)' : '打开悬浮窗 (Alt+Shift+M)'}
              </TooltipContent>
            </Tooltip>

            {meetingState === 'idle' ? (
              <div className="inline-flex items-center">
                <button
                  type="button"
                  data-testid="meeting-start-btn"
                  aria-busy={!isConnected || undefined}
                  disabled={!isConnected || (isProduction && !startReadiness.ready)}
                  title={
                    !isConnected
                      ? '正在连接本地引擎…'
                      : isProduction && !startReadiness.ready
                        ? (startReadiness.reason ?? undefined)
                        : '启动双声道真实语音识别记录'
                  }
                  onClick={handleStartClick}
                  className="inline-flex items-center gap-1.5 rounded-l-[8px] bg-brand px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  <span className="whitespace-nowrap">开始实时记录</span>
                </button>
                <Popover>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      data-testid="meeting-start-more-btn"
                      aria-label="更多开始方式"
                      className="inline-flex h-[32px] w-7 items-center justify-center rounded-r-[8px] border-l border-white/25 bg-brand text-white transition-colors hover:bg-brand-hover"
                    >
                      <ChevronDown className="h-3.5 w-3.5" />
                    </button>
                  </PopoverTrigger>
                  <PopoverContent align="end" className="w-52 p-1.5">
                    <button
                      type="button"
                      data-testid="meeting-replay-menu-item"
                      onClick={() => {
                        clearReplayFeedback();
                        setReplayModalOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-ink-primary transition-colors hover:bg-subtle"
                    >
                      <FileAudio className="h-3.5 w-3.5 text-ink-muted" />
                      <span>导入录音 / 剧本模拟演示</span>
                    </button>
                  </PopoverContent>
                </Popover>
              </div>
            ) : (
              <>
                <button
                  type="button"
                  data-testid="meeting-pause-resume-btn"
                  disabled={!isConnected}
                  onClick={() =>
                    handleSimpleControl(meetingState === 'listening' ? 'pause' : 'resume')
                  }
                  className={cn(
                    'inline-flex shrink-0 items-center rounded-[8px] border px-[12px] py-[6px] text-[13px] font-medium leading-[18px] transition-colors disabled:opacity-50',
                    meetingState === 'listening'
                      ? 'border-border-soft bg-surface text-ink-primary hover:bg-subtle'
                      : 'border-brand bg-brand text-white hover:bg-brand-hover',
                  )}
                >
                  <span className="whitespace-nowrap">
                    {meetingState === 'listening' ? '⏸ 暂停' : '▶ 继续'}
                  </span>
                </button>

                <span aria-hidden="true" className="h-[20px] w-px shrink-0 bg-hairline" />

                <button
                  type="button"
                  data-testid="meeting-stop-btn"
                  disabled={!isConnected}
                  onClick={handleRequestStopMeeting}
                  className="inline-flex shrink-0 items-center rounded-[8px] border border-border-danger-soft bg-danger-soft px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-status-danger transition-colors hover:bg-status-danger hover:text-white disabled:opacity-50"
                >
                  <span className="whitespace-nowrap">结束</span>
                </button>
              </>
            )}
          </div>
        </header>

        {/* Screen-Reader / Telemetry Status Mirror (kept out of visual flow to preserve Figma 1:1 canvas) */}
        <div
          data-testid="meeting-realtime-telemetry-bar"
          className="sr-only"
        >
          <span data-testid="telemetry-audio-backend">
            音频后端: {resolvedAudioBackend === 'wasapi' ? 'WASAPI' : 'Mock'}
          </span>
          <span data-testid="telemetry-asr-provider">
            ASR: {formatAsrProviderTelemetry(settings.asr.provider, settings.asr.engine)}
          </span>
          <span data-testid="telemetry-diarization">
            声纹分离: {formatDiarizationTelemetry(serverStatus?.diarization_backend)}
          </span>
          <span data-testid="telemetry-output-device">
            输出回采: {resolvedOutputDeviceName}
          </span>
          <span data-testid="telemetry-loopback-level">
            系统音量: {loopbackLevelPercent}%
          </span>
          <span data-testid="telemetry-asr-status">
            ASR 通道: 他人 {formatAsrChannelStatus(asrStatus.loopback)} / 我{' '}
            {micEnabled ? formatAsrChannelStatus(asrStatus.mic) : '已静音'}
          </span>
        </div>

        {/* Wave 15 (Screen P2): Live WASAPI / ASR Connecting Handshake Strip */}
        {meetingState === 'listening' &&
        (asrStatus.loopback === 'connecting' || asrStatus.mic === 'connecting') ? (
          <div
            data-testid="meeting-asr-handshake-bar"
            role="status"
            aria-busy="true"
            aria-live="polite"
            className="flex shrink-0 flex-wrap items-center justify-between gap-2.5 rounded-[10px] border border-border-soft bg-callout px-[14px] py-[10px] text-[12px] font-medium leading-[17px] text-brand dark:text-brand-hover"
          >
            <div className="flex items-center gap-[8px]">
              <span
                className="h-[8px] w-[8px] shrink-0 rounded-full bg-brand animate-pulse"
                aria-hidden="true"
              />
              <span>
                正在校验 WASAPI 双路设备并与
                {settings.asr.provider === 'volcengine'
                  ? '火山豆包 Seed-ASR '
                  : settings.asr.provider === 'dashscope' || settings.asr.provider === 'aliyun'
                    ? '阿里云百炼千问 ASR '
                    : settings.asr.provider === 'tencent'
                      ? '腾讯云实时语音 '
                      : '当前实时 ASR 服务'}
                建立加密握手…
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="tabular-nums-strict rounded-full bg-surface/80 px-2.5 py-0.5 text-[11px] font-normal text-ink-secondary">
                他人 {formatAsrChannelStatus(asrStatus.loopback)} · 我{' '}
                {micEnabled ? formatAsrChannelStatus(asrStatus.mic) : '已静音'}
              </span>
              <span
                aria-disabled="true"
                className="inline-flex cursor-not-allowed items-center rounded-[7px] bg-brand px-[10px] py-[5px] text-[11px] font-medium leading-[16px] text-white"
              >
                启动中…（禁用防连点）
              </span>
            </div>
          </div>
        ) : null}

        {/* Production Pre-Start Readiness Blocker Banner */}
        {meetingState === 'idle' && isProduction && isConnected && !startReadiness.ready ? (
          <div
            data-testid="meeting-start-readiness-banner"
            role="status"
            className="flex shrink-0 flex-wrap items-center justify-between gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2 text-xs font-medium text-amber-900 dark:text-amber-200"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
              <span>{startReadiness.reason}</span>
            </div>
            {onNavigateToSettings ? (
              <Button
                variant="secondary"
                size="xs"
                data-testid="meeting-readiness-goto-settings-btn"
                onClick={onNavigateToSettings}
              >
                前往系统设置
              </Button>
            ) : null}
          </div>
        ) : null}

        {/* Non-blocking warning when all knowledge bases are disabled (M7-FE-001 AC-7) */}
        {noEnabledKbsWarning ? (
          <div
            data-testid="no-enabled-kb-banner"
            role="status"
            className="flex shrink-0 items-center gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2 text-xs font-medium text-amber-900 dark:text-amber-200"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
            <span>当前没有启用中的知识库，解释将显示知识库中未找到相关内容</span>
          </div>
        ) : null}

        {/* 60-Second Silence Warning Banner (PRD §5.1) */}
        {silenceWarning ? (
          <div
            data-testid="silence-warning-banner"
            role="alert"
            className="flex shrink-0 items-center gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2.5 text-xs font-medium text-amber-900 dark:text-amber-200"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
            <span>未检测到声音，请确认腾讯会议的扬声器是否为当前设备</span>
          </div>
        ) : null}

        {/* Error Banner */}
        {combinedError ? (
          <div
            data-testid="meeting-error-banner"
            role="alert"
            className="flex shrink-0 items-center justify-between gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2.5 text-xs font-medium text-rose-800 dark:text-rose-200"
          >
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-status-danger" />
              <span>{combinedError}</span>
            </div>
            <button
              type="button"
              onClick={() => {
                setActionError(null);
                clearError();
              }}
              className="rounded p-0.5 text-rose-700 hover:bg-status-danger/15 dark:text-rose-300"
              aria-label="关闭错误提示"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : null}

        {/* Text Selection Quick Ask Prompt Bar */}
        {selectedTextCandidate ? (
          <div
            data-testid="selection-ask-bar"
            className="flex shrink-0 items-center justify-between gap-2 rounded-xl border border-brand/25 bg-brand-soft px-3.5 py-2 text-xs text-ink-primary"
          >
            <div className="flex min-w-0 items-center gap-1.5">
              <Quote className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
              <span className="truncate">
                已选中文本：「<strong>{selectedTextCandidate}</strong>」
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <Button
                variant="primary"
                size="xs"
                data-testid="selection-ask-btn"
                onClick={handleUseSelectedTextForAsk}
              >
                对此追问
              </Button>
              <button
                type="button"
                onClick={() => setSelectedTextCandidate(null)}
                className="rounded p-1 text-ink-secondary hover:bg-brand/15 hover:text-ink-primary"
                aria-label="取消选中文本追问"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ) : null}

        {/* AC-4 & AC-2: Resizable Three-Column Desktop Workspace (26% / 46% / 28% Granola-inspired Hero Focus) or Compact Stack */}
        <div
          onMouseUp={handleTextSelectionMouseUp}
          className="flex min-h-0 flex-1 flex-col"
        >
          {isCompactViewport ? (
            <div
              data-testid="meeting-compact-stack"
              className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto"
            >
              <div className="flex min-h-[280px] flex-col">{transcriptNode}</div>
              <div className="flex min-h-[280px] flex-col">{explainNode}</div>
              <div className="flex min-h-[280px] flex-col">{contextNode}</div>
            </div>
          ) : (
            <Group
              orientation="horizontal"
              id="meeting-workspace-group"
              data-testid="meeting-resizable-group"
              className="min-h-0 flex-1"
            >
              <Panel
                id="meeting-panel-transcript"
                defaultSize="25%"
                minSize="18%"
                className="flex min-h-0 flex-col"
              >
                {transcriptNode}
              </Panel>

              <Separator
                id="meeting-sep-1"
                data-testid="resize-handle-transcript-explain"
                className="group relative flex w-px shrink-0 cursor-col-resize items-center justify-center bg-hairline transition-colors after:absolute after:inset-y-0 after:-left-1 after:-right-1 after:content-[''] hover:bg-brand data-[separator=active]:bg-brand"
              />

              <Panel
                id="meeting-panel-explain"
                defaultSize="47%"
                minSize="28%"
                className="flex min-h-0 flex-col"
              >
                {explainNode}
              </Panel>

              <Separator
                id="meeting-sep-2"
                data-testid="resize-handle-explain-context"
                className="group relative flex w-px shrink-0 cursor-col-resize items-center justify-center bg-hairline transition-colors after:absolute after:inset-y-0 after:-left-1 after:-right-1 after:content-[''] hover:bg-brand data-[separator=active]:bg-brand"
              />

              <Panel
                id="meeting-panel-context"
                defaultSize="28%"
                minSize="18%"
                className="flex min-h-0 flex-col"
              >
                {contextNode}
              </Panel>
            </Group>
          )}
        </div>

        {/* AC-2: Citation Preview Sheet for 'explain' Fullscreen (z-[60], stays in explain fullscreen) */}
        <Sheet open={citationSheetOpen} onOpenChange={setCitationSheetOpen}>
          <SheetContent
            side="right"
            data-testid="fullscreen-citation-sheet"
            onEscapeKeyDown={(e) => {
              e.stopPropagation();
            }}
            className="flex w-[95vw] max-w-none flex-col gap-0 p-0 sm:w-[65vw]"
          >
            <SheetHeader className="shrink-0 border-b border-hairline px-5 py-4 pr-12">
              <SheetTitle>PRD 原文出处预览</SheetTitle>
              <SheetDescription>
                查看关联知识库原文与命中分块，关闭抽屉后仍保持人话解释全屏视图
              </SheetDescription>
            </SheetHeader>
            <PrdPreviewBody
              preview={rightPreview}
              active={citationSheetOpen}
              testIdPrefix="sheet"
            />
          </SheetContent>
        </Sheet>

        {/* First-Time Privacy Compliance Modal (z-[60]) */}
        <PrivacyConsentModal
          open={privacyModalOpen}
          onConfirm={handleConfirmPrivacy}
          onCancel={cancelPrivacyConsent}
        />

        {/* Mock Meeting Audio / Script Replay Modal (z-[60]) */}
        <ReplayUploadModal
          open={replayModalOpen}
          replaying={replaying}
          defaultTitle={meetingTitle}
          error={replayError}
          onClose={() => setReplayModalOpen(false)}
          onSubmit={handleReplaySubmit}
        />

        {/* Wave 8 P0 (M8-FE-001): Stop Confirmation Modal (recording keeps running until confirmed) */}
        {stopConfirmOpen ? (
          <div
            data-testid="stop-meeting-confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="stop-meeting-confirm-title"
            className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4 backdrop-blur-[2px] dark:bg-black/60"
          >
            <div className="w-full max-w-md rounded-2xl border border-border-soft bg-surface p-6 text-ink-primary shadow-modal">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-status-danger/10 text-status-danger">
                    <AlertTriangle className="h-5 w-5" />
                  </div>
                  <div>
                    <h2
                      id="stop-meeting-confirm-title"
                      className="text-base font-semibold text-ink-primary"
                    >
                      结束当前会议？
                    </h2>
                    <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                      已记录 <strong className="tabular-nums-strict text-ink-primary">{formatDurationMs(displayedElapsedMs)}</strong> ·{' '}
                      {segments.length} 段解释 ·{' '}
                      {segments.filter((s) => bookmarkedSegmentIds[s.segment_id]).length} 条标疑重点。确认前录音保持继续，避免误点丢失发言。
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setStopConfirmOpen(false)}
                  aria-label="取消结束并继续记录"
                  className="rounded-lg p-1 text-ink-muted hover:bg-subtle hover:text-ink-primary"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-callout-border bg-callout px-3.5 py-3 text-xs text-ink-primary">
                <input
                  type="checkbox"
                  data-testid="auto-summary-checkbox"
                  checked={autoGenerateSummaryOnStop}
                  onChange={(e) => setAutoGenerateSummaryOnStop(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 rounded border-border-soft text-brand focus:ring-brand/30"
                />
                <span>
                  <span className="block font-semibold text-ink-primary">
                    结束后自动在后台生成 7 段式会议纪要
                  </span>
                  <span className="mt-0.5 block text-[11px] text-ink-secondary">
                    不弹窗干等，生成完成后通过桌面通知与顶部提示条一键直达历史纪要
                  </span>
                </span>
              </label>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-2.5">
                <span className="text-[11.5px] text-ink-muted">
                  默认聚焦「继续记录」，防止误敲回车中断会议
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    data-testid="confirm-stop-meeting-btn"
                    onClick={handleConfirmStopMeeting}
                    className="inline-flex items-center rounded-[8px] border border-border-danger-soft bg-danger-soft px-[14px] py-[7px] text-[13px] font-medium leading-[18px] text-status-danger transition-colors hover:bg-status-danger hover:text-white"
                  >
                    确认结束
                  </button>
                  <button
                    ref={cancelStopBtnRef}
                    type="button"
                    data-testid="cancel-stop-meeting-btn"
                    onClick={() => setStopConfirmOpen(false)}
                    className="inline-flex items-center rounded-[8px] bg-brand px-[16px] py-[7px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
                  >
                    继续记录（推荐）
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </TooltipProvider>
  );
}
