import { useCallback, useMemo, useRef, useState, type MutableRefObject } from 'react';
import {
  ArrowDown,
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  GitBranch,
  GitMerge,
  HelpCircle,
  Loader2,
  Maximize2,
  MessageCircle,
  MessageSquarePlus,
  Minimize2,
  Paperclip,
  Pin,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  WifiOff,
  Zap,
} from 'lucide-react';
import { toast } from 'sonner';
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
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';
import { useStreamingFollowScroll } from '../../hooks/useStreamingFollowScroll';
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
  onClickCitation: (citation: CitationItem) => void;
  scrollContainerRef?: MutableRefObject<HTMLDivElement | null>;
  isFullscreen?: boolean;
  onEnterFullscreen?: () => void;
  onExitFullscreen?: () => void;
  wsDisconnected?: boolean;
}

const VERBOSITY_OPTIONS: Array<{ value: ExplainVerbosity; label: string }> = [
  { value: 'concise', label: '简洁' },
  { value: 'standard', label: '标准' },
  { value: 'detailed', label: '详细' },
];

export function ExplainCardStream({
  segments,
  utterances,
  verbosity,
  explainingNow,
  regeneratingSegmentIds,
  feedbackSubmittingIds,
  canTriggerExplain,
  activeTerms = [],
  bookmarkedSegmentIds = {},
  onToggleBookmark,
  onChangeVerbosity,
  onExplainNow,
  onRegenerate,
  onFeedback,
  onAskSegment,
  onClickCitation,
  scrollContainerRef,
  isFullscreen = false,
  onEnterFullscreen,
  onExitFullscreen,
  wsDisconnected = false,
}: ExplainCardStreamProps) {
  const [expandedSegmentIds, setExpandedSegmentIds] = useState<Record<string, boolean>>(
    {},
  );
  const [copiedSegmentId, setCopiedSegmentId] = useState<string | null>(null);
  const [pinnedSegmentId, setPinnedSegmentId] = useState<string | null>(null);

  const internalScrollRef = useRef<HTMLDivElement | null>(null);
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});

  // M7-FE-002 AC-6: During 2-way concurrency, follow user-selected streaming card or latest active segment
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
        isFullscreen
          ? 'rounded-none border-hairline bg-surface md:rounded-2xl md:border md:shadow-modal'
          : 'rounded-none border-0',
      )}
    >
      {/* Header Toolbar */}
      <div className="flex h-[46px] shrink-0 items-center justify-between gap-2 border-b border-hairline bg-canvas/90 px-5">
        <div className="flex items-center gap-2">
          <h2 className="text-[14px] font-semibold tracking-tight text-ink-primary">人话解释</h2>
          <Badge variant="brand" size="sm" shape="pill" className="tabular-nums-strict">
            {segments.length > 0 ? `${segments.length} 段` : '实时跟随'}
          </Badge>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Verbosity Switcher (concise / standard / detailed) */}
          <div
            data-testid="explain-verbosity-switcher"
            className="inline-flex rounded-lg bg-subtle p-0.5 text-[11px]"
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
                    'rounded-md px-2 py-0.5 font-medium transition-all',
                    active
                      ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                      : 'text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          {/* Explain Now Button */}
          <button
            type="button"
            data-testid="explain-now-btn"
            disabled={!canTriggerExplain || explainingNow}
            onClick={onExplainNow}
            className="inline-flex h-7 items-center gap-1 rounded-lg border border-brand/25 bg-brand-soft px-2.5 text-xs font-medium text-brand transition-colors hover:bg-brand/15 disabled:cursor-not-allowed disabled:opacity-50 dark:text-brand-hover"
            title="立即切分当前缓冲发言并生成人话解释"
          >
            {explainingNow ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Zap className="h-3.5 w-3.5" />
            )}
            <span>立即解释当前段</span>
          </button>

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
                  className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <Maximize2 className="h-3.5 w-3.5" />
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
          className="flex shrink-0 items-center gap-2 border-b border-status-warning/25 bg-status-warning/10 px-4 py-1.5 text-xs text-amber-800 dark:text-amber-200"
        >
          <WifiOff className="h-3.5 w-3.5 shrink-0 text-status-warning" />
          <span>实时连接已断开，已生成的解释卡片保持只读，重连后自动恢复流式更新。</span>
        </div>
      ) : null}

      {/* Card Stream Body */}
      <div className="relative flex min-h-0 flex-1 flex-col bg-canvas/55 dark:bg-canvas/45">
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
            'flex-1 space-y-4 overflow-y-auto p-4',
            isFullscreen && 'p-6',
          )}
        >
        {segments.length === 0 ? (
          <EmptyState
            compact
            icon={<Sparkles className="h-5 w-5 text-brand dark:text-brand-hover" />}
            title="等待发言成段或点击「立即解释当前段」"
            description="当停顿 ≥ 2.0s、字数达标或手动触发后，系统将结合实时转写与知识库检索，流式输出 Granola 风格大白话解读。"
            className="my-auto min-h-[260px] rounded-2xl border border-hairline/80 bg-surface shadow-card"
            action={
              <ul className="mt-2 grid w-full max-w-md grid-cols-1 gap-2 text-left text-xs text-ink-secondary">
                <li className="flex items-center gap-2 rounded-xl bg-canvas px-3.5 py-2">
                  <MessageCircle className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                  <span>
                    <strong className="text-ink-primary">他在说什么</strong>：1~3 句大白话复述
                  </span>
                </li>
                {verbosity !== 'concise' ? (
                  <>
                    <li className="flex items-center gap-2 rounded-xl bg-canvas px-3.5 py-2">
                      <GitBranch className="h-3.5 w-3.5 shrink-0 text-ink-secondary" />
                      <span>
                        <strong className="text-ink-primary">业务逻辑</strong>：条件、分支与边界
                      </span>
                    </li>
                    <li className="flex items-center gap-2 rounded-xl border-l-[3px] border-brand bg-callout px-3.5 py-2">
                      <BookOpen className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                      <span>
                        <strong className="text-ink-primary">和以往需求的关系</strong>：严格基于知识库出处
                      </span>
                    </li>
                  </>
                ) : null}
                <li className="flex items-center gap-2 rounded-xl bg-canvas px-3.5 py-2">
                  <HelpCircle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
                  <span>
                    <strong className="text-ink-primary">你可以问</strong>：可直接抛出的边界与异常问题
                  </span>
                </li>
              </ul>
            }
          />
        ) : null}

        {segments.map((segment) => {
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

          const citations = exp?.citations ?? [];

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
              className="mc-card-enter rounded-2xl border border-hairline/80 bg-surface p-6 shadow-card transition-shadow hover:shadow-popover/50"
            >
              {/* Card Header */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="tabular-nums-strict rounded-md bg-brand-soft px-1.5 py-0.5 font-mono text-[11px] font-semibold text-brand dark:text-brand-hover">
                    #{segment.seq_num}
                  </span>
                  <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                    [{formatDurationMs(segment.start_ms)}]
                  </span>
                  <span
                    className="inline-block h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: segment.speaker_color || '#3370FF' }}
                    aria-hidden="true"
                  />
                  <span
                    className="font-semibold"
                    style={{ color: segment.speaker_color || '#3370FF' }}
                  >
                    {segment.speaker_name}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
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
                    >
                      <Loader2 className="h-3 w-3 animate-spin" />
                      <span>生成中…</span>
                    </Badge>
                  ) : null}

                  {onToggleBookmark ? (
                    <button
                      type="button"
                      data-testid={`bookmark-segment-${segment.segment_id}`}
                      aria-pressed={Boolean(bookmarkedSegmentIds[segment.segment_id])}
                      title={
                        bookmarkedSegmentIds[segment.segment_id]
                          ? '取消标疑/重点标记'
                          : '标记为没听懂/重点 (Alt+Shift+B)'
                      }
                      onClick={(e) => {
                        e.stopPropagation();
                        onToggleBookmark(segment.segment_id);
                      }}
                      className={cn(
                        'inline-flex h-6 items-center gap-1 rounded-md border px-1.5 text-[11px] font-medium transition-colors',
                        bookmarkedSegmentIds[segment.segment_id]
                          ? 'border-status-warning/50 bg-status-warning/15 text-amber-800 dark:text-amber-200'
                          : 'border-hairline bg-surface text-ink-muted hover:bg-subtle hover:text-ink-primary',
                      )}
                    >
                      <Pin className="h-3 w-3" />
                      {bookmarkedSegmentIds[segment.segment_id] ? <span>已标疑</span> : null}
                    </button>
                  ) : null}
                </div>
              </div>

              {/* Four-Block Structured Explanation (Granola Airy Editorial Layout · Zero Card-in-Card) */}
              <div className="mt-4 space-y-4">
                {/* Block 1: 他在说什么 */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:talk`] = el;
                  }}
                  data-testid={`segment-section-talk-${segment.segment_id}`}
                  className="space-y-1.5"
                >
                  <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                    <MessageCircle className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                    <span>他在说什么</span>
                  </div>
                  <div className="text-[14px] leading-6 text-ink-primary">
                    {exp?.sections.talk ? (
                      <MarkdownChunkRenderer
                        content={exp.sections.talk}
                        highlightTerms={activeTerms}
                        className="text-[14px] leading-6 text-ink-primary"
                      />
                    ) : (
                      <span className="italic text-ink-muted">
                        {isStreaming ? '正在提炼人话复述…' : '暂无内容'}
                      </span>
                    )}
                    {isStreaming && exp?.sections.talk ? (
                      <span className="mc-streaming-cursor" aria-hidden="true" />
                    ) : null}
                  </div>
                </div>

                {/* Block 2 & 3 hidden in concise mode */}
                {verbosity !== 'concise' ? (
                  <>
                    {/* Block 2: 业务逻辑 */}
                    <div
                      ref={(el) => {
                        sectionRefs.current[`${segment.segment_id}:logic`] = el;
                      }}
                      data-testid={`segment-section-logic-${segment.segment_id}`}
                      className="space-y-1.5"
                    >
                      <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                        <GitBranch className="h-3.5 w-3.5 shrink-0 text-ink-secondary" />
                        <span>业务逻辑</span>
                      </div>
                      <div className="text-[14px] leading-6 text-ink-secondary">
                        {exp?.sections.logic ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.logic}
                            highlightTerms={activeTerms}
                            className="text-[14px] leading-6 text-ink-secondary"
                          />
                        ) : (
                          <span className="italic text-ink-muted">
                            {isStreaming ? '正在拆解业务条件与分支…' : '暂无业务逻辑拆解'}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Block 3: 和以往需求的关系 (Single 3px Left-Accented Callout) */}
                    <div
                      ref={(el) => {
                        sectionRefs.current[`${segment.segment_id}:relation`] = el;
                      }}
                      data-testid={`segment-section-relation-${segment.segment_id}`}
                      className="space-y-2"
                    >
                      <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                        <BookOpen className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                        <span>和以往需求的关系</span>
                      </div>
                      <div className="rounded-lg border-l-[3px] border-brand bg-callout px-3.5 py-3">
                        <div className="text-[13.5px] leading-6 text-ink-primary">
                          {exp?.sections.relation ? (
                            <MarkdownChunkRenderer
                              content={exp.sections.relation}
                              highlightTerms={activeTerms}
                              className="text-[13.5px] leading-6 text-ink-primary"
                            />
                          ) : (
                            <span className="italic text-ink-muted">
                              {isStreaming
                                ? '正在比对知识库历史需求…'
                                : '知识库中未找到相关内容'}
                            </span>
                          )}
                        </div>

                        {/* Clickable Citation Capsules */}
                        {citations.length > 0 ? (
                          <div
                            data-testid={`segment-citations-${segment.segment_id}`}
                            className="mt-2.5 flex flex-wrap gap-1.5"
                          >
                            {citations.map((cit) => (
                              <button
                                key={`${cit.chunk_id}-${cit.citation_index}`}
                                type="button"
                                data-testid={`citation-capsule-${segment.segment_id}-${cit.chunk_id}`}
                                onClick={() => onClickCitation(cit)}
                                className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-callout-border bg-brand-soft/80 px-2.5 py-1 text-left text-[12px] font-medium text-brand transition-colors hover:border-brand/50 hover:bg-brand-soft dark:text-brand-hover"
                                title={cit.snippet || `${cit.doc_name} › ${cit.heading_path}`}
                              >
                                <Paperclip className="h-3 w-3 shrink-0" />
                                <span className="truncate">
                                  {cit.doc_name} › {cit.heading_path}
                                </span>
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </>
                ) : citations.length > 0 ? (
                  <div
                    data-testid={`segment-citations-${segment.segment_id}`}
                    className="flex flex-wrap gap-1.5"
                  >
                    {citations.map((cit) => (
                      <button
                        key={`${cit.chunk_id}-${cit.citation_index}`}
                        type="button"
                        data-testid={`citation-capsule-${segment.segment_id}-${cit.chunk_id}`}
                        onClick={() => onClickCitation(cit)}
                        className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-callout-border bg-brand-soft/80 px-2.5 py-1 text-left text-[12px] font-medium text-brand transition-colors hover:border-brand/50 hover:bg-brand-soft dark:text-brand-hover"
                      >
                        <Paperclip className="h-3 w-3 shrink-0" />
                        <span className="truncate">
                          {cit.doc_name} › {cit.heading_path}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null}

                {/* Block 4: 你可以问 */}
                <div
                  ref={(el) => {
                    sectionRefs.current[`${segment.segment_id}:questions`] = el;
                  }}
                  data-testid={`segment-section-questions-${segment.segment_id}`}
                  className="space-y-1.5 border-t border-hairline/70 pt-3"
                >
                  <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-primary">
                    <HelpCircle className="h-3.5 w-3.5 shrink-0 text-status-warning" />
                    <span>你可以问</span>
                  </div>
                  <div className="text-[13.5px] leading-6 text-ink-secondary">
                    {exp?.sections.questions ? (
                      <MarkdownChunkRenderer
                        content={exp.sections.questions}
                        highlightTerms={activeTerms}
                        className="text-[13.5px] leading-6 text-ink-secondary"
                      />
                    ) : (
                      <span className="italic text-ink-muted">
                        {isStreaming ? '正在生成建议追问…' : '暂无建议追问'}
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Collapsible Raw Transcript Section */}
              {isExpanded ? (
                <div
                  data-testid={`segment-raw-transcript-${segment.segment_id}`}
                  className="mt-2.5 rounded-lg border border-hairline bg-subtle/50 px-3 py-2 text-xs text-ink-secondary"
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

              {/* Card Action Footer */}
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-2.5 text-xs">
                <div className="flex items-center gap-1">
                  {/* Like 👍 */}
                  <button
                    type="button"
                    data-testid={`feedback-up-${segment.segment_id}`}
                    disabled={isSubmittingFeedback || !exp}
                    onClick={() =>
                      onFeedback(segment.segment_id, feedback === 1 ? 0 : 1)
                    }
                    aria-label="有帮助（点赞）"
                    className={cn(
                      'inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors disabled:opacity-50',
                      feedback === 1
                        ? 'border-status-success/40 bg-status-success/10 text-emerald-700 dark:text-emerald-300'
                        : 'border-hairline bg-surface text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <ThumbsUp className="h-3 w-3" />
                    <span>有用</span>
                  </button>

                  {/* Dislike 👎 */}
                  <button
                    type="button"
                    data-testid={`feedback-down-${segment.segment_id}`}
                    disabled={isSubmittingFeedback || !exp}
                    onClick={() =>
                      onFeedback(segment.segment_id, feedback === -1 ? 0 : -1)
                    }
                    aria-label="无帮助（点踩）"
                    className={cn(
                      'inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors disabled:opacity-50',
                      feedback === -1
                        ? 'border-status-danger/40 bg-status-danger/10 text-rose-700 dark:text-rose-300'
                        : 'border-hairline bg-surface text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <ThumbsDown className="h-3 w-3" />
                    <span>没用</span>
                  </button>

                  {/* Copy Markdown */}
                  <button
                    type="button"
                    data-testid={`copy-explain-${segment.segment_id}`}
                    onClick={() => void handleCopyMarkdown(segment)}
                    className="inline-flex items-center gap-1 rounded-md border border-hairline bg-surface px-2 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary"
                  >
                    {isCopied ? (
                      <>
                        <Check className="h-3 w-3 text-status-success" />
                        <span className="text-status-success">已复制</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        <span>复制</span>
                      </>
                    )}
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  {/* Expand/Collapse Raw Transcript */}
                  <button
                    type="button"
                    data-testid={`toggle-raw-transcript-${segment.segment_id}`}
                    onClick={() => toggleExpandRaw(segment.segment_id)}
                    className="inline-flex items-center gap-1 rounded-md border border-hairline bg-surface px-2 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary"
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

                  {/* Regenerate */}
                  <button
                    type="button"
                    data-testid={`regenerate-explain-${segment.segment_id}`}
                    disabled={isStreaming}
                    onClick={() => onRegenerate(segment.segment_id)}
                    className="inline-flex items-center gap-1 rounded-md border border-hairline bg-surface px-2 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50"
                  >
                    <RefreshCw
                      className={cn('h-3 w-3', isStreaming && 'animate-spin')}
                    />
                    <span>重新生成</span>
                  </button>

                  {/* Follow-up Ask on this segment */}
                  <button
                    type="button"
                    data-testid={`ask-segment-${segment.segment_id}`}
                    onClick={() => onAskSegment(segment)}
                    className="inline-flex items-center gap-1 rounded-md border border-brand/25 bg-brand-soft px-2.5 py-1 text-[11px] font-medium text-brand transition-colors hover:bg-brand/15 dark:text-brand-hover"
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

        {/* Floating Resume-Follow Button when user scrolled up (M7-FE-002 AC-5) */}
        {showResumeButton ? (
          <button
            type="button"
            data-testid="explain-resume-follow-btn"
            onClick={resumeFollow}
            className="absolute bottom-3 right-4 z-20 inline-flex items-center gap-1.5 rounded-full border border-brand/30 bg-brand px-3 py-1.5 text-xs font-medium text-white shadow-popover transition-transform hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
          >
            <ArrowDown className="h-3.5 w-3.5" />
            <span>有新内容 · 回到最新</span>
          </button>
        ) : null}
      </div>
    </section>
  );
}
