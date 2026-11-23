import { useEffect, useState, type CSSProperties } from 'react';
import {
  ExternalLink,
  GitMerge,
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

export type FloatingDisplayMode = 'explain_only' | 'transcript_and_explain';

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
  const [opacity, setOpacity] = useState<number>(0.92);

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

  const isConnected = wsState === 'connected';
  const showMock = isMock || sourceMode === 'mock';

  return (
    <div
      data-testid="floating-overlay-view"
      className="flex h-full min-h-[360px] w-full flex-col overflow-hidden bg-slate-900/95 text-slate-100"
    >
      {/* Top Frameless Header & Controls */}
      <header
        data-testid="floating-drag-header"
        style={DRAG_REGION_STYLE}
        className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/80 bg-slate-950/90 px-3 py-2"
      >
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-indigo-400" />
          <span className="text-xs font-bold tracking-tight text-white">
            Copilot 悬浮窗
          </span>
          <span
            data-testid="floating-timer"
            className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-emerald-400"
          >
            {formatDurationMs(elapsedMs)}
          </span>
          {showMock ? (
            <MockModeBadge compact label="模拟模式" />
          ) : null}
        </div>

        <div className="flex items-center gap-1.5" style={NO_DRAG_REGION_STYLE}>
          {/* Start / Pause / Resume */}
          <button
            type="button"
            data-testid="floating-toggle-listen-btn"
            style={NO_DRAG_REGION_STYLE}
            disabled={!isConnected}
            onClick={handleToggleListen}
            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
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
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-700"
            title="回到主窗口 (Ctrl+Shift+M)"
          >
            <ExternalLink className="h-3 w-3" />
            <span>回到主窗口</span>
          </button>
        </div>
      </header>

      {/* Secondary Toolbar: Mode Switcher, Verbosity, Opacity Slider */}
      <div
        style={NO_DRAG_REGION_STYLE}
        className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900 px-3 py-1.5 text-[11px]"
      >
        {/* Mode Switcher: 仅看解释 (default) vs 转写+解释 */}
        <div
          className="inline-flex rounded-md border border-slate-700 bg-slate-800 p-0.5"
          role="group"
          aria-label="悬浮窗显示模式"
        >
          <button
            type="button"
            data-testid="floating-mode-explain-only"
            onClick={() => setDisplayMode('explain_only')}
            className={`rounded px-2 py-0.5 font-medium transition-colors ${
              displayMode === 'explain_only'
                ? 'bg-indigo-600 text-white'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            仅看解释
          </button>
          <button
            type="button"
            data-testid="floating-mode-both"
            onClick={() => setDisplayMode('transcript_and_explain')}
            className={`rounded px-2 py-0.5 font-medium transition-colors ${
              displayMode === 'transcript_and_explain'
                ? 'bg-indigo-600 text-white'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            转写+解释
          </button>
        </div>

        {/* Verbosity Switcher */}
        <div
          className="inline-flex rounded-md border border-slate-700 bg-slate-800 p-0.5"
          role="group"
          aria-label="悬浮窗详略档位"
        >
          {VERBOSITY_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              data-testid={`floating-verbosity-${opt.value}`}
              onClick={() => handleVerbosityChange(opt.value)}
              className={`rounded px-1.5 py-0.5 font-medium ${
                verbosity === opt.value
                  ? 'bg-indigo-600 text-white'
                  : 'text-slate-300 hover:text-white'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        {/* Opacity Slider (50% ~ 100%) */}
        <label className="inline-flex items-center gap-1.5 text-slate-300">
          <span>透明度</span>
          <input
            type="range"
            min={0.5}
            max={1.0}
            step={0.05}
            value={opacity}
            data-testid="floating-opacity-slider"
            aria-label="悬浮窗透明度"
            onChange={(e) => handleOpacityChange(Number(e.target.value))}
            className="h-1.5 w-16 cursor-pointer accent-indigo-500"
          />
          <span
            data-testid="floating-opacity-value"
            className="w-8 text-right font-mono text-[10px] text-slate-400"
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
            className="rounded-lg border border-slate-700/80 bg-slate-800/70 p-2.5 text-xs"
          >
            <div className="mb-1.5 text-[11px] font-bold text-slate-300">
              实时转写 ({utterances.length})
            </div>
            {utterances.length === 0 && activePartials.length === 0 ? (
              <div className="text-[11px] italic text-slate-500">暂无实时转写…</div>
            ) : (
              <div className="max-h-28 space-y-1 overflow-y-auto">
                {utterances.slice(-4).map((u) => (
                  <div key={u.utterance_id} className="leading-snug text-slate-200">
                    <span className="font-mono text-[10px] text-slate-400">
                      [{formatDurationMs(u.start_ms)}]
                    </span>{' '}
                    <span className="font-semibold text-indigo-300">
                      {u.speaker_name}：
                    </span>
                    <span>{u.text}</span>
                  </div>
                ))}
                {activePartials.map((p) => (
                  <div
                    key={`float-partial-${p.channel}`}
                    className="italic text-slate-400"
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
        <div data-testid="floating-explain-section" className="space-y-2.5">
          {segments.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-700 bg-slate-800/40 p-4 text-center text-xs text-slate-400">
              等待发言成段生成人话解释…
            </div>
          ) : (
            segments.map((seg) => {
              const exp = seg.explanation;
              const isStreaming =
                seg.status === 'streaming' || seg.status === 'pending';

              return (
                <article
                  key={seg.segment_id}
                  data-testid={`floating-segment-${seg.segment_id}`}
                  className="rounded-lg border border-slate-700 bg-slate-800/90 p-2.5 text-xs shadow-sm"
                >
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-700/70 pb-1.5">
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-300">
                        #{seg.seq_num}
                      </span>
                      <span className="font-semibold text-slate-200">
                        {seg.speaker_name}
                      </span>
                    </div>

                    <div className="flex items-center gap-1">
                      {seg.is_merged ? (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-purple-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-purple-200">
                          <GitMerge className="h-2.5 w-2.5" />
                          <span>合并解释</span>
                        </span>
                      ) : null}
                      {exp?.used_fallback ? (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                          <ShieldAlert className="h-2.5 w-2.5" />
                          <span>备用模型</span>
                        </span>
                      ) : null}
                      {isStreaming ? (
                        <Loader2 className="h-3 w-3 animate-spin text-indigo-400" />
                      ) : null}
                    </div>
                  </div>

                  <div className="space-y-2 text-slate-200">
                    <div>
                      <div className="font-bold text-indigo-300">🗣 他在说什么</div>
                      <div className="mt-0.5 leading-relaxed text-slate-100">
                        {exp?.sections.talk || (isStreaming ? '正在生成…' : '暂无')}
                      </div>
                    </div>

                    {verbosity !== 'concise' ? (
                      <>
                        <div>
                          <div className="font-bold text-indigo-300">🧩 业务逻辑</div>
                          <div className="mt-0.5 leading-relaxed text-slate-100">
                            <MarkdownChunkRenderer
                              content={exp?.sections.logic || '（暂无）'}
                              className="text-xs !text-slate-100"
                            />
                          </div>
                        </div>
                        <div>
                          <div className="font-bold text-indigo-300">
                            📚 和以往需求的关系
                          </div>
                          <div className="mt-0.5 leading-relaxed text-slate-100">
                            {exp?.sections.relation || '知识库中未找到相关内容'}
                          </div>
                        </div>
                      </>
                    ) : null}

                    <div>
                      <div className="font-bold text-amber-300">❓ 你可以问</div>
                      <div className="mt-0.5 leading-relaxed text-slate-100">
                        <MarkdownChunkRenderer
                          content={exp?.sections.questions || '（暂无）'}
                          className="text-xs !text-slate-100"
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
