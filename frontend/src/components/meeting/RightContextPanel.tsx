import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type MutableRefObject,
  type ReactNode,
} from 'react';
import {
  AlertCircle,
  ArrowDown,
  BookOpen,
  FileText,
  Hash,
  Layers,
  Loader2,
  Maximize2,
  MessageSquare,
  Minimize2,
  Quote,
  Sparkles,
  WifiOff,
} from 'lucide-react';
import { useStreamingFollowScroll } from '../../hooks/useStreamingFollowScroll';
import type { RightPreviewState } from '../../stores/meetingStore';
import type { CitationItem, MeetingQaItem } from '../../types/contract';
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

export interface PrdPreviewBodyProps {
  preview: RightPreviewState;
  active?: boolean;
  onSelectChunk?: (chunkId: string) => void;
  scrollRef?: MutableRefObject<HTMLDivElement | null>;
  testIdPrefix?: string;
}

export function PrdPreviewBody({
  preview,
  active = true,
  onSelectChunk,
  scrollRef,
  testIdPrefix = 'right',
}: PrdPreviewBodyProps) {
  const [docViewMode, setDocViewMode] = useState<'chunks' | 'full'>('chunks');
  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (active && preview.highlightChunkId) {
      setDocViewMode('chunks');
    }
  }, [active, preview.highlightChunkId]);

  useEffect(() => {
    if (
      !active ||
      docViewMode !== 'chunks' ||
      !preview.highlightChunkId ||
      !preview.data
    ) {
      return;
    }
    const targetEl = chunkRefs.current[preview.highlightChunkId];
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [active, docViewMode, preview.highlightChunkId, preview.data]);

  return (
    <div
      data-testid={`${testIdPrefix}-prd-preview-panel`}
      className="flex min-h-0 flex-1 flex-col overflow-hidden"
    >
      {preview.loading ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-xs text-ink-secondary">
          <Loader2 className="h-5 w-5 animate-spin text-brand" />
          <span>正在加载 PRD 原文与命中分块…</span>
        </div>
      ) : preview.error ? (
        <div className="m-1 flex items-start gap-2 rounded-xl border border-status-danger/25 bg-status-danger/10 p-3 text-xs text-rose-700 dark:text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
          <div>
            <div className="font-semibold">无法加载 PRD 原文</div>
            <p className="mt-0.5">{preview.error}</p>
          </div>
        </div>
      ) : !preview.data ? (
        <EmptyState
          compact
          icon={<BookOpen className="h-5 w-5" />}
          title="尚未选择原文出处"
          description="点击解释卡片或追问回答中的「文档 · 章节」出处胶囊，即可在此展开原文并自动高亮对应分块。"
          className="my-auto flex-1"
        />
      ) : (
        <>
          <div className="shrink-0 rounded-[10px] border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2.5 dark:border-hairline dark:bg-canvas">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-1.5">
                <FileText className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                <span
                  data-testid={`${testIdPrefix}-preview-doc-name`}
                  className="truncate text-xs font-semibold text-ink-primary"
                  title={preview.data.document.filename}
                >
                  {preview.data.document.filename}
                </span>
                {preview.data.document.version ? (
                  <Badge variant="brand" size="sm" shape="pill">
                    {preview.data.document.version}
                  </Badge>
                ) : null}
              </div>
            </div>

            <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5">
              <div className="inline-flex rounded-[7px] bg-subtle p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setDocViewMode('chunks')}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-[5px] px-2 py-0.5 font-medium transition-colors',
                    docViewMode === 'chunks'
                      ? 'bg-surface text-brand shadow-card dark:text-brand-hover'
                      : 'text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  <Layers className="h-3 w-3" />
                  <span>分块 ({preview.data.chunks.length})</span>
                </button>
                <button
                  type="button"
                  onClick={() => setDocViewMode('full')}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-[5px] px-2 py-0.5 font-medium transition-colors',
                    docViewMode === 'full'
                      ? 'bg-surface text-brand shadow-card dark:text-brand-hover'
                      : 'text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  <BookOpen className="h-3 w-3" />
                  <span>全文</span>
                </button>
              </div>

              {preview.highlightChunkId ? (
                <Badge variant="brand" size="sm" shape="pill">
                  <Sparkles className="h-3 w-3" />
                  <span>已高亮定位命中分块</span>
                </Badge>
              ) : null}
            </div>
          </div>

          <div
            ref={(el) => {
              if (scrollRef) {
                scrollRef.current = el;
              }
            }}
            className="mt-3 flex-1 space-y-2.5 overflow-y-auto"
          >
            {docViewMode === 'full' ? (
              <div className="rounded-[10px] border border-hairline bg-canvas p-3">
                <MarkdownChunkRenderer
                  content={preview.data.content_md}
                  className="text-xs"
                />
              </div>
            ) : (
              preview.data.chunks.map((chunk) => {
                const isHighlighted = preview.highlightChunkId === chunk.id;
                return (
                  <div
                    key={chunk.id}
                    ref={(el) => {
                      chunkRefs.current[chunk.id] = el;
                    }}
                    data-testid={`preview-chunk-${chunk.id}`}
                    data-highlighted={isHighlighted ? 'true' : 'false'}
                    onClick={() => onSelectChunk?.(chunk.id)}
                    className={cn(
                      'cursor-pointer rounded-[10px] border p-3 transition-all',
                      isHighlighted
                        ? 'border-callout-border bg-callout shadow-card ring-1 ring-brand/25'
                        : 'border-hairline bg-surface hover:border-border-soft',
                    )}
                  >
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 border-b border-hairline pb-1.5">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span
                          className={cn(
                            'tabular-nums-strict inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                            isHighlighted
                              ? 'bg-brand-soft text-brand dark:text-brand-hover'
                              : 'bg-subtle text-ink-secondary',
                          )}
                        >
                          <Hash className="h-2.5 w-2.5" />
                          {chunk.chunk_index + 1}
                        </span>
                        <span
                          className="truncate text-[11px] font-semibold text-brand dark:text-brand-hover"
                          title={chunk.heading_path || '正文'}
                        >
                          {chunk.heading_path || '正文'}
                        </span>
                      </div>

                      {isHighlighted ? (
                        <span
                          data-testid="highlighted-chunk-badge"
                          className="rounded-full bg-brand px-2 py-0.5 text-[10px] font-semibold text-white"
                        >
                          命中片段
                        </span>
                      ) : null}
                    </div>

                    <MarkdownChunkRenderer
                      content={chunk.content}
                      className="text-xs"
                    />
                  </div>
                );
              })
            )}
          </div>
        </>
      )}
    </div>
  );
}

export interface RightContextPanelProps {
  activeTab: 'ask' | 'preview';
  qas: MeetingQaItem[];
  preview: RightPreviewState;
  onChangeTab: (tab: 'ask' | 'preview') => void;
  onClickCitation: (citation: CitationItem) => void;
  onSelectChunk?: (chunkId: string) => void;
  scrollContainerRef?: MutableRefObject<HTMLDivElement | null>;
  isFullscreen?: boolean;
  onEnterFullscreen?: () => void;
  onExitFullscreen?: () => void;
  wsDisconnected?: boolean;
  footerSlot?: ReactNode;
}

export function RightContextPanel({
  activeTab,
  qas,
  preview,
  onChangeTab,
  onClickCitation,
  onSelectChunk,
  scrollContainerRef,
  isFullscreen = false,
  onEnterFullscreen,
  onExitFullscreen,
  wsDisconnected = false,
  footerSlot,
}: RightContextPanelProps) {
  const askScrollRef = useRef<HTMLDivElement | null>(null);
  const qaItemRefs = useRef<Record<string, HTMLElement | null>>({});
  const qaAnswerRefs = useRef<Record<string, HTMLElement | null>>({});

  const activeStreamingQa = useMemo(() => {
    const streaming = qas.filter((qa) => qa.status === 'streaming');
    return streaming.length > 0 ? streaming[streaming.length - 1] : null;
  }, [qas]);

  const askContentRevision = useMemo(() => {
    if (!activeStreamingQa) {
      return 'idle';
    }
    return `${activeStreamingQa.ask_id}:${activeStreamingQa.answer_md?.length ?? 0}`;
  }, [activeStreamingQa]);

  const getQaElement = useCallback(
    (askId: string) => qaItemRefs.current[askId] ?? null,
    [],
  );
  const getQaAnswerElement = useCallback(
    (askId: string) => qaAnswerRefs.current[askId] ?? null,
    [],
  );

  const {
    showResumeButton: showAskResumeBtn,
    onContainerScroll: onAskScroll,
    resumeFollow: resumeAskFollow,
  } = useStreamingFollowScroll({
    containerRef: askScrollRef,
    activeItemId: activeStreamingQa?.ask_id ?? null,
    activeSection: activeStreamingQa ? 'answer' : null,
    isStreaming: activeStreamingQa !== null,
    contentRevision: askContentRevision,
    getItemElement: getQaElement,
    getSectionElement: getQaAnswerElement,
    enabled: activeTab === 'ask',
  });

  return (
    <section
      aria-label="原文与追问面板"
      data-testid="m4-ask-placeholder"
      className={cn(
        'group/context relative flex h-full min-h-0 flex-1 flex-col justify-between rounded-[16px] border border-[#E2E9F5] bg-surface px-[16px] pb-[14px] pt-[14px] shadow-[0_4px_16px_rgba(15,23,42,0.035)] dark:border-hairline',
        isFullscreen && 'rounded-none md:rounded-2xl md:border md:border-hairline md:p-6 md:shadow-modal',
      )}
    >
      {/* Top Area: Segmented Tabs + Scrollable Content */}
      <div className="flex min-h-0 flex-1 flex-col gap-[14px]">
        <div className="flex shrink-0 items-center justify-between gap-2">
          <div
            className="inline-flex h-[32px] items-center gap-[2px] rounded-[9px] bg-[#F1F5F9] p-[3px] dark:bg-subtle"
            role="tablist"
            aria-label="右侧面板视图切换"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'ask'}
              data-testid="right-tab-ask"
              onClick={() => onChangeTab('ask')}
              className={cn(
                'inline-flex h-[26px] items-center justify-center rounded-[7px] px-[12px] text-[12.5px] leading-[18px] transition-all',
                activeTab === 'ask'
                  ? 'bg-surface font-semibold text-[#0F172A] shadow-[0_1px_3px_rgba(15,23,42,0.08)] dark:text-ink-primary'
                  : 'font-medium text-[#64748B] hover:text-ink-primary dark:text-ink-secondary',
              )}
            >
              <span className="whitespace-nowrap">随行追问</span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'preview'}
              data-testid="right-tab-preview"
              onClick={() => onChangeTab('preview')}
              className={cn(
                'inline-flex h-[26px] items-center justify-center gap-1.5 rounded-[7px] px-[12px] text-[12.5px] leading-[18px] transition-all',
                activeTab === 'preview'
                  ? 'bg-surface font-semibold text-[#0F172A] shadow-[0_1px_3px_rgba(15,23,42,0.08)] dark:text-ink-primary'
                  : 'font-medium text-[#64748B] hover:text-ink-primary dark:text-ink-secondary',
              )}
            >
              <span className="whitespace-nowrap">PRD 原文</span>
              {preview.highlightChunkId ? (
                <span className="h-[6px] w-[6px] shrink-0 rounded-full bg-status-warning" />
              ) : null}
            </button>
          </div>

          {isFullscreen ? (
            <Button
              variant="secondary"
              size="xs"
              data-testid="exit-fullscreen-btn"
              onClick={onExitFullscreen}
              className="shrink-0 gap-1.5"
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
                  data-testid="fullscreen-btn-context"
                  aria-label="全屏查看随行追问与 PRD 原文"
                  onClick={onEnterFullscreen}
                  className="xiaoqi-expand-circle inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center transition-colors hover:border-brand/50 hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                >
                  <Maximize2 className="h-[13px] w-[13px]" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">全屏查看追问与原文</TooltipContent>
            </Tooltip>
          ) : null}
        </div>

        {/* Subtle WS Offline Notice inside Fullscreen */}
        {isFullscreen && wsDisconnected ? (
          <div
            data-testid="fullscreen-ws-offline-banner"
            role="status"
            className="flex shrink-0 items-center gap-2 rounded-lg border border-status-warning/25 bg-status-warning/10 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-200"
          >
            <WifiOff className="h-3.5 w-3.5 shrink-0 text-status-warning" />
            <span>实时连接已断开，当前对话历史与原文出处保持只读查看。</span>
          </div>
        ) : null}

        {/* Tab 1: Follow-up Q&A Multi-turn Conversation */}
        {activeTab === 'ask' ? (
          <div className="relative flex min-h-0 flex-1 flex-col">
            <div
              ref={(el) => {
                askScrollRef.current = el;
                if (scrollContainerRef) {
                  scrollContainerRef.current = el;
                }
              }}
              onScroll={onAskScroll}
              data-testid="ask-conversation-list"
              className="flex-1 space-y-[12px] overflow-y-auto pb-2"
            >
              {qas.length === 0 ? (
                <EmptyState
                  compact
                  icon={<MessageSquare className="h-5 w-5" />}
                  title="会中上下文追问与原文定位"
                  description="点击解释卡片中的建议追问、划选任意转写文本，或在下方输入问题，即可结合知识库实时流式解答。"
                  className="my-auto min-h-[220px]"
                />
              ) : (
                qas.map((qa) => {
                  return (
                    <article
                      key={qa.ask_id}
                      ref={(el) => {
                        qaItemRefs.current[qa.ask_id] = el;
                      }}
                      data-testid={`qa-item-${qa.ask_id}`}
                      className="mc-card-enter flex flex-col gap-[12px]"
                    >
                      {/* User Bubble */}
                      <div className="flex flex-col items-end gap-1.5">
                        {qa.selected_text ? (
                          <div
                            data-testid={`qa-selected-text-${qa.ask_id}`}
                            className="flex max-w-[92%] items-start gap-1.5 rounded-[8px] bg-subtle px-2.5 py-1.5 text-[11px] text-ink-secondary"
                          >
                            <Quote className="mt-0.5 h-3 w-3 shrink-0 text-brand dark:text-brand-hover" />
                            <span className="line-clamp-2">引用：「{qa.selected_text}」</span>
                          </div>
                        ) : null}

                        <div className="flex max-w-[92%] flex-wrap items-center justify-end gap-1.5">
                          {qa.is_mock ? <MockModeBadge compact label="模拟回答" /> : null}
                          <div className="rounded-[12px_12px_4px_12px] border border-[#CDE0FE] bg-[#EBF3FF] px-[13px] py-[9px] text-[12.5px] font-medium leading-[1.55] text-[#1E293B] dark:border-brand/35 dark:bg-brand-soft dark:text-ink-primary">
                            {qa.question}
                          </div>
                        </div>
                      </div>

                      {/* AI Bubble Card */}
                      <div
                        ref={(el) => {
                          qaAnswerRefs.current[qa.ask_id] = el;
                        }}
                        data-testid={`qa-answer-${qa.ask_id}`}
                        className="flex flex-col gap-[9px] rounded-[12px] border border-[#E2E8F0] bg-[#F8FAFC] p-[12px_13px] text-[12.5px] leading-[1.6] text-[#1E293B] dark:border-hairline dark:bg-subtle/60 dark:text-ink-primary"
                      >
                        {qa.status === 'failed' && !qa.answer_md ? (
                          <div
                            role="alert"
                            data-testid={`qa-failed-${qa.ask_id}`}
                            className="flex items-start gap-[6px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-2.5 py-2 text-[12px] leading-[18px] text-rose-700 dark:text-rose-300"
                          >
                            <AlertCircle
                              className="mt-[2px] h-[13px] w-[13px] shrink-0"
                              aria-hidden="true"
                            />
                            <span className="min-w-0 flex-1 break-words">
                              {qa.error_message || '追问生成失败，请稍后重试。'}
                            </span>
                          </div>
                        ) : qa.answer_md ? (
                          <MarkdownChunkRenderer
                            content={qa.answer_md}
                            className="w-full text-[12.5px] leading-[1.6] text-[#1E293B] dark:text-ink-primary"
                          />
                        ) : qa.status === 'streaming' ? (
                          <div className="flex items-center gap-1.5 text-ink-muted">
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
                            <span>正在结合会议上下文与知识库生成回答…</span>
                          </div>
                        ) : (
                          <span className="italic text-ink-muted">（暂无回答）</span>
                        )}

                        {qa.status === 'failed' && qa.answer_md ? (
                          <div
                            role="alert"
                            data-testid={`qa-failed-${qa.ask_id}`}
                            className="flex items-start gap-[6px] rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-2.5 py-2 text-[12px] leading-[18px] text-rose-700 dark:text-rose-300"
                          >
                            <AlertCircle
                              className="mt-[2px] h-[13px] w-[13px] shrink-0"
                              aria-hidden="true"
                            />
                            <span className="min-w-0 flex-1 break-words">
                              {qa.error_message || '追问生成失败，请稍后重试。'}
                            </span>
                          </div>
                        ) : null}

                        {qa.status === 'streaming' && qa.answer_md ? (
                          <div className="inline-flex items-center gap-1 text-[11px] font-medium text-brand dark:text-brand-hover">
                            <Loader2 className="h-3 w-3 animate-spin" />
                            <span>流式回答中…</span>
                          </div>
                        ) : null}

                        {qa.citations && qa.citations.length > 0 ? (
                          <div className="flex flex-wrap gap-[6px]">
                            {qa.citations.map((cit) => (
                              <button
                                key={`${cit.chunk_id}-${cit.citation_index}`}
                                type="button"
                                data-testid={`qa-citation-${qa.ask_id}-${cit.chunk_id}`}
                                onClick={() => onClickCitation(cit)}
                                className="xiaoqi-cite-pill inline-flex max-w-full items-center gap-[5px] rounded-full px-[10px] py-[3px] text-left text-[11.5px] font-medium leading-[16px] transition-opacity hover:opacity-85"
                              >
                                <FileText className="h-[11px] w-[11px] shrink-0" aria-hidden="true" />
                                <span className="truncate">
                                  {cit.doc_name} · {cit.heading_path}
                                </span>
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    </article>
                  );
                })
              )}
            </div>

            {showAskResumeBtn ? (
              <button
                type="button"
                data-testid="ask-resume-follow-btn"
                onClick={resumeAskFollow}
                className="absolute bottom-2 right-1 z-20 inline-flex items-center gap-1.5 rounded-full border border-brand/30 bg-brand px-3 py-1.5 text-xs font-medium text-white shadow-popover transition-transform hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                <ArrowDown className="h-3.5 w-3.5" />
                <span>有新内容 · 回到最新</span>
              </button>
            ) : null}
          </div>
        ) : (
          /* Tab 2: PRD Original Text & Highlighted Chunk Preview */
          <PrdPreviewBody
            preview={preview}
            active={activeTab === 'preview'}
            onSelectChunk={onSelectChunk}
            scrollRef={scrollContainerRef}
            testIdPrefix="right"
          />
        )}
      </div>

      {/* Pinned Ask Input Composer */}
      {footerSlot ? (
        <footer
          data-testid={isFullscreen ? 'context-fullscreen-ask-footer' : 'bottom-ask-placeholder'}
          className="mt-2.5 shrink-0 border-t border-[#EEF2F7] pt-[10px] dark:border-hairline"
        >
          {footerSlot}
        </footer>
      ) : null}
    </section>
  );
}
