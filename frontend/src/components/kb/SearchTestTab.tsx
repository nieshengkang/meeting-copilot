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
import {
  Badge,
  Button,
  EmptyState,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  cn,
} from '../ui';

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

const TOP_K_OPTIONS = [3, 5, 8, 10, 15, 20];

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
  const reindexTargetId =
    search.reindexRequiredKbId ?? kbs.find((k) => k.needs_reindex)?.id ?? 'default';
  const isReindexingTarget = Boolean(reindexingKbIds[reindexTargetId]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!disabled) {
      void onRunSearch();
    }
  };

  return (
    <div className="space-y-4">
      {/* Search form */}
      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-hairline bg-surface p-5 shadow-soft"
      >
        <div>
          <label
            htmlFor="kb-search-query"
            className="block text-xs font-medium text-ink-primary"
          >
            测试问题 / 检索语句 <span className="text-status-danger">*</span>
          </label>
          <div className="mt-1.5 flex gap-2">
            <Input
              id="kb-search-query"
              data-testid="kb-search-query-input"
              inputSize="lg"
              value={search.query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="例如：积分过期是自然年清零还是滚动12个月"
              className="flex-1"
            />
            <Button
              type="submit"
              variant="primary"
              size="lg"
              disabled={disabled || search.loading || !search.query.trim()}
              className="shrink-0"
            >
              {search.loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              <span>{search.loading ? '检索中…' : '发起检索'}</span>
            </Button>
          </div>
        </div>

        {/* Optional query expansion inputs */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label
              htmlFor="kb-search-topic"
              className="block text-xs font-medium text-ink-secondary"
            >
              会议主题（可选，用于查询扩写）
            </label>
            <Input
              id="kb-search-topic"
              inputSize="sm"
              value={search.meetingTopic}
              onChange={(e) => onMeetingTopicChange(e.target.value)}
              placeholder="如：会员积分 V3 评审"
              className="mt-1.5"
            />
          </div>

          <div>
            <label
              htmlFor="kb-search-terms"
              className="block text-xs font-medium text-ink-secondary"
            >
              业务术语（可选，逗号分隔）
            </label>
            <Input
              id="kb-search-terms"
              inputSize="sm"
              value={search.termsInput}
              onChange={(e) => onTermsInputChange(e.target.value)}
              placeholder="如：滚动12个月, 自然年清零"
              className="mt-1.5"
            />
          </div>

          <div>
            <label
              htmlFor="kb-search-topk"
              className="block text-xs font-medium text-ink-secondary"
            >
              返回条数 Top-K（1~20）
            </label>
            <div className="mt-1.5">
              <Select
                value={String(search.topK)}
                onValueChange={(val) => onTopKChange(Number(val))}
              >
                <SelectTrigger
                  id="kb-search-topk"
                  data-testid="kb-search-topk-trigger"
                  aria-label="Top-K"
                  className="h-[30px] text-xs"
                >
                  <SelectValue placeholder="选择返回条数" />
                </SelectTrigger>
                <SelectContent>
                  {TOP_K_OPTIONS.map((val) => (
                    <SelectItem key={val} value={String(val)}>
                      Top-{val}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        </div>

        {parsedTerms.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink-secondary">
            <Tag className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
            <span>已解析术语：</span>
            {parsedTerms.map((term) => (
              <Badge key={term} variant="brand" size="sm" shape="pill">
                {term}
              </Badge>
            ))}
          </div>
        ) : null}

        {/* Knowledge base scope selector */}
        <div className="flex flex-wrap items-center gap-2 border-t border-hairline pt-3 text-xs">
          <span className="font-medium text-ink-secondary">检索范围：</span>
          <button
            type="button"
            onClick={onClearSelectedKbs}
            className={cn(
              'rounded-full border px-2.5 py-0.5 transition-colors',
              search.selectedKbIds.length === 0
                ? 'border-brand/35 bg-brand-soft font-medium text-brand dark:text-brand-hover'
                : 'border-hairline bg-surface text-ink-secondary hover:bg-subtle',
            )}
          >
            全部已启用知识库
          </button>
          {kbs.map((kb) => {
            const checked = search.selectedKbIds.includes(kb.id);
            return (
              <button
                key={kb.id}
                type="button"
                aria-pressed={checked}
                onClick={() => onToggleKbId(kb.id)}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 transition-colors',
                  checked
                    ? 'border-brand/40 bg-brand-soft font-medium text-brand dark:text-brand-hover'
                    : 'border-hairline bg-surface text-ink-secondary hover:bg-subtle',
                )}
              >
                <span
                  className={cn(
                    'h-1.5 w-1.5 rounded-full',
                    checked ? 'bg-brand' : 'bg-ink-muted/40',
                  )}
                />
                <span>{kb.name}</span>
                {!kb.enabled ? (
                  <span className="text-[10px] text-ink-muted">(停用)</span>
                ) : null}
              </button>
            );
          })}
        </div>
      </form>

      {/* 409 KB_REINDEX_REQUIRED alert */}
      {search.reindexRequired ? (
        <div
          data-testid="search-reindex-required-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-3 text-xs text-amber-900 dark:text-amber-200"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-status-warning" />
            <div>
              <div className="font-semibold">
                向量维度不一致，需要重建知识库索引
              </div>
              <p className="mt-0.5 text-amber-800/90 dark:text-amber-200/85">
                {search.error ||
                  '当前向量模型与该知识库已有索引不匹配，请一键重建索引后重试。'}
              </p>
            </div>
          </div>
          <Button
            variant="primary"
            size="sm"
            disabled={disabled || isReindexingTarget}
            onClick={() => void onTriggerReindex(reindexTargetId)}
            className="bg-status-warning text-white hover:opacity-90"
          >
            <RefreshCw
              className={cn('h-3.5 w-3.5', isReindexingTarget && 'animate-spin')}
            />
            <span>{isReindexingTarget ? '重建索引中…' : '一键重建索引'}</span>
          </Button>
        </div>
      ) : search.error ? (
        <div className="rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-3 text-xs text-rose-700 dark:text-rose-300">
          检索失败：{search.error}
        </div>
      ) : null}

      {/* Search results */}
      {search.result ? (
        <div className="space-y-3" data-testid="kb-search-results">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-hairline bg-surface px-4 py-3 text-xs shadow-soft">
            <div className="flex flex-wrap items-center gap-3 text-ink-secondary">
              <span className="font-semibold text-ink-primary">
                命中 {search.result.hits.length} 条片段
              </span>
              <span className="tabular-nums-strict inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5 text-ink-muted" />
                耗时 <strong className="font-mono">{search.result.latency_ms} ms</strong>
              </span>
              <span className="font-mono text-[11px] text-ink-muted">
                {search.result.embedding_provider} / {search.result.embedding_model}
              </span>
            </div>

            {search.result.is_mock ? (
              <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
            ) : null}
          </div>

          {search.result.effective_query &&
          search.result.effective_query !== search.result.query ? (
            <div className="flex items-center gap-2 rounded-xl border border-callout-border bg-callout px-3.5 py-2 text-xs text-ink-primary">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
              <span className="font-medium text-brand dark:text-brand-hover">
                扩写后实际检索词：
              </span>
              <span className="truncate text-ink-secondary">
                {search.result.effective_query}
              </span>
            </div>
          ) : null}

          {search.result.hits.length === 0 ? (
            <EmptyState
              compact
              icon={<Search className="h-5 w-5 text-ink-muted" />}
              title="未找到相关内容"
              description="请尝试调整关键词，或确认目标需求文档已启用并完成索引。"
            />
          ) : (
            <div className="space-y-3">
              {search.result.hits.map((hit, idx) => {
                const citation = `${hit.doc_name}${hit.version ? ` (${hit.version})` : ''} › ${hit.heading_path || '正文'}`;
                return (
                  <button
                    key={hit.chunk_id}
                    type="button"
                    data-testid={`search-hit-${hit.chunk_id}`}
                    onClick={() => void onOpenHitPreview(hit.doc_id, hit.chunk_id)}
                    className="group mc-card-enter block w-full rounded-2xl border border-hairline bg-surface p-5 text-left shadow-card transition-all hover:border-brand/40 hover:shadow-popover"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="tabular-nums-strict flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand-soft font-mono text-[11px] font-semibold text-brand dark:text-brand-hover">
                          {idx + 1}
                        </span>
                        <span className="inline-flex items-center gap-1 truncate text-xs font-semibold text-brand group-hover:underline dark:text-brand-hover">
                          <Paperclip className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">{citation}</span>
                        </span>
                      </div>

                      <div className="tabular-nums-strict flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                        <Badge variant="brand" size="sm">
                          综合 {hit.score.toFixed(4)}
                        </Badge>
                        <Badge variant="success" size="sm">
                          向量 {hit.vector_score.toFixed(3)}
                        </Badge>
                        <Badge variant="default" size="sm">
                          BM25 {hit.bm25_score.toFixed(2)}
                        </Badge>
                      </div>
                    </div>

                    <p className="mt-2.5 line-clamp-4 whitespace-pre-wrap text-sm leading-relaxed text-ink-secondary">
                      {hit.content}
                    </p>

                    <div className="mt-3 flex items-center justify-end gap-1 text-[11px] font-medium text-brand opacity-80 transition-opacity group-hover:opacity-100 dark:text-brand-hover">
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
