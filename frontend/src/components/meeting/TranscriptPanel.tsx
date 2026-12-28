import { useCallback, useEffect, useRef, useState, type ReactNode, type MutableRefObject } from 'react';
import {
  ArrowDown,
  AudioLines,
  Check,
  Edit2,
  Loader2,
  Maximize2,
  Minimize2,
  MoreHorizontal,
  Radio,
  Volume2,
  WifiOff,
  X,
} from 'lucide-react';
import { formatDurationMs } from '../../stores/meetingStore';
import type {
  AsrChannelStatus,
  AudioChannel,
  KbTermItem,
  MeetingUtterance,
  SpeakerInfo,
  WsTranscriptPartialPayload,
} from '../../types/contract';
import {
  Badge,
  Button,
  EmptyState,
  Popover,
  PopoverContent,
  PopoverTrigger,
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
  diarizationLabel?: string;
  speakerDetails?: ReactNode;
  loadingHistory: boolean;
  renamingSpeakerId: string | null;
  canRenameSpeaker: boolean;
  onRenameSpeaker: (speakerId: string, newName: string) => Promise<void>;
  speakerOptions?: SpeakerInfo[];
  onReassignUtterance?: (
    utteranceId: string,
    options: {
      targetSpeakerId?: string;
      newSpeakerName?: string;
      rebindVoiceprint?: boolean;
    },
  ) => Promise<void>;
  activeTerms?: readonly KbTermItem[];
  scrollContainerRef?: MutableRefObject<HTMLDivElement | null>;
  isFullscreen?: boolean;
  onEnterFullscreen?: () => void;
  onExitFullscreen?: () => void;
  wsDisconnected?: boolean;
  watchHighlight?: {
    channel?: 'loopback' | 'mic';
    utteranceId: string;
    from16: number;
    to16: number;
    text: string;
  } | null;
}

function isSafeUtf16Boundary(text: string, idx: number): boolean {
  if (idx <= 0 || idx >= text.length) return true;
  const prev = text.charCodeAt(idx - 1);
  const curr = text.charCodeAt(idx);
  // Refuse splitting a surrogate pair.
  return !(prev >= 0xd800 && prev <= 0xdbff && curr >= 0xdc00 && curr <= 0xdfff);
}

function renderUtteranceBody(
  item: MeetingUtterance,
  activeTerms: readonly KbTermItem[] | undefined,
  watchHighlight: TranscriptPanelProps['watchHighlight'],
): ReactNode {
  if (
    watchHighlight &&
    (!watchHighlight.channel || watchHighlight.channel === item.channel) &&
    watchHighlight.utteranceId === item.utterance_id &&
    watchHighlight.text === item.text &&
    watchHighlight.from16 >= 0 &&
    watchHighlight.to16 > watchHighlight.from16 &&
    watchHighlight.to16 <= item.text.length &&
    isSafeUtf16Boundary(item.text, watchHighlight.from16) &&
    isSafeUtf16Boundary(item.text, watchHighlight.to16)
  ) {
    const before = item.text.slice(0, watchHighlight.from16);
    const match = item.text.slice(watchHighlight.from16, watchHighlight.to16);
    const after = item.text.slice(watchHighlight.to16);
    return (
      <>
        {before ? <HighlightedTermText text={before} activeTerms={activeTerms} /> : null}
        <mark
          data-testid="w28-watch-highlight"
          className="rounded bg-amber-200/80 px-0.5 text-ink-primary dark:bg-amber-500/35"
        >
          {match}
        </mark>
        {after ? <HighlightedTermText text={after} activeTerms={activeTerms} /> : null}
      </>
    );
  }
  return <HighlightedTermText text={item.text} activeTerms={activeTerms} />;
}

const SCROLL_BOTTOM_THRESHOLD_PX = 40;

function fallbackSpeakerColor(channel: AudioChannel): string {
  return channel === 'mic' ? '#2563EB' : '#14B8A6';
}

function resolveSpeakerPillBg(channel: AudioChannel, rawColor?: string | null): string {
  const norm = (rawColor || '').trim().toLowerCase();
  if (channel === 'mic' || norm === '#3370ff' || norm === '#2563eb') {
    return '#2563EB';
  }
  if (norm === '#14b8a6') {
    return '#14B8A6';
  }
  if (norm === '#8b5cf6') {
    return '#8B5CF6';
  }
  return rawColor?.trim() || fallbackSpeakerColor(channel);
}

function formatCompactTime(ms: number): string {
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

function UtteranceSpeakerMenu({
  item,
  speakerOptions,
  onRenameSpeaker,
  onReassignUtterance,
}: {
  item: MeetingUtterance;
  speakerOptions: SpeakerInfo[];
  onRenameSpeaker: (speakerId: string, newName: string) => Promise<void>;
  onReassignUtterance?: TranscriptPanelProps['onReassignUtterance'];
}) {
  const [nameDraft, setNameDraft] = useState(item.speaker_name);
  const [targetSpeakerId, setTargetSpeakerId] = useState('');
  const [newSpeakerName, setNewSpeakerName] = useState('');
  const [rebindVoiceprint, setRebindVoiceprint] = useState(false);
  const [busy, setBusy] = useState(false);

  const options = speakerOptions.filter(
    (speaker) => speaker.id !== item.speaker_id,
  );

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid={`utterance-speaker-menu-${item.utterance_id}`}
          aria-label="修改本句说话人归属"
          className="inline-flex h-5 w-5 items-center justify-center rounded text-ink-muted opacity-0 transition-opacity hover:bg-subtle hover:text-ink-primary group-hover:opacity-100 focus:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
        >
          <MoreHorizontal className="h-3.5 w-3.5" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="bottom" align="start" className="w-[300px] space-y-3">
        <div>
          <div className="text-xs font-semibold text-ink-primary">修改说话人名称</div>
          <p className="mt-0.5 text-[11px] text-ink-muted">同角色在本场会议内全局同步</p>
          <div className="mt-2 flex items-center gap-1.5">
            <input
              type="text"
              value={nameDraft}
              onChange={(event) => setNameDraft(event.target.value)}
              data-testid="speaker-menu-rename-input"
              aria-label="说话人新名称"
              className="h-8 min-w-0 flex-1 rounded-md border border-border-soft bg-surface px-2 text-xs text-ink-primary focus:border-brand focus:outline-none"
            />
            <Button
              size="xs"
              variant="secondary"
              disabled={busy || !nameDraft.trim()}
              onClick={() =>
                void run(async () => {
                  await onRenameSpeaker(item.speaker_id, nameDraft.trim());
                })
              }
            >
              保存
            </Button>
          </div>
        </div>

        <div className="border-t border-hairline pt-3">
          <div className="text-xs font-semibold text-ink-primary">仅将本句改归</div>
          <select
            value={targetSpeakerId}
            onChange={(event) => {
              setTargetSpeakerId(event.target.value);
              setNewSpeakerName('');
            }}
            data-testid="speaker-menu-target-select"
            aria-label="选择已有参会人"
            className="mt-2 h-8 w-full rounded-md border border-border-soft bg-surface px-2 text-xs text-ink-primary focus:border-brand focus:outline-none"
          >
            <option value="">选择已有参会人…</option>
            {options.map((speaker) => (
              <option key={speaker.id} value={speaker.id}>
                {speaker.name}
                {speaker.is_persistent ? '（跨会议）' : ''}
              </option>
            ))}
          </select>
          <input
            type="text"
            value={newSpeakerName}
            onChange={(event) => {
              setNewSpeakerName(event.target.value);
              setTargetSpeakerId('');
            }}
            placeholder="或新建参会人名称"
            data-testid="speaker-menu-new-name-input"
            aria-label="新建参会人名称"
            className="mt-2 h-8 w-full rounded-md border border-border-soft bg-surface px-2 text-xs text-ink-primary focus:border-brand focus:outline-none"
          />
          <label className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-secondary">
            <input
              type="checkbox"
              checked={rebindVoiceprint}
              onChange={(event) => setRebindVoiceprint(event.target.checked)}
              data-testid="speaker-menu-rebind-checkbox"
            />
            同时把本句声纹并入目标角色
          </label>
          <Button
            size="xs"
            variant="primary"
            className="mt-2 w-full"
            disabled={
              busy ||
              !onReassignUtterance ||
              (!targetSpeakerId && !newSpeakerName.trim())
            }
            data-testid="speaker-menu-reassign-btn"
            onClick={() =>
              void run(async () => {
                if (!onReassignUtterance) {
                  return;
                }
                await onReassignUtterance(item.utterance_id, {
                  ...(targetSpeakerId
                    ? { targetSpeakerId }
                    : { newSpeakerName: newSpeakerName.trim() }),
                  rebindVoiceprint,
                });
              })
            }
          >
            应用到本句
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

export function TranscriptPanel({
  utterances,
  partialsByChannel,
  asrStatus,
  diarizationLabel,
  speakerDetails,
  loadingHistory,
  renamingSpeakerId,
  canRenameSpeaker,
  onRenameSpeaker,
  speakerOptions = [],
  onReassignUtterance,
  activeTerms = [],
  scrollContainerRef,
  isFullscreen = false,
  onEnterFullscreen,
  onExitFullscreen,
  wsDisconnected = false,
  watchHighlight = null,
}: TranscriptPanelProps) {
  const internalScrollRef = useRef<HTMLDivElement | null>(null);
  const [isUserScrolledUp, setIsUserScrolledUp] = useState(false);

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
        'ling-transcript group/transcript relative flex h-full min-h-0 flex-1 flex-col rounded-[16px] border border-hairline bg-surface shadow-[0_4px_20px_rgba(30,77,153,0.025)] dark:border-hairline',
        isFullscreen && 'rounded-none md:rounded-2xl md:border md:border-hairline md:shadow-modal',
      )}
      aria-label="实时转写面板"
    >
      {/* Transcript header */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline px-4 py-3.5">
        <div className="flex min-w-0 items-center gap-[9px]">
          <AudioLines size={18} className="shrink-0 text-brand" />
          <h2 className="truncate text-[15.5px] font-bold leading-[22px] text-[#0F172A] dark:text-ink-primary">
            实时转写
          </h2>
          {speakerDetails ? (
            <Popover>
              <PopoverTrigger asChild>
                <button type="button" data-testid="speaker-status" aria-label="声纹状态与重新聚类"
                  className="min-w-0 truncate rounded-md bg-brand-soft px-2 py-1 text-xs text-brand hover:bg-subtle">
                  {diarizationLabel}
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-80 p-0" align="start">{speakerDetails}</PopoverContent>
            </Popover>
          ) : (
            <span className="rounded-md bg-subtle px-2 py-1 text-xs text-ink-secondary"
              title={`语音识别通道 — 他人：${asrStatus.loopback} · 我：${asrStatus.mic}`}>
              {diarizationLabel || '双路音频'}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {isFullscreen ? (
            <Button
              variant="secondary"
              size="xs"
              data-testid="exit-fullscreen-btn"
              onClick={onExitFullscreen}
              className="gap-1.5"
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
                  className="ling-expand-button rounded-[8px] text-ink-muted hover:bg-subtle inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center transition-colors hover:border-brand/50 hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <Maximize2 className="h-[13px] w-[13px]" />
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
          className="mx-[16px] mb-3 flex shrink-0 items-center gap-2 rounded-lg border border-status-warning/25 bg-status-warning/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-200"
        >
          <WifiOff className="h-3.5 w-3.5 shrink-0 text-status-warning" />
          <span>实时连接已断开，当前历史转写保持只读，恢复连接后自动继续同步。</span>
        </div>
      ) : null}

      {/* Scrollable Stream (Clean white background, NO nested utterance card boxes) */}
      <div
        ref={setScrollNode}
        onScroll={handleScroll}
        data-testid="transcript-scroll-container"
        className={cn(
          'min-h-0 flex-1 space-y-4 overflow-y-auto px-[18px] py-3.5',
          isFullscreen && 'px-6 py-4',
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
            description="点击顶部控制条的「开始实时记录」或从下拉菜单「导入录音」即可查看双声道实时转写；点击说话人名称可快捷改名或改归属。"
            className="my-auto min-h-[220px]"
          />
        ) : null}

        {/* Finalized utterances */}
        {utterances.map((item) => {
          const pillBg = resolveSpeakerPillBg(item.channel, item.speaker_color);
          const isEditingThis = editingKey === item.utterance_id;
          const isSavingThis = renamingSpeakerId === item.speaker_id;
          const confidence =
            typeof item.speaker_confidence === 'number'
              ? item.speaker_confidence
              : 1;
          const lowConfidence = confidence < 0.7;

          return (
            <article
              key={item.utterance_id}
              data-testid={`utterance-${item.utterance_id}`}
              data-speaker-confidence={confidence}
              className={cn(
                'group flex flex-col gap-[5px] transition-colors',
                lowConfidence &&
                  'rounded-lg border border-dashed border-amber-400/60 bg-amber-50/30 p-2.5 dark:border-amber-500/40 dark:bg-amber-500/5',
              )}
            >
              <div className="flex items-center justify-between gap-1.5">
                <div className="flex min-w-0 items-center gap-1.5">
                  {isEditingThis ? (
                    <span className="inline-flex items-center gap-1">
                      <span
                        className="inline-block h-2 w-2 shrink-0 rounded-full"
                        style={{ backgroundColor: pillBg }}
                        aria-hidden="true"
                      />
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
                        className="w-28 rounded-md border border-brand bg-surface px-1.5 py-0.5 text-xs font-medium text-ink-primary focus:outline-none focus:ring-2 focus:ring-brand/25"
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
                      aria-label={`${item.speaker_name}：`}
                      onClick={() =>
                        startEditingSpeaker(
                          item.utterance_id,
                          item.speaker_id,
                          item.speaker_name,
                        )
                      }
                      className="inline-flex min-w-0 items-center rounded-full transition-opacity hover:opacity-90 focus:outline-none disabled:cursor-default"
                      title={canRenameSpeaker ? '点击修改说话人名称' : undefined}
                    >
                      <span
                        className="inline-flex min-w-0 items-center gap-2 text-[13px] font-semibold leading-4 text-ink-primary"
                      >
                        <span aria-hidden="true" style={{ backgroundColor: `color-mix(in srgb, ${pillBg} 16%, var(--bg-surface))` }}
                          className="grid h-[27px] w-[27px] shrink-0 place-items-center rounded-full text-xs">
                          {Array.from(item.speaker_name).at(-1)}
                        </span>
                        <span className="truncate whitespace-nowrap">{item.speaker_name}</span>
                        {canRenameSpeaker ? (
                          <Edit2 className="h-2.5 w-2.5 opacity-0 transition-opacity group-hover:opacity-85" />
                        ) : null}
                      </span>
                    </button>
                  )}

                  {lowConfidence ? (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Badge
                          variant="warning"
                          size="sm"
                          shape="pill"
                          data-testid={`speaker-low-confidence-${item.utterance_id}`}
                        >
                          低置信 {Math.round(confidence * 100)}%
                        </Badge>
                      </TooltipTrigger>
                      <TooltipContent side="bottom">
                        声纹归属把握较低，可就地改归说话人
                      </TooltipContent>
                    </Tooltip>
                  ) : null}

                  {canRenameSpeaker ? (
                    <UtteranceSpeakerMenu
                      item={item}
                      speakerOptions={speakerOptions}
                      onRenameSpeaker={onRenameSpeaker}
                      onReassignUtterance={onReassignUtterance}
                    />
                  ) : null}
                </div>

                <span
                  className="tabular-nums-strict shrink-0 text-xs font-normal text-ink-muted"
                  title={`[${formatDurationMs(item.start_ms)}]`}
                >
                  {formatCompactTime(item.start_ms)}
                </span>
              </div>

              <p className="whitespace-pre-wrap break-words text-sm font-normal leading-[1.72] text-ink-secondary dark:text-ink-primary">
                {renderUtteranceBody(item, activeTerms, watchHighlight)}
              </p>
            </article>
          );
        })}

        {/* Mutable partial results */}
        {activePartials.map((partial) => {
          const pillBg = resolveSpeakerPillBg(partial.channel, partial.speaker_color);
          return (
            <article
              key={`partial-${partial.channel}`}
              data-testid={`transcript-partial-${partial.channel}`}
              className="flex flex-col gap-[7px]"
            >
              <div className="flex items-center justify-between gap-1.5">
                <span
                  style={{ backgroundColor: pillBg }}
                  className="inline-flex h-[24px] items-center gap-[5px] rounded-full px-[10px] text-[11.5px] font-semibold leading-[16px] text-white"
                >
                  <Volume2 className="h-[11.5px] w-[11.5px] shrink-0" aria-hidden="true" />
                  <span className="whitespace-nowrap">{partial.speaker_name}</span>
                </span>
                <span className="tabular-nums-strict shrink-0 text-[11.5px] font-normal leading-[16px] text-[#94A3B8]">
                  {formatCompactTime(partial.start_ms)}
                </span>
              </div>
              <p className="whitespace-pre-wrap text-[13px] font-normal leading-[1.65] text-ink-secondary">
                {partial.text}
                <span
                  className="mc-streaming-cursor ml-[2px] inline-block !h-[14px] !w-[2px] align-middle !bg-[#2563EB]"
                  aria-hidden="true"
                />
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
