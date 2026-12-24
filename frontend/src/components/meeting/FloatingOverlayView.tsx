import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { toast } from 'sonner';
import {
  AlertTriangle,
  ArrowDown,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  GitBranch,
  HelpCircle,
  Layers,
  Link2,
  List,
  Loader2,
  Maximize2,
  MessageSquare,
  Minimize2,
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
  Zap,
} from 'lucide-react';
import recDot from '../../assets/figma/rec-dot.svg';
import { getCopilotBridge } from '../../services/bridgeClient';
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
import { Badge, cn } from '../ui';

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
  const saveSettings = useSettingsStore((s) => s.saveSettings);

  const {
    meetingId,
    hydratedMeetingId,
    meetingState,
    elapsedMs,
    sourceMode,
    isMock,
    utterances,
    partialsByChannel,
    segments,
    qas,
    askingQuestion,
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
    confirmStopMeeting,
  } = useMeetingStore();

  const [displayMode, setDisplayMode] = useState<FloatingDisplayMode>('explain_only');
  const [cardLayoutMode, setCardLayoutMode] = useState<FloatingCardLayoutMode>(() =>
    isFigmaDemoRoute() ? 'single_card' : 'stream',
  );
  const [opacity, setOpacity] = useState<number>(0.92);
  const [contentProtection, setContentProtection] = useState<boolean>(true);
  const [collapsed, setCollapsed] = useState<boolean>(false);
  const [controlsActive, setControlsActive] = useState<boolean>(false);
  const [stopConfirmOpen, setStopConfirmOpen] = useState<boolean>(false);
  // M21-FE-001：悬浮窗的“开始”只转交主窗口统一确认，不直接发 start。
  const startIntentTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Single-card history paging: null means pinned to latest segment
  const [pinnedCardIndex, setPinnedCardIndex] = useState<number | null>(null);
  // Inline PRD citation preview: key = `${segmentId}:${chunkId}`
  const [expandedCitationKey, setExpandedCitationKey] = useState<string | null>(null);

  // Slide-up inline Quick-Ask drawer state
  const [askDrawerOpen, setAskDrawerOpen] = useState<boolean>(false);
  const [quickQuestion, setQuickQuestion] = useState<string>('');
  const quickAskInputRef = useRef<HTMLInputElement | null>(null);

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
        setAskDrawerOpen(true);
        setTimeout(() => {
          quickAskInputRef.current?.focus();
        }, 30);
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
      if (e.key === 'Escape') {
        if (askDrawerOpen) {
          e.preventDefault();
          setAskDrawerOpen(false);
          return;
        }
        if (stopConfirmOpen) {
          e.preventDefault();
          setStopConfirmOpen(false);
          return;
        }
      }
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
  }, [askDrawerOpen, stopConfirmOpen, cardLayoutMode, orderedSingleSegments.length, currentSingleIndex]);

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

  const handleVerbosityChange = (nextVerbosity: ExplainVerbosity) => {
    updateExplain({ verbosity: nextVerbosity });
    if (apiClient && typeof apiClient.updateSettings === 'function') {
      void saveSettings(apiClient).catch(() => undefined);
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
    setStopConfirmOpen(false);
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

  const handleOpenCitationInMain = (cit: CitationItem) => {
    const bridge = getCopilotBridge();
    if (bridge?.openMainCitation) {
      void bridge
        .openMainCitation({ doc_id: cit.doc_id, chunk_id: cit.chunk_id })
        .catch(() => undefined);
    }
  };

  const handleSubmitQuickAsk = useCallback(async () => {
    const q = quickQuestion.trim();
    if (!q || !apiClient || !meetingId) {
      return;
    }
    setAskDrawerOpen(true);
    setQuickQuestion('');
    const currentSeg =
      cardLayoutMode === 'single_card'
        ? orderedSingleSegments[currentSingleIndex]
        : segments[segments.length - 1];
    try {
      await askQuestion(apiClient, q, {
        segmentId: currentSeg?.segment_id ?? null,
      });
    } catch {
      // surfaced via store
    }
  }, [quickQuestion, apiClient, meetingId, cardLayoutMode, orderedSingleSegments, segments, currentSingleIndex, askQuestion]);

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

  // Collapsed 280×44 compact frosted capsule view (Xiaoqi Screen 02 State 1)
  if (collapsed) {
    const latestSeg = segments[segments.length - 1];
    return (
      <div
        data-testid="floating-collapsed-capsule"
        style={DRAG_REGION_STYLE}
        className="mc-glass-hud flex h-full min-h-[44px] max-h-[54px] w-full items-center justify-between gap-[10px] rounded-full border-[1.5px] border-white/[0.88] bg-[rgba(235,242,250,0.88)] px-[14px] py-[8px] text-xs text-ink-primary shadow-hud dark:border-border-soft dark:bg-surface/90"
      >
        <div className="flex min-w-0 items-center gap-[8px]">
          {meetingState === 'listening' ? (
            <span className="inline-flex h-[8px] w-[8px] shrink-0 items-center justify-center">
              <img src={recDot} alt="" width={8} height={8} />
            </span>
          ) : (
            <span
              className={cn(
                'h-[8px] w-[8px] shrink-0 rounded-full',
                meetingState === 'paused' ? 'bg-status-warning' : 'bg-ink-muted',
              )}
            />
          )}
          <span className="tabular-nums-strict whitespace-nowrap text-[13px] font-semibold leading-[18px] text-ink-primary">
            {formatDurationMs(elapsedMs)}
          </span>
          <span className="inline-flex h-[16px] items-center gap-[2.5px]" aria-hidden="true">
            <span className={cn('w-[2.5px] rounded-[2px] bg-[#2563EB]', meetingState === 'listening' ? 'h-[6px] animate-pulse' : 'h-[4px]')} />
            <span className={cn('w-[2.5px] rounded-[2px] bg-[#2563EB]', meetingState === 'listening' ? 'h-[12px]' : 'h-[8px]')} />
            <span className={cn('w-[2.5px] rounded-[2px] bg-[#2563EB]', meetingState === 'listening' ? 'h-[16px] animate-pulse' : 'h-[10px]')} />
            <span className={cn('w-[2.5px] rounded-[2px] bg-[#2563EB]', meetingState === 'listening' ? 'h-[10px]' : 'h-[6px]')} />
            <span className={cn('w-[2.5px] rounded-[2px] bg-[#2563EB]', meetingState === 'listening' ? 'h-[6px]' : 'h-[4px]')} />
          </span>
          <span className="mx-0.5 h-[16px] w-px shrink-0 bg-hairline" aria-hidden="true" />
          <span
            className={cn(
              'inline-flex items-center gap-[4px] rounded-full border py-[3px] pl-[7px] pr-[9px] text-[11.5px] font-semibold leading-[15px]',
              contentProtection
                ? 'border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] dark:border-status-success/35 dark:bg-success-soft dark:text-status-success'
                : 'border-amber-200 bg-warning-soft text-status-warning',
            )}
          >
            {contentProtection ? (
              <ShieldCheck className="h-[12.5px] w-[12.5px] shrink-0" />
            ) : (
              <ShieldOff className="h-[12.5px] w-[12.5px] shrink-0" />
            )}
            <span className="truncate whitespace-nowrap">
              {contentProtection
                ? latestSeg
                  ? `防共享隐身 · #${latestSeg.seq_num}`
                  : '防共享隐身 · 就绪'
                : '未隐身'}
            </span>
          </span>
        </div>
        <button
          type="button"
          data-testid="floating-expand-btn"
          style={NO_DRAG_REGION_STYLE}
          onClick={() => handleToggleCollapsed(false)}
          aria-label="展开悬浮窗"
          title="展开悬浮窗"
          className="inline-flex h-[24px] w-[24px] shrink-0 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-white/80 hover:text-ink-primary dark:hover:bg-subtle"
        >
          <Maximize2 className="h-[13px] w-[13px]" />
        </button>
      </div>
    );
  }

  return (
    <div
      data-testid="floating-overlay-view"
      className="@container mc-glass-hud relative flex h-full min-h-[320px] w-full flex-col overflow-hidden rounded-[22px] border-[1.5px] border-white/95 bg-[linear-gradient(155deg,rgba(241,246,253,0.92)_0%,rgba(232,240,252,0.88)_55%,rgba(238,244,255,0.92)_100%)] text-ink-primary shadow-[0_24px_48px_-12px_rgba(37,99,235,0.16),0_4px_16px_rgba(15,23,42,0.06),inset_0_1px_0_rgba(255,255,255,0.95)] dark:border-border-soft dark:bg-surface/92"
      onMouseEnter={() => setControlsActive(true)}
      onMouseLeave={() => setControlsActive(false)}
    >
      {/* Xiaoqi Screen 02: Frameless Frosted Drag Header */}
      <header
        data-testid="floating-drag-header"
        style={DRAG_REGION_STYLE}
        className={cn(
          'flex shrink-0 items-center justify-between gap-1.5 px-[14px] pb-[6px] pt-[11px] backdrop-blur-md',
          !isConnected ? 'bg-danger-soft/90' : 'bg-transparent',
        )}
      >
        <div className="flex min-w-0 items-center gap-[7px]">
          {meetingState === 'listening' ? (
            <span className="inline-flex h-[8px] w-[8px] shrink-0 items-center justify-center">
              <img src={recDot} alt="" width={8} height={8} />
            </span>
          ) : (
            <span
              className={cn(
                'h-[8px] w-[8px] shrink-0 rounded-full',
                meetingState === 'paused' ? 'bg-status-warning' : 'bg-ink-muted',
              )}
            />
          )}
          <span
            data-testid="floating-timer"
            className="tabular-nums-strict whitespace-nowrap text-[12.5px] font-bold leading-[18px] text-[#0F172A] dark:text-ink-primary"
          >
            {formatDurationMs(elapsedMs)}
          </span>

          <span className="inline-flex h-[13px] items-center gap-[2px]" aria-hidden="true">
            <span className={cn('w-[2px] rounded-full bg-[#2563EB]', meetingState === 'listening' ? 'h-[6px]' : 'h-[4px]')} />
            <span className={cn('w-[2px] rounded-full bg-[#2563EB]', meetingState === 'listening' ? 'h-[11px]' : 'h-[7px]')} />
            <span className={cn('w-[2px] rounded-full bg-[#2563EB]', meetingState === 'listening' ? 'h-[8px]' : 'h-[5px]')} />
            <span className={cn('w-[2px] rounded-full bg-[#2563EB]', meetingState === 'listening' ? 'h-[12px]' : 'h-[8px]')} />
          </span>

          {/* Screen-share protection shield pill toggle (StealthShieldBadge) */}
          <button
            type="button"
            data-testid="floating-content-protection-btn"
            style={NO_DRAG_REGION_STYLE}
            aria-pressed={contentProtection}
            onClick={handleToggleContentProtection}
            title={
              contentProtection
                ? '已开启共享屏幕隐身保护（腾讯会议共享画面中对方看不到此窗，点击切换）'
                : '共享屏幕隐身保护已关闭（点击开启防社死保护）'
            }
            className={cn(
              'inline-flex shrink-0 items-center gap-[4px] rounded-full border py-[2.5px] pl-[7px] pr-[9px] text-[11px] font-semibold leading-[15px] transition-colors',
              contentProtection
                ? 'border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] hover:bg-[#DCFCE7]/90 dark:border-status-success/35 dark:bg-success-soft dark:text-status-success'
                : 'border-amber-200 bg-warning-soft text-status-warning hover:opacity-90',
            )}
          >
            {contentProtection ? (
              <ShieldCheck className="h-[12px] w-[12px] shrink-0" />
            ) : (
              <ShieldOff className="h-[12px] w-[12px] shrink-0" />
            )}
            <span className="whitespace-nowrap">{contentProtection ? '防共享隐身' : '未隐身'}</span>
          </button>
          {showMock ? <MockModeBadge compact label="演示" /> : null}
        </div>

        <div className="flex shrink-0 items-center gap-[3px]" style={NO_DRAG_REGION_STYLE}>
          {meetingState !== 'idle' ? (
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
              className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-white/85 hover:text-brand disabled:opacity-45 dark:hover:bg-subtle"
            >
              {explainingNow ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-brand dark:text-brand-hover" />
              ) : (
                <Zap className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
              )}
            </button>
          ) : null}

          {/* Collapse to Pill Capsule */}
          <button
            type="button"
            data-testid="floating-collapse-btn"
            style={NO_DRAG_REGION_STYLE}
            onClick={() => handleToggleCollapsed(true)}
            title="折叠为极简贴边胶囊"
            className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-secondary transition-colors hover:bg-white/85 hover:text-ink-primary dark:hover:bg-subtle"
          >
            <Minimize2 className="h-3.5 w-3.5" />
          </button>

          {/* Back to Main Window */}
          <button
            type="button"
            data-testid="floating-back-to-main-btn"
            style={NO_DRAG_REGION_STYLE}
            onClick={handleBackToMain}
            className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-white/85 hover:text-ink-primary dark:hover:bg-subtle"
            title="回到主窗口 (Alt+Shift+M)"
          >
            <ExternalLink className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Always-Visible Compact Mode + Segment Pager Sub-bar */}
      <div
        style={NO_DRAG_REGION_STYLE}
        className="flex shrink-0 items-center justify-between gap-2 px-[14px] pb-[6px]"
      >
        <div className="inline-flex items-center gap-[3px] rounded-full bg-white/55 p-[2px] backdrop-blur-sm dark:bg-surface/60">
          <button
            type="button"
            onClick={() => setDisplayMode('explain_only')}
            className={cn(
              'rounded-full px-[10px] py-[2.5px] text-[11px] font-semibold transition-colors',
              displayMode === 'explain_only'
                ? 'bg-white text-[#0F172A] shadow-[0_1px_3px_rgba(15,23,42,0.08)] dark:bg-surface dark:text-ink-primary'
                : 'text-[#64748B] hover:text-ink-primary',
            )}
          >
            人话解释
          </button>
          <button
            type="button"
            onClick={() => setDisplayMode('transcript_and_explain')}
            className={cn(
              'rounded-full px-[10px] py-[2.5px] text-[11px] font-medium transition-colors',
              displayMode === 'transcript_and_explain'
                ? 'bg-white text-[#0F172A] shadow-[0_1px_3px_rgba(15,23,42,0.08)] dark:bg-surface dark:text-ink-primary'
                : 'text-[#64748B] hover:text-ink-primary',
            )}
          >
            实时转写
          </button>
        </div>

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
              className="flex items-center gap-[5px] text-[11px] text-[#475569] dark:text-ink-secondary"
            >
              <button
                type="button"
                data-testid="floating-prev-card-btn"
                disabled={currentSingleIndex <= 0}
                onClick={() => setPinnedCardIndex(Math.max(0, currentSingleIndex - 1))}
                aria-label="上一张解释卡片"
                className="inline-flex h-[18px] w-[18px] items-center justify-center rounded-full bg-white/75 text-[#475569] transition-colors hover:bg-white disabled:opacity-35 dark:bg-surface"
              >
                <ChevronLeft className="h-3 w-3" />
              </button>
              <span className="tabular-nums-strict font-medium text-[#0F172A] dark:text-ink-primary">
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
                className="inline-flex h-[18px] w-[18px] items-center justify-center rounded-full bg-white/75 text-[#475569] transition-colors hover:bg-white disabled:opacity-35 dark:bg-surface"
              >
                <ChevronRight className="h-3 w-3" />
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
          <span className="tabular-nums-strict text-[11px] font-medium text-[#64748B]">
            共 {segments.length} 段
          </span>
        )}
      </div>

      {/* Inline Stop Confirmation Strip (never hijacks focus with main window) */}
      {stopConfirmOpen ? (
        <div
          data-testid="floating-stop-confirm-bar"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-status-danger/30 bg-status-danger/10 px-3 py-1.5 text-[11px]"
        >
          <span className="font-medium text-rose-800 dark:text-rose-200">
            确认结束当前会议？
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              data-testid="floating-stop-cancel-btn"
              onClick={() => setStopConfirmOpen(false)}
              className="rounded border border-hairline bg-surface px-2 py-0.5 text-ink-secondary hover:bg-subtle"
            >
              取消
            </button>
            <button
              type="button"
              data-testid="floating-stop-confirm-btn"
              onClick={handleConfirmInlineStop}
              className="rounded bg-status-danger px-2 py-0.5 font-semibold text-white hover:opacity-90"
            >
              确认结束
            </button>
          </div>
        </div>
      ) : null}

      {/* Single Compact Error / Disconnection Strip */}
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

      {/* Hover-Reveal Secondary Controls Toolbar (collapsed out of sight at rest to match Figma B) */}
      <div
        data-testid="floating-secondary-toolbar"
        data-controls-faded={controlsActive ? 'false' : 'true'}
        style={NO_DRAG_REGION_STYLE}
        onFocusCapture={() => setControlsActive(true)}
        onBlurCapture={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setControlsActive(false);
          }
        }}
        className={cn(
          'flex shrink-0 flex-wrap items-center justify-between gap-1.5 overflow-hidden bg-surface/90 px-3 text-[11px] transition-all duration-200',
          controlsActive
            ? 'max-h-28 border-b border-hairline py-1.5 opacity-100'
            : 'max-h-0 border-b-0 py-0 opacity-0',
        )}
      >
        {/* Content Mode: 仅看解释 vs 转写+解释 */}
        <div
          className="inline-flex rounded-md bg-subtle p-0.5"
          role="group"
          aria-label="悬浮窗显示模式"
        >
          <button
            type="button"
            data-testid="floating-mode-explain-only"
            onClick={() => setDisplayMode('explain_only')}
            className={cn(
              'rounded px-1.5 py-0.5 font-medium transition-colors',
              displayMode === 'explain_only'
                ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                : 'text-ink-secondary hover:text-ink-primary',
            )}
          >
            仅看解释
          </button>
          <button
            type="button"
            data-testid="floating-mode-both"
            onClick={() => setDisplayMode('transcript_and_explain')}
            className={cn(
              'rounded px-1.5 py-0.5 font-medium transition-colors',
              displayMode === 'transcript_and_explain'
                ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                : 'text-ink-secondary hover:text-ink-primary',
            )}
          >
            转写+解释
          </button>
        </div>

        {/* Layout Mode: 滚动流 vs 单卡专注 */}
        <div
          className="inline-flex rounded-md bg-subtle p-0.5"
          role="group"
          aria-label="悬浮窗卡片视图"
        >
          <button
            type="button"
            data-testid="floating-layout-stream"
            onClick={() => setCardLayoutMode('stream')}
            className={cn(
              'inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-medium transition-colors',
              cardLayoutMode === 'stream'
                ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                : 'text-ink-secondary hover:text-ink-primary',
            )}
            title="滚动流：按时间顺序查看全部解释"
          >
            <List className="h-3 w-3" />
            <span>滚动流</span>
          </button>
          <button
            type="button"
            data-testid="floating-layout-single"
            onClick={() => {
              setCardLayoutMode('single_card');
              setPinnedCardIndex(null);
            }}
            className={cn(
              'inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-medium transition-colors',
              cardLayoutMode === 'single_card'
                ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                : 'text-ink-secondary hover:text-ink-primary',
            )}
            title="单卡专注：支持翻看历史卡片"
          >
            <Layers className="h-3 w-3" />
            <span>单卡专注</span>
          </button>
        </div>

        {/* Verbosity Switcher */}
        <div
          className="inline-flex rounded-md bg-subtle p-0.5"
          role="group"
          aria-label="悬浮窗详略档位"
        >
          {VERBOSITY_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              data-testid={`floating-verbosity-${opt.value}`}
              onClick={() => handleVerbosityChange(opt.value)}
              className={cn(
                'rounded px-1.5 py-0.5 font-medium transition-colors',
                verbosity === opt.value
                  ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                  : 'text-ink-secondary hover:text-ink-primary',
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {/* Opacity Slider (50% ~ 100%) */}
        <label className="inline-flex items-center gap-1 text-ink-secondary">
          <span>透明</span>
          <input
            type="range"
            min={0.5}
            max={1.0}
            step={0.05}
            value={opacity}
            data-testid="floating-opacity-slider"
            aria-label="悬浮窗透明度"
            onChange={(e) => handleOpacityChange(Number(e.target.value))}
            className="h-1.5 w-12 cursor-pointer accent-brand"
          />
          <span
            data-testid="floating-opacity-value"
            className="tabular-nums-strict w-7 text-right font-mono text-[10px] text-ink-muted"
          >
            {Math.round(opacity * 100)}%
          </span>
        </label>
      </div>

      {/* Main Content Stream (dims gently when Quick-Ask drawer is open, matching Figma B State 3) */}
      <div
        className={cn(
          'relative flex-1 space-y-[8px] overflow-y-auto px-[12px] py-[4px] transition-opacity duration-200',
          askDrawerOpen ? 'opacity-50' : 'opacity-100',
        )}
      >
        {/* Optional Compact Transcript Stream when in transcript_and_explain mode */}
        {displayMode === 'transcript_and_explain' ? (
          <div
            data-testid="floating-transcript-section"
            className="rounded-xl border border-hairline bg-surface p-2.5 text-xs shadow-soft"
          >
            <div className="mb-1.5 flex items-center justify-between text-[11px] font-semibold text-ink-secondary">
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

        {/* Explanation Cards Stream */}
        <div
          data-testid="floating-explain-section"
          data-card-layout={cardLayoutMode}
          className="space-y-2.5"
        >
          {visibleSegments.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border-soft bg-surface/70 p-4 text-center text-xs text-ink-muted">
              {meetingState === 'idle'
                ? '准备就绪：按 Alt+Shift+R 或点击下方「开始」启动实时记录'
                : autoExplain
                  ? '正在聆听会议发言… 已开启自动解释，也可按 Alt+Shift+E 立即解释'
                  : '正在聆听会议发言… 人话解释默认暂停，点击上方闪电按钮或按 Alt+Shift+E 解读当前新增内容'}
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
                    className={cn(
                      'mc-card-enter text-xs',
                      cardLayoutMode === 'stream' &&
                        'rounded-[14px] border border-white/80 bg-white/40 p-[9px]',
                    )}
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
                            title={isBookmarked ? '取消标疑' : '标记为没听懂/重点 (Alt+Shift+B)'}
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
                  className={cn(
                    'mc-card-enter text-xs',
                    cardLayoutMode === 'stream' &&
                      'rounded-[14px] border border-white/80 bg-white/40 p-[9px]',
                  )}
                >
                  <div className="space-y-[7px] text-ink-primary">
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
                    {/* Sub-card 1: 他在说什么 */}
                    <div className="rounded-[12px] border border-white/95 bg-white/95 px-[12px] py-[9px] shadow-[0_2px_10px_rgba(15,23,42,0.04)] dark:border-border-soft dark:bg-surface">
                      <div className="mb-1 flex items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5 text-[11.5px] font-bold text-[#0F172A] dark:text-ink-primary">
                          <span className="inline-flex h-[16px] w-[16px] items-center justify-center rounded-[5px] bg-[#DBEAFE] text-[#2563EB]">
                            <MessageSquare className="h-[10px] w-[10px] shrink-0" />
                          </span>
                          <span>他在说什么</span>
                        </div>

                        <div className="flex items-center gap-1">
                          <span className="tabular-nums-strict rounded-full bg-[#F1F5F9] px-[6px] py-[1px] text-[10px] font-medium text-[#64748B] dark:bg-subtle">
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
                            <Loader2 className="h-3 w-3 animate-spin text-brand" />
                          ) : null}
                          <button
                            type="button"
                            data-testid={`floating-bookmark-${seg.segment_id}`}
                            aria-pressed={isBookmarked}
                            title={isBookmarked ? '取消标疑' : '标记为没听懂/重点 (Alt+Shift+B)'}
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
                      <div className="text-[13px] font-bold leading-[19px] text-[#0F172A] dark:text-ink-primary">
                        {exp?.sections.talk || (isStreaming ? '正在生成…' : '暂无')}
                      </div>
                    </div>

                    {verbosity !== 'concise' ? (
                      <>
                        {/* Sub-card 2: 业务逻辑 */}
                        {exp?.sections.logic ? (
                          <div className="rounded-[12px] border border-white/95 bg-white/95 px-[12px] py-[9px] shadow-[0_2px_10px_rgba(15,23,42,0.04)] dark:border-border-soft dark:bg-surface">
                            <div className="mb-1 flex items-center gap-1.5 text-[11.5px] font-bold text-[#0F172A] dark:text-ink-primary">
                              <span className="inline-flex h-[16px] w-[16px] items-center justify-center rounded-[5px] bg-[#E0F2FE] text-[#0284C7]">
                                <GitBranch className="h-[10px] w-[10px] shrink-0" />
                              </span>
                              <span>业务逻辑</span>
                            </div>
                            <div className="text-[12px] font-normal leading-[18px] text-[#334155] dark:text-ink-secondary">
                              <MarkdownChunkRenderer
                                content={exp.sections.logic}
                                className="text-[12px] leading-[18px] text-[#334155] dark:text-ink-secondary"
                              />
                            </div>
                          </div>
                        ) : null}

                        {/* Sub-card 3: 和以往需求的关系 & 引用溯源 */}
                        <div className="rounded-[12px] border border-white/95 bg-white/95 px-[12px] py-[9px] shadow-[0_2px_10px_rgba(15,23,42,0.04)] dark:border-border-soft dark:bg-surface">
                          <div className="mb-1 flex items-center gap-1.5 text-[11.5px] font-bold text-[#0F172A] dark:text-ink-primary">
                            <span className="inline-flex h-[16px] w-[16px] items-center justify-center rounded-[5px] bg-[#EDE9FE] text-[#7C3AED]">
                              <Link2 className="h-[10px] w-[10px] shrink-0" />
                            </span>
                            <span>和以往需求的关系</span>
                          </div>
                          <div className="text-[12px] leading-[18px] text-[#334155] dark:text-ink-primary">
                            {exp?.sections.relation || '知识库中未找到相关内容'}
                          </div>

                          {citations.length > 0 ? (
                            <div className="mt-2 space-y-2">
                              <div className="flex flex-wrap gap-1.5">
                                {citations.map((cit) => {
                                  const key = `${seg.segment_id}:${cit.chunk_id}`;
                                  const expanded = expandedCitationKey === key;
                                  return (
                                    <button
                                      key={`${cit.chunk_id}-${cit.citation_index}`}
                                      type="button"
                                      data-testid={`floating-citation-${seg.segment_id}-${cit.chunk_id}`}
                                      onClick={() =>
                                        setExpandedCitationKey(expanded ? null : key)
                                      }
                                      className={cn(
                                        'inline-flex max-w-full items-center gap-[5px] rounded-full border px-[9px] py-[3px] text-left text-[11.5px] font-medium leading-[16px] transition-colors',
                                        expanded
                                          ? 'border-brand bg-brand text-white'
                                          : 'xiaoqi-cite-pill hover:border-brand/40',
                                      )}
                                      title={`${cit.doc_name} · ${cit.heading_path}`}
                                    >
                                      <FileText className="h-[11.5px] w-[11.5px] shrink-0" />
                                      <span className="truncate">
                                        {cit.doc_name} · {cit.heading_path}
                                      </span>
                                    </button>
                                  );
                                })}
                              </div>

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
                                          onClick={() => handleOpenCitationInMain(cit)}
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

                    {/* Sub-card 4: 建议追问 */}
                    {exp?.sections.questions ? (
                      <div className="rounded-[12px] border border-[#DCE8FE] bg-white/95 px-[12px] py-[9px] shadow-[0_2px_10px_rgba(37,99,235,0.04)] dark:border-border-soft dark:bg-surface">
                        <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-bold text-[#0F172A] dark:text-ink-primary">
                          <span className="inline-flex h-[16px] w-[16px] items-center justify-center rounded-[5px] bg-[#DBEAFE] text-[#2563EB]">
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
                                  setQuickQuestion(qText);
                                  quickAskInputRef.current?.focus();
                                }}
                                className="inline-flex items-center rounded-full border border-[#DCE8FE] bg-[#EEF4FF] px-[9px] py-[3px] text-left text-[11px] font-medium leading-[16px] text-[#2563EB] transition-colors hover:border-[#93C5FD] hover:bg-[#DBEAFE] dark:border-border-soft dark:bg-brand-soft dark:text-brand-hover"
                              >
                                {qText}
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

      {/* Slide-up Inline Quick-Ask Drawer (Xiaoqi Screen 02 State 3) */}
      {askDrawerOpen ? (
        <div
          data-testid="floating-ask-drawer"
          className="flex max-h-[66%] min-h-[180px] shrink-0 flex-col rounded-t-[18px] border-t border-white/80 bg-white/95 shadow-[0px_-6px_24px_0px_rgba(31,36,41,0.1)] backdrop-blur-md dark:border-hairline dark:bg-surface"
        >
          <div className="flex justify-center pt-[8px] pb-1" aria-hidden="true">
            <span className="h-[4px] w-[40px] rounded-full bg-border-soft" />
          </div>
          <div className="flex shrink-0 items-center justify-between px-[16px] py-1">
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

          <div className="flex-1 space-y-[12px] overflow-y-auto px-[16px] py-2.5 text-xs">
            {qas.length === 0 ? (
              <div className="space-y-2 py-2 text-center text-[11.5px] text-ink-muted">
                <p>输入问题后回车，结合当前会议与知识库实时直答</p>
                <div className="flex flex-wrap justify-center gap-1.5">
                  {['和老逻辑有啥区别？', '开发要注意啥边界？'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setQuickQuestion(preset)}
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
                    <span className="mt-0.5 inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand dark:text-brand-hover">
                      <Sparkles className="h-[11px] w-[11px]" />
                    </span>
                    <div className="flex min-w-0 flex-1 flex-col items-start gap-[8px] text-[12.5px] leading-[19px] text-ink-primary">
                      {qa.answer_md ? (
                        <MarkdownChunkRenderer content={qa.answer_md} className="text-[12.5px] leading-[19px]" />
                      ) : (
                        <span className="inline-flex items-center gap-1 text-brand">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          <span>流式回答中…</span>
                        </span>
                      )}
                      {qa.citations && qa.citations.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {qa.citations.map((cit) => (
                            <span
                              key={`${qa.ask_id}-${cit.chunk_id}`}
                              className="xiaoqi-cite-pill inline-flex items-center gap-[5px] rounded-full px-[8px] py-[3px] text-[11px] font-medium leading-[15px]"
                            >
                              <FileText className="h-[11px] w-[11px] shrink-0" />
                              <span className="truncate">
                                {cit.doc_name} · {cit.heading_path}
                              </span>
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}

      {/* Pinned Bottom Quick-Ask Input Bar (Xiaoqi Screen 02 Frameless HUD Bottom Row) */}
      <div
        style={NO_DRAG_REGION_STYLE}
        className="flex shrink-0 items-center gap-[6px] px-[12px] pb-[11px] pt-[5px] transition-all"
      >
        <div
          className={cn(
            'flex min-w-0 flex-1 items-center gap-[5px] rounded-full border bg-white/95 py-[3.5px] pl-[10px] pr-[4px] shadow-[0_2px_8px_rgba(37,99,235,0.06)] transition-all dark:bg-surface',
            askDrawerOpen
              ? 'border-brand ring-2 ring-brand/15'
              : 'border-[#DCE5F2] dark:border-border-soft',
          )}
        >
          <Zap className="h-[12.5px] w-[12.5px] shrink-0 text-[#2563EB] dark:text-brand-hover" />
          <input
            ref={quickAskInputRef}
            type="text"
            data-testid="floating-quick-ask-input"
            value={quickQuestion}
            disabled={!isConnected || !meetingId}
            onFocus={() => setAskDrawerOpen(true)}
            onChange={(e) => setQuickQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void handleSubmitQuickAsk();
              }
            }}
            placeholder={
              !isConnected
                ? '连接恢复中…'
                : !meetingId
                  ? '开始后可追问…'
                  : askDrawerOpen
                    ? '继续追问...'
                    : '快问一句...'
            }
            className="min-w-0 flex-1 bg-transparent text-[12px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none disabled:opacity-50"
          />
          <button
            type="button"
            data-testid="floating-quick-ask-submit-btn"
            disabled={askingQuestion || !quickQuestion.trim() || !isConnected || !meetingId}
            onClick={() => void handleSubmitQuickAsk()}
            aria-label="发送快速追问"
            className="inline-flex h-[24px] w-[24px] shrink-0 items-center justify-center rounded-full bg-[#2563EB] text-white shadow-[0_2px_6px_rgba(37,99,235,0.28)] transition-colors hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-65"
          >
            {askingQuestion ? (
              <Loader2 className="h-[11.5px] w-[11.5px] animate-spin" />
            ) : (
              <Send className="h-[11.5px] w-[11.5px]" />
            )}
          </button>
        </div>

        <button
          type="button"
          data-testid="floating-toggle-listen-btn"
          style={NO_DRAG_REGION_STYLE}
          disabled={!isConnected}
          onClick={handleToggleListen}
          title={
            meetingState === 'idle'
              ? '开始实时记录'
              : meetingState === 'listening'
                ? '暂停记录'
                : '继续记录'
          }
          className={cn(
            'inline-flex h-[32px] shrink-0 items-center gap-1 rounded-full border px-[10px] text-[11.5px] font-semibold transition-colors disabled:opacity-45',
            meetingState === 'idle'
              ? 'border-[#2563EB] bg-[#2563EB] text-white hover:bg-[#1D4ED8]'
              : 'border-[#DCE5F2] bg-white/95 text-[#334155] hover:bg-white dark:border-border-soft dark:bg-surface dark:text-ink-primary',
          )}
        >
          {meetingState === 'idle' ? (
            <>
              <Play className="h-3 w-3 shrink-0" />
              <span>开始</span>
            </>
          ) : meetingState === 'listening' ? (
            <>
              <Pause className="h-3 w-3 shrink-0" />
              <span>暂停</span>
            </>
          ) : (
            <>
              <RotateCcw className="h-3 w-3 shrink-0" />
              <span>继续</span>
            </>
          )}
        </button>

        {meetingState !== 'idle' ? (
          <button
            type="button"
            data-testid="floating-stop-btn"
            style={NO_DRAG_REGION_STYLE}
            disabled={!isConnected}
            onClick={() => setStopConfirmOpen((v) => !v)}
            title="结束当前会议"
            className="inline-flex h-[32px] shrink-0 items-center gap-1 rounded-full border border-[#FECACA] bg-white/95 px-[10px] text-[11.5px] font-semibold text-[#EF4444] transition-colors hover:bg-[#FEF2F2] disabled:opacity-45 dark:bg-surface"
          >
            <Square className="h-2.5 w-2.5 shrink-0 fill-current" />
            <span>结束</span>
          </button>
        ) : null}
      </div>
    </div>
  );
}
