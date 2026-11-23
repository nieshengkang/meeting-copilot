import { useEffect, useState, type CSSProperties } from 'react';
import {
  ExternalLink,
  GitMerge,
  Layers,
  List,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { getCopilotBridge } from '../../services/bridgeClient';
import { useConnectionStore } from '../../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../../stores/meetingStore';
import { useSettingsStore } from '../../stores/settingsStore';
import type { ExplainVerbosity, WsTranscriptPartialPayload } from '../../types/contract';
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
    meetingState,
    elapsedMs,
    sourceMode,
    isMock,
    utterances,
    partialsByChannel,
    segments,
    hydrateCurrentMeeting,
  } = useMeetingStore();

  const [displayMode, setDisplayMode] = useState<FloatingDisplayMode>('explain_only');
  const [cardLayoutMode, setCardLayoutMode] = useState<FloatingCardLayoutMode>('stream');
  const [opacity, setOpacity] = useState<number>(0.92);
  const [controlsActive, setControlsActive] = useState<boolean>(false);

  useEffect(() => {
    const bridge = getCopilotBridge();
    if (bridge?.getFloatingWindowState) {
      void bridge
        .getFloatingWindowState()
        .then((state) => {
          if (state && typeof state.opacity === 'number') {
            setOpacity(state.opacity);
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

  const handleOpacityChange = (nextRaw: number) => {
    const clamped = Math.min(1.0, Math.max(0.5, Number(nextRaw.toFixed(2))));
    setOpacity(clamped);
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge.setFloatingWindowOptions({ opacity: clamped }).catch(() => undefined);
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
        sendControl('start');
      } else if (meetingState === 'listening') {
        sendControl('pause');
      } else if (meetingState === 'paused') {
        sendControl('resume');
      }
    } catch {
      // ignore if WS not connected
    }
  };

  const handleBackToMain = () => {
    const bridge = getCopilotBridge();
    if (bridge?.setFloatingWindowOptions) {
      void bridge.setFloatingWindowOptions({ open: false }).catch(() => undefined);
    } else if (bridge?.toggleFloatingWindow) {
      void bridge.toggleFloatingWindow().catch(() => undefined);
    }
    onBackToMain?.();
  };

  const activePartials = (['loopback', 'mic'] as const)
    .map((ch) => partialsByChannel[ch])
    .filter((item): item is WsTranscriptPartialPayload =>
      Boolean(item && item.text.trim()),
    );

  const visibleSegments =
    cardLayoutMode === 'single_card' && segments.length > 0
      ? [segments[segments.length - 1]]
      : segments;

  const isConnected = wsState === 'connected';
  const showMock = isMock || sourceMode === 'mock';

  return (
    <div
      data-testid="floating-overlay-view"
      className="flex h-full min-h-[360px] w-full flex-col overflow-hidden border border-hairline bg-canvas/95 text-ink-primary"
    >
      {/* Compact 36px Frameless Drag Header */}
      <header
        data-testid="floating-drag-header"
        style={DRAG_REGION_STYLE}
        onMouseEnter={() => setControlsActive(true)}
        onMouseLeave={() => setControlsActive(false)}
        className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-hairline bg-surface/95 px-3"
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <Sparkles className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
          <span className="truncate text-xs font-semibold tracking-tight text-ink-primary">
            Copilot 悬浮窗
          </span>
          <span
            data-testid="floating-timer"
            className="tabular-nums-strict rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium text-status-success"
          >
            {formatDurationMs(elapsedMs)}
          </span>
          {showMock ? <MockModeBadge compact label="演示" /> : null}
        </div>

        <div className="flex shrink-0 items-center gap-1.5" style={NO_DRAG_REGION_STYLE}>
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

          {/* Back to Main Window */}
          <button
            type="button"
            data-testid="floating-back-to-main-btn"
            style={NO_DRAG_REGION_STYLE}
            onClick={handleBackToMain}
            className="inline-flex h-6 items-center gap-1 rounded-md border border-border-soft bg-surface px-2 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary"
            title="回到主窗口 (Ctrl+Shift+M)"
          >
            <ExternalLink className="h-3 w-3" />
            <span>回到主窗口</span>
          </button>
        </div>
      </header>

      {/* Auto-Fade Secondary Controls Toolbar */}
      <div
        data-testid="floating-secondary-toolbar"
        data-controls-faded={controlsActive ? 'false' : 'true'}
        style={NO_DRAG_REGION_STYLE}
        onMouseEnter={() => setControlsActive(true)}
        onMouseLeave={() => setControlsActive(false)}
        onFocusCapture={() => setControlsActive(true)}
        onBlurCapture={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setControlsActive(false);
          }
        }}
        className={cn(
          'flex shrink-0 flex-wrap items-center justify-between gap-1.5 border-b border-hairline bg-surface/85 px-3 py-1.5 text-[11px] transition-opacity duration-200',
          controlsActive ? 'opacity-100' : 'opacity-45 hover:opacity-100 focus-within:opacity-100',
        )}
      >
        {/* Content Mode: 仅看解释 (default) vs 转写+解释 */}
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

        {/* Layout Mode: 滚动流 vs 最新单卡专注 */}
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
            onClick={() => setCardLayoutMode('single_card')}
            className={cn(
              'inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-medium transition-colors',
              cardLayoutMode === 'single_card'
                ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                : 'text-ink-secondary hover:text-ink-primary',
            )}
            title="单卡专注：仅显示最新一段人话解释"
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
            className="h-1.5 w-14 cursor-pointer accent-brand"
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
      <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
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
          {cardLayoutMode === 'single_card' && segments.length > 0 ? (
            <div
              data-testid="floating-single-card-indicator"
              className="flex items-center justify-between px-1 text-[11px] text-ink-muted"
            >
              <span>单卡专注模式 · 展示最新解释</span>
              <span className="tabular-nums-strict font-mono">
                第 {segments.length} / {segments.length} 段
              </span>
            </div>
          ) : null}

          {visibleSegments.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border-soft bg-surface/70 p-4 text-center text-xs text-ink-muted">
              等待发言成段生成人话解释…
            </div>
          ) : (
            visibleSegments.map((seg) => {
              const exp = seg.explanation;
              const isStreaming =
                seg.status === 'streaming' || seg.status === 'pending';

              return (
                <article
                  key={seg.segment_id}
                  data-testid={`floating-segment-${seg.segment_id}`}
                  className="rounded-xl border border-hairline bg-surface p-3 text-xs shadow-soft"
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
                    </div>
                  </div>

                  <div className="space-y-2 text-ink-primary">
                    <div className="rounded-lg bg-subtle/50 p-2">
                      <div className="font-semibold text-brand dark:text-brand-hover">
                        🗣 他在说什么
                      </div>
                      <div className="mt-0.5 leading-relaxed text-ink-primary">
                        {exp?.sections.talk || (isStreaming ? '正在生成…' : '暂无')}
                      </div>
                    </div>

                    {verbosity !== 'concise' ? (
                      <>
                        <div className="rounded-lg bg-subtle/50 p-2">
                          <div className="font-semibold text-ink-primary">🧩 业务逻辑</div>
                          <div className="mt-0.5 leading-relaxed text-ink-secondary">
                            <MarkdownChunkRenderer
                              content={exp?.sections.logic || '（暂无）'}
                              className="text-xs"
                            />
                          </div>
                        </div>
                        <div className="rounded-lg bg-brand-soft/45 p-2">
                          <div className="font-semibold text-brand dark:text-brand-hover">
                            📚 和以往需求的关系
                          </div>
                          <div className="mt-0.5 leading-relaxed text-ink-primary">
                            {exp?.sections.relation || '知识库中未找到相关内容'}
                          </div>
                        </div>
                      </>
                    ) : null}

                    <div className="rounded-lg border-l-2 border-status-warning/60 bg-status-warning/5 p-2">
                      <div className="font-semibold text-amber-800 dark:text-amber-300">
                        ❓ 你可以问
                      </div>
                      <div className="mt-0.5 leading-relaxed text-ink-primary">
                        <MarkdownChunkRenderer
                          content={exp?.sections.questions || '（暂无）'}
                          className="text-xs text-ink-primary"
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
    </div>
  );
}
