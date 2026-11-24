import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  Database,
  ExternalLink,
  FileText,
  Loader2,
  MessageSquare,
  Quote,
  Send,
  Sparkles,
  X,
} from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { toast } from 'sonner';
import { AudioLevelMeter } from '../components/meeting/AudioLevelMeter';
import { ExplainCardStream } from '../components/meeting/ExplainCardStream';
import { MeetingActionDial } from '../components/meeting/MeetingActionDial';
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
  TooltipProvider,
  cn,
} from '../components/ui';
import { getCopilotBridge } from '../services/bridgeClient';
import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import {
  PRESET_QUICK_QUESTIONS,
  formatDurationMs,
  useMeetingStore,
} from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';
import type {
  CitationItem,
  ControlAction,
  ExplainVerbosity,
  ExplanationFeedback,
  KbTermItem,
  MeetingSegment,
  MeetingState,
  MeetingSummaryDocument,
  ReplayMeetingOptions,
} from '../types/contract';

export type MeetingFullscreenModule = 'transcript' | 'explain' | 'context';

export interface MeetingPageProps {
  onNavigateToHistory?: (
    meetingId: string,
    tab?: 'transcript' | 'explain' | 'qa' | 'summary',
  ) => void;
}

const MEETING_STATE_META: Record<
  MeetingState,
  { label: string; dotClass: string; badgeClass: string }
> = {
  idle: {
    label: '待命中',
    dotClass: 'bg-ink-muted',
    badgeClass: 'border-hairline bg-subtle text-ink-secondary',
  },
  listening: {
    label: '监听中',
    dotClass: 'bg-status-success animate-pulse',
    badgeClass:
      'border-status-success/30 bg-status-success/10 text-emerald-700 dark:text-emerald-300',
  },
  paused: {
    label: '已暂停',
    dotClass: 'bg-status-warning',
    badgeClass:
      'border-status-warning/30 bg-status-warning/10 text-amber-800 dark:text-amber-300',
  },
};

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

export function MeetingPage({ onNavigateToHistory }: MeetingPageProps = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const wsState = useConnectionStore((s) => s.wsState);
  const lastWsError = useConnectionStore((s) => s.lastWsError);
  const sendControl = useConnectionStore((s) => s.sendControl);

  const asrProvider = useSettingsStore((s) => s.settings.asr.provider);
  const verbosity = useSettingsStore((s) => s.settings.explain.verbosity);
  const updateExplain = useSettingsStore((s) => s.updateExplain);
  const saveSettings = useSettingsStore((s) => s.saveSettings);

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
  } = useMeetingStore();

  const [replayModalOpen, setReplayModalOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [tickNowMs, setTickNowMs] = useState<number>(() => Date.now());
  const [selectedTextCandidate, setSelectedTextCandidate] = useState<string | null>(
    null,
  );
  const [floatingOpen, setFloatingOpen] = useState<boolean>(false);
  const [activeTerms, setActiveTerms] = useState<KbTermItem[]>([]);

  // Phase 2 AC-2: Independent fullscreen state & citation sheet for 'explain' fullscreen
  const [fullscreenModule, setFullscreenModule] =
    useState<MeetingFullscreenModule | null>(null);
  const [citationSheetOpen, setCitationSheetOpen] = useState(false);
  const [isCompactViewport, setIsCompactViewport] = useState<boolean>(() =>
    readIsCompactViewport(),
  );

  // Post-meeting summary confirmation modal state
  const [summaryModalOpen, setSummaryModalOpen] = useState(false);
  const [endedMeetingId, setEndedMeetingId] = useState<string | null>(null);
  const [endedMeetingTitle, setEndedMeetingTitle] = useState<string>('');
  const [generatingSummary, setGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] =
    useState<MeetingSummaryDocument | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);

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
  const stateMeta = MEETING_STATE_META[meetingState] ?? MEETING_STATE_META.idle;
  const showMockBadge = isMock || sourceMode === 'mock' || asrProvider === 'mock';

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

  // Load knowledge bases for the top bar KB Popover multi-selector
  useEffect(() => {
    if (!apiClient || typeof apiClient.listKnowledgeBases !== 'function') {
      return;
    }
    if (kbs.length === 0) {
      void loadKnowledgeBases(apiClient).catch(() => undefined);
    }
  }, [apiClient, kbs.length, loadKnowledgeBases]);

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
        if (summaryModalOpen) {
          e.preventDefault();
          setSummaryModalOpen(false);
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
    summaryModalOpen,
    replayModalOpen,
    privacyModalOpen,
    citationSheetOpen,
    fullscreenModule,
    cancelPrivacyConsent,
    exitFullscreen,
    handleToggleFloatingWindow,
  ]);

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
    try {
      requestStartListening(sendControl, {
        meeting_title: meetingTitle.trim() || undefined,
        mic_enabled: micEnabled,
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

  const handleStopMeetingClick = () => {
    const targetId = meetingId;
    const targetTitle = meetingTitle.trim();
    handleSimpleControl('stop');
    setEndedMeetingId(targetId);
    setEndedMeetingTitle(targetTitle);
    setGeneratedSummary(null);
    setSummaryError(null);
    setSummaryModalOpen(true);
  };

  const handleConfirmGenerateSummary = async () => {
    if (!apiClient || !endedMeetingId) {
      setSummaryError('缺少会议 ID 或本地后端未就绪，请稍后在历史会议中生成');
      return;
    }
    setGeneratingSummary(true);
    setSummaryError(null);
    try {
      const doc = await apiClient.generateMeetingSummary(endedMeetingId);
      setGeneratedSummary(doc);
    } catch (err) {
      setSummaryError(err instanceof Error ? err.message : String(err));
    } finally {
      setGeneratingSummary(false);
    }
  };

  const handleGoToHistorySummary = () => {
    const targetId = endedMeetingId;
    setSummaryModalOpen(false);
    if (targetId) {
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

  const renderAskBarContent = () => (
    <div className="flex flex-col gap-2">
      {/* Active Context Banner + 3 Preset Quick Question Capsules */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-[11px] font-medium text-ink-muted">快捷追问:</span>
          {PRESET_QUICK_QUESTIONS.map((preset, idx) => (
            <button
              key={preset}
              type="button"
              data-testid={`quick-ask-capsule-${idx}`}
              disabled={askingQuestion}
              onClick={() => handleQuickCapsuleClick(preset)}
              className="rounded-full border border-brand/20 bg-brand-soft/75 px-2.5 py-0.5 text-[11px] font-medium text-brand transition-colors hover:border-brand/40 hover:bg-brand-soft disabled:opacity-50 dark:text-brand-hover"
            >
              {preset}
            </button>
          ))}
        </div>

        {askDraft.selectedText || askDraft.segmentId ? (
          <div
            data-testid="ask-active-context-pill"
            className="inline-flex max-w-md items-center gap-1.5 rounded-full border border-status-warning/30 bg-status-warning/10 px-2.5 py-0.5 text-[11px] text-amber-800 dark:text-amber-200"
          >
            <Quote className="h-3 w-3 shrink-0 text-status-warning" />
            <span className="truncate">
              {askDraft.selectedText
                ? `针对：「${askDraft.selectedText}」`
                : `关联段落：${askDraft.segmentId}`}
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
      </div>

      {/* Ask Input Row */}
      <div className="flex items-center gap-2.5">
        <MessageSquare className="h-4 w-4 shrink-0 text-brand dark:text-brand-hover" />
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
          placeholder="输入追问内容（支持 Ctrl+Shift+Q 快捷聚焦，结合当前发言与知识库流式解答）…"
          className="h-9 flex-1 rounded-lg border border-border-soft bg-surface px-3 text-xs text-ink-primary placeholder:text-ink-muted focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
        />
        <Button
          variant="primary"
          size="sm"
          data-testid="bottom-ask-submit-btn"
          disabled={
            askingQuestion ||
            !askDraft.question.trim() ||
            !apiClient ||
            !meetingId
          }
          onClick={() => void handleSubmitAsk()}
        >
          {askingQuestion ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Send className="h-3.5 w-3.5" />
          )}
          <span>发送追问</span>
        </Button>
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
          onChangeVerbosity={handleChangeVerbosity}
          onExplainNow={handleExplainNow}
          onRegenerate={handleRegenerateSegment}
          onFeedback={handleFeedbackSegment}
          onAskSegment={handleAskSegment}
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
          footerSlot={
            contextSlot.isActiveFullscreen ? renderAskBarContent() : undefined
          }
        />
      </div>
    </div>
  );

  return (
    <TooltipProvider delayDuration={250}>
      <div className="flex h-full min-h-[600px] flex-col gap-3 p-4">
        {/* AC-1: Slim Single-Row Meeting Top Bar (56px, Zero Wrap) */}
        <header
          data-testid="meeting-top-bar"
          className="flex h-14 shrink-0 flex-nowrap items-center justify-between gap-3 rounded-xl border border-hairline bg-surface px-4 shadow-soft"
        >
          {/* Left: Meeting State Indicator + Timer + Compact Dual-Channel Audio Levels */}
          <div className="flex shrink-0 items-center gap-2.5">
            <div
              className={cn(
                'inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold',
                stateMeta.badgeClass,
              )}
            >
              <span className={cn('h-2 w-2 rounded-full', stateMeta.dotClass)} />
              <span>{stateMeta.label}</span>
              <span data-testid="meeting-state-value" className="sr-only">
                {meetingState}
              </span>
              <span
                data-testid="meeting-timer"
                className="tabular-nums-strict font-mono text-xs font-semibold tracking-tight"
              >
                {formatDurationMs(displayedElapsedMs)}
              </span>
            </div>

            <AudioLevelMeter
              loopbackLevel={audioLevels.loopback}
              micLevel={audioLevels.mic}
              micEnabled={micEnabled}
              compact
            />
          </div>

          {/* Center: Inline Editable Meeting Title */}
          <div className="flex min-w-0 flex-1 items-center justify-center px-1">
            <label htmlFor="meeting-title-input" className="sr-only">
              会议主题
            </label>
            <input
              id="meeting-title-input"
              type="text"
              value={meetingTitle}
              onChange={(e) => setMeetingTitle(e.target.value)}
              placeholder="点击输入会议主题（如：会员积分 V3 评审）"
              className="h-9 w-full max-w-md truncate rounded-lg border border-transparent bg-transparent px-3 text-center text-sm font-medium text-ink-primary placeholder:text-ink-muted transition-colors hover:bg-subtle/65 focus:border-brand focus:bg-surface focus:text-left focus:outline-none focus:ring-2 focus:ring-brand/20"
            />
          </div>

          {/* Right: Radix Popover KB Multi-Selector + Subtle MockModeBadge */}
          <div className="flex shrink-0 items-center gap-2">
            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  data-testid="meeting-kb-selector"
                  aria-label="关联知识库选择"
                  className={cn(
                    'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                    selectedKbIds.length > 0
                      ? 'border-brand/30 bg-brand-soft text-brand dark:text-brand-hover'
                      : 'border-hairline bg-surface text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                  )}
                >
                  <Database className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                  <span className="tabular-nums-strict whitespace-nowrap">
                    知识库 ({kbDisplayCount})
                  </span>
                  <ChevronDown className="h-3.5 w-3.5 opacity-70" />
                </button>
              </PopoverTrigger>

              <PopoverContent
                align="end"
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

            {/* Subtle Anti-Fake MockModeBadge */}
            {showMockBadge ? (
              <MockModeBadge
                compact
                label={
                  sourceMode === 'replay'
                    ? '模拟回放（演示）'
                    : '演示模式'
                }
              />
            ) : null}
          </div>
        </header>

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

        {/* AC-4 & AC-2: Resizable Three-Column Desktop Workspace (30% / 40% / 30%) or Compact Stack */}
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
                defaultSize="30%"
                minSize="18%"
                className="flex min-h-0 flex-col"
              >
                {transcriptNode}
              </Panel>

              <Separator
                id="meeting-sep-1"
                data-testid="resize-handle-transcript-explain"
                className="group relative mx-1 flex w-1.5 shrink-0 cursor-col-resize items-center justify-center rounded-full transition-colors hover:bg-brand/20 data-[separator=active]:bg-brand/35"
              >
                <span className="h-8 w-0.5 rounded-full bg-hairline transition-colors group-hover:bg-brand" />
              </Separator>

              <Panel
                id="meeting-panel-explain"
                defaultSize="40%"
                minSize="25%"
                className="flex min-h-0 flex-col"
              >
                {explainNode}
              </Panel>

              <Separator
                id="meeting-sep-2"
                data-testid="resize-handle-explain-context"
                className="group relative mx-1 flex w-1.5 shrink-0 cursor-col-resize items-center justify-center rounded-full transition-colors hover:bg-brand/20 data-[separator=active]:bg-brand/35"
              >
                <span className="h-8 w-0.5 rounded-full bg-hairline transition-colors group-hover:bg-brand" />
              </Separator>

              <Panel
                id="meeting-panel-context"
                defaultSize="30%"
                minSize="18%"
                className="flex min-h-0 flex-col"
              >
                {contextNode}
              </Panel>
            </Group>
          )}
        </div>

        {/* Bottom Persistent Follow-up Ask Bar (moves inside RightContextPanel footer in 'context' fullscreen) */}
        {fullscreenModule !== 'context' ? (
          <footer
            data-testid="bottom-ask-placeholder"
            aria-hidden={fullscreenModule !== null || undefined}
            className={cn(
              'shrink-0 rounded-xl border border-hairline bg-surface px-4 py-2.5 shadow-soft',
              fullscreenModule !== null && 'hidden',
            )}
          >
            {renderAskBarContent()}
          </footer>
        ) : null}

        {/* AC-3: 360° Radial Floating Action Dial */}
        <MeetingActionDial
          meetingState={meetingState}
          isConnected={isConnected}
          micEnabled={micEnabled}
          floatingOpen={floatingOpen}
          canReplay={Boolean(apiClient)}
          replaying={replaying}
          isFullscreenActive={fullscreenModule !== null}
          onStartListening={handleStartClick}
          onPauseListening={() => handleSimpleControl('pause')}
          onResumeListening={() => handleSimpleControl('resume')}
          onStopListening={handleStopMeetingClick}
          onToggleMic={handleToggleMic}
          onToggleFloatingWindow={() => void handleToggleFloatingWindow()}
          onOpenReplayModal={() => {
            clearReplayFeedback();
            setReplayModalOpen(true);
          }}
        />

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

        {/* Post-Meeting Summary Confirmation Modal (z-[60]) */}
        {summaryModalOpen ? (
          <div
            data-testid="post-meeting-summary-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="post-meeting-summary-title"
            className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4 backdrop-blur-[2px] dark:bg-black/60"
          >
            <div className="w-full max-w-md rounded-2xl border border-hairline bg-surface p-5 text-ink-primary shadow-modal">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-2">
                  <FileText className="h-5 w-5 text-brand dark:text-brand-hover" />
                  <h2
                    id="post-meeting-summary-title"
                    className="text-base font-semibold text-ink-primary"
                  >
                    是否立即生成会议纪要？
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={() => setSummaryModalOpen(false)}
                  aria-label="关闭纪要提示弹窗"
                  className="rounded-lg p-1 text-ink-muted hover:bg-subtle hover:text-ink-primary"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <p className="mt-2 text-xs leading-relaxed text-ink-secondary">
                会议「{endedMeetingTitle || endedMeetingId || '当前会议'}
                」已结束。系统可自动汇总转写、需求变更出处、待确认问题与 Action
                Items，生成标准 7 块 Markdown 纪要。
              </p>

              {summaryError ? (
                <div
                  role="alert"
                  className="mt-3 rounded-lg border border-status-danger/30 bg-status-danger/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300"
                >
                  {summaryError}
                </div>
              ) : null}

              {generatedSummary ? (
                <div
                  data-testid="post-meeting-summary-success"
                  className="mt-3 space-y-2 rounded-lg border border-status-success/30 bg-status-success/10 p-3 text-xs text-ink-primary"
                >
                  <div className="flex flex-wrap items-center gap-2 font-semibold text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-4 w-4 text-status-success" />
                    <span>会议纪要已生成</span>
                    {generatedSummary.is_mock ? (
                      <MockModeBadge compact label="模拟纪要" />
                    ) : null}
                    {generatedSummary.used_map_reduce ? (
                      <Badge variant="brand" size="sm" shape="pill">
                        Map-Reduce 长会议汇总
                      </Badge>
                    ) : null}
                  </div>
                  <p className="text-ink-secondary">
                    可立即前往「历史纪要 → 纪要」Tab 查看、编辑、复制或导出 .md 文件。
                  </p>
                </div>
              ) : null}

              <div className="mt-5 flex flex-wrap justify-end gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="skip-generate-summary-btn"
                  onClick={() => setSummaryModalOpen(false)}
                >
                  {generatedSummary ? '留在当前页' : '暂不生成'}
                </Button>

                {generatedSummary ? (
                  <Button
                    variant="primary"
                    size="sm"
                    data-testid="goto-history-summary-btn"
                    onClick={handleGoToHistorySummary}
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    <span>前往历史会议 → 纪要</span>
                  </Button>
                ) : (
                  <Button
                    variant="primary"
                    size="sm"
                    data-testid="confirm-generate-summary-btn"
                    disabled={generatingSummary || !apiClient || !endedMeetingId}
                    onClick={() => void handleConfirmGenerateSummary()}
                  >
                    {generatingSummary ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    <span>{generatingSummary ? '正在生成纪要…' : '立即生成纪要'}</span>
                  </Button>
                )}
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </TooltipProvider>
  );
}
