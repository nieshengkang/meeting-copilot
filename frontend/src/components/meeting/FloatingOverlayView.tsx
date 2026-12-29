import { Ling } from '../Ling';
import './floating.css';
import { AudioLevelMeter } from './AudioLevelMeter';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { toast } from 'sonner';
import {
  GripVertical,
  SlidersHorizontal,
  X,
  HelpCircle,
  Link2,
  AlertTriangle,
  ArrowDown,
  ChevronLeft,
  ChevronRight,
  GitBranch,
  Loader2,
  Maximize2,
  MessageSquare,
  Minus,
  Pause,
  Pin,
  Play,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  Square,
} from 'lucide-react';
import { getCopilotBridge } from '../../services/bridgeClient';
import { useStopMeetingConfirmation } from '../../hooks/useStopMeetingConfirmation';
import { useConnectionStore } from '../../stores/connectionStore';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  clearStartIntent,
  formatDurationMs,
  issueStartIntent,
  readStartIntentAck,
  useMeetingStore,
} from '../../stores/meetingStore';
import { useSettingsStore } from '../../stores/settingsStore';
import type {
  CitationItem,
  ExplainVerbosity,
  WsTranscriptPartialPayload,
} from '../../types/contract';
import { isFigmaDemoRoute } from '../../utils/figmaDemoSeed';
import { MarkdownChunkRenderer } from '../kb/MarkdownChunkRenderer';
import { MockModeBadge } from '../MockModeBadge';
import { Badge, Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, Switch, cn } from '../ui';
import { MeetingTopic } from './MeetingTopic';
import { CitationList } from './CitationList';
import { createFloatingWatchSubscriber } from '../../agent/watchChannel';
import { isW28WatchRelayEnabled } from '../../agent/registry';
import type { WatchRelaySnapshotItem } from '../../types/bridge';

export type FloatingDisplayMode = 'explain_only' | 'transcript_and_explain';
export type FloatingCardLayoutMode = 'stream' | 'single_card';

export interface FloatingOverlayViewProps {
  onBackToMain?: () => void;
}

const DRAG_REGION_STYLE = { WebkitAppRegion: 'drag' } as CSSProperties;
const NO_DRAG_REGION_STYLE = { WebkitAppRegion: 'no-drag' } as CSSProperties;

const VERBOSITY_OPTIONS: Array<{ value: ExplainVerbosity; label: string }> = [
  { value: 'concise', label: '简洁' },
  { value: 'standard', label: '标准' },
  { value: 'detailed', label: '详细' },
];

export function FloatingOverlayView({ onBackToMain }: FloatingOverlayViewProps) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const wsState = useConnectionStore((s) => s.wsState);
  const sendControl = useConnectionStore((s) => s.sendControl);

  const verbosity = useSettingsStore((s) => s.settings.explain.verbosity);
  const autoExplain = useSettingsStore((s) => Boolean(s.settings.explain.auto_explain));
  const updateExplain = useSettingsStore((s) => s.updateExplain);
  const [savingVerbosity, setSavingVerbosity] = useState(false);

  const {
    meetingId,
    hydratedMeetingId,
    meetingState,
    lastStatusAtMs,
    audioLevels,
    micEnabled,
    elapsedMs,
    sourceMode,
    isMock,
    utterances,
    partialsByChannel,
    segments,
    qas,
    askingQuestion,
    askDraft,
    setAskDraftQuestion,
    setAskContext,
    clearAskContext,
    explainingNow,
    lastError,
    reconnectSync,
    retryReconnectSync,
    bookmarkedSegmentIds,
    hydrateCurrentMeeting,
    triggerExplainNow,
    regenerateSegment,
    askQuestion,
    toggleBookmarkSegment,
    syncBookmarksFromStorage,
  } = useMeetingStore();

  const [displayMode, setDisplayMode] = useState<FloatingDisplayMode>('explain_only');
  const [cardLayoutMode, setCardLayoutMode] = useState<FloatingCardLayoutMode>(() =>
    isFigmaDemoRoute() ? 'single_card' : 'stream',
  );
  const [opacity, setOpacity] = useState<number>(0.92);
  const [contentProtection, setContentProtection] = useState<boolean>(true);
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [collapsed, setCollapsed] = useState<boolean>(false);
  const [controlsActive, setControlsActive] = useState<boolean>(false);
  const { canRequestStop, stopConfirmOpen, setStopConfirmOpen, confirmStopMeeting } = useStopMeetingConfirmation('floating');
  // M21-FE-001：悬浮窗的“开始”只转交主窗口统一确认，不直接发 start。
  const startIntentTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Single-card history paging: null means pinned to latest segment
  const [pinnedCardIndex, setPinnedCardIndex] = useState<number | null>(null);
  // Inline PRD citation preview: key = `${segmentId}:${chunkId}`
  const [expandedCitationKey, setExpandedCitationKey] = useState<string | null>(null);

  // Slide-up inline Quick-Ask drawer state
  const [askDrawerOpen, setAskDrawerOpen] = useState<boolean>(false);
  const quickQuestion = askDraft.question;
  const quickSource = askDraft.segmentId
    ? segments.find((seg) => seg.meeting_id === meetingId && seg.segment_id === askDraft.segmentId)
    : undefined;
  const quickAskInputRef = useRef<HTMLInputElement | null>(null);
  const [watchItems, setWatchItems] = useState<WatchRelaySnapshotItem[]>([]);
  const watchSubRef = useRef<ReturnType<typeof createFloatingWatchSubscriber> | null>(null);
  useEffect(() => {
    if (!isW28WatchRelayEnabled() || !meetingId || meetingState === 'idle' || collapsed) {
      setWatchItems([]);
      void watchSubRef.current?.clear();
      watchSubRef.current = null;
      return;
    }
    const MAX_LATE_BIND_RETRIES = 8;
    const LATE_BIND_RETRY_MS = 150;
    let active = true;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let retryCount = 0;
    const sub = createFloatingWatchSubscriber();
    watchSubRef.current = sub;
    const unsubSnap = sub.onSnapshot((items) => {
      if (active) setWatchItems(items);
    });
    const unsubClear = sub.onCleared(() => {
      if (active) setWatchItems([]);
    });

    const cancelRetry = () => {
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
        retryTimer = null;
      }
    };
    const isHidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';
    const attemptJoin = () => {
      if (!active || isHidden() || sub.isJoined()) return;
      void sub.join(meetingId).then((link) => {
        if (!active || isHidden()) return;
        if (link) {
          retryCount = 0;
          cancelRetry();
          return;
        }
        if (retryCount < MAX_LATE_BIND_RETRIES && retryTimer === null) {
          retryCount += 1;
          retryTimer = setTimeout(() => {
            retryTimer = null;
            attemptJoin();
          }, LATE_BIND_RETRY_MS);
        }
      });
    };
    const rejoinIfVisible = (resetBudget = false) => {
      if (!active || isHidden() || sub.isJoined()) return;
      if (resetBudget) {
        retryCount = 0;
        cancelRetry();
      }
      attemptJoin();
    };
    const handleVisibilityChange = () => {
      if (!active) return;
      if (isHidden()) {
        cancelRetry();
        setWatchItems([]);
        void sub.clear();
      } else {
        rejoinIfVisible(true);
      }
    };
    const handleFocus = () => {
      rejoinIfVisible(true);
    };

    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', handleVisibilityChange);
    }
    if (typeof window !== 'undefined') {
      window.addEventListener('focus', handleFocus);
    }
    rejoinIfVisible(true);

    return () => {
      active = false;
      cancelRetry();
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', handleVisibilityChange);
      }
      if (typeof window !== 'undefined') {
        window.removeEventListener('focus', handleFocus);
      }
      unsubSnap();
      unsubClear();
      setWatchItems([]);
      void sub.clear();
      if (watchSubRef.current === sub) watchSubRef.current = null;
    };
  }, [meetingId, meetingState, collapsed]);
  useLayoutEffect(() => {
    if (askDrawerOpen) quickAskInputRef.current?.focus();
  }, [askDrawerOpen]);
  useEffect(() => {
    setExpandedCitationKey(null);
    setPinnedCardIndex(null);
    setAskDrawerOpen(false);
    quickAskInputRef.current?.blur();
  }, [meetingId]);

  useEffect(() => {
    const bridge = getCopilotBridge();
    if (bridge?.getFloatingWindowState) {
      void bridge
        .getFloatingWindowState()
        .then((state) => {
          if (state) {
            if (typeof state.opacity === 'number') setOpacity(state.opacity);
            if (typeof state.contentProtection === 'boolean') {
              setContentProtection(state.contentProtection);
            }
            if (typeof state.collapsed === 'boolean') setCollapsed(state.collapsed);
          }
        })
        .catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    return () => {
      if (startIntentTimerRef.current !== null) {
        clearTimeout(startIntentTimerRef.current);
      }
    };
  }, []);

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

  // Cross-window bookmark sync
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

  // Listen for Electron global shortcut 'focus-ask'
  useEffect(() => {
    const bridge = getCopilotBridge();
    if (!bridge?.onGlobalAction) {
      return;
    }
    return bridge.onGlobalAction((action) => {
      if (action === 'focus-ask') {
        setCollapsed(false);
        setOptionsOpen(false);
        setAskDrawerOpen(true);
        // An already open drawer will not trigger the layout effect again.
        quickAskInputRef.current?.focus();
      }
    });
  }, []);

  const orderedSingleSegments = useMemo(
    () => [...segments].sort((a, b) => a.seq_num - b.seq_num),
    [segments],
  );

  const currentSingleIndex = useMemo(() => {
    if (orderedSingleSegments.length === 0) {
      return 0;
    }
    if (pinnedCardIndex === null) {
      return orderedSingleSegments.length - 1;
    }
    return Math.max(0, Math.min(pinnedCardIndex, orderedSingleSegments.length - 1));
  }, [pinnedCardIndex, orderedSingleSegments.length]);

  const unseenNewCount =
    cardLayoutMode === 'single_card' && pinnedCardIndex !== null
      ? Math.max(0, orderedSingleSegments.length - 1 - currentSingleIndex)
      : 0;

  // Keyboard navigation inside overlay: Esc closes ask drawer / stop confirm; arrows flip single card
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (stopConfirmOpen || e.isComposing) return;
      if (e.key === 'Escape') {
        if (optionsOpen) {
          e.preventDefault();
          setOptionsOpen(false);
        } else if (askDrawerOpen) {
          e.preventDefault();
          setAskDrawerOpen(false);
          quickAskInputRef.current?.blur();
        }
        return;
      }
      if (optionsOpen || askDrawerOpen || collapsed) return;
      if (
        cardLayoutMode === 'single_card' &&
        orderedSingleSegments.length > 1 &&
        document.activeElement !== quickAskInputRef.current
      ) {
        if (e.key === 'ArrowLeft') {
          e.preventDefault();
          setPinnedCardIndex(Math.max(0, currentSingleIndex - 1));
        } else if (e.key === 'ArrowRight') {
          e.preventDefault();
          const next = currentSingleIndex + 1;
          setPinnedCardIndex(next >= orderedSingleSegments.length - 1 ? null : next);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [askDrawerOpen, optionsOpen, collapsed, stopConfirmOpen, cardLayoutMode, orderedSingleSegments.length, currentSingleIndex]);

  const handleOpacityChange = (nextRaw: number) => {
    const clamped = Math.min(1.0, Math.max(0.5, Number(nextRaw.toFixed(2))));
    setOpacity(clamped);
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge.setFloatingWindowOptions({ opacity: clamped }).catch(() => undefined);
    }
  };

  const handleToggleContentProtection = () => {
    const next = !contentProtection;
    setContentProtection(next);
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge.setFloatingWindowOptions({ contentProtection: next }).catch(() => undefined);
    }
  };

  const handleToggleCollapsed = (nextCollapsed: boolean) => {
    setCollapsed(nextCollapsed);
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge.setFloatingWindowOptions({ collapsed: nextCollapsed }).catch(() => undefined);
    }
  };

  const handleVerbosityChange = async (nextVerbosity: ExplainVerbosity) => {
    if (!apiClient) {
      updateExplain({ verbosity: nextVerbosity });
      return;
    }
    if (savingVerbosity) return;
    setSavingVerbosity(true);
    try {
      const settings = await apiClient.updateOverlayVerbosity(nextVerbosity);
      if (useConnectionStore.getState().apiClient === apiClient) {
        useSettingsStore.setState({ settings, dirty: false });
      }
    } catch {
      toast.error('未能保存解释详略，请在主窗口重试。');
    } finally {
      setSavingVerbosity(false);
    }
  };

  const handleToggleListen = () => {
    if (meetingState === 'idle') {
      // M21-FE-001：悬浮窗不直发 start。只向主窗口转交一次性开始意图，由主窗口
      // 统一读取当前选择 / 麦克风 / 标题 / 运行模式 / 同意状态并走同意门。
      const bridge = getCopilotBridge();
      if (!bridge?.setFloatingWindowOptions) {
        toast.error('主窗口不可用，无法发起开始，请在主窗口重试');
        return;
      }
      const intent = issueStartIntent('floating');
      if (!intent) {
        toast.error('主窗口不可用，无法发起开始，请在主窗口重试');
        return;
      }
      try {
        void bridge.setFloatingWindowOptions({ open: false }).catch(() => {
          clearStartIntent();
          toast.error('主窗口不可用，无法发起开始，请在主窗口重试');
        });
      } catch {
        clearStartIntent();
        toast.error('主窗口不可用，无法发起开始，请在主窗口重试');
        return;
      }
      if (startIntentTimerRef.current !== null) {
        clearTimeout(startIntentTimerRef.current);
      }
      startIntentTimerRef.current = setTimeout(() => {
        const ack = readStartIntentAck();
        if (!ack || ack.id !== intent.id) {
          clearStartIntent();
          toast.error('主窗口未响应，无法发起开始，请在主窗口重试');
          return;
        }
        if (!ack.handled && ack.reason) {
          toast.error(ack.reason);
        }
      }, 800);
      return;
    }
    try {
      if (meetingState === 'listening') {
        sendControl('pause');
      } else if (meetingState === 'paused') {
        sendControl('resume');
      }
    } catch {
      // ignore if WS not connected
    }
  };

  const handleConfirmInlineStop = () => {
    try {
      // M21-INT-001：与主窗同一个结束协调入口（默认自动纪要，与主窗默认勾选一致）。
      confirmStopMeeting(sendControl, apiClient, { autoGenerateSummary: true });
    } catch {
      // ignore if WS not connected
    }
  };

  const handleBackToMain = () => {
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge
        .setFloatingWindowOptions({ open: false })
        .catch(() => undefined);
    } else if (bridge?.toggleFloatingWindow) {
      void bridge.toggleFloatingWindow().catch(() => undefined);
    }
    onBackToMain?.();
  };

  const handleOpenCitationInMain = (
    cit: CitationItem,
    origin: { segment_id: string } | { ask_id: string },
    owner: string,
  ) => {
    if (!meetingId || owner !== meetingId) return;
    const bridge = getCopilotBridge();
    if (bridge?.openMainCitation) {
      void bridge
        .openMainCitation({
          ...origin, meeting_id: owner, doc_id: cit.doc_id, chunk_id: cit.chunk_id,
          kb_id: cit.kb_id, version: cit.version,
        })
        .catch(() => undefined);
    }
  };

  const handleSubmitQuickAsk = useCallback(async () => {
    const q = quickQuestion.trim();
    if (!q || !apiClient || !meetingId || askingQuestion || wsState !== 'connected') {
      return;
    }
    setAskDrawerOpen(true);
    try {
      await askQuestion(apiClient, q);
    } catch {
      // surfaced via store
    }
  }, [quickQuestion, apiClient, meetingId, askingQuestion, askQuestion, wsState]);

  const handleRegenerate = useCallback(
    (segmentId: string) => {
      if (!apiClient) {
        return;
      }
      void regenerateSegment(apiClient, segmentId).catch(() => undefined);
    },
    [apiClient, regenerateSegment],
  );

  const activePartials = (['loopback', 'mic'] as const)
    .map((ch) => partialsByChannel[ch])
    .filter((item): item is WsTranscriptPartialPayload =>
      Boolean(item && item.text.trim()),
    );

  const visibleSegments =
    cardLayoutMode === 'single_card' && orderedSingleSegments.length > 0
      ? [orderedSingleSegments[currentSingleIndex]]
      : segments;

  const isConnected = wsState === 'connected';
  const showMock = isMock || sourceMode === 'mock';

  const status = meetingState === 'idle' ? '待开始' : meetingState === 'paused' ? '已暂停' : '录音中';
  const controlLabel = meetingState === 'idle' ? '开始实时记录' : meetingState === 'paused' ? '继续记录' : '暂停记录';
  const iconButton = 'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink-primary disabled:opacity-40';
  const dot = (
    <span
      aria-label={status}
      className={cn('h-2 w-2 shrink-0 rounded-full',
        meetingState === 'listening' ? 'bg-status-danger' : meetingState === 'paused' ? 'bg-status-warning' : 'bg-ink-muted')}
    />
  );
  const listenButton = (
    <button
      type="button"
      data-testid="floating-toggle-listen-btn"
      style={NO_DRAG_REGION_STYLE}
      disabled={!isConnected}
      onClick={handleToggleListen}
      title={controlLabel}
      aria-label={controlLabel}
      className={cn(iconButton, !collapsed && meetingState === 'idle' && 'w-auto gap-1 bg-brand-soft px-3 text-brand dark:text-brand-hover')}
    >
      {meetingState === 'listening' ? <Pause size={17} /> : <Play size={17} />}
      {!collapsed && meetingState === 'idle' && '开始'}
    </button>
  );
  const shield = contentProtection ? <ShieldCheck size={16} /> : <ShieldOff size={16} />;

  if (collapsed) {
    return (
      <div
        data-testid="floating-collapsed-capsule"
        style={DRAG_REGION_STYLE}
        className="mc-glass-hud ling-float flex h-full w-full items-center justify-between gap-1 rounded-full px-2 text-xs text-ink-primary"
      >
        <Ling pose="listen" size={38} className="shrink-0" />
        {dot}
        <strong className="text-[13px] font-semibold tabular-nums">
          {meetingState === 'listening' ? formatDurationMs(elapsedMs) : status}
        </strong>
        {showMock && <span className="text-xs text-status-warning">演示</span>}
        <span aria-label={contentProtection ? '防共享隐身' : '未隐身'}
          className={contentProtection ? 'text-status-success' : 'text-status-warning'}>{shield}</span>
        {listenButton}
        <button
          type="button" style={NO_DRAG_REGION_STYLE}
          data-testid="floating-expand-btn" onClick={() => handleToggleCollapsed(false)}
          aria-label="展开悬浮窗" title="展开悬浮窗" className={iconButton}
        >
          <Maximize2 size={16} />
        </button>
        <button type="button" style={NO_DRAG_REGION_STYLE} data-testid="floating-back-to-main-btn"
          onClick={handleBackToMain} aria-label="回到主窗口" title="回到主窗口 (Alt+Shift+M)" className={iconButton}>
          <X size={16} />
        </button>
      </div>
    );
  }

  const segmentButton = 'rounded-md px-3 py-1.5 text-[13px] text-ink-muted aria-pressed:bg-surface aria-pressed:font-medium aria-pressed:text-ink-primary aria-pressed:shadow-xs';
  return (
    <div
      data-testid="floating-overlay-view"
      className="mc-glass-hud ling-float relative flex h-full min-h-0 w-full flex-col overflow-hidden rounded-[20px] px-3 text-sm text-ink-primary"
      onMouseEnter={() => setControlsActive(true)}
      onMouseLeave={() => setControlsActive(false)}
    >
      <header
        data-testid="floating-drag-header"
        style={DRAG_REGION_STYLE}
        className="flex h-[58px] shrink-0 items-center gap-1.5 max-[360px]:gap-1 max-[360px]:h-12"
      >
        <GripVertical size={14} className="hidden shrink-0 text-ink-muted min-[420px]:block" />
        <Ling pose="listen" size={44} className="shrink-0" />
        <strong className="text-sm max-[380px]:sr-only">小聆</strong>
        <button
          type="button"
          data-testid="floating-content-protection-btn"
          style={NO_DRAG_REGION_STYLE}
          aria-pressed={contentProtection}
          onClick={handleToggleContentProtection}
          title={contentProtection ? '关闭防共享隐身' : '开启防共享隐身'}
          className={cn(
            'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-1 text-xs font-medium',
            contentProtection ? 'bg-brand-soft text-brand' : 'bg-warning-soft text-status-warning',
          )}
        >
          {shield} {contentProtection ? '防共享隐身' : '未隐身'}
        </button>
        {showMock && <MockModeBadge compact label="演示" className="shrink-0 gap-1 px-1.5" />}
        <div className="flex-1" />
        <button type="button" aria-label="悬浮窗显示设置" title="悬浮窗显示设置" style={NO_DRAG_REGION_STYLE}
          className={cn(iconButton, optionsOpen && 'bg-brand-soft text-brand dark:text-brand-hover')}
          data-testid="floating-options-btn" aria-expanded={optionsOpen}
          onClick={() => { setAskDrawerOpen(false); setOptionsOpen(!optionsOpen); }}>
          <SlidersHorizontal size={17} />
        </button>
        <button type="button" style={NO_DRAG_REGION_STYLE} data-testid="floating-collapse-btn" className={iconButton}
          onClick={() => handleToggleCollapsed(true)} aria-label="折叠悬浮窗" title="折叠为贴边胶囊">
          <Minus size={17} />
        </button>
        <button type="button" style={NO_DRAG_REGION_STYLE} data-testid="floating-back-to-main-btn" className={iconButton}
          onClick={handleBackToMain} aria-label="回到主窗口" title="回到主窗口 (Alt+Shift+M)">
          <X size={18} />
        </button>
      </header>

      <Dialog open={stopConfirmOpen} onOpenChange={setStopConfirmOpen}>
        <DialogContent data-testid="floating-stop-confirm-bar" className="max-w-[min(340px,92vw)]">
          <DialogHeader>
            <DialogTitle>结束这场会议？</DialogTitle>
            <DialogDescription>
              {meetingState === 'listening' ? '确认之前仍会继续录音。' : '当前记录已暂停。'}
              结束后将在后台生成纪要。
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" data-testid="floating-stop-cancel-btn" onClick={() => setStopConfirmOpen(false)}>
              继续会议
            </Button>
            <Button variant="danger" data-testid="floating-stop-confirm-btn" disabled={!isConnected}
              onClick={handleConfirmInlineStop}>
              确认结束
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Single Compact Error / Disconnection Strip */}
      {isW28WatchRelayEnabled() && watchItems.length > 0 ? (
        <div
          data-testid="floating-w28-watch-strip"
          className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-hairline bg-surface/90 px-3 py-1 text-[10.5px] text-ink-secondary"
        >
          <span className="font-semibold text-ink-primary">关注 {watchItems.length}</span>
          {watchItems.map((item) => (
            <button
              key={item.topicId}
              type="button"
              onClick={() => {
                const reqId = Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)))
                  .map((b) => b.toString(16).padStart(2, '0'))
                  .join('');
                void watchSubRef.current?.sendIntent('open_topic', item.topicId, reqId);
              }}
              className="max-w-[140px] truncate rounded-full bg-subtle px-2 py-0.5 hover:text-ink-primary"
              title={`${item.question}（${item.state}）`}
            >
              {item.state === 'clear'
                ? '✓'
                : item.state === 'review'
                  ? '!'
                  : item.state === 'incomplete'
                    ? '⚠'
                    : '·'}{' '}
              {item.question}
            </button>
          ))}
        </div>
      ) : null}
      {!isConnected || lastError ? (
        <div
          data-testid="floating-error-bar"
          role="status"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-status-warning/30 bg-status-warning/10 px-3 py-1.5 text-[11px] text-amber-900 dark:text-amber-200"
        >
          <span className="flex min-w-0 items-center gap-1.5 truncate">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
            <span className="truncate">
              {!isConnected ? '实时连接已断开，历史内容保持只读…' : lastError}
            </span>
          </span>
        </div>
      ) : null}

      {/* M21-FE-004: 重连后会议记录补拉失败 — 可见且可重试（只重做 REST 读，不重放写命令） */}
      {reconnectSync.phase === 'error' ? (
        <div
          data-testid="floating-reconnect-sync-error"
          role="alert"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-status-warning/30 bg-status-warning/10 px-3 py-1.5 text-[11px] text-amber-900 dark:text-amber-200"
        >
          <span className="flex min-w-0 items-center gap-1.5 truncate">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
            <span className="truncate">
              重连后会议记录补拉失败：{reconnectSync.error ?? '未知错误'}
            </span>
          </span>
          <button
            type="button"
            data-testid="floating-reconnect-sync-retry"
            onClick={() => {
              if (apiClient) void retryReconnectSync(apiClient);
            }}
            className="shrink-0 rounded border border-hairline bg-surface px-1.5 py-0.5 text-ink-secondary hover:bg-subtle"
          >
            重试
          </button>
        </div>
      ) : null}

      <section
        data-testid="floating-secondary-toolbar"
        data-controls-faded={controlsActive || optionsOpen ? 'false' : 'true'}
        style={NO_DRAG_REGION_STYLE}
        hidden={!optionsOpen}
        className="ling-float-tabs min-h-0 flex-1 space-y-4 overflow-y-auto py-3"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">悬浮窗显示</h2>
          <button type="button" className={iconButton} onClick={() => setOptionsOpen(false)} aria-label="关闭悬浮窗设置">
            <X size={17} />
          </button>
        </div>
        <div className="flex items-center justify-between gap-2">
          <b className="font-medium">内容</b>
          <div role="group" aria-label="悬浮窗显示模式" className="inline-flex rounded-lg bg-subtle p-[3px]">
            <button type="button" data-testid="floating-mode-explain-only" className={segmentButton}
              aria-pressed={displayMode === 'explain_only'} onClick={() => setDisplayMode('explain_only')}>
              仅解释
            </button>
            <button type="button" data-testid="floating-mode-both" className={segmentButton}
              aria-pressed={displayMode === 'transcript_and_explain'} onClick={() => setDisplayMode('transcript_and_explain')}>
              转写 + 解释
            </button>
          </div>
        </div>
        <div className="flex items-center justify-between gap-2">
          <b className="font-medium">阅读方式</b>
          <div role="group" aria-label="悬浮窗卡片视图" className="inline-flex rounded-lg bg-subtle p-[3px]">
            <button type="button" data-testid="floating-layout-single" aria-pressed={cardLayoutMode === 'single_card'}
              onClick={() => { setCardLayoutMode('single_card'); setPinnedCardIndex(null); }}
              className={segmentButton}>翻卡</button>
            <button type="button" data-testid="floating-layout-stream" aria-pressed={cardLayoutMode === 'stream'}
              onClick={() => setCardLayoutMode('stream')} className={segmentButton}>滚动</button>
          </div>
        </div>
        <div className="flex items-center justify-between gap-2">
          <b className="font-medium">解释详略</b>
          <div role="group" aria-label="悬浮窗详略档位" className="inline-flex rounded-lg bg-subtle p-[3px]">
            {VERBOSITY_OPTIONS.map((opt) => (
              <button key={opt.value} type="button" data-testid={`floating-verbosity-${opt.value}`}
                disabled={savingVerbosity} aria-pressed={verbosity === opt.value} onClick={() => void handleVerbosityChange(opt.value)}
                className={segmentButton}>{opt.label}</button>
            ))}
          </div>
        </div>
        <div className="flex items-center justify-between border-t border-hairline pt-4">
          <b className="font-medium">防共享隐身</b>
          <Switch checked={contentProtection} onCheckedChange={handleToggleContentProtection} aria-label="防共享隐身" />
        </div>
        <div>
          <div className="mb-2 flex items-center justify-between">
            <label htmlFor="floating-opacity" className="font-medium">不透明度</label>
            <b data-testid="floating-opacity-value" className="text-brand dark:text-brand-hover">{Math.round(opacity * 100)}%</b>
          </div>
          <input
            id="floating-opacity" type="range" min={0.5} max={1} step={0.01} value={opacity}
            data-testid="floating-opacity-slider" aria-label="悬浮窗透明度"
            onChange={(e) => handleOpacityChange(Number(e.target.value))}
            className="w-full cursor-pointer accent-brand"
          />
          <div className="flex justify-between text-xs text-ink-muted"><span>50%</span><span>100%</span></div>
        </div>
      </section>

      <div className="ling-hud-status flex shrink-0 items-center gap-1.5 border-b border-hairline pb-2 text-[13px] text-ink-secondary">
        {dot}
        <span className="flex-1 font-semibold tabular-nums" data-testid="floating-timer">{status}　{formatDurationMs(elapsedMs)}</span>
        {meetingState !== 'idle' && (
          <AudioLevelMeter
            compact
            loopbackLevel={audioLevels.loopback}
            micLevel={audioLevels.mic}
            micEnabled={micEnabled}
            lastStatusAtMs={lastStatusAtMs}
            listening={meetingState === 'listening'}
            connected={isConnected}
          />
        )}
        {visibleSegments.length > 0 && !askDrawerOpen && !optionsOpen && (
          <>
        {cardLayoutMode === 'single_card' && orderedSingleSegments.length > 0 ? (() => {
          const activeSeg = orderedSingleSegments[currentSingleIndex];
          const maxSeq = Math.max(
            orderedSingleSegments.length,
            orderedSingleSegments[orderedSingleSegments.length - 1]?.seq_num ?? 0,
          );
          const displayCur =
            maxSeq > orderedSingleSegments.length && activeSeg
              ? activeSeg.seq_num
              : currentSingleIndex + 1;
          return (
            <div
              data-testid="floating-single-card-indicator"
              className="flex items-center gap-[5px] text-xs text-ink-secondary"
            >
              <button
                type="button"
                data-testid="floating-prev-card-btn"
                disabled={currentSingleIndex <= 0}
                onClick={() => setPinnedCardIndex(Math.max(0, currentSingleIndex - 1))}
                aria-label="上一张解释卡片"
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-ink-secondary hover:bg-subtle disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="tabular-nums-strict font-medium text-ink-primary">
                <span className="sr-only">第 </span>
                {displayCur} / {maxSeq}
                <span className="sr-only"> 段</span>
              </span>
              <button
                type="button"
                data-testid="floating-next-card-btn"
                disabled={currentSingleIndex >= orderedSingleSegments.length - 1}
                onClick={() => {
                  const next = currentSingleIndex + 1;
                  setPinnedCardIndex(next >= orderedSingleSegments.length - 1 ? null : next);
                }}
                aria-label="下一张解释卡片"
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-ink-secondary hover:bg-subtle disabled:opacity-40"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
              {unseenNewCount > 0 ? (
                <button
                  type="button"
                  data-testid="floating-jump-latest-btn"
                  onClick={() => setPinnedCardIndex(null)}
                  className="inline-flex items-center gap-0.5 rounded-full bg-[#2563EB] px-1.5 py-[1px] text-[10px] font-semibold text-white hover:bg-brand-hover"
                >
                  <ArrowDown className="h-2.5 w-2.5" />
                  <span>
                    +{unseenNewCount}
                    <span className="sr-only">新 · 回最新</span>
                  </span>
                </button>
              ) : null}
            </div>
          );
        })() : (
          <span className="tabular-nums-strict text-[11px] font-medium text-ink-muted">
            共 {segments.length} 段
          </span>
        )}
          </>
        )}
      </div>
      <div className={cn('min-h-0 flex-1 space-y-3 overflow-y-auto py-3', (askDrawerOpen || optionsOpen) && 'hidden')}>
        {/* Optional Compact Transcript Stream when in transcript_and_explain mode */}
        {displayMode === 'transcript_and_explain' ? (
          <div
            data-testid="floating-transcript-section"
            className="border-b border-hairline pb-3 text-[13px] leading-6"
          >
            <div className="mb-1.5 flex items-center justify-between font-semibold text-ink-primary">
              <span>实时转写</span>
              <span className="tabular-nums-strict text-ink-muted">{utterances.length} 条</span>
            </div>
            {utterances.length === 0 && activePartials.length === 0 ? (
              <div className="text-[11px] italic text-ink-muted">暂无实时转写…</div>
            ) : (
              <div className="max-h-28 space-y-1 overflow-y-auto">
                {utterances.slice(-4).map((u) => (
                  <div key={u.utterance_id} className="leading-snug text-ink-primary">
                    <span className="tabular-nums-strict font-mono text-[10px] text-ink-muted">
                      [{formatDurationMs(u.start_ms)}]
                    </span>{' '}
                    <span className="font-semibold text-brand dark:text-brand-hover">
                      {u.speaker_name}：
                    </span>
                    <span>{u.text}</span>
                  </div>
                ))}
                {activePartials.map((p) => (
                  <div
                    key={`float-partial-${p.channel}`}
                    className="italic text-ink-muted"
                  >
                    <span>{p.speaker_name}：</span>
                    <span>{p.text}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : null}

        <div
          data-testid="floating-explain-section"
          data-card-layout={cardLayoutMode}
          className="space-y-2.5"
        >
          {visibleSegments.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border-soft bg-surface/70 px-3 py-6 text-center text-[13px] leading-6 text-ink-secondary">
              <Ling pose="listen" size={90} />
              <h3 className="text-base font-semibold text-ink-primary">
                {meetingState === 'idle' ? '准备就绪' : meetingState === 'paused' ? '记录已暂停' : '等待新的发言'}
              </h3>
              <p>{meetingState === 'idle'
                ? '按 Alt + Shift + R 或点击下方「开始」启动实时记录。'
                : autoExplain ? '已开启自动解释，也可以手动点击「立即解释」。'
                : '有新发言后，按 Alt + Shift + E 获取解释。'}</p>
            </div>
          ) : (
            visibleSegments.map((seg) => {
              const exp = seg.explanation;
              const isStreaming =
                seg.status === 'streaming' || seg.status === 'pending';
              const isBookmarked = Boolean(bookmarkedSegmentIds[seg.segment_id]);
              const citations = exp?.citations ?? [];
              const isFailed = seg.status === 'failed' && !isStreaming;
              // A failed regenerate keeps the previous explanation and reports the failure through
              // `error_message`; a first-explain failure has no sections left to show (M17-FE-001).
              const regenerateNotice =
                !isStreaming && seg.status !== 'failed' ? exp?.error_message ?? null : null;

              if (isFailed) {
                return (
                  <article
                    key={seg.segment_id}
                    data-testid={`floating-segment-${seg.segment_id}`}
                    data-failed="true"
                    className="mc-card-enter break-words py-3 text-[13px]"
                  >
                    <div className="rounded-[12px] border border-status-danger/25 bg-white/95 px-[12px] py-[9px] shadow-[0_2px_10px_rgba(15,23,42,0.04)] dark:border-border-soft dark:bg-surface">
                      <div className="mb-1 flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5 text-[11.5px] font-bold text-[#0F172A] dark:text-ink-primary">
                          <span className="inline-flex h-[16px] w-[16px] items-center justify-center rounded-[5px] bg-status-danger/10 text-status-danger">
                            <AlertTriangle
                              className="h-[10px] w-[10px] shrink-0"
                              aria-hidden="true"
                            />
                          </span>
                          <span>生成失败</span>
                        </div>
                        <div className="flex items-center gap-1">
                          <span className="tabular-nums-strict rounded-full bg-[#F1F5F9] px-[6px] py-[1px] text-[10px] font-medium text-[#64748B] dark:bg-subtle">
                            第 {seg.seq_num} 段 · {seg.speaker_name}
                          </span>
                          <button
                            type="button"
                            data-testid={`floating-bookmark-${seg.segment_id}`}
                            aria-pressed={isBookmarked}
                            title={isBookmarked ? '取消标疑' : '标记为没听懂 (Alt+Shift+B)'}
                            onClick={() => toggleBookmarkSegment(seg.segment_id)}
                            className={cn(
                              'inline-flex h-5 items-center gap-0.5 rounded-full px-1.5 text-[10px] font-medium transition-colors',
                              isBookmarked
                                ? 'bg-status-warning/15 text-amber-800 dark:text-amber-200'
                                : 'text-ink-muted hover:bg-subtle hover:text-ink-primary',
                            )}
                          >
                            <Pin className="h-2.5 w-2.5" />
                            {isBookmarked ? <span>已标疑</span> : null}
                          </button>
                        </div>
                      </div>
                      <div
                        role="alert"
                        data-testid={`floating-segment-failed-${seg.segment_id}`}
                        className="flex items-start gap-[6px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-2.5 py-2 text-[12px] leading-[18px] text-rose-700 dark:text-rose-300"
                      >
                        <AlertTriangle
                          className="mt-[2px] h-[12px] w-[12px] shrink-0"
                          aria-hidden="true"
                        />
                        <span className="min-w-0 flex-1 break-words">
                          {exp?.error_message || '解释生成失败，可重新生成。'}
                          {exp?.error_message && exp.error_message.includes('重建索引') ? (
                            <span
                              data-testid={`floating-segment-kb-reindex-hint-${seg.segment_id}`}
                              className="ml-1 inline-flex items-center rounded bg-status-warning/20 px-1 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-200"
                            >
                              需重建索引
                            </span>
                          ) : null}
                        </span>
                      </div>
                      <div className="mt-2 flex items-center justify-end">
                        <button
                          type="button"
                          data-testid={`floating-failed-regenerate-${seg.segment_id}`}
                          disabled={!apiClient}
                          onClick={() => handleRegenerate(seg.segment_id)}
                          className="inline-flex items-center gap-1 rounded-full border border-status-danger/25 bg-status-danger/10 px-[9px] py-[3px] text-[11px] font-medium text-rose-700 transition-colors hover:bg-status-danger/15 disabled:opacity-50 dark:text-rose-300"
                        >
                          <RotateCcw className="h-3 w-3" aria-hidden="true" />
                          <span>重新生成</span>
                        </button>
                      </div>
                    </div>
                  </article>
                );
              }

              return (
                <article
                  key={seg.segment_id}
                  data-testid={`floating-segment-${seg.segment_id}`}
                  className="mc-card-enter break-words rounded-xl border border-hairline bg-surface p-3 text-sm leading-6"
                >
                  <div className="space-y-3 text-ink-primary">
                    {cardLayoutMode === 'single_card' && !isStreaming && (
                      <MeetingTopic talk={exp?.sections.talk} raw={seg.raw_text} />
                    )}
                    {regenerateNotice ? (
                      <div
                        role="alert"
                        data-testid={`floating-regenerate-failed-${seg.segment_id}`}
                        className="flex items-start gap-[6px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-2.5 py-1.5 text-[11.5px] leading-[17px] text-rose-700 dark:text-rose-300"
                      >
                        <AlertTriangle
                          className="mt-[1px] h-[12px] w-[12px] shrink-0"
                          aria-hidden="true"
                        />
                        <span className="min-w-0 flex-1 break-words">
                          重新生成失败，已保留上一版解释：{regenerateNotice}
                        </span>
                        <button
                          type="button"
                          data-testid={`floating-regenerate-retry-${seg.segment_id}`}
                          disabled={!apiClient}
                          onClick={() => handleRegenerate(seg.segment_id)}
                          className="shrink-0 font-medium underline underline-offset-2 hover:opacity-80 disabled:opacity-50"
                        >
                          重试
                        </button>
                      </div>
                    ) : null}
                    <div className="ling-float-block">
                      <div className="mb-1 flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                          <span className="ling-float-symbol bg-brand-soft text-brand">
                            <MessageSquare className="h-[10px] w-[10px] shrink-0" />
                          </span>
                          <span>通俗讲了啥</span>
                        </div>
                        <div className="flex min-w-0 flex-wrap items-center gap-1">
                          <span className="max-w-[150px] truncate text-xs text-ink-muted">
                            第 {seg.seq_num} 段 · {seg.speaker_name}
                          </span>
                          {seg.is_merged ? (
                            <Badge variant="brand" size="sm" shape="pill">
                              <GitBranch className="h-2.5 w-2.5" />
                              <span>
                                合并<span className="sr-only">解释</span>
                              </span>
                            </Badge>
                          ) : null}
                          {exp?.used_fallback ? (
                            <Badge variant="warning" size="sm" shape="pill">
                              <ShieldAlert className="h-2.5 w-2.5" />
                              <span>
                                备用<span className="sr-only">模型</span>
                              </span>
                            </Badge>
                          ) : null}
                          {isStreaming ? (
                            <Loader2 className="h-3 w-3 animate-spin text-brand dark:text-brand-hover" />
                          ) : null}
                          <button
                            type="button"
                            data-testid={`floating-bookmark-${seg.segment_id}`}
                            aria-pressed={isBookmarked}
                            title={isBookmarked ? '取消标疑' : '标记为没听懂 (Alt+Shift+B)'}
                            onClick={() => toggleBookmarkSegment(seg.segment_id)}
                            className={cn(
                              'inline-flex h-5 items-center gap-0.5 rounded-full px-1.5 text-[10px] font-medium transition-colors',
                              isBookmarked
                                ? 'bg-status-warning/15 text-amber-800 dark:text-amber-200'
                                : 'text-ink-muted hover:bg-subtle hover:text-ink-primary',
                            )}
                          >
                            <Pin className="h-2.5 w-2.5" />
                            {isBookmarked ? <span>已标疑</span> : null}
                          </button>
                        </div>
                      </div>
                      <div className="text-sm leading-6 text-ink-secondary">
                        {exp?.sections.talk || (isStreaming ? '正在生成…' : '暂无')}
                      </div>
                    </div>

                    {verbosity !== 'concise' ? (
                      <>
                        {exp?.sections.logic ? (
                          <div className="ling-float-block">
                            <div className="mb-1 flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                              <span className="ling-float-symbol bg-violet-soft text-[var(--speaker-purple)]">
                                <GitBranch className="h-[10px] w-[10px] shrink-0" />
                              </span>
                              <span>底层逻辑</span>
                            </div>
                            <MarkdownChunkRenderer content={exp.sections.logic} className="text-sm leading-6" />
                          </div>
                        ) : null}
                        <div className="ling-float-block">
                          <div className="mb-1 flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                            <span className="ling-float-symbol bg-success-soft text-status-success">
                              <Link2 className="h-[10px] w-[10px] shrink-0" />
                            </span>
                            <span>和以往需求的关系</span>
                          </div>
                          <div className="text-sm leading-6 text-ink-secondary">
                            {exp?.verbosity === 'concise' && !isStreaming
                              ? '简洁模式未生成历史关系'
                              : exp?.sections.relation || (isStreaming ? '正在核对历史出处…' : '知识库中未找到相关内容')}
                          </div>

                          {citations.length > 0 ? (
                            <div className="mt-2 space-y-2">
                              <CitationList
                                citations={citations}
                                text={exp?.verbosity === 'concise' ? '' : exp?.sections.relation ?? ''}
                                livePolicy={exp?.liveCitationPolicy}
                                testIdPrefix={`floating-citation-${seg.segment_id}`}
                                expandedChunkId={citations.find((cit) => expandedCitationKey === `${seg.segment_id}:${cit.chunk_id}`)?.chunk_id ?? ''}
                                onSelect={(cit) => {
                                  const key = `${seg.segment_id}:${cit.chunk_id}`;
                                  setExpandedCitationKey(expandedCitationKey === key ? null : key);
                                }}
                              />

                              {citations.map((cit) => {
                                const key = `${seg.segment_id}:${cit.chunk_id}`;
                                if (expandedCitationKey !== key) {
                                  return null;
                                }
                                return (
                                  <div
                                    key={`inline-${key}`}
                                    data-testid={`floating-citation-inline-${cit.chunk_id}`}
                                    className="flex overflow-hidden rounded-[8px] border border-[#DCE5F2] bg-[#EEF4FF] text-[12px] leading-[18px] text-ink-primary dark:border-border-soft dark:bg-callout"
                                  >
                                    <div className="w-[3px] shrink-0 self-stretch bg-brand" aria-hidden="true" />
                                    <div className="min-w-0 flex-1 space-y-1.5 p-2.5">
                                      <div className="line-clamp-4">
                                        “{cit.snippet || '命中分块暂无预览文本'}”
                                      </div>
                                      <div className="flex items-center justify-end">
                                        <button
                                          type="button"
                                          data-testid={`floating-open-main-citation-${cit.chunk_id}`}
                                          onClick={() => handleOpenCitationInMain(cit, { segment_id: seg.segment_id }, seg.meeting_id)}
                                          className="inline-flex shrink-0 items-center gap-0.5 text-[11.5px] font-semibold leading-[16px] text-brand hover:underline dark:text-brand-hover"
                                        >
                                          <span>在主窗看全文 ↗</span>
                                        </button>
                                      </div>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          ) : null}
                        </div>
                      </>
                    ) : null}

                    {exp?.sections.questions ? (
                      <div className="ling-float-block ling-float-questions">
                        <div className="mb-1.5 flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                          <span className="ling-float-symbol bg-warning-soft text-status-warning">
                            <HelpCircle className="h-[10px] w-[10px] shrink-0" />
                          </span>
                          <span>建议追问</span>
                        </div>
                        <div className="flex flex-wrap gap-[5px]">
                          {exp.sections.questions
                            .split(/\n+/)
                            .map((line) => line.replace(/^[-*•\d.]+\s*/, '').trim())
                            .filter(Boolean)
                            .map((qText, qIdx) => (
                              <button
                                key={qIdx}
                                type="button"
                                onClick={() => {
                                  if (seg.meeting_id !== meetingId) return;
                                  setAskContext({ question: qText, segmentId: seg.segment_id });
                                  setAskDrawerOpen(true);
                                }}
                                className="inline-flex w-full items-center justify-between gap-2 rounded-lg bg-subtle px-3 py-2 text-left text-[13px] font-medium text-brand dark:text-brand-hover hover:bg-brand-soft"
                              >
                                {qText} <span aria-hidden="true">↗</span>
                              </button>
                            ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                </article>
              );
            })
          )}
        </div>
      </div>

      {askDrawerOpen ? (
        <div
          data-testid="floating-ask-drawer"
          className="flex min-h-0 flex-1 flex-col rounded-t-2xl border-t border-hairline bg-surface px-2 py-3"
        >
          <div className="flex shrink-0 items-center justify-between py-1">
            <span className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
              快速追问{qas.length > 0 ? ` (${qas.length})` : ''}
            </span>
            <button
              type="button"
              data-testid="floating-close-ask-drawer-btn"
              onClick={() => setAskDrawerOpen(false)}
              aria-label="收起追问抽屉"
              className="rounded-full bg-subtle px-[9px] py-[2px] text-[11px] font-medium leading-[16px] text-ink-secondary transition-colors hover:text-ink-primary"
            >
              Esc 收起
            </button>
          </div>

          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto py-3 text-sm">
            {qas.length === 0 ? (
              <div className="space-y-2 py-2 text-center text-[11.5px] text-ink-muted">
                <p>输入问题后按回车，查找知识库中的历史需求。</p>
                <div className="flex flex-wrap justify-center gap-1.5">
                  {['和老逻辑有啥区别？', '开发要注意啥边界？'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setAskContext({ question: preset })}
                      className="rounded-full border border-hairline bg-subtle px-2.5 py-1 text-[11.5px] text-ink-primary transition-colors hover:border-callout-border hover:bg-brand-soft hover:text-brand dark:hover:text-brand-hover"
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              qas.slice(-3).map((qa) => (
                <div key={qa.ask_id} className="space-y-[10px]">
                  <div className="flex justify-end">
                    <div className="max-w-[85%] rounded-[12px] rounded-br-[4px] bg-[#EBF3FF] px-[12px] py-[8px] text-[12.5px] font-normal leading-[18px] text-ink-primary dark:bg-brand-soft">
                      {qa.question}
                    </div>
                  </div>
                  <div className="flex items-start gap-[8px]">
                    {qa.provider !== 'local_rule' && <Ling pose="inspect" size={32} className="shrink-0" />}
                    <div className="flex min-w-0 flex-1 flex-col items-start gap-[8px] text-[12.5px] leading-[19px] text-ink-primary">
                      {qa.provider === 'local_rule' ? <span className="text-xs text-ink-secondary">本地提示</span> : null}
                      {qa.is_mock ? <span className="text-xs text-ink-secondary">模拟回答</span> : null}
                      {qa.status === 'failed' ? (
                        <span role="alert" className="text-status-danger">{qa.error_message || '追问生成失败，请稍后重试。'}</span>
                      ) : qa.answer_md ? (
                        <MarkdownChunkRenderer content={qa.answer_md} className="text-[12.5px] leading-[19px]" />
                      ) : qa.status === 'streaming' ? (
                        <span className="inline-flex items-center gap-1 text-brand dark:text-brand-hover">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          <span>流式回答中…</span>
                        </span>
                      ) : <span>（暂无回答）</span>}
                      {qa.status === 'done' ? (
                        <CitationList
                          citations={qa.citations}
                          text={qa.answer_md}
                          livePolicy={qa.liveCitationPolicy}
                          testIdPrefix={`floating-qa-citation-${qa.ask_id}`}
                          onSelect={(cit) => handleOpenCitationInMain(cit, { ask_id: qa.ask_id }, qa.meeting_id)}
                        />
                      ) : null}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}

      {!optionsOpen && askDraft.segmentId ? (
        <button
          type="button"
          style={NO_DRAG_REGION_STYLE}
          aria-label="清除追问上下文"
          onClick={clearAskContext}
          className="mb-2 flex shrink-0 items-center justify-between gap-2 rounded-lg bg-brand-soft px-2.5 py-1.5 text-left text-xs text-brand dark:text-brand-hover"
        >
          <span className="truncate">{quickSource ? `关联第 ${quickSource.seq_num} 段 · ${quickSource.raw_text.slice(0, 60)}` : '原段已失效'}</span>
          <span aria-hidden="true">×</span>
        </button>
      ) : null}
      <footer className="ling-hud-actions flex min-h-14 shrink-0 flex-wrap items-center gap-1 border-t border-hairline py-2">
      <div
        style={NO_DRAG_REGION_STYLE}
        className={cn('flex min-w-0 flex-1 items-center gap-2', optionsOpen && 'hidden', askDrawerOpen && 'basis-full')}
      >
        <div
          className={cn(
            'flex min-w-0 items-center gap-1.5 rounded-lg px-2.5',
            askDrawerOpen
              ? 'h-[38px] flex-1 border border-brand bg-surface shadow-sm'
              : 'h-9 w-[105px] bg-brand text-white',
          )}
        >
          {!askDrawerOpen && <MessageSquare size={15} className="shrink-0 text-white" />}
          <input
            ref={quickAskInputRef}
            type="text"
            data-testid="floating-quick-ask-input"
            value={quickQuestion}
            disabled={!isConnected || !meetingId}
            onFocus={() => setAskDrawerOpen(true)}
            onChange={(e) => setAskDraftQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && !askingQuestion) {
                e.preventDefault();
                void handleSubmitQuickAsk();
              }
            }}
            aria-label="快速追问"
            placeholder={
              !isConnected
                ? '连接恢复中…'
                : !meetingId
                  ? '开始后可追问…'
                  : askDrawerOpen
                    ? '查历史需求…'
                    : '快速追问'
            }
            className={cn('min-w-0 flex-1 bg-transparent text-xs font-medium focus:outline-none disabled:opacity-60',
              askDrawerOpen ? 'text-ink-primary placeholder:text-ink-muted' : 'cursor-text text-white placeholder:text-white')}
          />
          <button
            type="button"
            data-testid="floating-quick-ask-submit-btn"
            disabled={askingQuestion || !quickQuestion.trim() || !isConnected || !meetingId}
            onClick={() => void handleSubmitQuickAsk()}
            aria-label="发送快速追问"
            className={cn('inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-brand text-white disabled:opacity-50', !askDrawerOpen && 'hidden')}
          >
            {askingQuestion ? (
              <Loader2 className="h-[11.5px] w-[11.5px] animate-spin" />
            ) : (
              <Send className="h-[11.5px] w-[11.5px]" />
            )}
          </button>
        </div>

          {!askDrawerOpen && meetingState !== 'idle' ? (
            <button
              type="button"
              data-testid="floating-explain-now-btn"
              style={NO_DRAG_REGION_STYLE}
              aria-busy={explainingNow || undefined}
              disabled={!isConnected || explainingNow}
              onClick={() =>
                void triggerExplainNow(apiClient, sendControl).catch((err) => {
                  const code =
                    typeof err === 'object' && err !== null && 'code' in err
                      ? (err as { code?: string }).code
                      : undefined;
                  if (code === 'NO_UTTERANCE_TO_EXPLAIN') {
                    toast.info(err instanceof Error && err.message ? err.message : '暂无新内容可解释');
                  }
                })
              }
              title={explainingNow ? '正在生成解释…' : '立即解释当前新增发言 (Alt+Shift+E)'}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border-soft px-3 text-xs font-medium text-ink-secondary hover:bg-subtle disabled:opacity-50"
            >
              {explainingNow ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-brand dark:text-brand-hover" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
              )}
              <span className={visibleSegments.length ? 'sr-only' : undefined}>{explainingNow ? '解释中' : '立即解释'}</span>
            </button>
          ) : null}
      </div>
      <div className="ml-auto flex shrink-0 items-center gap-1">
        {listenButton}
        {meetingState !== 'idle' ? (
          <button
            type="button"
            data-testid="floating-stop-btn"
            style={NO_DRAG_REGION_STYLE}
            disabled={!isConnected || !canRequestStop}
            onClick={() => setStopConfirmOpen(true)}
            title="结束当前会议"
            className="inline-flex h-8 shrink-0 items-center gap-2 rounded-lg border border-border-soft px-3 text-xs font-medium text-ink-secondary hover:bg-danger-soft hover:text-status-danger disabled:opacity-50"
          >
            <Square className="h-2.5 w-2.5 shrink-0 fill-current" />
            <span className="sr-only">结束</span>
          </button>
        ) : null}
        <button type="button" style={NO_DRAG_REGION_STYLE} onClick={handleBackToMain}
          className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2 text-xs text-ink-secondary hover:bg-subtle"
          aria-label="回到工作台" title="回到工作台">
          <Maximize2 size={16} /><span className="max-[355px]:sr-only">回到工作台</span>
        </button>
      </div>
      </footer>
    </div>
  );
}
