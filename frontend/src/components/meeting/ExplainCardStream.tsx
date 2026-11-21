import { useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  GitMerge,
  Loader2,
  MessageSquarePlus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Zap,
} from 'lucide-react';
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
  onChangeVerbosity: (verbosity: ExplainVerbosity) => void;
  onExplainNow: () => void;
  onRegenerate: (segmentId: string) => void;
  onFeedback: (segmentId: string, feedback: ExplanationFeedback) => void;
  onAskSegment: (segment: MeetingSegment) => void;
  onClickCitation: (citation: CitationItem) => void;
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
  onChangeVerbosity,
  onExplainNow,
  onRegenerate,
  onFeedback,
  onAskSegment,
  onClickCitation,
}: ExplainCardStreamProps) {
  const [expandedSegmentIds, setExpandedSegmentIds] = useState<Record<string, boolean>>(
    {},
  );
  const [copiedSegmentId, setCopiedSegmentId] = useState<string | null>(null);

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
    setTimeout(() => {
      setCopiedSegmentId((curr) => (curr === segment.segment_id ? null : curr));
    }, 1800);
  };

  return (
    <section
      aria-label="人话解释卡片流"
      data-testid="m4-explain-placeholder"
      className="flex min-h-[260px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-5"
    >
      {/* Header Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          <h2 className="text-sm font-bold text-slate-900">人话解释</h2>
          <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
            {segments.length} 段
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Verbosity Switcher (concise / standard / detailed) */}
          <div
            data-testid="explain-verbosity-switcher"
            className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]"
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
                  className={`rounded-md px-2 py-0.5 font-medium transition-colors ${
                    active
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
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
            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 transition-colors hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
            title="立即切分当前缓冲发言并生成人话解释"
          >
            {explainingNow ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Zap className="h-3.5 w-3.5" />
            )}
            <span>立即解释当前段</span>
          </button>
        </div>
      </div>

      {/* Card Stream Body */}
      <div
        data-testid="explain-card-list"
        className="flex-1 space-y-3 overflow-y-auto p-4"
      >
        {segments.length === 0 ? (
          <div className="flex h-full min-h-[220px] flex-col justify-center rounded-xl border border-dashed border-indigo-200 bg-indigo-50/40 p-4">
            <div className="text-xs font-bold text-indigo-950">
              等待发言成段或点击右上角「立即解释当前段」
            </div>
            <p className="mt-1 text-xs leading-relaxed text-slate-600">
              当语义分段器在停顿 ≥ 2.0s、累计字数达标或手动触发后，系统将结合左侧实时转写与知识库混合检索结果，流式输出结构化大白话解读：
            </p>
            <ul className="mt-3 space-y-1.5 text-xs text-slate-700">
              <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                🗣 <strong>他在说什么</strong>：1~3 句大白话复述，术语附括号解释
              </li>
              {verbosity !== 'concise' ? (
                <>
                  <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                    🧩 <strong>业务逻辑</strong>：条件、分支、边界与涉及角色/系统
                  </li>
                  <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                    📚 <strong>和以往需求的关系</strong>：严格基于知识库出处，绝不编造
                  </li>
                </>
              ) : null}
              <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                ❓ <strong>你可以问</strong>：1~3 个可直接抛出的边界与异常问题
              </li>
            </ul>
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
              data-testid={`segment-card-${segment.segment_id}`}
              className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm transition-shadow hover:shadow-md"
            >
              {/* Card Header */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] font-bold text-indigo-700">
                    #{segment.seq_num}
                  </span>
                  <span className="font-mono text-[11px] text-slate-400">
                    [{formatDurationMs(segment.start_ms)}]
                  </span>
                  <span
                    className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: segment.speaker_color || '#2563eb' }}
                    aria-hidden="true"
                  />
                  <span
                    className="font-semibold"
                    style={{ color: segment.speaker_color || '#2563eb' }}
                  >
                    {segment.speaker_name}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {segment.is_merged ? (
                    <span
                      data-testid={`merged-badge-${segment.segment_id}`}
                      className="inline-flex items-center gap-1 rounded-full border border-purple-300 bg-purple-50 px-2 py-0.5 text-[11px] font-semibold text-purple-800"
                      title="待解释队列积压超3段，已自动合并解释"
                    >
                      <GitMerge className="h-3 w-3" />
                      <span>合并解释</span>
                    </span>
                  ) : null}

                  {exp?.used_fallback ? (
                    <span
                      data-testid={`fallback-badge-${segment.segment_id}`}
                      className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900"
                      title="主模型超时，已自动切换备用模型完成生成"
                    >
                      <ShieldAlert className="h-3 w-3 text-amber-600" />
                      <span>备用模型</span>
                    </span>
                  ) : null}

                  {exp?.is_mock ? (
                    <MockModeBadge compact label="模拟解释（非真实云端）" />
                  ) : null}

                  {isStreaming ? (
                    <span
                      data-testid={`streaming-badge-${segment.segment_id}`}
                      className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700"
                    >
                      <Loader2 className="h-3 w-3 animate-spin" />
                      <span>生成中…</span>
                    </span>
                  ) : null}
                </div>
              </div>

              {/* Four-Block Structured Explanation */}
              <div className="mt-3 space-y-2.5">
                {/* Block 1: 🗣 他在说什么 */}
                <div
                  data-testid={`segment-section-talk-${segment.segment_id}`}
                  className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5"
                >
                  <div className="mb-1 text-xs font-bold text-slate-900">
                    🗣 他在说什么
                  </div>
                  <div className="text-xs leading-relaxed text-slate-800">
                    {exp?.sections.talk ? (
                      <MarkdownChunkRenderer
                        content={exp.sections.talk}
                        highlightTerms={activeTerms}
                        className="text-xs"
                      />
                    ) : (
                      <span className="italic text-slate-400">
                        {isStreaming ? '正在提炼人话复述…' : '暂无内容'}
                      </span>
                    )}
                  </div>
                </div>

                {/* Block 2 & 3 hidden in concise mode */}
                {verbosity !== 'concise' ? (
                  <>
                    {/* Block 2: 🧩 业务逻辑 */}
                    <div
                      data-testid={`segment-section-logic-${segment.segment_id}`}
                      className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5"
                    >
                      <div className="mb-1 text-xs font-bold text-slate-900">
                        🧩 业务逻辑
                      </div>
                      <div className="text-xs leading-relaxed text-slate-800">
                        {exp?.sections.logic ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.logic}
                            highlightTerms={activeTerms}
                            className="text-xs"
                          />
                        ) : (
                          <span className="italic text-slate-400">
                            {isStreaming ? '正在拆解业务条件与分支…' : '暂无业务逻辑拆解'}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Block 3: 📚 和以往需求的关系 */}
                    <div
                      data-testid={`segment-section-relation-${segment.segment_id}`}
                      className="rounded-lg border border-indigo-100 bg-indigo-50/40 p-2.5"
                    >
                      <div className="mb-1 text-xs font-bold text-indigo-950">
                        📚 和以往需求的关系
                      </div>
                      <div className="text-xs leading-relaxed text-slate-800">
                        {exp?.sections.relation ? (
                          <MarkdownChunkRenderer
                            content={exp.sections.relation}
                            highlightTerms={activeTerms}
                            className="text-xs"
                          />
                        ) : (
                          <span className="italic text-slate-500">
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
                          className="mt-2 flex flex-wrap gap-1.5"
                        >
                          {citations.map((cit) => (
                            <button
                              key={`${cit.chunk_id}-${cit.citation_index}`}
                              type="button"
                              data-testid={`citation-capsule-${segment.segment_id}-${cit.chunk_id}`}
                              onClick={() => onClickCitation(cit)}
                              className="inline-flex max-w-full items-center gap-1 rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-left text-[11px] font-medium text-indigo-700 shadow-sm transition-colors hover:border-indigo-400 hover:bg-indigo-50"
                              title={cit.snippet || `${cit.doc_name} › ${cit.heading_path}`}
                            >
                              <span className="truncate">
                                📎 {cit.doc_name} › {cit.heading_path}
                              </span>
                            </button>
                          ))}
                        </div>
                      ) : null}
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
                        className="inline-flex max-w-full items-center gap-1 rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-left text-[11px] font-medium text-indigo-700 shadow-sm transition-colors hover:border-indigo-400 hover:bg-indigo-50"
                      >
                        <span className="truncate">
                          📎 {cit.doc_name} › {cit.heading_path}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : null}

                {/* Block 4: ❓ 你可以问 */}
                <div
                  data-testid={`segment-section-questions-${segment.segment_id}`}
                  className="rounded-lg border border-amber-100 bg-amber-50/50 p-2.5"
                >
                  <div className="mb-1 text-xs font-bold text-amber-950">
                    ❓ 你可以问
                  </div>
                  <div className="text-xs leading-relaxed text-slate-800">
                    {exp?.sections.questions ? (
                      <MarkdownChunkRenderer
                        content={exp.sections.questions}
                        highlightTerms={activeTerms}
                        className="text-xs"
                      />
                    ) : (
                      <span className="italic text-slate-400">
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
                  className="mt-2.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700"
                >
                  <div className="mb-1 font-semibold text-slate-500">
                    关联原始转写句：
                  </div>
                  {matchedUtterances.length > 0 ? (
                    <ul className="space-y-1">
                      {matchedUtterances.map((u) => (
                        <li key={u.utterance_id} className="leading-relaxed">
                          <span className="font-mono text-[11px] text-slate-400">
                            [{formatDurationMs(u.start_ms)}]
                          </span>{' '}
                          <span className="font-semibold text-slate-700">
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
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-xs">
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
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                      feedback === 1
                        ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                        : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                    }`}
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
                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                      feedback === -1
                        ? 'border-rose-300 bg-rose-50 text-rose-800'
                        : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    <ThumbsDown className="h-3 w-3" />
                    <span>没用</span>
                  </button>

                  {/* Copy Markdown */}
                  <button
                    type="button"
                    data-testid={`copy-explain-${segment.segment_id}`}
                    onClick={() => void handleCopyMarkdown(segment)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                  >
                    {isCopied ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-600" />
                        <span className="text-emerald-700">已复制</span>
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
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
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
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`h-3 w-3 ${isStreaming ? 'animate-spin' : ''}`}
                    />
                    <span>重新生成</span>
                  </button>

                  {/* Follow-up Ask on this segment */}
                  <button
                    type="button"
                    data-testid={`ask-segment-${segment.segment_id}`}
                    onClick={() => onAskSegment(segment)}
                    className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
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
    </section>
  );
}
