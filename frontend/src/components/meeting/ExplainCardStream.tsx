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
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  GitBranch,
  GitMerge,
  HelpCircle,
  MessageCircle,
  MessageSquarePlus,
  Minimize2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  WifiOff,
} from 'lucide-react';
import { toast } from 'sonner';
import iconCopy from '../../assets/figma/icon-copy.svg';
import iconMaximize from '../../assets/figma/icon-maximize.svg';
import iconPaperclip from '../../assets/figma/icon-paperclip.svg';
import iconPin from '../../assets/figma/icon-pin.svg';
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
  utterances: MeetingUtterance[];
  verbosity: ExplainVerbosity;
  explainingNow: boolean;
  regeneratingSegmentIds: Record<string, boolean>;
  feedbackSubmittingIds: Record<string, boolean>;
  canTriggerExplain: boolean;
  activeTerms?: readonly KbTermItem[];
  bookmarkedSegmentIds?: Record<string, boolean>;
  onToggleBookmark?: (segmentId: string) => void;
  onChangeVerbosity: (verbosity: ExplainVerbosity) => void;
  onExplainNow: () => void;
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
  segments,
  utterances,
  verbosity,
  explainingNow: _explainingNow,
  regeneratingSegmentIds,
  feedbackSubmittingIds,
  canTriggerExplain: _canTriggerExplain,
  activeTerms = [],
  bookmarkedSegmentIds = {},
  onToggleBookmark,
  onChangeVerbosity,
  onExplainNow: _onExplainNow,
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

  const internalScrollRef = useRef<HTMLDivElement | null>(null);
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

  return (
    <section
      aria-label="人话解释卡片流"
      data-testid="m4-explain-placeholder"
      className={cn(
        'flex h-full min-h-0 flex-1 flex-col bg-canvas',
        isFullscreen && 'rounded-none md:rounded-2xl md:border md:border-hairline md:shadow-modal',
      )}
    >
      {/* Header Toolbar (Figma Screen A: flush on canvas, 16px Bold + 实时跟随 pill on left, 简洁/标准/详细 + 28x28 maximize on right) */}
      <div className="flex shrink-0 items-center justify-between gap-2 px-[24px] pb-[16px] pt-[20px]">
        <div className="flex items-center gap-[10px]">
          <h2 className="text-[16px] font-bold leading-[22px] text-ink-primary">
            人话解释
          </h2>
          <span className="inline-flex items-center rounded-[6px] bg-brand-soft px-[8px] py-[3px] text-[11px] font-medium leading-[16px] text-brand dark:text-brand-hover">
            实时跟随
          </span>
        </div>

        <div className="flex items-center gap-[8px]">
          {/* Verbosity Switcher (简洁 / 标准 / 详细) */}
          <div
            data-testid="explain-verbosity-switcher"
            className="inline-flex items-center gap-[2px] rounded-[8px] bg-subtle p-[3px]"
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
                    'px-[12px] py-[4px] text-[12.5px] leading-[18px] transition-all',
                    active
                      ? 'rounded-[6px] bg-surface font-medium text-ink-primary shadow-card'
                      : 'font-normal text-ink-secondary hover:text-ink-primary',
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
                  className="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[6px] border border-hairline bg-surface transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <img src={iconMaximize} alt="" width={14} height={14} />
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
          className="mx-[24px] mb-3 flex shrink-0 items-center gap-2 rounded-lg border border-status-warning/25 bg-status-warning/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-200"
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
            'flex-1 space-y-[16px] overflow-y-auto px-[24px] pb-[20px]',
            isFullscreen && 'px-6 pb-6',
          )}
        >
          {segments.length === 0 ? (
            <div className="flex flex-col gap-3">
              {emptyHeaderSlot}
              <EmptyState
                compact
                icon={<Sparkles className="h-5 w-5 text-brand dark:text-brand-hover" />}
                title="等待发言成段或点击「立即解释」"
                description="当停顿 ≥ 2.0s、字数达标或手动触发后，系统将结合实时转写与知识库检索，流式输出大白话解读。"
                className="my-auto min-h-[260px] rounded-[12px] border border-hairline bg-surface shadow-card"
                action={
                  <ul className="mt-2 grid w-full max-w-md grid-cols-1 gap-2 text-left text-xs text-ink-secondary">
                    <li className="flex items-center gap-2 rounded-[8px] bg-canvas px-3.5 py-2">
                      <MessageCircle className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                      <span>
                        <strong className="text-ink-primary">通俗讲了啥</strong>：1~3 句大白话复述
                      </span>
                    </li>
                    {verbosity !== 'concise' ? (
                      <>
                        <li className="flex items-center gap-2 rounded-[8px] bg-canvas px-3.5 py-2">
                          <GitBranch className="h-3.5 w-3.5 shrink-0 text-ink-secondary" />
                          <span>
                            <strong className="text-ink-primary">底层逻辑</strong>：条件、分支与权衡
                          </span>
                        </li>
                        <li className="flex items-center gap-2 rounded-[8px] border-l-[3px] border-brand bg-callout px-3.5 py-2">
                          <BookOpen className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                          <span>
                            <strong className="text-ink-primary">和以往需求的关系</strong>：严格基于知识库出处
                          </span>
                        </li>
                      </>
                    ) : null}
                    <li className="flex items-center gap-2 rounded-[8px] bg-canvas px-3.5 py-2">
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

          {segments.map((segment) => {
            const exp = segment.explanation;
            const isStreaming =
              segment.status === 'streaming' ||
              segment.status === 'pending' ||
              Boolean(regeneratingSegmentIds[segment.segment_id]);
            const isExpanded = Boolean(expandedSegmentIds[segment.segment_id]);
            const isCopied = copiedSegmentId === segment.segment_id;
            const isBookmarked = Boolean(bookmarkedSegmentIds[segment.segment_id]);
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

            if (isPeekCard) {
              return (
                <article
                  key={segment.segment_id}
                  ref={(el) => {
                    cardRefs.current[segment.segment_id] = el;
                  }}
                  data-testid={`segment-card-${segment.segment_id}`}
                  data-follow-target="false"
                  className="group/card mc-card-enter flex flex-col gap-[6px] rounded-[12px] border border-hairline bg-surface px-[20px] pb-[16px] pt-[14px] opacity-85 transition-opacity hover:opacity-100"
                >
                  <p className="tabular-nums-strict text-[12px] font-medium leading-[16px] text-ink-muted">
                    第 {segment.seq_num} 段 · {timeRangeLabel}
                  </p>
                  <div className="text-[13px] font-normal leading-[20px] text-ink-secondary">
                    <MarkdownChunkRenderer
                      content={exp?.sections.talk ?? ''}
                      highlightTerms={activeTerms}
                      className="text-[13px] leading-[20px] text-ink-secondary"
                    />
                  </div>
                </article>
              );
            }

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
                className="group/card mc-card-enter flex flex-col gap-[18px] rounded-[12px] border border-hairline bg-surface px-[24px] pb-[24px] pt-[22px] shadow-card"
              >
                {/* Card Meta Header (Figma Screen A: 第 4 段 · 18:36–18:41 + 多方讨论 on left, pin + copy on right) */}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-[8px]">
                    <span className="tabular-nums-strict text-[12.5px] font-medium leading-[18px] text-ink-muted">
                      第 {segment.seq_num} 段 · {timeRangeLabel}
                    </span>

                    {speakerTagLabel ? (
                      <span className="inline-flex items-center rounded-[6px] bg-subtle px-[7px] py-[2px] text-[11px] font-normal leading-[16px] text-ink-secondary">
                        {speakerTagLabel}
                      </span>
                    ) : null}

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
                        title="主模型超时，已自动切换备用模型完成生成"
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

                  {/* Card Actions (Figma Screen A: icon/pin 15x15 + icon/copy 15x15) */}
                  <div className="flex items-center gap-[12px]">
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
                          'inline-flex h-[22px] items-center justify-center gap-1 rounded-[6px] transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                          isBookmarked && 'bg-status-warning/15 px-1.5 text-[11px] font-medium text-amber-800 dark:text-amber-200',
                        )}
                      >
                        <img src={iconPin} alt="" width={15} height={15} />
                        {isBookmarked ? <span>已标疑</span> : null}
                      </button>
                    ) : null}

                    <button
                      type="button"
                      data-testid={`copy-explain-${segment.segment_id}`}
                      aria-label={isCopied ? '已复制解释内容' : '复制解释内容'}
                      title={isCopied ? '已复制' : '复制解释内容'}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleCopyMarkdown(segment);
                      }}
                      className="inline-flex h-[22px] items-center justify-center rounded-[6px] transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                    >
                      {isCopied ? (
                        <Check className="h-[15px] w-[15px] text-status-success" />
                      ) : (
                        <img src={iconCopy} alt="" width={15} height={15} />
                      )}
                    </button>
                  </div>
                </div>

                {/* Block 1: 通俗讲了啥 */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:talk`] = el;
                  }}
                  data-testid={`segment-section-talk-${segment.segment_id}`}
                  className="flex flex-col gap-[6px]"
                >
                  <p className="flex items-center gap-1.5 text-[13.5px] font-bold leading-[20px] text-ink-primary">
                    <span>通俗讲了啥</span>
                    {isStreaming ? (
                      <span className="text-[11px] font-normal text-ink-muted">
                        （正在流式输出）
                      </span>
                    ) : null}
                  </p>
                  <div className="text-[14px] font-normal leading-[23px] text-ink-primary">
                    {exp?.sections.talk ? (
                      <div className={cn(isStreaming && 'mc-streaming-inline-text')}>
                        <MarkdownChunkRenderer
                          content={exp.sections.talk}
                          highlightTerms={activeTerms}
                          className="text-[14px] leading-[23px] text-ink-primary"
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
                      className="flex flex-col gap-[6px]"
                    >
                      <p className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                        底层逻辑
                      </p>
                      <div className="text-[14px] font-normal leading-[23px] text-ink-secondary">
                        {exp?.sections.logic ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.logic}
                            highlightTerms={activeTerms}
                            className="text-[14px] leading-[23px] text-ink-secondary"
                          />
                        ) : isStreaming ? (
                          <ExplainSectionSkeleton label="正在拆解底层业务逻辑…" lines={2} />
                        ) : (
                          <span className="italic text-ink-muted">暂无底层逻辑拆解</span>
                        )}
                      </div>
                    </div>

                    {/* Block 3: 和以往需求的关系 (Figma Screen A & P2: KbRelationCallout with 3px brand AccentBar) */}
                    <div
                      ref={(el) => {
                        sectionRefs.current[`${segment.segment_id}:relation`] = el;
                      }}
                      data-testid={`segment-section-relation-${segment.segment_id}`}
                      className="flex flex-col gap-[8px]"
                    >
                      {!isStreaming || exp?.sections.relation ? (
                        <p className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                          和以往需求的关系
                        </p>
                      ) : null}
                      <div className="flex w-full items-start overflow-hidden rounded-[10px] bg-callout">
                        <div className="w-[3px] shrink-0 self-stretch bg-brand" aria-hidden="true" />
                        <div className="flex min-w-0 flex-1 flex-col items-start gap-[10px] px-[14px] py-[12px]">
                          <div className="w-full text-[13.5px] font-normal leading-[22px] text-ink-primary">
                            {exp?.sections.relation ? (
                              <MarkdownChunkRenderer
                                content={exp.sections.relation}
                                highlightTerms={activeTerms}
                                className="text-[13.5px] leading-[22px] text-ink-primary"
                              />
                            ) : isStreaming ? (
                              <div role="status" aria-busy="true" className="flex flex-col gap-[8px]">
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

                          {citations.length > 0 ? (
                            <div
                              data-testid={`segment-citations-${segment.segment_id}`}
                              className="flex flex-wrap gap-[6px]"
                            >
                              {citations.map((cit) => (
                                <button
                                  key={`${cit.chunk_id}-${cit.citation_index}`}
                                  type="button"
                                  data-testid={`citation-capsule-${segment.segment_id}-${cit.chunk_id}`}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onClickCitation(cit);
                                  }}
                                  className="inline-flex max-w-full items-center gap-[6px] rounded-[6px] bg-brand-soft px-[10px] py-[5px] text-left text-[12px] font-medium leading-[18px] text-brand transition-colors hover:bg-brand/15 dark:text-brand-hover"
                                  title={cit.snippet || `${cit.doc_name} · ${cit.heading_path}`}
                                >
                                  <span className="inline-flex h-[13px] w-[13px] shrink-0 items-center justify-center">
                                    <img src={iconPaperclip} alt="" width={13} height={13} />
                                  </span>
                                  <span className="truncate">
                                    {cit.doc_name} · {cit.heading_path}
                                  </span>
                                </button>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  </>
                ) : citations.length > 0 ? (
                  <div
                    data-testid={`segment-citations-${segment.segment_id}`}
                    className="flex flex-wrap gap-[6px]"
                  >
                    {citations.map((cit) => (
                      <button
                        key={`${cit.chunk_id}-${cit.citation_index}`}
                        type="button"
                        data-testid={`citation-capsule-${segment.segment_id}-${cit.chunk_id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onClickCitation(cit);
                        }}
                        className="inline-flex max-w-full items-center gap-[6px] rounded-[6px] bg-brand-soft px-[10px] py-[5px] text-left text-[12px] font-medium leading-[18px] text-brand transition-colors hover:bg-brand/15 dark:text-brand-hover"
                      >
                        <span className="inline-flex h-[13px] w-[13px] shrink-0 items-center justify-center">
                          <img src={iconPaperclip} alt="" width={13} height={13} />
                        </span>
                        <span className="truncate">
                          {cit.doc_name} · {cit.heading_path}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null}

                {/* Block 4: 建议追问 (Figma Screen A: SuggestionChip pills / Screen P2: inline skeleton pills) */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:questions`] = el;
                  }}
                  data-testid={`segment-section-questions-${segment.segment_id}`}
                  className={cn(
                    isStreaming && !exp?.sections.questions && suggestedChips.length === 0
                      ? 'flex flex-wrap items-center gap-[8px]'
                      : 'flex flex-col gap-[8px]',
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
                      <p className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                        建议追问
                      </p>
                      {suggestedChips.length > 0 ? (
                        <div className="flex flex-wrap gap-[8px]">
                          {suggestedChips.map((chip, idx) => (
                            <button
                              key={`${segment.segment_id}-chip-${idx}`}
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                if (onAskSuggestedQuestion) {
                                  onAskSuggestedQuestion(chip, segment);
                                } else {
                                  onAskSegment(segment);
                                }
                              }}
                              className="inline-flex items-center rounded-full border border-hairline bg-subtle px-[12px] py-[6px] text-[12px] font-normal leading-[18px] text-ink-primary transition-colors hover:border-callout-border hover:bg-brand-soft hover:text-brand dark:hover:text-brand-hover"
                            >
                              {chip}
                            </button>
                          ))}
                        </div>
                      ) : exp?.sections.questions ? (
                        <MarkdownChunkRenderer
                          content={exp.sections.questions}
                          highlightTerms={activeTerms}
                          className="text-[13.5px] leading-[22px] text-ink-secondary"
                        />
                      ) : (
                        <span className="text-[13px] italic text-ink-muted">
                          暂无建议追问
                        </span>
                      )}
                    </>
                  )}
                </div>

                {/* Collapsible Raw Transcript Section */}
                {isExpanded ? (
                  <div
                    data-testid={`segment-raw-transcript-${segment.segment_id}`}
                    className="rounded-[8px] border border-hairline bg-canvas px-3 py-2 text-xs text-ink-secondary"
                  >
                    <div className="mb-1 font-semibold text-ink-muted">
                      关联原始转写句：
                    </div>
                    {matchedUtterances.length > 0 ? (
                      <ul className="space-y-1">
                        {matchedUtterances.map((u) => (
                          <li key={u.utterance_id} className="leading-relaxed">
                            <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                              [{formatDurationMs(u.start_ms)}]
                            </span>{' '}
                            <span className="font-semibold text-ink-primary">
                              {u.speaker_name}：
                            </span>
                            <span>
                              <HighlightedTermText
                                text={u.text}
                                activeTerms={activeTerms}
                              />
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="whitespace-pre-wrap leading-relaxed">
                        <HighlightedTermText
                          text={segment.raw_text}
                          activeTerms={activeTerms}
                        />
                      </p>
                    )}
                  </div>
                ) : null}

                {/* Subtle Hover-Revealed Secondary Card Actions (zero resting height & gap so card proportions match Figma 1:1) */}
                <div className="-mt-[18px] flex max-h-0 flex-wrap items-center justify-between gap-2 overflow-hidden text-[11px] opacity-0 transition-all duration-150 focus-within:mt-0 focus-within:max-h-12 focus-within:opacity-100 group-hover/card:mt-0 group-hover/card:max-h-12 group-hover/card:opacity-100">
                  <div className="flex items-center gap-1.5">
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
                        'inline-flex items-center gap-1 rounded-[6px] px-2 py-0.5 font-medium transition-colors disabled:opacity-50',
                        feedback === 1
                          ? 'bg-status-success/10 text-emerald-700 dark:text-emerald-300'
                          : 'text-ink-muted hover:bg-subtle hover:text-ink-primary',
                      )}
                    >
                      <ThumbsUp className="h-3 w-3" />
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
                        'inline-flex items-center gap-1 rounded-[6px] px-2 py-0.5 font-medium transition-colors disabled:opacity-50',
                        feedback === -1
                          ? 'bg-status-danger/10 text-rose-700 dark:text-rose-300'
                          : 'text-ink-muted hover:bg-subtle hover:text-ink-primary',
                      )}
                    >
                      <ThumbsDown className="h-3 w-3" />
                      <span>没用</span>
                    </button>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      data-testid={`toggle-raw-transcript-${segment.segment_id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        toggleExpandRaw(segment.segment_id);
                      }}
                      className="inline-flex items-center gap-1 rounded-[6px] px-2 py-0.5 font-medium text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
                    >
                      {isExpanded ? (
                        <>
                          <ChevronUp className="h-3 w-3" />
                          <span>收起原句</span>
                        </>
                      ) : (
                        <>
                          <ChevronDown className="h-3 w-3" />
                          <span>原句</span>
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      data-testid={`regenerate-explain-${segment.segment_id}`}
                      disabled={isStreaming}
                      onClick={(e) => {
                        e.stopPropagation();
                        onRegenerate(segment.segment_id);
                      }}
                      className="inline-flex items-center gap-1 rounded-[6px] px-2 py-0.5 font-medium text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50"
                    >
                      <RefreshCw
                        className={cn('h-3 w-3', isStreaming && 'animate-spin')}
                      />
                      <span>重新生成</span>
                    </button>

                    <button
                      type="button"
                      data-testid={`ask-segment-${segment.segment_id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onAskSegment(segment);
                      }}
                      className="inline-flex items-center gap-1 rounded-[6px] bg-brand-soft px-2 py-0.5 font-medium text-brand transition-colors hover:bg-brand/15 dark:text-brand-hover"
                    >
                      <MessageSquarePlus className="h-3 w-3" />
                      <span>追问</span>
                    </button>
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
    </section>
  );
}
