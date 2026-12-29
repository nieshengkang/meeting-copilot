import { guideOutput } from '../utils/guideOutput';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  SlidersHorizontal,
  FileAudio,
  Headphones,
  RotateCcw,
  Loader2,
  BookOpen,
  CalendarDays,
  Mic,
  MessagesSquare,
  Pause,
  PictureInPicture2,
  Play,
  Quote,
  Sparkles,
  Send,
  Square,
  X,
} from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { toast } from 'sonner';
import { bookmarkNotice, summaryNotice } from '../utils/feedback';
import recDot from '../assets/figma/rec-dot.svg';
import { LingPortrait } from '../components/Ling';
import { ReadinessPanel, RecentMeetings } from '../components/meeting/MeetingLobby';
import '../components/meeting/meeting.css';
import { useStopMeetingConfirmation } from '../hooks/useStopMeetingConfirmation';
import { AudioLevelMeter } from '../components/meeting/AudioLevelMeter';
import { ExplainCardStream } from '../components/meeting/ExplainCardStream';
import { PrivacyConsentModal } from '../components/meeting/PrivacyConsentModal';
import { ReclusterPanel } from '../components/meeting/ReclusterPanel';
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
  Dialog, DialogTrigger, DialogContent, DialogTitle, DialogDescription, DialogClose,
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
import { isW28BuildEnabled, isW28WatchRelayEnabled } from '../agent/registry';
import { LiveWatchAdapter } from '../agent/liveAdapter';
import { createMainWatchPublisher, type MainWatchPublisher } from '../agent/watchChannel';
import { TrackingPanel } from '../agent/TrackingPanel';
import { useWatchStore, type WatchEvidenceRef } from '../agent/watchStore';
import { WrapDialog } from '../agent/WrapDialog';
import type { WatchRelaySnapshotItem } from '../types/bridge';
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
  askRequest?: number;
  onOpenCommandPalette?: () => void;
  onBrowseHistory?: () => void;
  onNavigateToSettings?: () => void;
  onCheckAudio?: () => void;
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
  return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
}

function readIsCompactViewport(): boolean {
  const threshold = useThemeStore.getState().sidebarCollapsed ? 1000 : 1125;
  if (typeof window === 'undefined') {
    return false;
  }
  if (typeof window.matchMedia === 'function') {
    try {
      return window.matchMedia(`(max-width: ${threshold}px)`).matches;
    } catch {
      // Fallback to innerWidth check
    }
  }
  return window.innerWidth > 0 && window.innerWidth <= threshold;
}

export function MeetingPage({
  isActive = true,
  askRequest = 0,
  onBrowseHistory,
  onNavigateToSettings,
  onCheckAudio,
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
  const loadingAudioDevices = useSettingsStore((s) => s.loadingAudioDevices);
  const audioDevicesError = useSettingsStore((s) => s.audioDevicesError);
  const [audioCheckOpen, setAudioCheckOpen] = useState(false);
  const connectivityResults = useSettingsStore((s) => s.connectivityResults);
  const loadAudioDevices = useSettingsStore((s) => s.loadAudioDevices);
  const verbosity = settings.explain.verbosity;
  const autoExplain = Boolean(settings.explain.auto_explain);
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
    stopFlow,
    hydratedMeetingId,
    startTitleDraft,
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
    reconnectSync,
    retryReconnectSync,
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
    clearBackgroundSummary,
    recluster,
    requestReclusterSuggestions,
    applyReclusterSuggestions,
    discardReclusterSuggestions,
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
  const [contextOpen, setContextOpen] = useState(false);
  const [isCompactViewport, setIsCompactViewport] = useState<boolean>(() =>
    readIsCompactViewport(),
  );

  const [previewWorkspace, setPreviewWorkspace] = useState(false);
  const [prepExpanded, setPrepExpanded] = useState(false);
  const emptyMeeting = meetingState === 'idle' && !meetingId &&
    !utterances.length && !segments.length && !qas.length;
  const showDesk = emptyMeeting && !previewWorkspace && !fullscreenModule;
  useEffect(() => {
    if (!emptyMeeting) {
      setPreviewWorkspace(false);
      setPrepExpanded(false);
    }
  }, [emptyMeeting]);

  // Wave 8 P0 (M8-FE-001): Stop confirmation modal (does NOT stop recording until confirmed)
  const { canRequestStop, stopConfirmOpen, setStopConfirmOpen, confirmStopMeeting } = useStopMeetingConfirmation('main');
  const [autoGenerateSummaryOnStop, setAutoGenerateSummaryOnStop] = useState(true);
  const kbTriggerRef = useRef<HTMLButtonElement>(null);
  const cancelStopBtnRef = useRef<HTMLButtonElement | null>(null);
  const lastBackgroundSummaryNoticeRef = useRef<string | null>(null);
  const prevMeetingIdRef = useRef<string | null>(meetingId);

  // Wave 28 Batch III (M28-FE-005): Build-gated watch & pre-wrap integration.
  // Zero behavioral/DOM effect when `isW28BuildEnabled()` is false.
  const w28Enabled = isW28BuildEnabled();
  const watchRelayEnabled = isW28WatchRelayEnabled();
  const activeWatch = useWatchStore((s) => (w28Enabled ? s.active : null));
  const liveWatchAdapterRef = useRef<LiveWatchAdapter | null>(null);
  const wrapTriggerRef = useRef<HTMLButtonElement | null>(null);
  const relayPublisherRef = useRef<MainWatchPublisher | null>(null);
  const relayLinksRef = useRef<Set<string>>(new Set());
  const latestWatchSnapshotRef = useRef<WatchRelaySnapshotItem[]>([]);
  const isCompactViewportRef = useRef(isCompactViewport);
  isCompactViewportRef.current = isCompactViewport;
  const [watchTabSelected, setWatchTabSelected] = useState(false);
  const [focusedWatchTopic, setFocusedWatchTopic] = useState<{ topicId: string; seq: number } | null>(null);
  const watchFocusSeqRef = useRef(0);
  const [watchHighlight, setWatchHighlight] = useState<{
    channel?: 'loopback' | 'mic';
    utteranceId: string;
    from16: number;
    to16: number;
    text: string;
  } | null>(null);
  const [wrapOpen, setWrapOpen] = useState(false);
  const [proposedSegmentId, setProposedSegmentId] = useState<string | null>(null);

  useEffect(() => {
    if (!w28Enabled) return;
    const adapter = new LiveWatchAdapter();
    liveWatchAdapterRef.current = adapter;
    const stop = adapter.start();
    return () => {
      stop();
      if (liveWatchAdapterRef.current === adapter) {
        liveWatchAdapterRef.current = null;
      }
    };
  }, [w28Enabled]);

  useEffect(() => {
    if (w28Enabled && stopConfirmOpen && wrapOpen) {
      setWrapOpen(false);
    }
  }, [w28Enabled, stopConfirmOpen, wrapOpen]);

  const activeWatchMeetingId = activeWatch?.meetingId ?? null;
  const activeWatchId = activeWatch?.watchId ?? null;
  useEffect(() => {
    if (!watchRelayEnabled || !activeWatchMeetingId || !activeWatchId) {
      return;
    }
    const publisher = createMainWatchPublisher();
    relayPublisherRef.current = publisher;
    const links = relayLinksRef.current;
    links.clear();
    const unsub = publisher.onEvent((ev) => {
      if (ev.type === 'ready') {
        links.add(ev.link);
        void publisher.publish(ev.link, latestWatchSnapshotRef.current);
      } else if (ev.type === 'detached') {
        links.delete(ev.link);
      } else if (ev.type === 'intent') {
        if (ev.action === 'open_topic') {
          setWatchTabSelected(true);
          if (isCompactViewportRef.current) setContextOpen(true);
          if (ev.target) {
            watchFocusSeqRef.current += 1;
            setFocusedWatchTopic({ topicId: ev.target, seq: watchFocusSeqRef.current });
          }
        } else if (ev.action === 'propose_mark' && ev.target) {
          setProposedSegmentId(ev.target);
          setWatchTabSelected(true);
          if (isCompactViewportRef.current) setContextOpen(true);
        }
      }
    });
    void publisher.bind(activeWatchMeetingId, activeWatchId);
    return () => {
      unsub();
      links.clear();
      if (relayPublisherRef.current === publisher) {
        relayPublisherRef.current = null;
      }
      void publisher.clear();
    };
  }, [watchRelayEnabled, activeWatchMeetingId, activeWatchId]);

  useEffect(() => {
    if (!watchRelayEnabled) {
      latestWatchSnapshotRef.current = [];
      return;
    }
    const items: WatchRelaySnapshotItem[] = activeWatch
      ? activeWatch.topics.slice(0, 6).map((topic) => ({
          topicId: topic.topicId,
          question: topic.question,
          state: activeWatch.projections[topic.topicId]?.state ?? 'unseen',
        }))
      : [];
    latestWatchSnapshotRef.current = items;
    const publisher = relayPublisherRef.current;
    if (publisher) {
      for (const link of relayLinksRef.current) {
        void publisher.publish(link, items);
      }
    }
  }, [watchRelayEnabled, activeWatch]);

  // Clear local context on every meeting transition, including direct switches.
  useEffect(() => {
    const prevId = prevMeetingIdRef.current;
    prevMeetingIdRef.current = meetingId;
    if (prevId !== meetingId) {
      setActionError(null);
      setSelectedTextCandidate(null);
      setCitationSheetOpen(false);
      setFullscreenModule(null);
      setContextOpen(false);
      if (w28Enabled) {
        setWatchHighlight(null);
        setProposedSegmentId(null);
        setWrapOpen(false);
        setWatchTabSelected(false);
        setFocusedWatchTopic(null);
      }
    }
  }, [meetingId, meetingState, w28Enabled]);

  // M21-INT-001: 纪要成功/失败通知统一由 backgroundSummary 的终态触发（只通知一次）
  useEffect(() => {
    if (backgroundSummary.status === 'done' && backgroundSummary.meetingId) {
      if (lastBackgroundSummaryNoticeRef.current === backgroundSummary.meetingId) {
        return;
      }
      lastBackgroundSummaryNoticeRef.current = backgroundSummary.meetingId;
      const doneMeetingId = backgroundSummary.meetingId;
      toast.success(summaryNotice(backgroundSummary.meetingTitle), {
        id: 'meeting-summary-' + doneMeetingId,
        duration: 7000,
        action: {
          label: <>立即查看<ChevronRight size={15} aria-hidden="true" /></>,
          onClick: () => {
            clearBackgroundSummary();
            onNavigateToHistory?.(doneMeetingId, 'summary');
          },
        },
      });
      const bridge = getCopilotBridge();
      if (bridge?.showNotification) {
        void bridge
          .showNotification({
            title: '会议纪要已生成',
            body: `《${backgroundSummary.meetingTitle}》结构化纪要已就绪，点击查看。`,
          })
          .catch(() => undefined);
      }
    } else if (backgroundSummary.status === 'error' && backgroundSummary.meetingId) {
      const errorKey = `error:${backgroundSummary.meetingId}`;
      if (lastBackgroundSummaryNoticeRef.current === errorKey) {
        return;
      }
      lastBackgroundSummaryNoticeRef.current = errorKey;
      toast.error(`会议纪要生成失败：${backgroundSummary.error ?? '未知错误'}`, {
        id: 'meeting-summary-' + backgroundSummary.meetingId,
        duration: 7000,
      });
    }
  }, [backgroundSummary, clearBackgroundSummary, onNavigateToHistory]);

  const askInputRef = useRef<HTMLTextAreaElement | null>(null);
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

  const sidebarCollapsed = useThemeStore(s => s.sidebarCollapsed);
  // Responsive viewport listener (narrow windows show Q&A in a drawer)
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const updateViewport = () => {
      const compact = readIsCompactViewport();
      setIsCompactViewport(compact);
      if (!compact) setContextOpen(false);
      if (compact) setFullscreenModule(current => current === 'context' ? null : current);
    };
    updateViewport();
    window.addEventListener('resize', updateViewport);
    return () => window.removeEventListener('resize', updateViewport);
  }, [sidebarCollapsed]);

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
                  ? `本次参考 · ${res.kb_ids.map((id) => kbs.find((kb) => kb.id === id)?.name ?? '知识库').join('、')}`
                  : '本次参考 · 全部启用知识库',
                { id: 'meeting-scope' },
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
    [meetingId, apiClient, syncMeetingKbScope, kbs],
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

  const showAsk = useCallback(() => {
    if (showDesk) setPreviewWorkspace(true);
    if (w28Enabled) setWatchTabSelected(false);
    setRightDrawerTab('ask');
    if (isCompactViewport) setContextOpen(true);
    if (fullscreenModule && fullscreenModule !== 'context') exitFullscreen();
    if (askInputRef.current) askInputRef.current.focus();
    else window.requestAnimationFrame(() => askInputRef.current?.focus());
  }, [isCompactViewport, setRightDrawerTab, fullscreenModule, exitFullscreen, showDesk, w28Enabled]);

  const lastAskRequest = useRef(0);
  useEffect(() => {
    if (!isActive || !askRequest || askRequest === lastAskRequest.current) return;
    const id = window.requestAnimationFrame(() => {
      lastAskRequest.current = askRequest;
      showAsk();
    });
    return () => window.cancelAnimationFrame(id);
  }, [askRequest, isActive, showAsk]);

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
          showAsk();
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
    showAsk,
    stopConfirmOpen,
    setStopConfirmOpen,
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
    if (!startReadiness.ready) {
      setActionError(startReadiness.reason ?? '当前未满足真实实时会议启动条件');
      return;
    }
    try {
      requestStartListening(sendControl, {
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
    const shouldSummarize = autoGenerateSummaryOnStop;
    try {
      // M21-INT-001：统一结束协调入口——锁目标会议/自动生成选项，只发一次 stop；
      // 等 status idle + 按会议 ID 核验 ended 之后才按会议 ID 触发一次生成。
      const started = confirmStopMeeting(sendControl, apiClient, {
        autoGenerateSummary: shouldSummarize,
      });
      if (started && shouldSummarize) {
        toast.info('正在整理会议纪要…', { id: 'meeting-summary-' + meetingId });
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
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

  // M18-FE-002：重新聚类建议（只读）→ 用户确认接受 / 放弃
  const handleRequestRecluster = useCallback(async () => {
    if (!apiClient || !meetingId) {
      return;
    }
    try {
      await requestReclusterSuggestions(apiClient, meetingId);
    } catch {
      // Readable error is stored in recluster.error
    }
  }, [apiClient, meetingId, requestReclusterSuggestions]);

  const handleAcceptRecluster = useCallback(async () => {
    if (!apiClient || !meetingId) {
      return;
    }
    try {
      const result = await applyReclusterSuggestions(apiClient, meetingId);
      await refreshSpeakerOptions();
      toast.success(`已应用 ${result.updated_count} 条说话人归属调整`);
    } catch {
      // Readable error is stored in recluster.error
    }
  }, [apiClient, meetingId, applyReclusterSuggestions, refreshSpeakerOptions]);

  const handleDiscardRecluster = useCallback(() => {
    // No request, no data change: only the local suggestion diff is cleared
    discardReclusterSuggestions();
    toast.info('已放弃本次重聚类建议，未做任何更改');
  }, [discardReclusterSuggestions]);

  // A different meeting must never show a stale suggestion diff
  useEffect(() => {
    discardReclusterSuggestions();
  }, [meetingId, discardReclusterSuggestions]);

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
    void triggerExplainNow(apiClient, isConnected ? sendControl : null).catch((err) => {
      const code =
        typeof err === 'object' && err !== null && 'code' in err
          ? (err as { code?: string }).code
          : undefined;
      if (code === 'NO_UTTERANCE_TO_EXPLAIN') {
        toast.info(err instanceof Error && err.message ? err.message : '暂无新内容可解释');
      }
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
    if (segment.meeting_id !== meetingId) return;
    setSelectedTextCandidate(null);
    setAskContext({ segmentId: segment.segment_id });
    showAsk();
  };

  const handleClickCitation = (citation: CitationItem) => {
    if (!apiClient) {
      return;
    }
    void openCitationPreview(apiClient, citation);
  };

  // Main-window clicks and verified overlay requests both select the preview tab.
  // Consume each open once, so a late response cannot reopen a dismissed sheet.
  const lastPreviewOpen = useRef<number>();
  useEffect(() => {
    if (!rightPreview.openSeq) {
      lastPreviewOpen.current = undefined;
      return;
    }
    if (!isActive || rightDrawerTab !== 'preview' || lastPreviewOpen.current === rightPreview.openSeq) return;
    lastPreviewOpen.current = rightPreview.openSeq;
    if (w28Enabled) setWatchTabSelected(false);
    if (fullscreenModule === 'explain' || fullscreenModule === 'transcript') {
      setCitationSheetOpen(true);
    } else if (isCompactViewport) {
      setContextOpen(true);
    }
  }, [rightPreview.openSeq, rightDrawerTab, isActive, fullscreenModule, isCompactViewport, w28Enabled]);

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
    showAsk();
  };

  const handleSubmitAsk = async (questionOverride?: string) => {
    const q = (questionOverride ?? askDraft.question).trim();
    if (!q || !isConnected) {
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
    showAsk();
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
      {/* Keep the current source attached until the user clears it. */}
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
                    : `关联段落：${segments.find((seg) => seg.segment_id === askDraft.segmentId)?.raw_text.slice(0, 120) ?? '原段已失效'}`}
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
                disabled={askingQuestion || !isConnected}
                onClick={() => handleQuickCapsuleClick(preset)}
                className="rounded-full border border-hairline bg-subtle px-2.5 py-0.5 text-[11px] font-normal text-ink-primary transition-colors hover:border-callout-border hover:bg-brand-soft hover:text-brand disabled:opacity-50 dark:hover:text-brand-hover"
              >
                {preset}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      <div className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-[13px] border border-hairline bg-subtle p-[11px] shadow-sm focus-within:bg-surface focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/15">
        <textarea
          ref={askInputRef}
          rows={2}
          data-testid="bottom-ask-input"
          value={askDraft.question}
          onChange={(e) => setAskDraftQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void handleSubmitAsk();
            }
          }}
          aria-label="会中追问输入框"
          title="快捷键 Ctrl+Shift+Q 聚焦 · 回车发送"
          placeholder="输入问题，查历史需求…"
          className="w-full resize-none bg-transparent text-sm text-ink-primary placeholder:text-ink-muted focus:outline-none"
        />
        <div className="flex min-w-0 flex-1 items-center gap-1.5 text-xs text-brand">
          <BookOpen size={14} />查历史
          <span className="ml-auto text-ink-muted">{isConnected ? 'Enter 发送' : '连接已断开，草稿已保留'}</span>
        </div>
        <button
          type="button"
          data-testid="bottom-ask-submit-btn"
          aria-label="发送追问"
          title="发送追问 (Enter)"
          disabled={
            !isConnected ||
            askingQuestion ||
            !askDraft.question.trim() ||
            !apiClient ||
            !meetingId
          }
          onClick={() => void handleSubmitAsk()}
          className="inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[9px] bg-brand text-white shadow-[0_3px_8px_rgba(37,99,235,0.3)] transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-75"
        >
          {askingQuestion ? (
            <Loader2 className="h-[13.5px] w-[13.5px] animate-spin text-white" />
          ) : (
            <Send className="h-[13.5px] w-[13.5px] text-white" />
          )}
        </button>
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
        ? 'absolute inset-0 z-10 flex min-h-0 flex-col overflow-hidden bg-canvas'
        : isHiddenByFullscreen
          ? 'hidden'
          : 'flex h-full min-h-0 flex-1 flex-col',
      innerClassName: 'flex h-full min-h-0 flex-1 flex-col',
    };
  };

  const transcriptSlot = getModuleSlotProps('transcript');
  const explainSlot = getModuleSlotProps('explain');
  const contextSlot = getModuleSlotProps('context');

  const speakerPanel = (
    <ReclusterPanel
      meetingId={meetingId}
      meetingState={meetingState}
      canCallApi={Boolean(apiClient)}
      status={recluster.status}
      suggestions={recluster.suggestions}
      clusterCount={recluster.clusterCount}
      utteranceCount={recluster.utteranceCount}
      error={recluster.error}
      appliedCount={recluster.appliedCount}
      onRequest={() => void handleRequestRecluster()}
      onAccept={() => void handleAcceptRecluster()}
      onDiscard={handleDiscardRecluster}
    />
  );

  const handleLocateWatchEvidence = useCallback(
    (ref: WatchEvidenceRef): boolean => {
      const matched = utterances.find(
        (u) => u.utterance_id === ref.utterance_id && u.channel === ref.channel,
      );
      if (
        !matched ||
        ref.from16 < 0 ||
        ref.to16 <= ref.from16 ||
        ref.to16 > matched.text.length
      ) {
        setWatchHighlight(null);
        return false;
      }
      if (
        liveWatchAdapterRef.current &&
        !liveWatchAdapterRef.current.verifyEvidenceRef(ref, matched.text)
      ) {
        setWatchHighlight(null);
        return false;
      }
      const isSafeBoundary = (idx: number) => {
        if (idx <= 0 || idx >= matched.text.length) return true;
        const prev = matched.text.charCodeAt(idx - 1);
        const curr = matched.text.charCodeAt(idx);
        return !(prev >= 0xd800 && prev <= 0xdbff && curr >= 0xdc00 && curr <= 0xdfff);
      };
      if (!isSafeBoundary(ref.from16) || !isSafeBoundary(ref.to16)) {
        setWatchHighlight(null);
        return false;
      }
      setWatchHighlight({
        channel: ref.channel,
        utteranceId: matched.utterance_id,
        from16: ref.from16,
        to16: ref.to16,
        text: matched.text,
      });
      return true;
    },
    [utterances],
  );

  const canFillAskDraftFromWrap =
    askDraft.question.trim() === '' &&
    !askDraft.selectedText &&
    !askDraft.segmentId &&
    !askingQuestion;

  const handleReturnToAskFromWrap = useCallback(
    (question: string): boolean => {
      const current = useMeetingStore.getState();
      const canFill =
        current.askDraft.question.trim() === '' &&
        !current.askDraft.selectedText &&
        !current.askDraft.segmentId &&
        !current.askingQuestion;
      if (!canFill) return false;
      setAskDraftQuestion(question);
      setWatchTabSelected(false);
      setRightDrawerTab('ask');
      if (isCompactViewport) setContextOpen(true);
      if (fullscreenModule && fullscreenModule !== 'context') exitFullscreen();
      window.requestAnimationFrame(() => askInputRef.current?.focus());
      return true;
    },
    [exitFullscreen, fullscreenModule, isCompactViewport, setAskDraftQuestion, setRightDrawerTab],
  );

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
        {meetingState !== 'listening' && meetingState !== 'paused' && speakerPanel}
        <TranscriptPanel
          utterances={utterances}
          partialsByChannel={partialsByChannel}
          asrStatus={asrStatus}
          speakerDetails={(meetingState === 'listening' || meetingState === 'paused') && meetingId ? speakerPanel : null}
          diarizationLabel={serverStatus?.diarization_backend === 'sherpa_onnx' ? '声纹已开启' : `声纹 · ${formatDiarizationTelemetry(serverStatus?.diarization_backend)}`}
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
          watchHighlight={w28Enabled ? watchHighlight : undefined}
        />
      </div>
    </div>
  );

  // Wave 15 (Screen O3): Gentle, dismissible pre-meeting readiness checklist when idle & empty.
  // Strictly non-blocking (Decision 11 §1.3: empty KB never blocks starting a meeting).
  const modelReady = !isAllDefaultMock(settings);
  const docsReady = kbs.some((kb) => kb.enabled && (kb.doc_count ?? 0) > 0);
  const detectedOutput = guideOutput(audioDevices, settings.audio.output_device_id);
  const loopbackReady = Boolean(detectedOutput);
  const primaryModel = settings.llm.profiles.find((p) => p.id === settings.llm.primary_profile_id);
  const modelLabel = modelReady
    ? [formatAsrProviderTelemetry(settings.asr.provider, ''), primaryModel?.name || primaryModel?.model]
        .filter(Boolean).join(' · ')
    : '配置语音识别与模型密钥';
  const activeBooks = enabledKbs.filter((kb) => !selectedKbIds.length || selectedKbIds.includes(kb.id));
  const scopeLabel = activeBooks.length === 1 ? activeBooks[0].name : undefined;
  const audioLabel = detectedOutput?.name ??
    (audioDevices?.is_mock || audioDevices?.backend === 'mock' ? '当前使用模拟音频' : '检查声音来源');
  const openAudioSettings = onCheckAudio ?? onNavigateToSettings;
  // An empty device inventory is different from silence, a stale selection or an unavailable service.
  const missingOutput = audioDevices && !audioDevices.is_mock && audioDevices.backend !== 'mock' &&
    !audioDevices.outputs.length && !loadingAudioDevices && !audioDevicesError;
  const checkOutput = missingOutput ? () => setAudioCheckOpen(true) : openAudioSettings;
  useEffect(() => {
    if (!showDesk || !isActive) setAudioCheckOpen(false);
  }, [showDesk, isActive]);
  const recheckOutput = async () => {
    if (!apiClient?.getAudioDevices || loadingAudioDevices) return;
    try {
      const devices = await loadAudioDevices(apiClient);
      if (devices.is_mock || devices.backend === 'mock') {
        setAudioCheckOpen(false);
        toast.info('当前使用模拟音频，无法确认系统输出设备');
      } else if (devices.outputs.length) {
        setAudioCheckOpen(false);
        toast.info(guideOutput(devices, settings.audio.output_device_id)
          ? '已检测到系统输出设备'
          : '已发现输出设备，请在音频设置中检查回采来源');
      } else {
        toast.info('仍未检测到系统输出设备');
      }
    } catch {
      // The settings store reports enumeration failures in the dialog.
    }
  };
  const showReadinessChecklist = hasLoadedSettings && !readinessChecklistDismissed &&
    (!modelReady || !docsReady || !loopbackReady);

  const today = new Date();
  const hour = today.getHours();
  const greeting = hour < 6 ? '凌晨好' : hour < 12 ? '上午好' : hour < 18 ? '下午好' : '晚上好';
  const openReplay = () => {
    clearReplayFeedback();
    setReplayModalOpen(true);
  };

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
          key={meetingId ?? 'idle'}
          paged
          onReviewScope={() => kbTriggerRef.current?.click()}
          recording={meetingState === 'listening'}
          segments={segments}
          utterances={utterances}
          verbosity={verbosity}
          explainingNow={explainingNow}
          autoExplain={autoExplain}
          regeneratingSegmentIds={regeneratingSegmentIds}
          feedbackSubmittingIds={feedbackSubmittingIds}
          canTriggerExplain={Boolean((apiClient && meetingId) || isConnected)}
          activeTerms={activeTerms}
          bookmarkedSegmentIds={bookmarkedSegmentIds}
          onToggleBookmark={(segId) => {
            const marked = toggleBookmarkSegment(segId);
            if (w28Enabled) {
              setProposedSegmentId((prev) => (marked ? segId : prev === segId ? null : prev));
            }
            toast.info(bookmarkNotice(marked), { id: 'bookmark' });
          }}
          onChangeVerbosity={handleChangeVerbosity}
          onExplainNow={handleExplainNow}
          onRegenerate={handleRegenerateSegment}
          onFeedback={handleFeedbackSegment}
          onAskSegment={handleAskSegment}
          onAskSuggestedQuestion={(question, segment) => {
            if (segment.meeting_id !== meetingId) return;
            setSelectedTextCandidate(null);
            setAskContext({ segmentId: segment.segment_id });
            handleQuickCapsuleClick(question);
          }}
          onClickCitation={handleClickCitation}
          scrollContainerRef={explainScrollRef}
          isFullscreen={explainSlot.isActiveFullscreen}
          onEnterFullscreen={() => enterFullscreen('explain')}
          onExitFullscreen={exitFullscreen}
          wsDisconnected={!isConnected}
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
          activeTab={w28Enabled && watchTabSelected ? 'watch' : rightDrawerTab}
          qas={qas}
          onReviewScope={() => kbTriggerRef.current?.click()}
          onFillExample={(question) => {
            setAskDraftQuestion(question);
            askInputRef.current?.focus();
          }}
          preview={rightPreview}
          onChangeTab={(tab) => {
            if (w28Enabled && tab === 'watch') {
              setWatchTabSelected(true);
            } else {
              if (w28Enabled) setWatchTabSelected(false);
              if (tab === 'ask' || tab === 'preview') {
                setRightDrawerTab(tab);
              }
            }
          }}
          onClickCitation={handleClickCitation}
          scrollContainerRef={contextScrollRef}
          isFullscreen={contextSlot.isActiveFullscreen}
          onEnterFullscreen={isCompactViewport ? undefined : () => enterFullscreen('context')}
          onExitFullscreen={exitFullscreen}
          wsDisconnected={!isConnected}
          footerSlot={renderAskBarContent(contextSlot.isActiveFullscreen)}
          watchBadgeCount={
            w28Enabled && activeWatch
              ? activeWatch.counts.review +
                activeWatch.counts.unseen +
                activeWatch.counts.incomplete
              : undefined
          }
          watchPanel={
            w28Enabled ? (
              <TrackingPanel
                onLocateEvidence={handleLocateWatchEvidence}
                onRevokeSelf={() => {
                  if (liveWatchAdapterRef.current) {
                    liveWatchAdapterRef.current.revokeSelf();
                  } else {
                    useWatchStore.getState().revokeIncludeSelf();
                  }
                }}
                onAddTopic={(question, sourceSegmentId) => {
                  const latest = useWatchStore.getState().active;
                  const added = latest?.topics[latest.topics.length - 1];
                  if (
                    added &&
                    added.question === question &&
                    added.sourceSegmentId === sourceSegmentId
                  ) {
                    liveWatchAdapterRef.current?.addTopic(added);
                  }
                }}
                proposedSegmentId={proposedSegmentId}
                onClearProposal={() => setProposedSegmentId(null)}
                focusTopicRequest={focusedWatchTopic}
              />
            ) : undefined
          }
        />
      </div>
    </div>
  );

  return (
    <TooltipProvider delayDuration={250}>
      <div className={cn('ling-room', showDesk && 'ling-room-desk')}>
        <header data-testid="meeting-top-bar" className={showDesk ? 'ling-meeting-hero' : 'ling-meeting-control'}
          data-prep-expanded={prepExpanded}>
          {showDesk && (
            <>
              <LingPortrait pose="inspect" />
              <div className="ling-meeting-greeting">
                <span className="inline-flex items-center gap-2 text-ink-muted">
                  <CalendarDays size={16} />
                  {today.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' })}
                </span>
                <h1>{greeting}，<span>准备开会了吗？</span></h1>
                <p>小聆帮你记录发言、核对需求出处，会后整理成纪要。</p>
                <button type="button" className="ling-prep-toggle" aria-label="会前选项"
                  aria-expanded={prepExpanded} title="会议主题、音频和窗口选项"
                  onClick={() => setPrepExpanded(open => !open)}>
                  <SlidersHorizontal size={17} />
                </button>
              </div>
            </>
          )}
          {meetingState === 'idle' ? (
            <div className="ling-meeting-topic">
              <label htmlFor="meeting-title-input" className="sr-only">新会议主题</label>
              <input id="meeting-title-input" type="text"
                placeholder="输入会议主题（可选）" value={startTitleDraft}
                onChange={(e) => setMeetingTitle(e.target.value)} />
            </div>
          ) : null}
          {emptyMeeting && (
            <button type="button" className="ling-desk-link ling-desk-toggle"
              onClick={() => setPreviewWorkspace(!previewWorkspace)}>
              {showDesk ? '预览三栏工作台' : '返回会前准备'}
            </button>
          )}
          <div className="ling-meeting-level">
            <div className="inline-flex shrink-0 items-center gap-1.5 text-[13px] text-ink-secondary">
              {meetingState === 'listening' ? (
                <span className="inline-flex h-[8px] w-[8px] shrink-0 items-center justify-center">
                  <img src={recDot} alt="" width={8} height={8} />
                </span>
              ) : (
                <span className={cn('h-[8px] w-[8px] shrink-0 rounded-full', stateMeta.dotClass)} />
              )}
              <span className={cn('whitespace-nowrap font-medium', meetingState === 'listening' && 'ling-recording')}>{stateMeta.label}</span>
              <span data-testid="meeting-state-value" className="sr-only">
                {meetingState}
              </span>
              <span
                data-testid="meeting-timer"
                className="tabular-nums-strict whitespace-nowrap font-bold text-base leading-[18px] text-[#0F172A] dark:text-ink-primary"
              >
                {formatControlBarTimer(displayedElapsedMs, meetingState)}
              </span>
            </div>

            <AudioLevelMeter
              loopbackLevel={audioLevels.loopback}
              micLevel={audioLevels.mic}
              micEnabled={micEnabled}
              lastStatusAtMs={lastStatusAtMs}
              listening={isActive && meetingState === 'listening'}
              connected={isConnected}
              onToggleMic={handleToggleMic}
            />
          </div>

          <div className="ling-meeting-flags">
            {showDesk && hasLoadedSettings && !showReadinessChecklist && (
              <nav className="ling-prep-links" aria-label="会前配置">
                <button type="button" data-testid="readiness-check-output-btn" disabled={!checkOutput}
                  title={audioLabel} onClick={checkOutput}>
                  {audioLabel}
                </button>
                <button type="button" data-testid="readiness-go-settings-btn" disabled={!onNavigateToSettings}
                  title={modelLabel} onClick={onNavigateToSettings}>
                  {modelLabel}
                </button>
                <button type="button" data-testid="readiness-go-kb-btn" disabled={!onNavigateToKnowledge}
                  onClick={onNavigateToKnowledge}>
                  {docsReady ? '管理文档' : '导入文档'}
                </button>
              </nav>
            )}
            {backgroundSummary.status === 'generating' ? (
              <div
                data-testid="background-summary-pill"
                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-brand/25 bg-brand-soft px-2.5 text-[11px] font-medium text-brand dark:text-brand-hover"
              >
                <Loader2 className="h-3 w-3 animate-spin" />
                <span>正在整理会议纪要…</span>
              </div>
            ) : backgroundSummary.status === 'done' ? (
              <button
                type="button"
                data-testid="background-summary-pill"
                onClick={handleOpenBackgroundSummary}
                className="inline-flex h-7 items-center gap-1.5 rounded-full border border-status-success/35 bg-status-success/10 px-2.5 text-[11px] font-medium text-emerald-700 transition-colors hover:bg-status-success/20 dark:text-emerald-300"
              >
                <CheckCircle2 className="h-3 w-3 text-status-success" />
                <span>会议纪要已生成 · 立即查看</span>
              </button>
            ) : null}

            {Boolean(meetingId) && sourceMode === 'replay' ? (
              <MockModeBadge compact label="模拟回放" />
            ) : mockStatus.kind !== 'none' ? (
              <MockModeBadge compact label={mockStatus.label} />
            ) : null}
          </div>
          <div className="ling-meeting-scope">
            <Dialog>
              <DialogTrigger asChild>
                <button
                  type="button"
                  ref={kbTriggerRef}
                  data-testid="meeting-kb-selector"
                  aria-label="关联知识库选择"
                  className={cn(
                    'inline-flex h-[32px] shrink-0 items-center gap-[5px] rounded-[8px] border px-[10px] text-[12px] font-medium leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                    noEnabledKbsWarning
                      ? 'border-status-warning/50 bg-status-warning/10 text-amber-800 dark:text-amber-200'
                      : 'border-[#D3DEEE] bg-surface text-[#1E293B] hover:bg-subtle dark:border-border-soft dark:text-ink-primary',
                  )}
                >
                  <BookOpen size={16} className="shrink-0 text-ink-muted" />
                  {showDesk && <span className="text-ink-muted">会议知识库</span>}
                  <span className={scopeLabel || showDesk ? 'sr-only' : 'tabular-nums-strict whitespace-nowrap'}>
                    知识库 ({kbDisplayCount})
                  </span>
                  {showDesk && !scopeLabel && (
                    <span>{selectedKbIds.length ? `已选 ${kbDisplayCount} 个库` : kbDisplayCount ? '全部已启用库' : '暂无可用库'}</span>
                  )}
                  {scopeLabel && <span className="max-w-[8em] truncate" title={scopeLabel}>{scopeLabel}</span>}
                  <ChevronDown size={13} aria-hidden="true" />
                </button>
              </DialogTrigger>

              <DialogContent
                data-testid="meeting-kb-popover"
                className="max-w-[520px] gap-2 rounded-[20px] p-[26px]"
              >
                <div className="flex items-end justify-between gap-2 pb-2">
                  <div>
                    <DialogTitle className="flex items-center gap-2 text-lg font-semibold"><BookOpen className="text-brand" size={22} />会议知识库</DialogTitle>
                    <DialogDescription className="mt-3 text-sm text-ink-muted">
                      {selectedKbIds.length > 0
                        ? `已选 ${selectedKbIds.length} 个知识库，供后续解释和追问检索`
                        : '未单独勾选时默认检索全部已启用知识库'}
                    </DialogDescription>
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

                <div className="max-h-56 divide-y divide-hairline overflow-y-auto">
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
                            'flex w-full items-center justify-between gap-2 px-1 py-5 text-left text-sm transition-colors',
                            selected
                              ? 'text-ink-primary hover:bg-subtle'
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
                            {kb.doc_count} 份文档
                          </Badge>
                        </button>
                      );
                    })
                  )}
                </div>
                <div className="mt-3 flex items-center justify-end gap-4">
                  <span className="text-xs text-ink-muted">勾选或取消后自动应用</span>
                  <DialogClose className="ling-action rounded-[10px] px-5 py-2 text-sm">完成</DialogClose>
                </div>
              </DialogContent>
            </Dialog>
          </div>
          <div className="ling-meeting-buttons">
            {!showDesk && isCompactViewport && (
              <button type="button" className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-surface px-3 text-sm hover:bg-subtle"
                data-testid="open-compact-context" aria-label="追问与原文" title="追问与原文" onClick={() => setContextOpen(true)}>
                <MessagesSquare size={15} /><span>追问</span>
              </button>
            )}
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  data-testid="explain-now-btn"
                  aria-busy={explainingNow || undefined}
                  disabled={!canTriggerExplain || explainingNow}
                  onClick={() => void handleExplainNow()}
                  className="ling-explain-now inline-flex shrink-0 items-center gap-1 rounded-lg px-3 font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {explainingNow ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Sparkles size={16} />
                  )}
                  <span className="whitespace-nowrap">
                    {explainingNow ? '解释中…' : '立即解释'}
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
                    'inline-flex h-[32px] shrink-0 items-center gap-1 rounded-[8px] border px-[11px] text-[12.5px] font-medium leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                    floatingOpen
                      ? 'border-brand/35 bg-brand-soft text-brand dark:text-brand-hover'
                      : 'border-[#D3DEEE] bg-surface text-[#1E293B] hover:bg-subtle dark:border-border-soft dark:text-ink-primary',
                  )}
                >
                  <PictureInPicture2 size={16} /><span className="whitespace-nowrap">悬浮窗</span>
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">
                {floatingOpen ? '隐藏悬浮窗 (Alt+Shift+M)' : '打开悬浮窗 (Alt+Shift+M)'}
              </TooltipContent>
            </Tooltip>

          </div>
          <div className="ling-meeting-lifecycle">
            {meetingState === 'idle' ? (
              <>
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
                          : '按当前语音识别与设备配置开始记录'
                    }
                    onClick={handleStartClick}
                    className="ling-live-start inline-flex h-[32px] items-center gap-1.5 rounded-l-[8px] px-[12px] text-[12.5px] font-medium leading-[18px] transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Mic size={18} />
                    <span className="whitespace-nowrap">开始实时记录</span>
                  </button>
                  <Popover>
                    <PopoverTrigger asChild>
                      <button
                        type="button"
                        data-testid="meeting-start-more-btn"
                        aria-label="更多开始方式"
                        className="ling-live-more inline-flex h-[32px] w-7 items-center justify-center rounded-r-[8px] border-l border-white/25 bg-[#1C5EE8] text-white transition-colors hover:bg-[#174EC6]"
                      >
                        <ChevronDown className="h-3.5 w-3.5" />
                      </button>
                    </PopoverTrigger>
                    <PopoverContent align="end" className="w-52 p-1.5">
                      <button
                        type="button"
                        data-testid="meeting-replay-menu-item"
                        onClick={openReplay}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-ink-primary transition-colors hover:bg-subtle"
                      >
                        <FileAudio className="h-3.5 w-3.5 text-ink-muted" />
                        <span>导入录音 / 剧本模拟演示</span>
                      </button>
                    </PopoverContent>
                  </Popover>
                </div>
                {showDesk && (
                  <button type="button" className="ling-replay" onClick={openReplay}>
                    <FileAudio size={18} /> 导入模拟回放
                  </button>
                )}
              </>
            ) : (
              <>
                {w28Enabled ? (
                  <button
                    ref={wrapTriggerRef}
                    type="button"
                    data-testid="w28-wrap-trigger-btn"
                    onClick={() => setWrapOpen(true)}
                    className="inline-flex h-[32px] shrink-0 items-center gap-1 rounded-[8px] border border-border-soft bg-surface px-[11px] text-[12.5px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                  >
                    <span className="whitespace-nowrap">散会核对</span>
                  </button>
                ) : null}

                <button
                  type="button"
                  data-testid="meeting-pause-resume-btn"
                  disabled={!isConnected}
                  onClick={() =>
                    handleSimpleControl(meetingState === 'listening' ? 'pause' : 'resume')
                  }
                  className={cn(
                    'inline-flex h-[32px] shrink-0 items-center gap-1 rounded-[8px] border px-[11px] text-[12.5px] font-medium leading-[18px] transition-colors disabled:opacity-50',
                    'border-border-soft bg-surface text-ink-primary hover:bg-subtle',
                  )}
                >
                  {meetingState === 'listening' ? <Pause size={15} /> : <Play size={15} />}
                  <span className="whitespace-nowrap">
                    {meetingState === 'listening' ? '暂停' : '继续'}
                  </span>
                </button>

                <button
                  type="button"
                  data-testid="meeting-stop-btn"
                  disabled={!isConnected || !canRequestStop}
                  onClick={handleRequestStopMeeting}
                  className="inline-flex h-[32px] shrink-0 items-center rounded-[8px] border-[1.3px] border-[#F87171] bg-surface px-[12px] text-[12.5px] font-semibold leading-[18px] text-[#DC2626] transition-colors hover:bg-[#FEF2F2] disabled:opacity-50 dark:border-border-danger-soft dark:bg-danger-soft dark:text-status-danger dark:hover:bg-status-danger dark:hover:text-white"
                >
                  <Square size={14} className="mr-1" /><span className="whitespace-nowrap">结束</span>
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
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 flex-wrap items-center justify-between gap-2.5 rounded-[10px] border border-border-soft bg-callout px-[14px] py-[10px] text-[12px] font-medium leading-[17px] text-brand dark:text-brand-hover"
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
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 flex-wrap items-center justify-between gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2 text-xs font-medium text-amber-900 dark:text-amber-200"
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
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 items-center gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2 text-xs font-medium text-amber-900 dark:text-amber-200"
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
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 items-center gap-2.5 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2.5 text-xs font-medium text-amber-900 dark:text-amber-200"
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
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 items-center justify-between gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2.5 text-xs font-medium text-rose-800 dark:text-rose-200"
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

        {/* M21-FE-004: 重连后会议记录补拉失败 — 可见且可重试（只重做 REST 读，不重放写命令） */}
        {reconnectSync.phase === 'error' ? (
          <div
            data-testid="meeting-reconnect-sync-error"
            role="alert"
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 items-center justify-between gap-2 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2.5 text-xs font-medium text-amber-900 dark:text-amber-200"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
              <span>重连后会议记录补拉失败：{reconnectSync.error ?? '未知错误'}</span>
            </div>
            <Button
              variant="secondary"
              size="xs"
              data-testid="meeting-reconnect-sync-retry"
              onClick={() => {
                if (apiClient) void retryReconnectSync(apiClient);
              }}
            >
              重试
            </Button>
          </div>
        ) : null}

        {/* Text Selection Quick Ask Prompt Bar */}
        {selectedTextCandidate ? (
          <div
            data-testid="selection-ask-bar"
            className="relative z-[2] mx-[20px] mb-2 flex shrink-0 items-center justify-between gap-2 rounded-xl border border-brand/25 bg-brand-soft px-3.5 py-2 text-xs text-ink-primary"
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


        <Dialog open={audioCheckOpen && showDesk && isActive} onOpenChange={setAudioCheckOpen}>
          <DialogContent data-testid="meeting-audio-check-modal" className="max-w-[520px] gap-4 rounded-[20px] p-[26px]">
            <DialogTitle className="flex items-center gap-2 text-lg font-semibold">
              <Headphones size={22} className="text-brand" />未检测到系统输出设备
            </DialogTitle>
            <DialogDescription className="text-sm leading-relaxed text-ink-secondary">
              请检查扬声器或耳机是否已连接，并确认会议软件的扬声器与系统回采设备一致，然后重新检测。
            </DialogDescription>
            <p role="status" className="rounded-[11px] bg-subtle px-3.5 py-3 text-[13px] text-ink-muted">
              {audioDevicesError ? '读取设备清单失败，请稍后重新检测。' : '仅刷新本机设备清单，不启动录音。关闭后仍可开始会议。'}
            </p>
            <div className="mt-2 flex justify-end gap-2">
              <Button variant="secondary" disabled={!openAudioSettings}
                onClick={() => { setAudioCheckOpen(false); openAudioSettings?.(); }}>
                音频设置
              </Button>
              <Button variant="primary" disabled={!apiClient?.getAudioDevices || loadingAudioDevices}
                data-testid="meeting-audio-recheck-btn" onClick={() => void recheckOutput()}>
                <RotateCcw size={16} className={loadingAudioDevices ? 'animate-spin' : ''} />
                {loadingAudioDevices ? '检测中…' : '重新检测'}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
        {showDesk && (
          <div className="ling-desk-grid">
            {/* The stop flow owns the ended-record lookup. Do not fetch recent items until it settles. */}
            {isActive && onNavigateToHistory &&
              (stopFlow.phase === 'idle' || stopFlow.phase === 'done' || stopFlow.phase === 'error') && (
                <RecentMeetings onOpen={onNavigateToHistory} onBrowse={onBrowseHistory} />
              )}
            {showReadinessChecklist && (
              <ReadinessPanel
                modelReady={modelReady}
                modelLabel={modelLabel}
                docsReady={docsReady}
                hasSelection={selectedKbIds.length > 0}
                loopbackReady={loopbackReady}
                output={audioLabel}
                onSettings={onNavigateToSettings}
                onCheckAudio={checkOutput}
                onKnowledge={onNavigateToKnowledge}
                onDismiss={() => setReadinessChecklistDismissed(true)}
                onReplay={!isProduction ? openReplay : undefined}
              />
            )}
          </div>
        )}

        {!showDesk && (
          <div onMouseUp={handleTextSelectionMouseUp} className="ling-room-panels relative">
            <Group
              orientation="horizontal"
              id="meeting-workspace-group"
              data-testid="meeting-resizable-group"
              className="min-h-0 flex-1"
            >
              <Panel
                id="meeting-panel-transcript"
                defaultSize={isCompactViewport ? "39%" : "29%"}
                minSize="18%"
                className="flex min-h-0 flex-col"
              >
                {transcriptNode}
              </Panel>

              <Separator
                id="meeting-sep-1"
                data-testid="resize-handle-transcript-explain"
                className="group relative flex w-[16px] shrink-0 cursor-col-resize items-center justify-center bg-transparent transition-colors after:h-12 after:w-[3px] after:rounded-full after:bg-[#D5E1F2] after:opacity-0 after:transition-opacity after:content-[''] hover:after:bg-brand hover:after:opacity-100 data-[separator=active]:after:bg-brand data-[separator=active]:after:opacity-100"
              />

              <Panel
                id="meeting-panel-explain"
                defaultSize={isCompactViewport ? "61%" : "44%"}
                minSize="28%"
                className="flex min-h-0 flex-col"
              >
                {explainNode}
              </Panel>

              {!isCompactViewport && (
                <>
                  <Separator
                    id="meeting-sep-2"
                    data-testid="resize-handle-explain-context"
                    className="group relative flex w-[16px] shrink-0 cursor-col-resize items-center justify-center bg-transparent transition-colors after:h-12 after:w-[3px] after:rounded-full after:bg-[#D5E1F2] after:opacity-0 after:transition-opacity after:content-[''] hover:after:bg-brand hover:after:opacity-100 data-[separator=active]:after:bg-brand data-[separator=active]:after:opacity-100"
                  />

                  <Panel
                    id="meeting-panel-context"
                    defaultSize="27%"
                    minSize="18%"
                    className="flex min-h-0 flex-col"
                  >
                    {contextNode}
                  </Panel>
                </>
              )}
            </Group>
            {isCompactViewport && (
              <Sheet open={contextOpen && isActive} onOpenChange={setContextOpen}>
                <SheetContent side="right" data-testid="compact-context-drawer" className="flex w-[420px] flex-col gap-0 p-0 pt-9">
                  <SheetHeader className="sr-only">
                    <SheetTitle>随行追问与原文</SheetTitle>
                    <SheetDescription>查看回答或定位到关联文档的原文</SheetDescription>
                  </SheetHeader>
                  {contextNode}
                </SheetContent>
              </Sheet>
            )}
          </div>
        )}

        {/* AC-2: Citation Preview Sheet for 'explain' Fullscreen (z-[60], stays in explain fullscreen) */}
        <Sheet open={citationSheetOpen && isActive} onOpenChange={setCitationSheetOpen}>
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
                查看关联知识库原文与命中分块，关闭抽屉后保留全屏视图
              </SheetDescription>
            </SheetHeader>
            <PrdPreviewBody
              preview={rightPreview}
              active={citationSheetOpen}
              testIdPrefix="sheet"
            />
          </SheetContent>
        </Sheet>

        {/* First-Time Privacy Compliance Modal (z-[65], portaled) */}
        <PrivacyConsentModal
          open={privacyModalOpen}
          onConfirm={handleConfirmPrivacy}
          onCancel={cancelPrivacyConsent}
        />

        {/* Mock Meeting Audio / Script Replay Modal (z-[60]) */}
        <ReplayUploadModal
          open={replayModalOpen}
          replaying={replaying}
          defaultTitle={startTitleDraft}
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
            className="fixed inset-0 z-[60] flex items-center justify-center bg-[#0c1f42]/30 p-4 backdrop-blur-[5px] dark:bg-black/60"
          >
            <div className="w-full max-w-[520px] rounded-[20px] border border-border-soft bg-surface p-[26px] text-ink-primary shadow-modal">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div>
                    <h2
                      id="stop-meeting-confirm-title"
                      className="flex items-center gap-2 text-lg font-semibold text-ink-primary"
                    >
                      <AlertTriangle size={20} className="text-brand" />结束当前会议？
                    </h2>
                    <p className="mt-4 text-sm leading-relaxed text-ink-secondary">
                      已记录 <strong className="tabular-nums-strict text-ink-primary">{formatDurationMs(displayedElapsedMs)}</strong> ·{' '}
                      {segments.length} 段解释 ·{' '}
                      {segments.filter((s) => bookmarkedSegmentIds[s.segment_id]).length} 条重点标记。{meetingState === 'paused' ? '当前已暂停。' : '确认前会继续录音。'}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setStopConfirmOpen(false)}
                  aria-label="取消结束会议"
                  className="rounded-lg p-1 text-ink-muted hover:bg-subtle hover:text-ink-primary"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <label className="my-4 flex cursor-pointer items-center gap-2.5 text-sm text-ink-primary">
                <input
                  type="checkbox"
                  data-testid="auto-summary-checkbox"
                  checked={autoGenerateSummaryOnStop}
                  onChange={(e) => setAutoGenerateSummaryOnStop(e.target.checked)}
                  className="h-[17px] w-[17px] rounded accent-brand focus:ring-brand/30"
                />
                结束后自动生成会议纪要
              </label>

              <p className="rounded-[11px] bg-subtle px-3.5 py-3 text-[13px] text-ink-muted">
                结束后将停止录音与转写。{autoGenerateSummaryOnStop && '生成期间可继续使用，完成后可在历史纪要中查看。'}
              </p>
              <div className="mt-6 flex flex-wrap items-center justify-end gap-2.5">
                <div className="flex items-center gap-2">
                  <button
                    ref={cancelStopBtnRef}
                    type="button"
                    data-testid="cancel-stop-meeting-btn"
                    onClick={() => setStopConfirmOpen(false)}
                    className="inline-flex items-center rounded-[10px] border border-hairline bg-surface px-[16px] py-[9px] text-sm font-medium text-ink-primary transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
                  >
                    {meetingState === 'paused' ? '保持暂停' : '继续记录'}
                  </button>
                  <button
                    type="button"
                    data-testid="confirm-stop-meeting-btn"
                    onClick={handleConfirmStopMeeting}
                    className="inline-flex items-center rounded-[8px] bg-status-danger px-[16px] py-[9px] text-sm font-medium text-white transition-opacity hover:opacity-90"
                  >
                    确认结束
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : null}

        {w28Enabled ? (
          <WrapDialog
            open={wrapOpen}
            onOpenChange={setWrapOpen}
            triggerRef={wrapTriggerRef}
            canFillAskDraft={canFillAskDraftFromWrap}
            onReturnToAsk={handleReturnToAskFromWrap}
            onRequestStopMeeting={() => setStopConfirmOpen(true)}
          />
        ) : null}
      </div>
    </TooltipProvider>
  );
}
