import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Database,
  ExternalLink,
  FileText,
  FlaskConical,
  Loader2,
  MessageSquare,
  Mic,
  MicOff,
  Pause,
  Play,
  Quote,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { AudioLevelMeter } from '../components/meeting/AudioLevelMeter';
import { ExplainCardStream } from '../components/meeting/ExplainCardStream';
import { PrivacyConsentModal } from '../components/meeting/PrivacyConsentModal';
import { ReplayUploadModal } from '../components/meeting/ReplayUploadModal';
import { RightContextPanel } from '../components/meeting/RightContextPanel';
import { TranscriptPanel } from '../components/meeting/TranscriptPanel';
import { MockModeBadge } from '../components/MockModeBadge';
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
    dotClass: 'bg-slate-400',
    badgeClass: 'border-slate-200 bg-slate-100 text-slate-700',
  },
  listening: {
    label: '监听中',
    dotClass: 'bg-emerald-500 animate-pulse',
    badgeClass: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  paused: {
    label: '已暂停',
    dotClass: 'bg-amber-500',
    badgeClass: 'border-amber-200 bg-amber-50 text-amber-800',
  },
};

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
    toggleSelectedKbId,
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

  // Post-meeting summary confirmation modal state (AC-2)
  const [summaryModalOpen, setSummaryModalOpen] = useState(false);
  const [endedMeetingId, setEndedMeetingId] = useState<string | null>(null);
  const [endedMeetingTitle, setEndedMeetingTitle] = useState<string>('');
  const [generatingSummary, setGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] =
    useState<MeetingSummaryDocument | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);

  const askInputRef = useRef<HTMLInputElement | null>(null);

  const isConnected = wsState === 'connected';
  const stateMeta = MEETING_STATE_META[meetingState] ?? MEETING_STATE_META.idle;
  const showMockBadge = isMock || sourceMode === 'mock' || asrProvider === 'mock';

  // Load knowledge bases for the top control bar KB multi-selector
  useEffect(() => {
    if (!apiClient || typeof apiClient.listKnowledgeBases !== 'function') {
      return;
    }
    if (kbs.length === 0) {
      void loadKnowledgeBases(apiClient).catch(() => undefined);
    }
  }, [apiClient, kbs.length, loadKnowledgeBases]);

  // Load active glossary terms for in-meeting real-time term highlighting (AC-4)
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

  // Restore active/latest meeting utterances, segments & QAs guarded by hydratedMeetingId (AC-2)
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

  // Keyboard shortcuts: Ctrl+Shift+Q focuses ask input; Ctrl+Shift+M toggles floating window
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey) {
        const key = e.key.toUpperCase();
        if (key === 'Q') {
          e.preventDefault();
          askInputRef.current?.focus();
        } else if (key === 'M') {
          e.preventDefault();
          void handleToggleFloatingWindow();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  });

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

  const handleToggleFloatingWindow = async () => {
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
    askInputRef.current?.focus();
  };

  const handleClickCitation = (citation: CitationItem) => {
    if (!apiClient) {
      return;
    }
    void openCitationPreview(apiClient, citation);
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

  const enabledKbs = kbs.filter((kb) => kb.enabled !== false);

  const combinedError =
    actionError ??
    lastError ??
    (lastWsError ? `[${lastWsError.code}] ${lastWsError.message}` : null);

  return (
    <div className="flex h-full min-h-[600px] flex-col gap-3 p-4">
      {/* Top Control Bar (PRD §6) */}
      <header className="flex flex-wrap items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        {/* Status Indicator + HH:MM:SS Timer */}
        <div
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${stateMeta.badgeClass}`}
        >
          <span className={`h-2.5 w-2.5 rounded-full ${stateMeta.dotClass}`} />
          <span>{stateMeta.label}</span>
          <span data-testid="meeting-state-value" className="sr-only">
            {meetingState}
          </span>
          <span
            data-testid="meeting-timer"
            className="font-mono text-xs font-bold tracking-tight"
          >
            {formatDurationMs(displayedElapsedMs)}
          </span>
        </div>

        {/* Dual-Channel Live Audio Levels */}
        <AudioLevelMeter
          loopbackLevel={audioLevels.loopback}
          micLevel={audioLevels.mic}
          micEnabled={micEnabled}
        />

        {/* Meeting Title Input */}
        <div className="flex min-w-[170px] flex-1 items-center gap-1.5">
          <label
            htmlFor="meeting-title-input"
            className="shrink-0 text-xs font-semibold text-slate-600"
          >
            主题:
          </label>
          <input
            id="meeting-title-input"
            type="text"
            value={meetingTitle}
            onChange={(e) => setMeetingTitle(e.target.value)}
            placeholder="输入会议主题（如：会员积分 V3 评审）"
            className="w-full min-w-[130px] rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
        </div>

        {/* Associated Knowledge Base Multi-Selector (AC-2) */}
        <div
          data-testid="meeting-kb-selector"
          className="flex flex-wrap items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs"
          aria-label="关联知识库选择"
        >
          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
            <Database className="h-3 w-3 text-indigo-600" />
            <span>知识库:</span>
          </span>
          {enabledKbs.length === 0 ? (
            <span className="text-[11px] text-slate-500">全部启用库</span>
          ) : (
            enabledKbs.map((kb) => {
              const selected = selectedKbIds.includes(kb.id);
              return (
                <button
                  key={kb.id}
                  type="button"
                  data-testid={`meeting-kb-option-${kb.id}`}
                  aria-pressed={selected}
                  onClick={() => toggleSelectedKbId(kb.id)}
                  className={`rounded-full border px-2 py-0.5 text-[11px] font-medium transition-colors ${
                    selected
                      ? 'border-indigo-300 bg-indigo-600 text-white'
                      : 'border-slate-200 bg-white text-slate-600 hover:border-indigo-200 hover:text-indigo-700'
                  }`}
                  title={`点击${selected ? '取消关联' : '关联'}知识库「${kb.name}」`}
                >
                  {kb.name}
                </button>
              );
            })
          )}
        </div>

        {/* Quick Mic Toggle */}
        <button
          type="button"
          data-testid="toggle-mic-btn"
          onClick={handleToggleMic}
          title={micEnabled ? '点击关闭麦克风采集（只听不说）' : '点击开启麦克风采集'}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
            micEnabled
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
              : 'border-slate-300 bg-slate-100 text-slate-600 hover:bg-slate-200'
          }`}
        >
          {micEnabled ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
          <span>{micEnabled ? '麦克风开' : '麦克风关'}</span>
        </button>

        {/* Meeting Lifecycle Controls: Start / Pause / Resume / Stop */}
        <div className="flex items-center gap-1.5">
          {meetingState === 'idle' ? (
            <button
              type="button"
              data-testid="start-listening-btn"
              disabled={!isConnected}
              onClick={handleStartClick}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              <Play className="h-3.5 w-3.5" />
              <span>开始监听</span>
            </button>
          ) : null}

          {meetingState === 'listening' ? (
            <button
              type="button"
              data-testid="pause-listening-btn"
              disabled={!isConnected}
              onClick={() => handleSimpleControl('pause')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Pause className="h-3.5 w-3.5" />
              <span>暂停</span>
            </button>
          ) : null}

          {meetingState === 'paused' ? (
            <button
              type="button"
              data-testid="resume-listening-btn"
              disabled={!isConnected}
              onClick={() => handleSimpleControl('resume')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>恢复</span>
            </button>
          ) : null}

          {meetingState !== 'idle' ? (
            <button
              type="button"
              data-testid="stop-listening-btn"
              disabled={!isConnected}
              onClick={handleStopMeetingClick}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              <span>结束</span>
            </button>
          ) : null}
        </div>

        {/* Mock Replay Import Entry */}
        <button
          type="button"
          data-testid="open-replay-modal-btn"
          disabled={!apiClient || replaying}
          onClick={() => {
            clearReplayFeedback();
            setReplayModalOpen(true);
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
          title="导入本地 .wav 音频或 .json 剧本模拟会议"
        >
          <FlaskConical className="h-3.5 w-3.5" />
          <span>模拟会议</span>
        </button>

        {/* Floating Overlay Toggle Button (Ctrl+Shift+M) */}
        <button
          type="button"
          data-testid="toggle-floating-window-btn"
          onClick={() => void handleToggleFloatingWindow()}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
            floatingOpen
              ? 'border-indigo-300 bg-indigo-600 text-white'
              : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
          }`}
          title="切换置顶半透明悬浮窗 (Ctrl+Shift+M)"
        >
          <ExternalLink className="h-3.5 w-3.5" />
          <span>悬浮窗</span>
        </button>

        {/* Prominent Anti-Fake MockModeBadge */}
        {showMockBadge ? (
          <MockModeBadge
            compact
            label={
              sourceMode === 'replay'
                ? '模拟回放模式（非真实云端）'
                : '模拟模式（非真实云端）'
            }
          />
        ) : null}
      </header>

      {/* 60-Second Silence Warning Banner (PRD §5.1) */}
      {silenceWarning ? (
        <div
          data-testid="silence-warning-banner"
          role="alert"
          className="flex items-center gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-950"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
          <span>未检测到声音，请确认腾讯会议的扬声器是否为当前设备</span>
        </div>
      ) : null}

      {/* Replay Notice Banner */}
      {replayNotice ? (
        <div
          data-testid="replay-notice-banner"
          className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-900"
        >
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{replayNotice}</span>
          </div>
          <button
            type="button"
            onClick={clearReplayFeedback}
            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
            aria-label="关闭模拟回放提示"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* Error Banner */}
      {combinedError ? (
        <div
          data-testid="meeting-error-banner"
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-900"
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{combinedError}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              setActionError(null);
              clearError();
            }}
            className="rounded p-0.5 text-rose-700 hover:bg-rose-100"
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
          className="flex items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs text-indigo-950"
        >
          <div className="flex min-w-0 items-center gap-1.5">
            <Quote className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
            <span className="truncate">
              已选中文本：「<strong>{selectedTextCandidate}</strong>」
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              data-testid="selection-ask-btn"
              onClick={handleUseSelectedTextForAsk}
              className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              对此追问
            </button>
            <button
              type="button"
              onClick={() => setSelectedTextCandidate(null)}
              className="rounded p-1 text-indigo-600 hover:bg-indigo-100"
              aria-label="取消选中文本追问"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      ) : null}

      {/* PRD §6 Three-Column Desktop Layout */}
      <div
        onMouseUp={handleTextSelectionMouseUp}
        className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12"
      >
        {/* Left Column: Real-Time Transcript Stream */}
        <div className="flex min-h-[320px] flex-col lg:col-span-4">
          <TranscriptPanel
            utterances={utterances}
            partialsByChannel={partialsByChannel}
            asrStatus={asrStatus}
            loadingHistory={loadingHistory}
            renamingSpeakerId={renamingSpeakerId}
            canRenameSpeaker={Boolean(apiClient)}
            onRenameSpeaker={handleRenameSpeaker}
            activeTerms={activeTerms}
          />
        </div>

        {/* Middle Column: Plain-Language Explanation Card Stream (AC-3) */}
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
        />

        {/* Right Column: Dual-View Follow-Up Q&A / PRD Citation Preview Drawer (AC-3, AC-4) */}
        <RightContextPanel
          activeTab={rightDrawerTab}
          qas={qas}
          preview={rightPreview}
          onChangeTab={setRightDrawerTab}
          onClickCitation={handleClickCitation}
        />
      </div>

      {/* Bottom Persistent Follow-up Ask Bar (AC-4 & PRD §5.8, §6) */}
      <footer
        data-testid="bottom-ask-placeholder"
        className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm"
      >
        {/* Active Context Banner + 3 Preset Quick Question Capsules */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[11px] font-semibold text-slate-500">快捷追问:</span>
            {PRESET_QUICK_QUESTIONS.map((preset, idx) => (
              <button
                key={preset}
                type="button"
                data-testid={`quick-ask-capsule-${idx}`}
                disabled={askingQuestion}
                onClick={() => handleQuickCapsuleClick(preset)}
                className="rounded-full border border-indigo-200 bg-indigo-50/70 px-2.5 py-0.5 text-[11px] font-medium text-indigo-700 transition-colors hover:border-indigo-400 hover:bg-indigo-100 disabled:opacity-50"
              >
                {preset}
              </button>
            ))}
          </div>

          {(askDraft.selectedText || askDraft.segmentId) ? (
            <div
              data-testid="ask-active-context-pill"
              className="inline-flex max-w-md items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] text-amber-900"
            >
              <Quote className="h-3 w-3 shrink-0 text-amber-600" />
              <span className="truncate">
                {askDraft.selectedText
                  ? `针对：「${askDraft.selectedText}」`
                  : `关联段落：${askDraft.segmentId}`}
              </span>
              <button
                type="button"
                data-testid="clear-ask-context-btn"
                onClick={clearAskContext}
                className="rounded-full p-0.5 text-amber-700 hover:bg-amber-200/60"
                aria-label="清除追问上下文"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ) : null}
        </div>

        {/* Ask Input Row */}
        <div className="flex items-center gap-2.5">
          <MessageSquare className="h-4 w-4 shrink-0 text-indigo-600" />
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
            className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
          <button
            type="button"
            data-testid="bottom-ask-submit-btn"
            disabled={
              askingQuestion ||
              !askDraft.question.trim() ||
              !apiClient ||
              !meetingId
            }
            onClick={() => void handleSubmitAsk()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {askingQuestion ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
            <span>发送追问</span>
          </button>
        </div>
      </footer>

      {/* First-Time Privacy Compliance Modal */}
      <PrivacyConsentModal
        open={privacyModalOpen}
        onConfirm={handleConfirmPrivacy}
        onCancel={cancelPrivacyConsent}
      />

      {/* Mock Meeting Audio / Script Replay Modal */}
      <ReplayUploadModal
        open={replayModalOpen}
        replaying={replaying}
        defaultTitle={meetingTitle}
        error={replayError}
        onClose={() => setReplayModalOpen(false)}
        onSubmit={handleReplaySubmit}
      />

      {/* Post-Meeting Summary Confirmation Modal (AC-2) */}
      {summaryModalOpen ? (
        <div
          data-testid="post-meeting-summary-modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="post-meeting-summary-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-xl">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2">
                <FileText className="h-5 w-5 text-indigo-600" />
                <h2
                  id="post-meeting-summary-title"
                  className="text-base font-bold text-slate-900"
                >
                  是否立即生成会议纪要？
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setSummaryModalOpen(false)}
                aria-label="关闭纪要提示弹窗"
                className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              会议「{endedMeetingTitle || endedMeetingId || '当前会议'}」已结束。系统可自动汇总转写、需求变更出处、待确认问题与 Action Items，生成标准 7 块 Markdown 纪要。
            </p>

            {summaryError ? (
              <div
                role="alert"
                className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
              >
                {summaryError}
              </div>
            ) : null}

            {generatedSummary ? (
              <div
                data-testid="post-meeting-summary-success"
                className="mt-3 space-y-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-950"
              >
                <div className="flex flex-wrap items-center gap-2 font-semibold">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>会议纪要已生成</span>
                  {generatedSummary.is_mock ? (
                    <MockModeBadge compact label="模拟纪要" />
                  ) : null}
                  {generatedSummary.used_map_reduce ? (
                    <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
                      Map-Reduce 长会议汇总
                    </span>
                  ) : null}
                </div>
                <p className="text-emerald-900">
                  可立即前往「历史会议 → 纪要」Tab 查看、编辑、复制或导出 .md 文件。
                </p>
              </div>
            ) : null}

            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                data-testid="skip-generate-summary-btn"
                onClick={() => setSummaryModalOpen(false)}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {generatedSummary ? '留在当前页' : '暂不生成'}
              </button>

              {generatedSummary ? (
                <button
                  type="button"
                  data-testid="goto-history-summary-btn"
                  onClick={handleGoToHistorySummary}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  <span>前往历史会议 → 纪要</span>
                </button>
              ) : (
                <button
                  type="button"
                  data-testid="confirm-generate-summary-btn"
                  disabled={generatingSummary || !apiClient || !endedMeetingId}
                  onClick={() => void handleConfirmGenerateSummary()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                  {generatingSummary ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span>{generatingSummary ? '正在生成纪要…' : '立即生成纪要'}</span>
                </button>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
