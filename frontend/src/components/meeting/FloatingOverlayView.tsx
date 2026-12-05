import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  GitBranch,
  GitMerge,
  HelpCircle,
  Layers,
  List,
  Loader2,
  Maximize2,
  MessageCircle,
  MessageSquare,
  Minus,
  Paperclip,
  Pause,
  Pin,
  Play,
  RotateCcw,
  Send,
  Shield,
  ShieldAlert,
  ShieldOff,
  Sparkles,
  Square,
  X,
  Zap,
} from 'lucide-react';
import { getCopilotBridge } from '../../services/bridgeClient';
import { useConnectionStore } from '../../stores/connectionStore';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  formatDurationMs,
  useMeetingStore,
} from '../../stores/meetingStore';
import { useSettingsStore } from '../../stores/settingsStore';
import type {
  CitationItem,
  ExplainVerbosity,
  WsTranscriptPartialPayload,
} from '../../types/contract';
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
  const updateExplain = useSettingsStore((s) => s.updateExplain);
  const saveSettings = useSettingsStore((s) => s.saveSettings);

  const {
    meetingId,
    hydratedMeetingId,
    meetingTitle,
    selectedKbIds,
    micEnabled,
    meetingState,
    elapsedMs,
    sourceMode,
    isMock,
    utterances,
    partialsByChannel,
    segments,
    qas,
    askingQuestion,
    lastError,
    bookmarkedSegmentIds,
    hydrateCurrentMeeting,
    triggerExplainNow,
    askQuestion,
    toggleBookmarkSegment,
    syncBookmarksFromStorage,
  } = useMeetingStore();

  const [displayMode, setDisplayMode] = useState<FloatingDisplayMode>('explain_only');
  const [cardLayoutMode, setCardLayoutMode] = useState<FloatingCardLayoutMode>('stream');
  const [opacity, setOpacity] = useState<number>(0.92);
  const [contentProtection, setContentProtection] = useState<boolean>(true);
  const [collapsed, setCollapsed] = useState<boolean>(false);
  const [controlsActive, setControlsActive] = useState<boolean>(false);
  const [stopConfirmOpen, setStopConfirmOpen] = useState<boolean>(false);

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

  const currentSingleIndex = useMemo(() => {
    if (segments.length === 0) {
      return 0;
    }
    if (pinnedCardIndex === null) {
      return segments.length - 1;
    }
    return Math.max(0, Math.min(pinnedCardIndex, segments.length - 1));
  }, [pinnedCardIndex, segments.length]);

  const unseenNewCount =
    cardLayoutMode === 'single_card' && pinnedCardIndex !== null
      ? Math.max(0, segments.length - 1 - currentSingleIndex)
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
        segments.length > 1 &&
        document.activeElement !== quickAskInputRef.current
      ) {
        if (e.key === 'ArrowLeft') {
          e.preventDefault();
          setPinnedCardIndex(Math.max(0, currentSingleIndex - 1));
        } else if (e.key === 'ArrowRight') {
          e.preventDefault();
          const next = currentSingleIndex + 1;
          setPinnedCardIndex(next >= segments.length - 1 ? null : next);
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [askDrawerOpen, stopConfirmOpen, cardLayoutMode, segments.length, currentSingleIndex]);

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
    try {
      if (meetingState === 'idle') {
        sendControl('start', {
          meeting_title: meetingTitle.trim() || undefined,
          mic_enabled: micEnabled,
          ...(selectedKbIds.length > 0 ? { kb_ids: selectedKbIds } : {}),
        });
      } else if (meetingState === 'listening') {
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
      sendControl('stop');
    } catch {
      // ignore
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
        ? segments[currentSingleIndex]
        : segments[segments.length - 1];
    try {
      await askQuestion(apiClient, q, {
        segmentId: currentSeg?.segment_id ?? null,
      });
    } catch {
      // surfaced via store
    }
  }, [quickQuestion, apiClient, meetingId, cardLayoutMode, segments, currentSingleIndex, askQuestion]);

  const activePartials = (['loopback', 'mic'] as const)
    .map((ch) => partialsByChannel[ch])
    .filter((item): item is WsTranscriptPartialPayload =>
      Boolean(item && item.text.trim()),
    );

  const visibleSegments =
    cardLayoutMode === 'single_card' && segments.length > 0
      ? [segments[currentSingleIndex]]
      : segments;

  const isConnected = wsState === 'connected';
  const showMock = isMock || sourceMode === 'mock';

  // Collapsed 260×44 compact frosted capsule view
  if (collapsed) {
    const latestSeg = segments[segments.length - 1];
    return (
      <div
        data-testid="floating-collapsed-capsule"
        style={DRAG_REGION_STYLE}
        className="mc-glass-hud flex h-full min-h-[42px] w-full items-center justify-between gap-2 rounded-full border border-border-soft px-3.5 text-xs text-ink-primary shadow-hud"
      >
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={cn(
              'h-2 w-2 shrink-0 rounded-full',
              meetingState === 'listening'
                ? 'bg-status-danger animate-pulse'
                : meetingState === 'paused'
                  ? 'bg-status-warning'
                  : 'bg-ink-muted',
            )}
          />
          <span className="tabular-nums-strict font-mono text-[11px] font-semibold">
            {formatDurationMs(elapsedMs)}
          </span>
          {meetingState === 'listening' ? (
            <span className="inline-flex h-3.5 items-center gap-[2px]" aria-hidden="true">
              <span className="h-1.5 w-[2px] rounded-full bg-brand/70" />
              <span className="h-3 w-[2px] rounded-full bg-brand" />
              <span className="h-2 w-[2px] rounded-full bg-brand/80" />
            </span>
          ) : null}
          <span className="h-3.5 w-px bg-hairline" aria-hidden="true" />
          <span
            className={cn(
              'inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium',
              contentProtection
                ? 'bg-status-success/10 text-status-success'
                : 'bg-status-warning/10 text-status-warning',
            )}
          >
            {contentProtection ? (
              <Shield className="h-3 w-3 shrink-0" />
            ) : (
              <ShieldOff className="h-3 w-3 shrink-0" />
            )}
            <span className="truncate">{contentProtection ? '隐身中' : '未隐身'}</span>
          </span>
          {latestSeg ? (
            <span className="truncate text-[11px] text-ink-muted">
              #{latestSeg.seq_num}
            </span>
          ) : null}
        </div>
        <button
          type="button"
          data-testid="floating-expand-btn"
          style={NO_DRAG_REGION_STYLE}
          onClick={() => handleToggleCollapsed(false)}
          className="inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-brand px-2.5 text-[11px] font-medium text-white transition-colors hover:bg-brand-hover"
        >
          <Maximize2 className="h-3 w-3" />
          <span>展开</span>
        </button>
      </div>
    );
  }

  return (
    <div
      data-testid="floating-overlay-view"
      className="@container mc-glass-hud relative flex h-full min-h-[320px] w-full flex-col overflow-hidden rounded-2xl border border-border-soft text-ink-primary shadow-hud"
      onMouseEnter={() => setControlsActive(true)}
      onMouseLeave={() => setControlsActive(false)}
    >
      {/* Compact 36px Frameless Drag Header */}
      <header
        data-testid="floating-drag-header"
        style={DRAG_REGION_STYLE}
        className={cn(
          'flex h-9 shrink-0 items-center justify-between gap-1.5 border-b border-hairline px-2.5',
          !isConnected ? 'bg-status-danger/10' : 'bg-surface/95',
        )}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          {/* Screen-share protection shield toggle */}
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
              'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md transition-colors',
              contentProtection
                ? 'text-status-success hover:bg-status-success/10'
                : 'text-status-warning hover:bg-status-warning/15',
            )}
          >
            {contentProtection ? (
              <Shield className="h-3.5 w-3.5" />
            ) : (
              <ShieldOff className="h-3.5 w-3.5" />
            )}
          </button>

          <Sparkles className="hidden h-3.5 w-3.5 shrink-0 text-brand @[440px]:inline dark:text-brand-hover" />
          <span className="hidden truncate text-xs font-semibold tracking-tight text-ink-primary @[440px]:inline">
            Copilot
          </span>
          <span
            data-testid="floating-timer"
            className={cn(
              'tabular-nums-strict rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium',
              meetingState === 'listening'
                ? 'text-status-success'
                : meetingState === 'paused'
                  ? 'text-status-warning'
                  : 'text-ink-muted',
            )}
          >
            {formatDurationMs(elapsedMs)}
          </span>
          {showMock ? <MockModeBadge compact label="演示" /> : null}
        </div>

        <div className="flex shrink-0 items-center gap-1" style={NO_DRAG_REGION_STYLE}>
          {meetingState !== 'idle' ? (
            <button
              type="button"
              data-testid="floating-explain-now-btn"
              style={NO_DRAG_REGION_STYLE}
              disabled={!isConnected}
              onClick={() => void triggerExplainNow(apiClient, sendControl).catch(() => undefined)}
              title="立即解释当前段 (Alt+Shift+E)"
              className="inline-flex h-6 items-center gap-0.5 rounded-md border border-hairline bg-surface px-1.5 text-[11px] font-medium text-ink-secondary hover:bg-subtle hover:text-ink-primary disabled:opacity-50"
            >
              <Zap className="h-3 w-3 text-brand dark:text-brand-hover" />
              <span className="hidden @[440px]:inline">解释</span>
            </button>
          ) : null}

          {/* Start / Pause / Resume */}
          <button
            type="button"
            data-testid="floating-toggle-listen-btn"
            style={NO_DRAG_REGION_STYLE}
            disabled={!isConnected}
            onClick={handleToggleListen}
            className="inline-flex h-6 items-center gap-1 rounded-md bg-brand px-2 text-[11px] font-semibold text-white transition-colors hover:bg-brand-hover disabled:opacity-50"
          >
            {meetingState === 'idle' ? (
              <>
                <Play className="h-3 w-3" />
                <span>开始</span>
              </>
            ) : meetingState === 'listening' ? (
              <>
                <Pause className="h-3 w-3" />
                <span>暂停</span>
              </>
            ) : (
              <>
                <RotateCcw className="h-3 w-3" />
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
              className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-status-danger/40 bg-surface text-status-danger hover:bg-status-danger hover:text-white disabled:opacity-50"
            >
              <Square className="h-2.5 w-2.5 fill-current" />
            </button>
          ) : null}

          {/* Collapse to 260×44 Capsule */}
          <button
            type="button"
            data-testid="floating-collapse-btn"
            style={NO_DRAG_REGION_STYLE}
            onClick={() => handleToggleCollapsed(true)}
            title="折叠为极简贴边胶囊"
            className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-hairline bg-surface text-ink-secondary hover:bg-subtle hover:text-ink-primary"
          >
            <Minus className="h-3 w-3" />
          </button>

          {/* Back to Main Window */}
          <button
            type="button"
            data-testid="floating-back-to-main-btn"
            style={NO_DRAG_REGION_STYLE}
            onClick={handleBackToMain}
            className="inline-flex h-6 items-center gap-1 rounded-md border border-border-soft bg-surface px-1.5 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary"
            title="回到主窗口 (Alt+Shift+M)"
          >
            <ExternalLink className="h-3 w-3" />
            <span className="hidden @[440px]:inline">回到主窗口</span>
          </button>
        </div>
      </header>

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

      {/* Auto-Fade Secondary Controls Toolbar */}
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
          'flex shrink-0 flex-wrap items-center justify-between gap-1.5 border-b border-hairline bg-surface/85 px-2.5 py-1.5 text-[11px] transition-opacity duration-200',
          controlsActive ? 'opacity-100' : 'opacity-45 hover:opacity-100 focus-within:opacity-100',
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

      {/* Main Content Stream */}
      <div className="relative flex-1 space-y-2.5 overflow-y-auto p-2.5 @[440px]:p-3.5">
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
          {/* Interactive Single-Card History Pager (M8-FE-004) */}
          {cardLayoutMode === 'single_card' && segments.length > 0 ? (
            <div
              data-testid="floating-single-card-indicator"
              className="flex items-center justify-between gap-2 rounded-lg border border-hairline bg-surface/90 px-2 py-1 text-[11px] text-ink-secondary"
            >
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  data-testid="floating-prev-card-btn"
                  disabled={currentSingleIndex <= 0}
                  onClick={() => setPinnedCardIndex(Math.max(0, currentSingleIndex - 1))}
                  aria-label="上一张解释卡片"
                  className="inline-flex h-5 w-5 items-center justify-center rounded border border-hairline bg-surface hover:bg-subtle disabled:opacity-35"
                >
                  <ChevronLeft className="h-3 w-3" />
                </button>
                <span className="tabular-nums-strict px-1 font-mono font-medium text-ink-primary">
                  第 {currentSingleIndex + 1} / {segments.length} 段
                </span>
                <button
                  type="button"
                  data-testid="floating-next-card-btn"
                  disabled={currentSingleIndex >= segments.length - 1}
                  onClick={() => {
                    const next = currentSingleIndex + 1;
                    setPinnedCardIndex(next >= segments.length - 1 ? null : next);
                  }}
                  aria-label="下一张解释卡片"
                  className="inline-flex h-5 w-5 items-center justify-center rounded border border-hairline bg-surface hover:bg-subtle disabled:opacity-35"
                >
                  <ChevronRight className="h-3 w-3" />
                </button>
              </div>

              {unseenNewCount > 0 ? (
                <button
                  type="button"
                  data-testid="floating-jump-latest-btn"
                  onClick={() => setPinnedCardIndex(null)}
                  className="inline-flex items-center gap-1 rounded-full bg-brand px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-brand-hover"
                >
                  <ArrowDown className="h-2.5 w-2.5" />
                  <span>+{unseenNewCount}新 · 回最新</span>
                </button>
              ) : (
                <span className="text-[10px] text-ink-muted">已同步最新</span>
              )}
            </div>
          ) : null}

          {visibleSegments.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border-soft bg-surface/70 p-4 text-center text-xs text-ink-muted">
              {meetingState === 'idle'
                ? '准备就绪：按 Alt+Shift+R 或点击右上「开始」启动实时记录'
                : '正在聆听会议发言… 对方发言成段后将自动输出人话解释，也可按 Alt+Shift+E 立即解释'}
            </div>
          ) : (
            visibleSegments.map((seg) => {
              const exp = seg.explanation;
              const isStreaming =
                seg.status === 'streaming' || seg.status === 'pending';
              const isBookmarked = Boolean(bookmarkedSegmentIds[seg.segment_id]);
              const citations = exp?.citations ?? [];

              return (
                <article
                  key={seg.segment_id}
                  data-testid={`floating-segment-${seg.segment_id}`}
                  className="rounded-xl border border-hairline bg-surface p-2.5 text-xs shadow-soft @[440px]:p-3.5"
                >
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 border-b border-hairline pb-1.5">
                    <div className="flex items-center gap-1.5">
                      <span className="tabular-nums-strict rounded bg-brand-soft px-1.5 py-0.5 font-mono text-[10px] font-semibold text-brand dark:text-brand-hover">
                        #{seg.seq_num}
                      </span>
                      <span className="font-semibold text-ink-primary">
                        {seg.speaker_name}
                      </span>
                    </div>

                    <div className="flex items-center gap-1">
                      {seg.is_merged ? (
                        <Badge variant="brand" size="sm" shape="pill">
                          <GitMerge className="h-2.5 w-2.5" />
                          <span>合并解释</span>
                        </Badge>
                      ) : null}
                      {exp?.used_fallback ? (
                        <Badge variant="warning" size="sm" shape="pill">
                          <ShieldAlert className="h-2.5 w-2.5" />
                          <span>备用模型</span>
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
                          'inline-flex h-5 items-center gap-0.5 rounded border px-1 text-[10px] font-medium transition-colors',
                          isBookmarked
                            ? 'border-status-warning/50 bg-status-warning/15 text-amber-800 dark:text-amber-200'
                            : 'border-hairline bg-surface text-ink-muted hover:bg-subtle hover:text-ink-primary',
                        )}
                      >
                        <Pin className="h-2.5 w-2.5" />
                        {isBookmarked ? <span>已标疑</span> : null}
                      </button>
                    </div>
                  </div>

                  <div className="space-y-2.5 text-ink-primary">
                    <div className="space-y-1">
                      <div className="flex items-center gap-1.5 font-semibold text-brand dark:text-brand-hover">
                        <MessageCircle className="h-3.5 w-3.5 shrink-0" />
                        <span>他在说什么</span>
                      </div>
                      <div className="text-[13px] leading-relaxed text-ink-primary">
                        {exp?.sections.talk || (isStreaming ? '正在生成…' : '暂无')}
                      </div>
                    </div>

                    {verbosity !== 'concise' ? (
                      <>
                        <div className="space-y-1">
                          <div className="flex items-center gap-1.5 font-semibold text-ink-primary">
                            <GitBranch className="h-3.5 w-3.5 shrink-0 text-ink-secondary" />
                            <span>业务逻辑</span>
                          </div>
                          <div className="text-[12.5px] leading-relaxed text-ink-secondary">
                            <MarkdownChunkRenderer
                              content={exp?.sections.logic || '（暂无）'}
                              className="text-[12.5px]"
                            />
                          </div>
                        </div>
                        <div className="rounded-lg border-l-[3px] border-brand bg-callout px-3 py-2.5">
                          <div className="flex items-center gap-1.5 font-semibold text-brand dark:text-brand-hover">
                            <BookOpen className="h-3.5 w-3.5 shrink-0" />
                            <span>和以往需求的关系</span>
                          </div>
                          <div className="mt-1 text-[12.5px] leading-relaxed text-ink-primary">
                            {exp?.sections.relation || '知识库中未找到相关内容'}
                          </div>

                          {/* Inline PRD Citation Capsules (never steals focus on click) */}
                          {citations.length > 0 ? (
                            <div className="mt-2 space-y-1.5">
                              <div className="flex flex-wrap gap-1">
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
                                        'inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-0.5 text-left text-[11px] font-medium transition-colors',
                                        expanded
                                          ? 'border-brand bg-brand text-white'
                                          : 'border-callout-border bg-brand-soft/80 text-brand hover:bg-brand-soft dark:text-brand-hover',
                                      )}
                                      title={`${cit.doc_name} › ${cit.heading_path}`}
                                    >
                                      <Paperclip className="h-2.5 w-2.5 shrink-0" />
                                      <span className="truncate">
                                        {cit.doc_name} › {cit.heading_path}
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
                                    className="rounded-lg border border-callout-border bg-surface p-2.5 text-[11.5px] leading-relaxed text-ink-secondary shadow-soft"
                                  >
                                    <div className="line-clamp-4 text-ink-primary">
                                      {cit.snippet || '（命中分块暂无预览文本）'}
                                    </div>
                                    <div className="mt-1.5 flex items-center justify-between border-t border-hairline pt-1.5 text-[10.5px]">
                                      <span className="truncate text-ink-muted">
                                        {cit.doc_name} {cit.version ? `· ${cit.version}` : ''}
                                      </span>
                                      <button
                                        type="button"
                                        data-testid={`floating-open-main-citation-${cit.chunk_id}`}
                                        onClick={() => handleOpenCitationInMain(cit)}
                                        className="inline-flex shrink-0 items-center gap-0.5 font-medium text-brand hover:underline dark:text-brand-hover"
                                      >
                                        <span>在主窗看全文</span>
                                        <ExternalLink className="h-2.5 w-2.5" />
                                      </button>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          ) : null}
                        </div>
                      </>
                    ) : null}

                    <div className="space-y-1 border-t border-hairline/70 pt-2">
                      <div className="flex items-center gap-1.5 font-semibold text-ink-primary">
                        <HelpCircle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
                        <span>你可以问</span>
                      </div>
                      <div className="text-[12.5px] leading-relaxed text-ink-secondary">
                        <MarkdownChunkRenderer
                          content={exp?.sections.questions || '（暂无）'}
                          className="text-[12.5px] text-ink-secondary"
                        />
                      </div>
                    </div>
                  </div>
                </article>
              );
            })
          )}
        </div>
      </div>

      {/* Slide-up Inline Quick-Ask Drawer (M8-FE-004 + Wave 13 Sheet Grab Handle) */}
      {askDrawerOpen ? (
        <div
          data-testid="floating-ask-drawer"
          className="flex max-h-[58%] min-h-[160px] shrink-0 flex-col rounded-t-2xl border-t border-callout-border bg-surface shadow-modal"
        >
          <div className="flex justify-center pt-2 pb-0.5" aria-hidden="true">
            <span className="h-1 w-10 rounded-full bg-border-soft" />
          </div>
          <div className="flex shrink-0 items-center justify-between border-b border-hairline px-3.5 py-1.5 text-[11px]">
            <span className="inline-flex items-center gap-1 font-semibold text-brand dark:text-brand-hover">
              <MessageSquare className="h-3 w-3" />
              <span>快速追问 ({qas.length})</span>
            </span>
            <button
              type="button"
              data-testid="floating-close-ask-drawer-btn"
              onClick={() => setAskDrawerOpen(false)}
              aria-label="收起追问抽屉"
              className="rounded p-0.5 text-ink-muted hover:bg-subtle hover:text-ink-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="flex-1 space-y-2 overflow-y-auto p-2.5 text-xs">
            {qas.length === 0 ? (
              <div className="space-y-2 py-2 text-center text-[11px] text-ink-muted">
                <p>输入问题后回车，结合当前会议与知识库实时解答</p>
                <div className="flex flex-wrap justify-center gap-1">
                  {['和老逻辑有啥区别？', '开发要注意啥边界？'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setQuickQuestion(preset)}
                      className="rounded-full border border-brand/25 bg-brand-soft/60 px-2 py-0.5 text-[10px] font-medium text-brand hover:bg-brand-soft dark:text-brand-hover"
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              qas.slice(-3).map((qa) => (
                <div
                  key={qa.ask_id}
                  className="space-y-1 rounded-lg border border-hairline bg-subtle/45 p-2"
                >
                  <div className="font-semibold text-ink-primary">Q: {qa.question}</div>
                  <div className="text-[11px] leading-relaxed text-ink-secondary">
                    {qa.answer_md ? (
                      <MarkdownChunkRenderer content={qa.answer_md} className="text-[11px]" />
                    ) : (
                      <span className="inline-flex items-center gap-1 text-brand">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        <span>流式回答中…</span>
                      </span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}

      {/* Pinned Bottom Quick-Ask Input Bar (36px) */}
      <div
        style={NO_DRAG_REGION_STYLE}
        className="flex h-9 shrink-0 items-center gap-1.5 border-t border-hairline bg-surface px-2.5"
      >
        <MessageSquare className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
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
              ? '实时连接恢复中…'
              : !meetingId
                ? '开始会议后可在此快速追问…'
                : '快速追问当前段… (Alt+Shift+Q)'
          }
          className="h-7 min-w-0 flex-1 bg-transparent text-xs text-ink-primary placeholder:text-ink-muted focus:outline-none disabled:opacity-50"
        />
        <button
          type="button"
          data-testid="floating-quick-ask-submit-btn"
          disabled={askingQuestion || !quickQuestion.trim() || !isConnected || !meetingId}
          onClick={() => void handleSubmitQuickAsk()}
          aria-label="发送快速追问"
          className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-brand text-white hover:bg-brand-hover disabled:opacity-40"
        >
          {askingQuestion ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Send className="h-3 w-3" />
          )}
        </button>
      </div>
    </div>
  );
}
