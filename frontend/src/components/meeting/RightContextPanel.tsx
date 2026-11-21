import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  FileText,
  Hash,
  Layers,
  Loader2,
  MessageSquare,
  Quote,
  Sparkles,
} from 'lucide-react';
import type { RightPreviewState } from '../../stores/meetingStore';
import type { CitationItem, MeetingQaItem } from '../../types/contract';
import { MarkdownChunkRenderer } from '../kb/MarkdownChunkRenderer';
import { MockModeBadge } from '../MockModeBadge';

export interface RightContextPanelProps {
  activeTab: 'ask' | 'preview';
  qas: MeetingQaItem[];
  preview: RightPreviewState;
  onChangeTab: (tab: 'ask' | 'preview') => void;
  onClickCitation: (citation: CitationItem) => void;
  onSelectChunk?: (chunkId: string) => void;
}

export function RightContextPanel({
  activeTab,
  qas,
  preview,
  onChangeTab,
  onClickCitation,
  onSelectChunk,
}: RightContextPanelProps) {
  const [docViewMode, setDocViewMode] = useState<'chunks' | 'full'>('chunks');
  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (activeTab === 'preview' && preview.highlightChunkId) {
      setDocViewMode('chunks');
    }
  }, [activeTab, preview.highlightChunkId]);

  useEffect(() => {
    if (
      activeTab !== 'preview' ||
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
  }, [activeTab, docViewMode, preview.highlightChunkId, preview.data]);

  return (
    <section
      aria-label="原文与追问面板"
      data-testid="m4-ask-placeholder"
      className="flex min-h-[260px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-3"
    >
      {/* Dual-View Header Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3 py-2.5">
        <div
          className="inline-flex w-full rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs"
          role="tablist"
          aria-label="右侧面板视图切换"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'ask'}
            data-testid="right-tab-ask"
            onClick={() => onChangeTab('ask')}
            className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 font-semibold transition-colors ${
              activeTab === 'ask'
                ? 'bg-indigo-600 text-white shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <span>💬 追问对话</span>
            {qas.length > 0 ? (
              <span
                className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                  activeTab === 'ask'
                    ? 'bg-indigo-500 text-white'
                    : 'bg-slate-200 text-slate-700'
                }`}
              >
                {qas.length}
              </span>
            ) : null}
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'preview'}
            data-testid="right-tab-preview"
            onClick={() => onChangeTab('preview')}
            className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 font-semibold transition-colors ${
              activeTab === 'preview'
                ? 'bg-indigo-600 text-white shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" />
            <span>📎 PRD 原文</span>
            {preview.highlightChunkId ? (
              <span className="h-2 w-2 rounded-full bg-amber-400" />
            ) : null}
          </button>
        </div>
      </div>

      {/* Tab 1: Follow-up Q&A Multi-turn Conversation */}
      {activeTab === 'ask' ? (
        <div
          data-testid="ask-conversation-list"
          className="flex-1 space-y-3 overflow-y-auto p-3.5"
        >
          {qas.length === 0 ? (
            <div className="flex h-full min-h-[200px] flex-col justify-center gap-2.5 text-xs text-slate-600">
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/80 p-3.5">
                <div className="font-semibold text-slate-800">💬 会中上下文追问</div>
                <p className="mt-1 leading-relaxed text-slate-500">
                  支持在左侧转写或中间解释中<strong>划选任意词句点「追问」</strong>、点击解释卡片右下角「追问」，或直接使用底部快捷问题胶囊提问。
                </p>
              </div>
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/80 p-3.5">
                <div className="font-semibold text-slate-800">📎 PRD 出处原文高亮</div>
                <p className="mt-1 leading-relaxed text-slate-500">
                  点击任意解释卡片或回答中的 <code className="rounded bg-white px-1 text-indigo-700">📎 文档 › 章节</code> 胶囊，即可在此展开 PRD 原文并自动滚动高亮命中分块。
                </p>
              </div>
            </div>
          ) : (
            qas.map((qa) => (
              <article
                key={qa.ask_id}
                data-testid={`qa-item-${qa.ask_id}`}
                className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/50 p-3 text-xs"
              >
                {/* User Question Header */}
                <div className="space-y-1">
                  {qa.selected_text ? (
                    <div
                      data-testid={`qa-selected-text-${qa.ask_id}`}
                      className="flex items-start gap-1.5 rounded-lg border border-indigo-100 bg-indigo-50/60 px-2.5 py-1.5 text-[11px] text-indigo-900"
                    >
                      <Quote className="mt-0.5 h-3 w-3 shrink-0 text-indigo-600" />
                      <span className="line-clamp-2">引用：「{qa.selected_text}」</span>
                    </div>
                  ) : null}

                  <div className="flex items-start justify-between gap-2">
                    <div className="font-bold text-slate-900">Q: {qa.question}</div>
                    {qa.is_mock ? (
                      <MockModeBadge compact label="模拟回答" />
                    ) : null}
                  </div>
                </div>

                {/* Assistant Streaming / Final Answer */}
                <div
                  data-testid={`qa-answer-${qa.ask_id}`}
                  className="rounded-lg border border-slate-200 bg-white p-2.5 text-xs leading-relaxed text-slate-800"
                >
                  {qa.answer_md ? (
                    <MarkdownChunkRenderer content={qa.answer_md} className="text-xs" />
                  ) : qa.status === 'streaming' ? (
                    <div className="flex items-center gap-1.5 text-slate-400">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600" />
                      <span>正在结合会议上下文与知识库生成回答…</span>
                    </div>
                  ) : (
                    <span className="italic text-slate-400">（暂无回答）</span>
                  )}

                  {qa.status === 'streaming' && qa.answer_md ? (
                    <div className="mt-1.5 inline-flex items-center gap-1 text-[10px] font-medium text-indigo-600">
                      <Loader2 className="h-3 w-3 animate-spin" />
                      <span>流式回答中…</span>
                    </div>
                  ) : null}

                  {/* Citations in QA answer */}
                  {qa.citations && qa.citations.length > 0 ? (
                    <div className="mt-2.5 flex flex-wrap gap-1.5 border-t border-slate-100 pt-2">
                      {qa.citations.map((cit) => (
                        <button
                          key={`${cit.chunk_id}-${cit.citation_index}`}
                          type="button"
                          data-testid={`qa-citation-${qa.ask_id}-${cit.chunk_id}`}
                          onClick={() => onClickCitation(cit)}
                          className="inline-flex max-w-full items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50/70 px-2.5 py-0.5 text-left text-[11px] font-medium text-indigo-700 hover:border-indigo-400 hover:bg-indigo-100"
                        >
                          <span className="truncate">
                            📎 {cit.doc_name} › {cit.heading_path}
                          </span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              </article>
            ))
          )}
        </div>
      ) : (
        /* Tab 2: PRD Original Text & Highlighted Chunk Preview */
        <div
          data-testid="right-prd-preview-panel"
          className="flex flex-1 flex-col overflow-hidden"
        >
          {preview.loading ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-xs text-slate-500">
              <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
              <span>正在加载 PRD 原文与命中分块…</span>
            </div>
          ) : preview.error ? (
            <div className="m-3 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <div>
                <div className="font-semibold">无法加载 PRD 原文</div>
                <p className="mt-0.5">{preview.error}</p>
              </div>
            </div>
          ) : !preview.data ? (
            <div className="flex flex-1 flex-col items-center justify-center p-6 text-center text-xs text-slate-500">
              <BookOpen className="mb-2 h-6 w-6 text-slate-300" />
              <div className="font-semibold text-slate-700">尚未选择 PRD 出处</div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
                点击中间解释卡片或追问对话中的 <code className="text-indigo-600">📎 文档 › 章节</code> 出处胶囊，即可在此展开 PRD 原文并自动高亮对应分块。
              </p>
            </div>
          ) : (
            <>
              {/* Document Meta Subheader */}
              <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                    <span
                      data-testid="right-preview-doc-name"
                      className="truncate text-xs font-bold text-slate-900"
                      title={preview.data.document.filename}
                    >
                      {preview.data.document.filename}
                    </span>
                    {preview.data.document.version ? (
                      <span className="rounded-full bg-indigo-50 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-700">
                        {preview.data.document.version}
                      </span>
                    ) : null}
                  </div>
                </div>

                <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5">
                  <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => setDocViewMode('chunks')}
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                        docViewMode === 'chunks'
                          ? 'bg-indigo-600 text-white'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      <Layers className="h-3 w-3" />
                      <span>分块 ({preview.data.chunks.length})</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setDocViewMode('full')}
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium ${
                        docViewMode === 'full'
                          ? 'bg-indigo-600 text-white'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      <BookOpen className="h-3 w-3" />
                      <span>全文</span>
                    </button>
                  </div>

                  {preview.highlightChunkId ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                      <Sparkles className="h-3 w-3 text-amber-600" />
                      <span>已高亮定位命中分块</span>
                    </span>
                  ) : null}
                </div>
              </div>

              {/* Chunks or Full Markdown Scroll Body */}
              <div className="flex-1 space-y-2.5 overflow-y-auto p-3.5">
                {docViewMode === 'full' ? (
                  <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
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
                        className={`rounded-xl border p-3 transition-all ${
                          isHighlighted
                            ? 'border-amber-400 bg-amber-50/70 shadow-sm ring-2 ring-amber-300/80'
                            : 'border-slate-200 bg-white hover:border-slate-300'
                        }`}
                      >
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-100 pb-1.5">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <span
                              className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                                isHighlighted
                                  ? 'bg-amber-200 text-amber-950'
                                  : 'bg-slate-100 text-slate-600'
                              }`}
                            >
                              <Hash className="h-2.5 w-2.5" />
                              {chunk.chunk_index + 1}
                            </span>
                            <span
                              className="truncate text-[11px] font-semibold text-indigo-700"
                              title={chunk.heading_path || '正文'}
                            >
                              {chunk.heading_path || '正文'}
                            </span>
                          </div>

                          {isHighlighted ? (
                            <span
                              data-testid="highlighted-chunk-badge"
                              className="rounded-full bg-amber-500 px-2 py-0.5 text-[10px] font-semibold text-white"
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
      )}
    </section>
  );
}
