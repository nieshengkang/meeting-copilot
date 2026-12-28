import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type MutableRefObject,
  type ReactNode,
} from 'react';
import {
  ArrowDown,
  ArrowUpRight,
  BookOpen,
  Clock3,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  GalleryHorizontal,
  Rows3,
  ChevronUp,
  Copy,
  Flag,
  GitBranch,
  GitMerge,
  HelpCircle,
  Link2,
  Maximize2,
  MessageCircle,
  MessageSquarePlus,
  Minimize2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  TriangleAlert,
  WifiOff,
} from 'lucide-react';
import { toast } from 'sonner';
import { Ling } from '../Ling';
import { MeetingTopic } from './MeetingTopic';
import { CitationList } from './CitationList';
import { useStreamingFollowScroll } from '../../hooks/useStreamingFollowScroll';
import {
  buildExplanationMarkdown,
  formatDurationMs,
} from '../../stores/meetingStore';
import type {
  CitationItem,
  ExplainVerbosity,
  ExplanationFeedback,
  KbTermItem,
  MeetingSegment,
  MeetingUtterance,
} from '../../types/contract';
import { MarkdownChunkRenderer } from '../kb/MarkdownChunkRenderer';
import { MockModeBadge } from '../MockModeBadge';
import {
  Badge,
  Button,
  EmptyState,
  ExplainSectionSkeleton,
  Skeleton,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';
import { HighlightedTermText } from './HighlightedTermText';

export interface ExplainCardStreamProps {
  segments: MeetingSegment[];
  paged?: boolean;
  recording?: boolean;
  utterances: MeetingUtterance[];
  verbosity: ExplainVerbosity;
  explainingNow: boolean;
  autoExplain?: boolean;
  regeneratingSegmentIds: Record<string, boolean>;
  feedbackSubmittingIds: Record<string, boolean>;
  canTriggerExplain: boolean;
  activeTerms?: readonly KbTermItem[];
  bookmarkedSegmentIds?: Record<string, boolean>;
  onToggleBookmark?: (segmentId: string) => void;
  onChangeVerbosity: (verbosity: ExplainVerbosity) => void;
  onExplainNow: () => void;
  onReviewScope?: () => void;
  onRegenerate: (segmentId: string) => void;
  onFeedback: (segmentId: string, feedback: ExplanationFeedback) => void;
  onAskSegment: (segment: MeetingSegment) => void;
  onAskSuggestedQuestion?: (question: string, segment: MeetingSegment) => void;
  onClickCitation: (citation: CitationItem) => void;
  scrollContainerRef?: MutableRefObject<HTMLDivElement | null>;
  isFullscreen?: boolean;
  onEnterFullscreen?: () => void;
  onExitFullscreen?: () => void;
  wsDisconnected?: boolean;
  emptyHeaderSlot?: ReactNode;
}

const VERBOSITY_OPTIONS: Array<{ value: ExplainVerbosity; label: string }> = [
  { value: 'concise', label: '简洁' },
  { value: 'standard', label: '标准' },
  { value: 'detailed', label: '详细' },
];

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

function parseSuggestedQuestionChips(raw: string): string[] {
  const lines = raw
    .split(/\r?\n/)
    .map((line) => line.replace(/^\s*(?:[-*•]|\d+[.、)])\s*/, '').trim())
    .filter(Boolean);
  if (lines.length === 0) {
    return [];
  }
  if (lines.every((line) => line.length <= 42)) {
    return lines;
  }
  return [];
}

export function ExplainCardStream({
  segments: allSegments,
  paged = false,
  recording = false,
  utterances,
  verbosity,
  explainingNow,
  autoExplain = false,
  regeneratingSegmentIds,
  feedbackSubmittingIds,
  canTriggerExplain,
  activeTerms = [],
  bookmarkedSegmentIds = {},
  onToggleBookmark,
  onChangeVerbosity,
  onExplainNow,
  onReviewScope,
  onRegenerate,
  onFeedback,
  onAskSegment,
  onAskSuggestedQuestion,
  onClickCitation,
  scrollContainerRef,
  isFullscreen = false,
  onEnterFullscreen,
  onExitFullscreen,
  wsDisconnected = false,
  emptyHeaderSlot,
}: ExplainCardStreamProps) {
  const [expandedSegmentIds, setExpandedSegmentIds] = useState<Record<string, boolean>>(
    {},
  );
  const [copiedSegmentId, setCopiedSegmentId] = useState<string | null>(null);
  const [pinnedSegmentId, setPinnedSegmentId] = useState<string | null>(null);

  const [showStream, setShowStream] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const single = paged && !showStream;
  // The store orders segments by seq_num. The preview and restored snapshots can arrive out of order.
  const ordered = useMemo(() => paged ? [...allSegments].sort((a, b) => a.seq_num - b.seq_num) : allSegments,
    [allSegments, paged]);
  const pinnedIndex = selectedId === null ? -1 : ordered.findIndex(item => item.segment_id === selectedId);
  const index = pinnedIndex < 0 ? ordered.length - 1 : pinnedIndex;
  const current = ordered[index];
  const segments = useMemo(() => single ? current ? [current] : [] : ordered, [single, current, ordered]);

  const internalScrollRef = useRef<HTMLDivElement | null>(null);
  const turnPage = (next: number) => {
    if (!ordered[next]) return;
    setSelectedId(next === ordered.length - 1 ? null : ordered[next].segment_id);
    if (internalScrollRef.current) internalScrollRef.current.scrollTop = 0;
  };
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});

  const streamingSegments = useMemo(
    () =>
      segments.filter(
        (seg) =>
          seg.status === 'streaming' ||
          seg.status === 'pending' ||
          Boolean(regeneratingSegmentIds[seg.segment_id]),
      ),
    [segments, regeneratingSegmentIds],
  );

  const activeStreamingSegment = useMemo(() => {
    if (streamingSegments.length === 0) {
      return null;
    }
    if (pinnedSegmentId) {
      const pinned = streamingSegments.find((s) => s.segment_id === pinnedSegmentId);
      if (pinned) {
        return pinned;
      }
    }
    return streamingSegments[streamingSegments.length - 1];
  }, [streamingSegments, pinnedSegmentId]);

  const activeSection = useMemo(() => {
    if (!activeStreamingSegment) {
      return null;
    }
    const sections = activeStreamingSegment.explanation?.sections;
    if (!sections) {
      return 'talk';
    }
    if (sections.questions) return 'questions';
    if (verbosity !== 'concise' && sections.relation) return 'relation';
    if (verbosity !== 'concise' && sections.logic) return 'logic';
    return 'talk';
  }, [activeStreamingSegment, verbosity]);

  const activeContentRevision = useMemo(() => {
    if (!activeStreamingSegment) {
      return 'idle';
    }
    const sec = activeStreamingSegment.explanation?.sections;
    const len =
      (sec?.talk?.length ?? 0) +
      (sec?.logic?.length ?? 0) +
      (sec?.relation?.length ?? 0) +
      (sec?.questions?.length ?? 0);
    return `${activeStreamingSegment.segment_id}:${activeSection ?? 'talk'}:${len}`;
  }, [activeStreamingSegment, activeSection]);

  const getItemElement = useCallback(
    (itemId: string) => cardRefs.current[itemId] ?? null,
    [],
  );
  const getSectionElement = useCallback(
    (itemId: string, section: string) => sectionRefs.current[`${itemId}:${section}`] ?? null,
    [],
  );

  const { showResumeButton, onContainerScroll, resumeFollow } = useStreamingFollowScroll({
    containerRef: internalScrollRef,
    activeItemId: activeStreamingSegment?.segment_id ?? null,
    activeSection,
    isStreaming: activeStreamingSegment !== null,
    contentRevision: activeContentRevision,
    getItemElement,
    getSectionElement,
  });

  const toggleExpandRaw = (segmentId: string) => {
    setExpandedSegmentIds((prev) => ({
      ...prev,
      [segmentId]: !prev[segmentId],
    }));
  };

  const handleCopyMarkdown = async (segment: MeetingSegment) => {
    const md = buildExplanationMarkdown(segment, verbosity);
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(md);
      }
    } catch {
      // Clipboard API may be unavailable in headless tests
    }
    setCopiedSegmentId(segment.segment_id);
    toast.success('已复制解释内容');
    setTimeout(() => {
      setCopiedSegmentId((curr) => (curr === segment.segment_id ? null : curr));
    }, 1800);
  };

  const renderCardActions = (segment: MeetingSegment, isStreaming: boolean) => {
    const isBookmarked = Boolean(bookmarkedSegmentIds[segment.segment_id]);
    return (
      <>
        <button
          type="button"
          data-testid={`regenerate-explain-${segment.segment_id}`}
          disabled={isStreaming}
          onClick={(e) => {
            e.stopPropagation();
            onRegenerate(segment.segment_id);
          }}
          className="inline-flex shrink-0 items-center gap-[3px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50"
        >
          <RefreshCw
            className={cn('h-[12.5px] w-[12.5px] shrink-0', isStreaming && 'animate-spin')}
          />
          <span>重生成</span>
        </button>

        {onToggleBookmark ? (
          <button
            type="button"
            data-testid={`bookmark-segment-${segment.segment_id}`}
            aria-pressed={isBookmarked}
            aria-label={isBookmarked ? '取消标疑/重点标记' : '标记为没听懂/重点'}
            title={
              isBookmarked
                ? '取消标疑/重点标记'
                : '标记为没听懂/重点 (Alt+Shift+B)'
            }
            onClick={(e) => {
              e.stopPropagation();
              onToggleBookmark(segment.segment_id);
            }}
            className={cn(
              'inline-flex shrink-0 items-center gap-[3px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors',
              isBookmarked
                ? 'bg-status-warning/15 text-amber-800 dark:text-amber-200'
                : 'hover:bg-subtle hover:text-ink-primary',
            )}
          >
            <Flag className="h-[12.5px] w-[12.5px] shrink-0" />
            <span>{isBookmarked ? '已标疑' : '标疑'}</span>
          </button>
        ) : null}
      </>
    );
  };

  return (
    <section
      aria-label="人话解释卡片流"
      data-testid="m4-explain-placeholder"
      data-single={single}
      data-focused={isFullscreen}
      className={cn(
        'ling-explanation flex h-full min-h-0 flex-1 flex-col rounded-[16px] border border-hairline bg-surface shadow-[0_4px_20px_rgba(30,77,153,0.025)] dark:border-hairline',
        isFullscreen && 'rounded-none md:rounded-2xl md:border md:border-hairline md:shadow-modal',
      )}
    >
      {/* Explanation controls */}
      <div className="flex shrink-0 items-center justify-between flex-wrap gap-1 border-b border-hairline bg-gradient-to-r from-brand-soft to-surface px-4 py-3.5 rounded-t-[16px]">
        <div className="flex min-w-0 items-center gap-[9px]">
          <Sparkles size={18} className="shrink-0 text-brand" />
          <h2 className="text-[15.5px] font-bold leading-[22px] text-[#0F172A] dark:text-ink-primary">
            人话解释
          </h2>
          <span className="sr-only">实时跟随</span>
        </div>

        <div className="flex shrink-0 items-center gap-[8px]">
          {single && current && current.status !== 'failed' && (
            <div className="ling-card-actions flex items-center gap-1 text-ink-muted">
              {renderCardActions(current, activeStreamingSegment !== null)}
            </div>
          )}
          {paged && (
            <button type="button" className="rounded-lg p-1.5 text-ink-muted hover:bg-subtle hover:text-brand"
              aria-label={single ? '连续滚动查看' : '单卡翻页查看'} title={single ? '连续滚动查看' : '单卡翻页查看'}
              onClick={() => {
                setSelectedId(null);
                setShowStream(value => !value);
              }}>
              {single ? <Rows3 size={16} /> : <GalleryHorizontal size={16} />}
            </button>
          )}
          <div
            data-testid="explain-verbosity-switcher"
            className="ling-verbosity inline-flex items-center gap-[2px] rounded-[8px] bg-[#F1F5F9] p-[3px] dark:bg-subtle"
            role="group"
            aria-label="解释详略档位"
          >
            {VERBOSITY_OPTIONS.map((opt) => {
              const active = verbosity === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  data-testid={`verbosity-btn-${opt.value}`}
                  onClick={() => onChangeVerbosity(opt.value)}
                  className={cn(
                    'rounded-[6px] px-[10px] py-[3px] text-[12px] leading-[17px] transition-all',
                    active
                      ? 'bg-surface font-semibold text-[#0F172A] shadow-[0_1px_3px_rgba(15,23,42,0.08)] dark:text-ink-primary'
                      : 'font-medium text-[#64748B] hover:text-ink-primary dark:text-ink-secondary',
                  )}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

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
                  data-testid="fullscreen-btn-explain"
                  aria-label="全屏查看人话解释"
                  onClick={onEnterFullscreen}
                  className="ling-expand-button rounded-[8px] text-ink-muted hover:bg-subtle inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center transition-colors hover:border-brand/50 hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <Maximize2 className="h-[13px] w-[13px]" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">全屏查看人话解释</TooltipContent>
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
          <span>实时连接已断开，已生成的解释卡片保持只读，重连后自动恢复流式更新。</span>
        </div>
      ) : null}

      {/* Card Stream Body */}
      <div className="relative flex min-h-0 flex-1 flex-col">
        <div
          ref={(el) => {
            internalScrollRef.current = el;
            if (scrollContainerRef) {
              scrollContainerRef.current = el;
            }
          }}
          onScroll={onContainerScroll}
          data-testid="explain-card-list"
          className={cn(
            'min-h-0 flex-1 space-y-3 overflow-y-auto p-3',
            isFullscreen && 'mx-auto w-full max-w-[850px] px-6 pb-6',
          )}
        >
          {segments.length === 0 && recording ? (
            <div className="flex min-h-full flex-col items-center justify-center gap-3 py-5 text-center">
              <Ling pose={explainingNow ? 'note' : 'listen'} size={explainingNow ? 128 : 164} />
              <h3 className="text-lg font-semibold">{explainingNow ? '正在整理这段讨论' : '正在记录对话'}</h3>
              {explainingNow ? <Skeleton className="h-2 w-48 rounded-full" /> : (
                <>
                  <p className="text-sm leading-6 text-ink-secondary">
                    {autoExplain ? '自动解释已开启，等待发言成段。' : '自动解释已关闭。想听懂这一段，'}<br />
                    {autoExplain ? '也可以手动生成解释。' : '点一下「立即解释」。'}
                  </p>
                  <Button variant="primary" onClick={onExplainNow} disabled={!canTriggerExplain}>
                    <Sparkles size={16} />立即解释
                  </Button>
                </>
              )}
            </div>
          ) : segments.length === 0 ? (
            <div className="flex flex-col gap-3">
              {emptyHeaderSlot}
              <EmptyState
                compact
                icon={<Sparkles className="h-5 w-5 text-brand dark:text-brand-hover" />}
                title={
                  autoExplain
                    ? '已开启自动解释 · 等待发言成段或点击「立即解释」'
                    : '默认暂停自动解释 · 点击「立即解释」解读当前进度'
                }
                description={
                  autoExplain
                    ? '当前已在设置中开启自动解释；你也可以随时点击「立即解释」或按 Alt+Shift+E 立即生成解读卡片。'
                    : '会议中默认只转写不自动调用解释模型；点击「立即解释」或按 Alt+Shift+E 后，将针对新增发言流式生成通俗解读、底层逻辑与知识库关系。'
                }
                className="my-auto min-h-[240px] rounded-[12px] border border-hairline bg-canvas/70"
                action={
                  <ul className="mt-2 grid w-full max-w-md grid-cols-1 gap-2 text-left text-xs text-ink-secondary">
                    <li className="flex items-center gap-2 rounded-[8px] bg-surface px-3.5 py-2 shadow-soft">
                      <MessageCircle className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                      <span>
                        <strong className="text-ink-primary">通俗讲了啥</strong>：1~3 句大白话复述
                      </span>
                    </li>
                    {verbosity !== 'concise' ? (
                      <>
                        <li className="flex items-center gap-2 rounded-[8px] bg-surface px-3.5 py-2 shadow-soft">
                          <GitBranch className="h-3.5 w-3.5 shrink-0 text-ink-secondary" />
                          <span>
                            <strong className="text-ink-primary">底层逻辑</strong>：条件、分支与权衡
                          </span>
                        </li>
                        <li className="flex items-center gap-2 rounded-[8px] border-l-[3px] border-brand bg-callout px-3.5 py-2">
                          <Link2 className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                          <span>
                            <strong className="text-ink-primary">和以往需求的关系</strong>：严格基于知识库出处
                          </span>
                        </li>
                      </>
                    ) : null}
                    <li className="flex items-center gap-2 rounded-[8px] bg-surface px-3.5 py-2 shadow-soft">
                      <HelpCircle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
                      <span>
                        <strong className="text-ink-primary">建议追问</strong>：可直接抛出的边界与异常问题
                      </span>
                    </li>
                  </ul>
                }
              />
            </div>
          ) : null}

          {segments.map((segment, cardIndex) => {
            const exp = segment.explanation;
            const isStreaming =
              segment.status === 'streaming' ||
              segment.status === 'pending' ||
              Boolean(regeneratingSegmentIds[segment.segment_id]);
            const isExpanded = Boolean(expandedSegmentIds[segment.segment_id]);
            const isCopied = copiedSegmentId === segment.segment_id;
            const feedback: ExplanationFeedback = exp?.feedback ?? 0;
            const isSubmittingFeedback = Boolean(
              feedbackSubmittingIds[segment.segment_id],
            );

            const matchedUtterances = utterances.filter((u) =>
              segment.utterance_ids?.includes(u.utterance_id),
            );
            const uniqueSpeakers = new Set(matchedUtterances.map((u) => u.speaker_id));
            const speakerTagLabel =
              uniqueSpeakers.size > 1 || segment.speaker_name === '多方讨论'
                ? '多方讨论'
                : segment.speaker_name;

            const citations = exp?.citations ?? [];
            const suggestedChips = exp?.sections.questions
              ? parseSuggestedQuestionChips(exp.sections.questions)
              : [];

            const timeRangeLabel =
              segment.end_ms && segment.end_ms > segment.start_ms
                ? `${formatCompactTime(segment.start_ms)}–${formatCompactTime(segment.end_ms)}`
                : formatCompactTime(segment.start_ms);

            const isPeekCard =
              !isStreaming &&
              Boolean(exp?.sections.talk) &&
              !exp?.sections.logic &&
              !exp?.sections.relation &&
              !exp?.sections.questions &&
              citations.length === 0;

            const isFailed = segment.status === 'failed' && !isStreaming;
            // A failed regenerate keeps the previous explanation and reports the failure through
            // `error_message`; a first-explain failure has no sections left to show (M17-FE-001).
            const regenerateNotice =
              !isStreaming && segment.status !== 'failed' ? exp?.error_message ?? null : null;

            const regenerateNoticeBlock = regenerateNotice ? (
              <div
                role="alert"
                data-testid={`regenerate-failed-${segment.segment_id}`}
                className="flex items-start gap-[8px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-3 py-2 text-[12px] leading-[1.5] text-rose-700 dark:text-rose-300"
              >
                <TriangleAlert
                  className="mt-[1px] h-[13px] w-[13px] shrink-0"
                  aria-hidden="true"
                />
                <span className="min-w-0 flex-1 break-words">
                  重新生成失败，已保留上一版解释：{regenerateNotice}
                </span>
                <button
                  type="button"
                  data-testid={`regenerate-retry-${segment.segment_id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRegenerate(segment.segment_id);
                  }}
                  className="shrink-0 font-medium underline underline-offset-2 hover:opacity-80"
                >
                  重试
                </button>
              </div>
            ) : null;

            const rawTranscriptBlock = isExpanded ? (
              <div
                data-testid={`segment-raw-transcript-${segment.segment_id}`}
                className="rounded-[8px] border border-hairline bg-canvas px-3 py-2 text-xs text-ink-secondary"
              >
                <div className="mb-1 font-semibold text-ink-muted">关联原始转写句：</div>
                {matchedUtterances.length > 0 ? (
                  <ul className="space-y-1">
                    {matchedUtterances.map((u) => (
                      <li key={u.utterance_id} className="leading-relaxed">
                        <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                          [{formatDurationMs(u.start_ms)}]
                        </span>{' '}
                        <span className="font-semibold text-ink-primary">{u.speaker_name}：</span>
                        <span>
                          <HighlightedTermText text={u.text} activeTerms={activeTerms} />
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="whitespace-pre-wrap leading-relaxed">
                    <HighlightedTermText text={segment.raw_text} activeTerms={activeTerms} />
                  </p>
                )}
              </div>
            ) : null;

            if (isFailed) {
              return (
                <article
                  key={segment.segment_id}
                  ref={(el) => {
                    cardRefs.current[segment.segment_id] = el;
                  }}
                  data-testid={`segment-card-${segment.segment_id}`}
                  data-follow-target="false"
                  data-failed="true"
                  className="group/card mc-card-enter flex flex-col gap-[9px] rounded-[12px] border border-status-danger/25 bg-surface px-[16px] pb-[11px] pt-[14px] shadow-card dark:border-hairline"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-[8px]">
                      <span className="text-[14.5px] font-bold leading-[20px] text-[#2563EB] dark:text-brand-bright">
                        #{segment.seq_num} {speakerTagLabel || `第 ${segment.seq_num} 段`}
                      </span>
                      <span className="tabular-nums-strict text-[11.5px] font-medium text-[#94A3B8]">
                        {timeRangeLabel}
                      </span>
                      <Badge
                        variant="danger"
                        size="sm"
                        shape="pill"
                        data-testid={`failed-badge-${segment.segment_id}`}
                      >
                        <TriangleAlert className="h-3 w-3" aria-hidden="true" />
                        <span>生成失败</span>
                      </Badge>
                      {segment.is_merged ? (
                        <Badge
                          variant="brand"
                          size="sm"
                          shape="pill"
                          data-testid={`merged-badge-${segment.segment_id}`}
                          title="待解释队列积压超3段，已自动合并解释"
                        >
                          <GitMerge className="h-3 w-3" aria-hidden="true" />
                          <span>合并解释</span>
                        </Badge>
                      ) : null}
                      {exp?.is_mock ? (
                        <MockModeBadge compact label="模拟解释（非真实云端）" />
                      ) : null}
                    </div>
                  </div>

                  <div
                    role="alert"
                    data-testid={`segment-failed-${segment.segment_id}`}
                    className="flex items-start gap-[8px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-3 py-2 text-[12.5px] leading-[1.55] text-rose-700 dark:text-rose-300"
                  >
                    <TriangleAlert
                      className="mt-[2px] h-[14px] w-[14px] shrink-0"
                      aria-hidden="true"
                    />
                    <span className="min-w-0 flex-1 break-words">
                      {exp?.error_message || '解释生成失败，可重新生成。'}
                      {exp?.error_message && exp.error_message.includes('重建索引') ? (
                        <span
                          data-testid={`segment-kb-reindex-hint-${segment.segment_id}`}
                          className="ml-1.5 inline-flex items-center rounded bg-status-warning/20 px-1.5 py-0.5 text-[10.5px] font-medium text-amber-800 dark:text-amber-200"
                        >
                          需重建知识库索引
                        </span>
                      ) : null}
                    </span>
                  </div>

                  {rawTranscriptBlock}

                  <div className="flex flex-wrap items-center justify-between gap-2 whitespace-nowrap border-t border-[#EEF2F7] pt-[9px] text-[11px] text-[#64748B] dark:border-hairline dark:text-ink-muted">
                    <div className="flex shrink-0 flex-nowrap items-center gap-[6px]">
                      <Button
                        variant="danger-soft"
                        size="xs"
                        data-testid={`failed-regenerate-${segment.segment_id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onRegenerate(segment.segment_id);
                        }}
                      >
                        <RefreshCw className="h-3 w-3" aria-hidden="true" />
                        <span>重新生成</span>
                      </Button>
                    </div>
                    <div className="flex flex-wrap items-center gap-[2px]">
                      <button
                        type="button"
                        data-testid={`toggle-raw-transcript-${segment.segment_id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleExpandRaw(segment.segment_id);
                        }}
                        className="inline-flex shrink-0 items-center gap-[2px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors hover:bg-subtle hover:text-ink-primary"
                      >
                        {isExpanded ? (
                          <>
                            <ChevronUp className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span>收起原句</span>
                          </>
                        ) : (
                          <>
                            <ChevronDown className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span>原句</span>
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                </article>
              );
            }

            if (!single && isPeekCard) {
              return (
                <article
                  key={segment.segment_id}
                  ref={(el) => {
                    cardRefs.current[segment.segment_id] = el;
                  }}
                  data-testid={`segment-card-${segment.segment_id}`}
                  data-follow-target="false"
                  className="group/card mc-card-enter flex flex-col gap-[5px] rounded-[12px] border border-[#E2E8F0] bg-[#F8FAFC] px-[16px] py-[11px] transition-colors hover:border-[#CBD5E1] dark:border-hairline dark:bg-subtle/60"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13.5px] font-bold leading-[20px] text-[#1E293B] dark:text-ink-primary">
                      #{segment.seq_num} {speakerTagLabel || `第 ${segment.seq_num} 段`}
                    </span>
                    <span className="tabular-nums-strict text-[11px] font-medium text-[#94A3B8]">
                      第 {segment.seq_num} 段 · {timeRangeLabel}
                    </span>
                  </div>
                  {regenerateNoticeBlock}
                  <div className="text-[12px] font-normal leading-[1.45] text-[#64748B] dark:text-ink-secondary">
                    <MarkdownChunkRenderer
                      content={exp?.sections.talk ?? ''}
                      highlightTerms={activeTerms}
                      className="text-[12px] leading-[1.45] text-[#64748B] dark:text-ink-secondary"
                    />
                  </div>
                </article>
              );
            }

            const isPrimaryFocus = cardIndex === 0 || isStreaming;

            return (
              <article
                key={segment.segment_id}
                ref={(el) => {
                  cardRefs.current[segment.segment_id] = el;
                }}
                onClick={() => {
                  if (isStreaming) {
                    setPinnedSegmentId(segment.segment_id);
                  }
                }}
                data-testid={`segment-card-${segment.segment_id}`}
                data-follow-target={
                  activeStreamingSegment?.segment_id === segment.segment_id ? 'true' : 'false'
                }
                className={cn(
                  'group/card mc-card-enter flex flex-col gap-4 bg-surface px-3 pb-3 pt-3',
                  isPrimaryFocus
                    ? 'rounded-xl border border-brand/30 shadow-[0_4px_14px_rgba(37,99,235,0.05)] only:border-transparent only:shadow-none'
                    : 'rounded-[12px] border border-[#E2E8F0] shadow-card dark:border-hairline',
                )}
              >
                <div className="ling-card-meta flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-[8px]">
                    <span className="text-[14.5px] font-bold leading-[20px] text-[#2563EB] dark:text-brand-bright">
                      #{segment.seq_num} {speakerTagLabel || `第 ${segment.seq_num} 段`}
                    </span>
                    <span className="tabular-nums-strict text-[11.5px] font-medium text-[#94A3B8]">
                      {single && <Clock3 size={14} aria-hidden="true" />}{timeRangeLabel}
                    </span>

                    {segment.is_merged ? (
                      <Badge
                        variant="brand"
                        size="sm"
                        shape="pill"
                        data-testid={`merged-badge-${segment.segment_id}`}
                        title="待解释队列积压超3段，已自动合并解释"
                      >
                        <GitMerge className="h-3 w-3" />
                        <span>合并解释</span>
                      </Badge>
                    ) : null}

                    {exp?.used_fallback ? (
                      <Badge
                        variant="warning"
                        size="sm"
                        shape="pill"
                        data-testid={`fallback-badge-${segment.segment_id}`}
                        title="已自动切换至备用模型完成生成"
                      >
                        <ShieldAlert className="h-3 w-3" />
                        <span>备用模型</span>
                      </Badge>
                    ) : null}

                    {exp?.is_mock ? (
                      <MockModeBadge compact label="模拟解释（非真实云端）" />
                    ) : null}

                    {isStreaming ? (
                      <Badge
                        variant="brand"
                        size="sm"
                        shape="pill"
                        data-testid={`streaming-badge-${segment.segment_id}`}
                        className="gap-[5px]"
                      >
                        <span
                          className="h-[6px] w-[6px] shrink-0 rounded-full bg-brand animate-pulse"
                          aria-hidden="true"
                        />
                        <span>正在检索知识库并流式生成…</span>
                      </Badge>
                    ) : null}
                  </div>
                  {single && (
                    <span aria-live="polite" className="text-xs tabular-nums text-ink-muted">
                      {index < ordered.length - 1 && (
                        <button type="button" className="mr-2 text-brand" onClick={() => turnPage(ordered.length - 1)}>
                          回到最新
                        </button>
                      )}
                      {String(index + 1).padStart(2, '0')} / {String(ordered.length).padStart(2, '0')}
                    </span>
                  )}
                </div>

                {single && !isStreaming && <MeetingTopic talk={exp?.sections.talk} raw={segment.raw_text} />}
                {regenerateNoticeBlock}

                {/* Block 1: 通俗讲了啥 */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:talk`] = el;
                  }}
                  data-testid={`segment-section-talk-${segment.segment_id}`}
                  className="flex flex-col gap-[4px]"
                >
                  <p className="flex items-center gap-[7px] text-[13px] font-bold leading-[19px] text-[#0F172A] dark:text-ink-primary">
                    <MessageCircle
                      className="h-[22px] w-[22px] shrink-0 rounded-lg bg-brand/10 p-1 text-brand"
                      aria-hidden="true"
                    />
                    <span>通俗讲了啥</span>
                    {isStreaming ? (
                      <span className="text-[11px] font-normal text-ink-muted">
                        （正在流式输出）
                      </span>
                    ) : null}
                  </p>
                  <div className="text-[12.5px] font-normal leading-[1.55] text-[#334155] dark:text-ink-primary">
                    {exp?.sections.talk ? (
                      <div className={cn(isStreaming && 'mc-streaming-inline-text')}>
                        <MarkdownChunkRenderer
                          content={exp.sections.talk}
                          highlightTerms={activeTerms}
                          className="text-sm leading-[1.75] text-ink-secondary dark:text-ink-primary"
                        />
                      </div>
                    ) : isStreaming ? (
                      <ExplainSectionSkeleton label="正在提炼人话复述…" lines={2} />
                    ) : (
                      <span className="italic text-ink-muted">暂无内容</span>
                    )}
                  </div>
                </div>

                {/* Block 2 & 3 hidden in concise mode */}
                {verbosity !== 'concise' ? (
                  <>
                    {/* Block 2: 底层逻辑 */}
                    <div
                      ref={(el) => {
                        sectionRefs.current[`${segment.segment_id}:logic`] = el;
                      }}
                      data-testid={`segment-section-logic-${segment.segment_id}`}
                      className="flex flex-col gap-[4px]"
                    >
                      <p className="flex items-center gap-[7px] text-[13px] font-bold leading-[19px] text-[#0F172A] dark:text-ink-primary">
                        <GitBranch
                          className="h-[22px] w-[22px] shrink-0 rounded-lg bg-speaker-purple/10 p-1 text-speaker-purple"
                          aria-hidden="true"
                        />
                        <span>底层逻辑</span>
                      </p>
                      <div className="text-[12.5px] font-normal leading-[1.55] text-[#334155] dark:text-ink-secondary">
                        {exp?.sections.logic ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.logic}
                            highlightTerms={activeTerms}
                            className="text-sm leading-[1.75] text-ink-secondary dark:text-ink-secondary"
                          />
                        ) : isStreaming ? (
                          <ExplainSectionSkeleton label="正在拆解底层业务逻辑…" lines={2} />
                        ) : (
                          <span className="italic text-ink-muted">暂无底层逻辑拆解</span>
                        )}
                      </div>
                    </div>

                    {/* Block 3: 和以往需求的关系 */}
                    <div
                      ref={(el) => {
                        sectionRefs.current[`${segment.segment_id}:relation`] = el;
                      }}
                      data-testid={`segment-section-relation-${segment.segment_id}`}
                      className="flex flex-col gap-[5px]"
                    >
                      {!isStreaming || exp?.sections.relation ? (
                        <p className="flex items-center gap-[7px] text-[13px] font-bold leading-[19px] text-[#0F172A] dark:text-ink-primary">
                          <Link2
                            className="h-[22px] w-[22px] shrink-0 rounded-lg bg-speaker-teal/10 p-1 text-speaker-teal"
                            aria-hidden="true"
                          />
                          <span>和以往需求的关系</span>
                        </p>
                      ) : null}

                      <div className="flex flex-col gap-[6px]">
                        <div className="text-[12.5px] font-normal leading-[1.55] text-[#334155] dark:text-ink-primary">
                          {exp?.verbosity === 'concise' && !isStreaming ? (
                            <span className="text-ink-muted">简洁模式未生成历史关系</span>
                          ) : exp?.sections.relation ? (
                            <MarkdownChunkRenderer
                              content={exp.sections.relation}
                              highlightTerms={activeTerms}
                              className="text-sm leading-[1.75] text-ink-secondary dark:text-ink-primary"
                            />
                          ) : isStreaming ? (
                            <div
                              role="status"
                              aria-busy="true"
                              className="flex flex-col gap-[8px] rounded-[8px] border-l-[3px] border-brand bg-callout px-3 py-2.5"
                            >
                              <p className="text-[11.5px] font-medium leading-[17px] text-brand dark:text-brand-hover">
                                和以往需求的关系 · 正在匹配本地知识库出处…
                              </p>
                              <Skeleton className="h-[11px] w-[90%] rounded-[4px]" />
                              <Skeleton className="h-[11px] w-[68%] rounded-[4px]" />
                            </div>
                          ) : (
                            <span className="italic text-ink-muted">
                              知识库中未找到相关内容
                            </span>
                          )}
                        </div>

                      </div>
                    </div>
                  </>
                ) : null}
                {onReviewScope && !isStreaming && verbosity !== 'concise' && exp?.verbosity !== 'concise' &&
                  !citations.length && (!exp?.sections.relation || exp.sections.relation.includes('知识库中未找到相关内容')) && (
                    <button type="button" className="-mt-2 inline-flex items-center gap-1.5 self-start text-[13px] font-medium text-brand hover:underline"
                      onClick={onReviewScope}>
                      <BookOpen size={15} />更改知识库
                    </button>
                  )}
                <CitationList
                  citations={citations}
                  text={exp?.verbosity === 'concise' ? '' : exp?.sections.relation ?? ''}
                  livePolicy={exp?.liveCitationPolicy}
                  testId={`segment-citations-${segment.segment_id}`}
                  testIdPrefix={`citation-capsule-${segment.segment_id}`}
                  onSelect={onClickCitation}
                />

                {/* Block 4: 建议追问 */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:questions`] = el;
                  }}
                  data-testid={`segment-section-questions-${segment.segment_id}`}
                  className={cn(
                    isStreaming && !exp?.sections.questions && suggestedChips.length === 0
                      ? 'flex flex-wrap items-center gap-[8px]'
                      : 'flex flex-col gap-[5px]',
                  )}
                >
                  {isStreaming && !exp?.sections.questions && suggestedChips.length === 0 ? (
                    <>
                      <span className="text-[11.5px] font-medium leading-[17px] text-ink-muted">
                        建议追问：
                      </span>
                      <div
                        role="status"
                        aria-busy="true"
                        data-testid={`segment-questions-skeleton-${segment.segment_id}`}
                        className="flex flex-wrap items-center gap-[8px]"
                      >
                        <Skeleton className="h-[24px] w-[128px] rounded-full" />
                        <Skeleton className="h-[24px] w-[156px] rounded-full" />
                        <span className="sr-only">正在生成建议追问…</span>
                      </div>
                    </>
                  ) : (
                    <>
                      <p className="flex items-center gap-[7px] text-[13px] font-bold leading-[19px] text-[#0F172A] dark:text-ink-primary">
                        <HelpCircle
                          className="h-[22px] w-[22px] shrink-0 rounded-lg bg-status-warning/10 p-1 text-status-warning"
                          aria-hidden="true"
                        />
                        <span>建议追问</span>
                      </p>
                      <div className="pl-[21px]">
                        {suggestedChips.length > 0 ? (
                          <div className="flex flex-wrap gap-[8px]">
                            {suggestedChips.map((chip, idx) => (
                              <button
                                key={`${segment.segment_id}-chip-${idx}`}
                                disabled={wsDisconnected}
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  if (onAskSuggestedQuestion) {
                                    onAskSuggestedQuestion(chip, segment);
                                  } else {
                                    onAskSegment(segment);
                                  }
                                }}
                                className="inline-flex min-h-[27px] items-center rounded-[8px] border border-[#DCE5F2] bg-[#F8FAFC] px-[11px] py-[3px] text-[11.5px] font-normal text-[#334155] transition-colors hover:border-callout-border hover:bg-brand-soft hover:text-brand dark:border-hairline dark:bg-subtle dark:text-ink-primary dark:hover:text-brand-hover"
                              >
                                {chip}
                                {single && <ArrowUpRight size={15} className="ml-auto shrink-0" />}
                              </button>
                            ))}
                          </div>
                        ) : exp?.sections.questions ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.questions}
                            highlightTerms={activeTerms}
                            className="text-[12.5px] leading-[1.55] text-ink-secondary"
                          />
                        ) : (
                          <span className="text-[12px] italic text-ink-muted">
                            暂无建议追问
                          </span>
                        )}
                      </div>
                    </>
                  )}
                </div>

                {/* Collapsible Raw Transcript Section */}
                {rawTranscriptBlock}

                {/* Clean Visible Feedback & Action Bar (Xiaoqi Screen 01: Zero-Clip Single Row) */}
                <div className="flex flex-wrap items-center justify-between gap-2 whitespace-nowrap border-t border-[#EEF2F7] pt-[9px] text-[11px] text-[#64748B] dark:border-hairline dark:text-ink-muted">
                  <div className="flex flex-wrap items-center gap-[2px]">
                    <button
                      type="button"
                      data-testid={`feedback-up-${segment.segment_id}`}
                      disabled={isSubmittingFeedback || !exp}
                      onClick={(e) => {
                        e.stopPropagation();
                        onFeedback(segment.segment_id, feedback === 1 ? 0 : 1);
                      }}
                      aria-label="有帮助（点赞）"
                      className={cn(
                        'inline-flex shrink-0 items-center gap-[3px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors disabled:opacity-50',
                        feedback === 1
                          ? 'bg-status-success/10 text-emerald-700 dark:text-emerald-300'
                          : 'hover:bg-subtle hover:text-ink-primary',
                      )}
                    >
                      <ThumbsUp className="h-[12.5px] w-[12.5px] shrink-0" />
                      <span>有用</span>
                    </button>

                    <button
                      type="button"
                      data-testid={`feedback-down-${segment.segment_id}`}
                      disabled={isSubmittingFeedback || !exp}
                      onClick={(e) => {
                        e.stopPropagation();
                        onFeedback(segment.segment_id, feedback === -1 ? 0 : -1);
                      }}
                      aria-label="无帮助（点踩）"
                      className={cn(
                        'inline-flex shrink-0 items-center gap-[2px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors disabled:opacity-50',
                        feedback === -1
                          ? 'bg-status-danger/10 text-rose-700 dark:text-rose-300'
                          : 'hover:bg-subtle hover:text-ink-primary',
                      )}
                    >
                      <ThumbsDown className="h-[12.5px] w-[12.5px] shrink-0" />
                      <span className="sr-only">没用</span>
                    </button>

                    <button
                      type="button"
                      data-testid={`copy-explain-${segment.segment_id}`}
                      aria-label={isCopied ? '已复制解释内容' : '复制解释内容'}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleCopyMarkdown(segment);
                      }}
                      className="inline-flex shrink-0 items-center gap-[3px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors hover:bg-subtle hover:text-ink-primary"
                    >
                      {isCopied ? (
                        <Check className="h-[12.5px] w-[12.5px] shrink-0 text-status-success" />
                      ) : (
                        <Copy className="h-[12.5px] w-[12.5px] shrink-0" />
                      )}
                      <span>{isCopied ? '已复制' : '复制'}</span>
                    </button>

                    {!single && renderCardActions(segment, isStreaming)}
                  </div>

                  <div className="flex flex-wrap items-center gap-[2px]">
                    <button
                      type="button"
                      data-testid={`toggle-raw-transcript-${segment.segment_id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        toggleExpandRaw(segment.segment_id);
                      }}
                      className="inline-flex shrink-0 items-center gap-[2px] rounded-[6px] px-[4px] py-[2px] font-medium transition-colors hover:bg-subtle hover:text-ink-primary"
                    >
                      {isExpanded ? (
                        <>
                          <ChevronUp className="h-3 w-3 shrink-0" />
                          <span>收起原句</span>
                        </>
                      ) : (
                        <>
                          <ChevronDown className="h-3 w-3 shrink-0" />
                          <span>原句</span>
                        </>
                      )}
                    </button>

                    {!single && <button
                      type="button"
                      data-testid={`ask-segment-${segment.segment_id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onAskSegment(segment);
                      }}
                      className="inline-flex shrink-0 items-center gap-[3px] rounded-full bg-[#EFF6FF] px-[7px] py-[2px] font-medium text-[#2563EB] transition-colors hover:bg-brand-soft dark:bg-brand-soft dark:text-brand-bright"
                    >
                      <MessageSquarePlus className="h-3 w-3 shrink-0" />
                      <span>追问</span>
                    </button>}
                  </div>
                </div>
              </article>
            );
          })}
        </div>

        {/* Floating Resume-Follow Button when user scrolled up */}
        {showResumeButton ? (
          <button
            type="button"
            data-testid="explain-resume-follow-btn"
            onClick={resumeFollow}
            className="absolute bottom-3 right-6 z-20 inline-flex items-center gap-1.5 rounded-full border border-brand/30 bg-brand px-3 py-1.5 text-xs font-medium text-white shadow-popover transition-transform hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
          >
            <ArrowDown className="h-3.5 w-3.5" />
            <span>有新内容 · 回到最新</span>
          </button>
        ) : null}
      </div>
      {single && current && (
        <nav aria-label="解释卡片导航" className="ling-card-navigation">
          <button type="button" disabled={index <= 0} onClick={() => turnPage(index - 1)}>
            <ChevronLeft size={16} />上一段
          </button>
          {current.status !== 'failed' && (
            <button type="button" data-testid={`ask-segment-${current.segment_id}`}
              onClick={() => {
                setSelectedId(current.segment_id);
                onAskSegment(current);
              }}>
              <MessageSquarePlus size={16} />追问原卡
            </button>
          )}
          <button type="button" disabled={index >= ordered.length - 1} onClick={() => turnPage(index + 1)}>
            下一段<ChevronRight size={16} />
          </button>
        </nav>
      )}
    </section>
  );
}
