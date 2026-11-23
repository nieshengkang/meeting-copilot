import { useCallback, useEffect, useRef, useState, type MutableRefObject } from 'react';
import {
  ArrowDown,
  Check,
  Edit2,
  Loader2,
  Maximize2,
  Minimize2,
  Radio,
  WifiOff,
  X,
} from 'lucide-react';
import { formatDurationMs } from '../../stores/meetingStore';
import type {
  AsrChannelStatus,
  AudioChannel,
  KbTermItem,
  MeetingUtterance,
  WsTranscriptPartialPayload,
} from '../../types/contract';
import {
  Badge,
  Button,
  EmptyState,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';
import { HighlightedTermText } from './HighlightedTermText';

export interface TranscriptPanelProps {
  utterances: MeetingUtterance[];
  partialsByChannel: Partial<Record<AudioChannel, WsTranscriptPartialPayload>>;
  asrStatus: { loopback: AsrChannelStatus; mic: AsrChannelStatus };
  loadingHistory: boolean;
  renamingSpeakerId: string | null;
  canRenameSpeaker: boolean;
  onRenameSpeaker: (speakerId: string, newName: string) => Promise<void>;
  activeTerms?: readonly KbTermItem[];
  scrollContainerRef?: MutableRefObject<HTMLDivElement | null>;
  isFullscreen?: boolean;
  onEnterFullscreen?: () => void;
  onExitFullscreen?: () => void;
  wsDisconnected?: boolean;
}

const SCROLL_BOTTOM_THRESHOLD_PX = 40;

function fallbackSpeakerColor(channel: AudioChannel): string {
  return channel === 'mic' ? '#00B365' : '#3370FF';
}

function asrBadgeVariant(
  status: AsrChannelStatus,
): 'success' | 'warning' | 'danger' | 'default' {
  if (status === 'connected') {
    return 'success';
  }
  if (status === 'reconnecting' || status === 'connecting') {
    return 'warning';
  }
  if (status === 'error') {
    return 'danger';
  }
  return 'default';
}

export function TranscriptPanel({
  utterances,
  partialsByChannel,
  asrStatus,
  loadingHistory,
  renamingSpeakerId,
  canRenameSpeaker,
  onRenameSpeaker,
  activeTerms = [],
  scrollContainerRef,
  isFullscreen = false,
  onEnterFullscreen,
  onExitFullscreen,
  wsDisconnected = false,
}: TranscriptPanelProps) {
  const internalScrollRef = useRef<HTMLDivElement | null>(null);
  const [isUserScrolledUp, setIsUserScrolledUp] = useState(false);

  // Inline speaker rename draft keyed by utterance/partial click target
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editingSpeakerId, setEditingSpeakerId] = useState<string | null>(null);
  const [draftSpeakerName, setDraftSpeakerName] = useState('');

  const setScrollNode = useCallback(
    (node: HTMLDivElement | null) => {
      internalScrollRef.current = node;
      if (scrollContainerRef) {
        scrollContainerRef.current = node;
      }
    },
    [scrollContainerRef],
  );

  const activePartials = (['loopback', 'mic'] as const)
    .map((channel) => partialsByChannel[channel])
    .filter((item): item is WsTranscriptPartialPayload => Boolean(item && item.text.trim()));

  // Auto-scroll when new utterances or partials arrive unless user scrolled up
  useEffect(() => {
    const el = internalScrollRef.current;
    if (!el || isUserScrolledUp) {
      return;
    }
    el.scrollTop = el.scrollHeight;
  }, [utterances, partialsByChannel, isUserScrolledUp]);

  const handleScroll = () => {
    const el = internalScrollRef.current;
    if (!el) {
      return;
    }
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setIsUserScrolledUp(distanceFromBottom > SCROLL_BOTTOM_THRESHOLD_PX);
  };

  const handleScrollToLatest = () => {
    const el = internalScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
    setIsUserScrolledUp(false);
  };

  const startEditingSpeaker = (key: string, speakerId: string, currentName: string) => {
    if (!canRenameSpeaker) {
      return;
    }
    setEditingKey(key);
    setEditingSpeakerId(speakerId);
    setDraftSpeakerName(currentName);
  };

  const cancelEditingSpeaker = () => {
    setEditingKey(null);
    setEditingSpeakerId(null);
    setDraftSpeakerName('');
  };

  const submitSpeakerRename = async () => {
    if (!editingSpeakerId) {
      return;
    }
    const trimmed = draftSpeakerName.trim();
    if (!trimmed) {
      cancelEditingSpeaker();
      return;
    }
    try {
      await onRenameSpeaker(editingSpeakerId, trimmed);
      cancelEditingSpeaker();
    } catch {
      // Error surfaced via store banner
    }
  };

  return (
    <section
      className={cn(
        'relative flex h-full min-h-0 flex-1 flex-col border-hairline bg-surface',
        isFullscreen
          ? 'rounded-none md:rounded-2xl md:border md:shadow-modal'
          : 'rounded-xl border shadow-soft',
      )}
      aria-label="实时转写面板"
    >
      {/* Panel Header */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <Radio className="h-4 w-4 shrink-0 text-brand dark:text-brand-hover" />
          <h2 className="truncate text-[15px] font-semibold text-ink-primary">
            实时转写
          </h2>
          <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
            {utterances.length} 条定稿
          </Badge>
        </div>

        <div className="flex items-center gap-1.5">
          <div className="flex items-center gap-1 text-[10px]">
            <Badge
              variant={asrBadgeVariant(asrStatus.loopback)}
              size="sm"
              shape="pill"
              title={`他人通道识别状态：${asrStatus.loopback}`}
            >
              他人:{asrStatus.loopback}
            </Badge>
            <Badge
              variant={asrBadgeVariant(asrStatus.mic)}
              size="sm"
              shape="pill"
              title={`我通道识别状态：${asrStatus.mic}`}
            >
              我:{asrStatus.mic}
            </Badge>
          </div>

          {isFullscreen ? (
            <Button
              variant="secondary"
              size="xs"
              data-testid="exit-fullscreen-btn"
              onClick={onExitFullscreen}
              className="ml-1 gap-1.5"
            >
              <Minimize2 className="h-3.5 w-3.5" />
              <span>退出全屏</span>
              <kbd className="hidden rounded border border-border-soft bg-subtle px-1 py-0.2 text-[10px] font-medium text-ink-muted sm:inline">
                Esc
              </kbd>
            </Button>
          ) : onEnterFullscreen ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  data-testid="fullscreen-btn-transcript"
                  aria-label="全屏查看实时转写"
                  onClick={onEnterFullscreen}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <Maximize2 className="h-3.5 w-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">全屏查看实时转写</TooltipContent>
            </Tooltip>
          ) : null}
        </div>
      </div>

      {/* Subtle WS Offline Notice inside Fullscreen */}
      {isFullscreen && wsDisconnected ? (
        <div
          data-testid="fullscreen-ws-offline-banner"
          role="status"
          className="flex shrink-0 items-center gap-2 border-b border-status-warning/25 bg-status-warning/10 px-4 py-1.5 text-xs text-amber-800 dark:text-amber-200"
        >
          <WifiOff className="h-3.5 w-3.5 shrink-0 text-status-warning" />
          <span>实时连接已断开，当前历史转写保持只读，恢复连接后自动继续同步。</span>
        </div>
      ) : null}

      {/* Scrollable Stream */}
      <div
        ref={setScrollNode}
        onScroll={handleScroll}
        data-testid="transcript-scroll-container"
        className={cn(
          'flex-1 space-y-2 overflow-y-auto px-4 py-3',
          isFullscreen && 'px-5 py-4',
        )}
      >
        {loadingHistory && utterances.length === 0 ? (
          <div className="flex items-center justify-center gap-2 py-12 text-xs text-ink-secondary">
            <Loader2 className="h-4 w-4 animate-spin text-brand" />
            <span>正在恢复当前会议转写记录…</span>
          </div>
        ) : utterances.length === 0 && activePartials.length === 0 ? (
          <EmptyState
            compact
            icon={<Radio className="h-5 w-5" />}
            title="暂无实时转写内容"
            description="点击右下角快捷操作圆盘中的「开始监听」或「模拟会议」导入 .wav / .json 即可查看双声道实时转写；点击说话人名称可快捷改名。"
            className="my-auto min-h-[220px]"
          />
        ) : null}

        {/* Finalized utterances */}
        {utterances.map((item) => {
          const color = item.speaker_color || fallbackSpeakerColor(item.channel);
          const isEditingThis = editingKey === item.utterance_id;
          const isSavingThis = renamingSpeakerId === item.speaker_id;

          return (
            <article
              key={item.utterance_id}
              data-testid={`utterance-${item.utterance_id}`}
              className="group rounded-xl border border-transparent px-3 py-2.5 text-sm leading-relaxed transition-colors hover:border-hairline hover:bg-subtle/50"
            >
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                  [{formatDurationMs(item.start_ms)}]
                </span>
                <span
                  className="inline-block h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />

                {isEditingThis ? (
                  <span className="inline-flex items-center gap-1">
                    <input
                      type="text"
                      value={draftSpeakerName}
                      onChange={(e) => setDraftSpeakerName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void submitSpeakerRename();
                        } else if (e.key === 'Escape') {
                          e.stopPropagation();
                          cancelEditingSpeaker();
                        }
                      }}
                      data-testid="speaker-rename-input"
                      aria-label="修改说话人名称"
                      autoFocus
                      className="w-28 rounded-md border border-brand bg-surface px-1.5 py-0.5 text-xs font-semibold text-ink-primary focus:outline-none focus:ring-2 focus:ring-brand/25"
                    />
                    <button
                      type="button"
                      disabled={isSavingThis}
                      onClick={() => void submitSpeakerRename()}
                      data-testid="speaker-rename-save"
                      className="rounded-md bg-brand p-1 text-white hover:bg-brand-hover disabled:opacity-50"
                      aria-label="保存说话人名称"
                    >
                      {isSavingThis ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Check className="h-3 w-3" />
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={cancelEditingSpeaker}
                      className="rounded-md border border-hairline bg-surface p-1 text-ink-muted hover:bg-subtle hover:text-ink-primary"
                      aria-label="取消修改说话人"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={!canRenameSpeaker}
                    onClick={() =>
                      startEditingSpeaker(
                        item.utterance_id,
                        item.speaker_id,
                        item.speaker_name,
                      )
                    }
                    className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-semibold transition-colors hover:bg-subtle disabled:cursor-default disabled:hover:bg-transparent"
                    style={{ color }}
                    title={canRenameSpeaker ? '点击修改说话人名称' : undefined}
                  >
                    <span>{item.speaker_name}：</span>
                    {canRenameSpeaker ? (
                      <Edit2 className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-70" />
                    ) : null}
                  </button>
                )}

                <span className="ml-auto rounded-md bg-subtle px-1.5 py-0.5 text-[10px] text-ink-muted">
                  {item.channel === 'mic' ? '我·麦' : '他人·声卡'}
                </span>
              </div>

              <p className="mt-1 whitespace-pre-wrap text-sm font-normal text-ink-primary">
                <HighlightedTermText text={item.text} activeTerms={activeTerms} />
              </p>
            </article>
          );
        })}

        {/* Mutable partial results */}
        {activePartials.map((partial) => {
          const color = partial.speaker_color || fallbackSpeakerColor(partial.channel);
          return (
            <article
              key={`partial-${partial.channel}`}
              data-testid={`transcript-partial-${partial.channel}`}
              className="rounded-xl border border-dashed border-border-soft bg-subtle/60 px-3 py-2.5 text-sm leading-relaxed"
            >
              <div className="flex items-center gap-1.5 text-xs">
                <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                  [{formatDurationMs(partial.start_ms)}]
                </span>
                <span
                  className="inline-block h-2 w-2 shrink-0 rounded-full opacity-75"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />
                <span className="font-semibold opacity-80" style={{ color }}>
                  {partial.speaker_name}：
                </span>
                <Badge variant="brand" size="sm" shape="pill" className="ml-auto">
                  识别中…
                </Badge>
              </div>
              <p className="mt-1 whitespace-pre-wrap text-sm italic text-ink-muted">
                {partial.text}
              </p>
            </article>
          );
        })}
      </div>

      {/* Floating "Scroll to latest" button when user manually scrolled up */}
      {isUserScrolledUp ? (
        <button
          type="button"
          data-testid="scroll-to-latest-btn"
          onClick={handleScrollToLatest}
          className="absolute bottom-4 right-4 inline-flex items-center gap-1.5 rounded-full bg-brand px-3.5 py-1.5 text-xs font-semibold text-white shadow-popover transition-transform hover:scale-105 hover:bg-brand-hover"
        >
          <ArrowDown className="h-3.5 w-3.5" />
          <span>回到最新</span>
        </button>
      ) : null}
    </section>
  );
}
