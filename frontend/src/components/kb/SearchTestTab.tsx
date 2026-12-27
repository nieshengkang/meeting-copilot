import { useSettingsStore } from '../../stores/settingsStore';
import { resolveEmbeddingTarget } from '../meeting/PrivacyConsentModal';
import {
  AlertTriangle,
  Loader2,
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
  const settings = useSettingsStore((s) => s.settings);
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
    <div className="space-y-[14px]">
      {/* Screen I Panel 4: Unified Hybrid Search Card */}
      <div className="space-y-4 bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-bold leading-[20px] text-ink-primary">
            混合检索测试（向量 + BM25）
          </h3>
          {search.result ? (
            <span className="tabular-nums-strict text-[12px] font-medium leading-[17px] text-status-success">
              耗时 {search.result.latency_ms} ms · 命中 {search.result.hits.length} 条
            </span>
          ) : (
            <span className="text-[12px] text-ink-muted">
              输入会议问题验证 LanceDB 向量 + BM25 混合召回效果
            </span>
          )}
        </div>

        <p className="break-all text-xs text-ink-muted">查询内容将发送给 {resolveEmbeddingTarget(settings).label}</p>
        <form onSubmit={handleSubmit} className="space-y-[12px]">
          <div className="flex flex-wrap items-center gap-[8px]">
            <input
              id="kb-search-query"
              data-testid="kb-search-query-input"
              aria-label="测试问题 / 检索语句"
              value={search.query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="例如：风控超时 200ms 时订单怎么兜底？"
              className="h-10 min-w-[170px] flex-1 rounded-[8px] border border-hairline bg-canvas px-[13px] text-[13px] text-ink-primary placeholder:text-ink-muted transition-colors focus:border-brand focus:bg-surface focus:outline-none"
            />

            <div className="w-[106px] shrink-0">
              <Select
                value={String(search.topK)}
                onValueChange={(val) => onTopKChange(Number(val))}
              >
                <SelectTrigger
                  id="kb-search-topk"
                  data-testid="kb-search-topk-trigger"
                  aria-label="Top-K"
                  className="h-10 rounded-[8px] border-border-soft bg-surface text-[12.5px]"
                >
                  <SelectValue placeholder="Top-K" />
                </SelectTrigger>
                <SelectContent>
                  {TOP_K_OPTIONS.map((val) => (
                    <SelectItem key={val} value={String(val)}>
                      Top-K: {val}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <button
              type="submit"
              disabled={disabled || search.loading || !search.query.trim()}
              className="inline-flex h-10 shrink-0 items-center gap-[6px] rounded-[8px] bg-brand px-[16px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {search.loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : null}
              <span>{search.loading ? '检索中…' : '发起检索'}</span>
            </button>
          </div>

          {/* Compact optional query expansion inputs */}
          <div className="grid grid-cols-1 gap-[10px] md:grid-cols-2">
            <div>
              <label
                htmlFor="kb-search-topic"
                className="block text-[11.5px] font-medium text-ink-secondary"
              >
                会议主题（可选，用于查询扩写）
              </label>
              <Input
                id="kb-search-topic"
                inputSize="sm"
                value={search.meetingTopic}
                onChange={(e) => onMeetingTopicChange(e.target.value)}
                placeholder="如：风控引擎 V2.3 需求评审"
                className="mt-1 bg-canvas"
              />
            </div>

            <div>
              <label
                htmlFor="kb-search-terms"
                className="block text-[11.5px] font-medium text-ink-secondary"
              >
                业务术语（可选，逗号分隔）
              </label>
              <Input
                id="kb-search-terms"
                inputSize="sm"
                value={search.termsInput}
                onChange={(e) => onTermsInputChange(e.target.value)}
                placeholder="如：灰度切流, 降级放行"
                className="mt-1 bg-canvas"
              />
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
          <div className="flex flex-wrap items-center gap-[6px] border-t border-hairline pt-[10px] text-[12px]">
            <span className="font-medium text-ink-secondary">检索范围：</span>
            <button
              type="button"
              onClick={onClearSelectedKbs}
              className={cn(
                'rounded-[6px] px-[9px] py-[3px] text-[11.5px] transition-colors',
                search.selectedKbIds.length === 0
                  ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                  : 'bg-subtle text-ink-secondary hover:text-ink-primary',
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
                    'inline-flex items-center gap-1.5 rounded-[6px] px-[9px] py-[3px] text-[11.5px] transition-colors',
                    checked
                      ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                      : 'bg-subtle text-ink-secondary hover:text-ink-primary',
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
            className="flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-status-warning/35 bg-status-warning/10 px-4 py-3 text-xs text-amber-900 dark:text-amber-200"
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
          <div className="rounded-[10px] border border-status-danger/30 bg-danger-soft px-4 py-3 text-xs text-rose-700 dark:text-rose-300">
            检索失败：{search.error}
          </div>
        ) : null}

        {/* Search results (Screen I Panel 4 sleek hit cards) */}
        {search.result ? (
          <div className="space-y-[10px] border-t border-hairline pt-[14px]" data-testid="kb-search-results">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <div className="flex flex-wrap items-center gap-3 text-ink-secondary">
                <span className="tabular-nums-strict font-medium text-status-success">
                  耗时 {search.result.latency_ms} ms · 命中 {search.result.hits.length} 条
                </span>
                <span className="font-mono text-[11px] text-ink-muted">
                  {search.result.embedding_provider} / {search.result.embedding_model}
                </span>
              </div>

              {search.result.is_mock ? (
                <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
              ) : null}
            </div>

            <div className="flex items-center gap-2 rounded-lg border border-callout-border/70 bg-callout px-3 py-2 text-xs text-ink-primary">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
              <span className="shrink-0 font-medium text-brand dark:text-brand-hover">实际检索词</span>
              <span className="break-all text-ink-secondary">
                {search.result.effective_query || search.result.query}
              </span>
            </div>

            {search.result.hits.length === 0 ? (
              <EmptyState
                compact
                icon={<Search className="h-5 w-5 text-ink-muted" />}
                title="知识库中未找到相关内容"
                description="请尝试调整关键词，或确认目标需求文档已启用并完成索引。"
              />
            ) : (
              <div className="space-y-[10px]">
                {search.result.hits.map((hit, idx) => {
                  const citation = `${hit.doc_name}${hit.version ? ` (${hit.version})` : ''} › ${hit.heading_path || '正文'}`;
                  return (
                    <button
                      key={hit.chunk_id}
                      type="button"
                      data-testid={`search-hit-${hit.chunk_id}`}
                      onClick={() => void onOpenHitPreview(hit.doc_id, hit.chunk_id)}
                      className="group mc-card-enter block w-full rounded-[8px] border border-hairline bg-canvas px-[14px] py-[12px] text-left transition-colors hover:border-callout-border hover:bg-callout/40"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="min-w-0 flex-1 truncate text-[13px] font-bold leading-[19px] text-brand group-hover:underline dark:text-brand-hover">
                          {citation}
                        </span>

                        <div className="tabular-nums-strict flex shrink-0 flex-wrap items-center gap-[6px]">
                          <span
                            className={cn(
                              'rounded-[5px] px-[8px] py-[2px] text-[11px] font-semibold leading-[16px]',
                              idx === 0
                                ? 'bg-success-soft text-status-success'
                                : 'bg-brand-soft text-brand dark:text-brand-hover',
                            )}
                          >
                            #{idx + 1} 综合 {hit.score.toFixed(4)}
                          </span>
                          <span className="rounded-[5px] bg-surface px-[7px] py-[2px] font-mono text-[10.5px] leading-[16px] text-ink-secondary">
                            向量 {hit.vector_score.toFixed(3)} · BM25 {hit.bm25_score.toFixed(2)}
                          </span>
                        </div>
                      </div>

                      <p className="mt-[6px] line-clamp-3 whitespace-pre-wrap text-[12.5px] leading-[19px] text-ink-secondary">
                        {hit.content}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        ) : null}
      </div>
    </div>
  );
}
