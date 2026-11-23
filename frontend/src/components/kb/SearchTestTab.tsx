import {
  AlertTriangle,
  Clock,
  ExternalLink,
  Loader2,
  Paperclip,
  RefreshCw,
  Search,
  Sparkles,
  Tag,
} from 'lucide-react';
import { parseSearchTerms, type SearchPanelState } from '../../stores/kbStore';
import type { KnowledgeBaseSummary } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';

export interface SearchTestTabProps {
  kbs: KnowledgeBaseSummary[];
  search: SearchPanelState;
  reindexingKbIds: Record<string, boolean>;
  disabled?: boolean;
  onQueryChange: (q: string) => void;
  onMeetingTopicChange: (topic: string) => void;
  onTermsInputChange: (terms: string) => void;
  onToggleKbId: (kbId: string) => void;
  onClearSelectedKbs: () => void;
  onTopKChange: (topK: number) => void;
  onRunSearch: () => Promise<void>;
  onTriggerReindex: (kbId: string) => Promise<void>;
  onOpenHitPreview: (docId: string, chunkId: string) => Promise<void>;
}

export function SearchTestTab({
  kbs,
  search,
  reindexingKbIds,
  disabled = false,
  onQueryChange,
  onMeetingTopicChange,
  onTermsInputChange,
  onToggleKbId,
  onClearSelectedKbs,
  onTopKChange,
  onRunSearch,
  onTriggerReindex,
  onOpenHitPreview,
}: SearchTestTabProps) {
  const parsedTerms = parseSearchTerms(search.termsInput);
  const reindexTargetId = search.reindexRequiredKbId ?? kbs.find((k) => k.needs_reindex)?.id ?? 'default';
  const isReindexingTarget = Boolean(reindexingKbIds[reindexTargetId]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!disabled) {
      void onRunSearch();
    }
  };

  return (
    <div className="space-y-5">
      {/* Search form */}
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div>
          <label
            htmlFor="kb-search-query"
            className="block text-xs font-semibold text-slate-700"
          >
            测试问题 / 检索语句 <span className="text-rose-500">*</span>
          </label>
          <div className="mt-1.5 flex gap-2">
            <input
              id="kb-search-query"
              data-testid="kb-search-query-input"
              type="text"
              value={search.query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="例如：积分过期是自然年清零还是滚动12个月"
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
            <button
              type="submit"
              disabled={disabled || search.loading || !search.query.trim()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              {search.loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              <span>{search.loading ? '检索中...' : '发起检索'}</span>
            </button>
          </div>
        </div>

        {/* Optional query expansion inputs */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label
              htmlFor="kb-search-topic"
              className="block text-xs font-medium text-slate-600"
            >
              会议主题（可选，用于查询扩写）
            </label>
            <input
              id="kb-search-topic"
              type="text"
              value={search.meetingTopic}
              onChange={(e) => onMeetingTopicChange(e.target.value)}
              placeholder="如：会员积分 V3 评审"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
          </div>

          <div>
            <label
              htmlFor="kb-search-terms"
              className="block text-xs font-medium text-slate-600"
            >
              业务术语（可选，逗号分隔）
            </label>
            <input
              id="kb-search-terms"
              type="text"
              value={search.termsInput}
              onChange={(e) => onTermsInputChange(e.target.value)}
              placeholder="如：滚动12个月, 自然年清零"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            />
          </div>

          <div>
            <label
              htmlFor="kb-search-topk"
              className="block text-xs font-medium text-slate-600"
            >
              返回条数 Top-K（1~20）
            </label>
            <select
              id="kb-search-topk"
              aria-label="Top-K"
              value={search.topK}
              onChange={(e) => onTopKChange(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              {[3, 5, 8, 10, 15, 20].map((val) => (
                <option key={val} value={val}>
                  Top-{val}
                </option>
              ))}
            </select>
          </div>
        </div>

        {parsedTerms.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
            <Tag className="h-3.5 w-3.5 text-indigo-500" />
            <span>已解析术语：</span>
            {parsedTerms.map((term) => (
              <span
                key={term}
                className="rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700"
              >
                {term}
              </span>
            ))}
          </div>
        ) : null}

        {/* Knowledge base scope selector */}
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-xs">
          <span className="font-medium text-slate-600">检索范围：</span>
          <button
            type="button"
            onClick={onClearSelectedKbs}
            className={`rounded-full border px-2.5 py-0.5 transition-colors ${
              search.selectedKbIds.length === 0
                ? 'border-indigo-300 bg-indigo-50 font-semibold text-indigo-700'
                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            全部已启用知识库
          </button>
          {kbs.map((kb) => {
            const checked = search.selectedKbIds.includes(kb.id);
            return (
              <label
                key={kb.id}
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-0.5 transition-colors ${
                  checked
                    ? 'border-indigo-400 bg-indigo-50 font-semibold text-indigo-800'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => onToggleKbId(kb.id)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>{kb.name}</span>
                {!kb.enabled ? (
                  <span className="text-[10px] text-slate-400">(停用)</span>
                ) : null}
              </label>
            );
          })}
        </div>
      </form>

      {/* 409 KB_REINDEX_REQUIRED alert */}
      {search.reindexRequired ? (
        <div
          data-testid="search-reindex-required-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
            <div>
              <div className="font-bold">
                向量维度不匹配，需要重建索引（409 KB_REINDEX_REQUIRED）
              </div>
              <p className="mt-0.5 text-xs text-amber-900">
                {search.error ||
                  '当前 Embedding 模型/维度与知识库既有向量不一致，请重建索引后重新检索。'}
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={disabled || isReindexingTarget}
            onClick={() => void onTriggerReindex(reindexTargetId)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isReindexingTarget ? 'animate-spin' : ''}`}
            />
            <span>{isReindexingTarget ? '重建索引中...' : '一键重建索引'}</span>
          </button>
        </div>
      ) : search.error ? (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900">
          检索失败：{search.error}
        </div>
      ) : null}

      {/* Search results */}
      {search.result ? (
        <div className="space-y-3" data-testid="kb-search-results">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs">
            <div className="flex flex-wrap items-center gap-3 text-slate-600">
              <span className="font-semibold text-slate-900">
                命中 {search.result.hits.length} 条片段
              </span>
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5 text-slate-400" />
                耗时 <strong className="font-mono">{search.result.latency_ms} ms</strong>
              </span>
              <span className="font-mono text-[11px] text-slate-500">
                {search.result.embedding_provider} / {search.result.embedding_model}
              </span>
            </div>

            {search.result.is_mock ? (
              <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
            ) : null}
          </div>

          {search.result.effective_query &&
          search.result.effective_query !== search.result.query ? (
            <div className="flex items-center gap-2 rounded-lg border border-indigo-100 bg-indigo-50/50 px-3.5 py-2 text-xs text-indigo-900">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
              <span className="font-medium">扩写后实际检索词：</span>
              <span className="truncate">{search.result.effective_query}</span>
            </div>
          ) : null}

          {search.result.hits.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white px-6 py-10 text-center text-sm text-slate-500">
              知识库中未找到相关内容，请尝试调整关键词或确认目标文档已启用
            </div>
          ) : (
            <div className="space-y-3">
              {search.result.hits.map((hit, idx) => {
                const citation = `📎 ${hit.doc_name}${hit.version ? ` (${hit.version})` : ''} › ${hit.heading_path || '正文'}`;
                return (
                  <button
                    key={hit.chunk_id}
                    type="button"
                    data-testid={`search-hit-${hit.chunk_id}`}
                    onClick={() => void onOpenHitPreview(hit.doc_id, hit.chunk_id)}
                    className="group block w-full rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition-all hover:border-indigo-300 hover:shadow-md"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-100 font-mono text-[11px] font-bold text-indigo-700">
                          {idx + 1}
                        </span>
                        <span className="inline-flex items-center gap-1 truncate text-xs font-semibold text-indigo-700 group-hover:underline">
                          <Paperclip className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">{citation}</span>
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                        <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                          综合 {hit.score.toFixed(4)}
                        </span>
                        <span className="rounded-md bg-emerald-50 px-2 py-0.5 text-emerald-700">
                          向量 {hit.vector_score.toFixed(3)}
                        </span>
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-slate-700">
                          BM25 {hit.bm25_score.toFixed(2)}
                        </span>
                      </div>
                    </div>

                    <p className="mt-2.5 line-clamp-4 whitespace-pre-wrap text-sm leading-relaxed text-slate-700">
                      {hit.content}
                    </p>

                    <div className="mt-3 flex items-center justify-end gap-1 text-[11px] font-medium text-indigo-600 opacity-80 group-hover:opacity-100">
                      <span>点击打开原文预览并高亮定位该分块</span>
                      <ExternalLink className="h-3 w-3" />
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
