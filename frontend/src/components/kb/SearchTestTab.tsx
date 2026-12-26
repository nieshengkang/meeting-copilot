import {
  FileText,
  AlertTriangle,
  Loader2,
  RefreshCw,
  Search,
  Tag,
} from 'lucide-react';
import { resolveEmbeddingTarget } from '../meeting/PrivacyConsentModal';
import { useSettingsStore } from '../../stores/settingsStore';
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
      <div className="space-y-4 pt-6">
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="flex flex-wrap items-center gap-[8px]">
            <input
              id="kb-search-query"
              data-testid="kb-search-query-input"
              aria-label="测试问题 / 检索语句"
              value={search.query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="例如：风控超时 200ms 时订单怎么兜底？"
              className="h-[38px] min-w-[220px] flex-1 rounded-[8px] border border-hairline bg-canvas px-[13px] text-[13px] text-ink-primary placeholder:text-ink-muted transition-colors focus:border-brand focus:bg-surface focus:outline-none"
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
                  className="h-[38px] rounded-[8px] border-border-soft bg-surface text-[12.5px]"
                >
                  <SelectValue placeholder="Top-K" />
                </SelectTrigger>
                <SelectContent>
                  {TOP_K_OPTIONS.map((val) => (
                    <SelectItem key={val} value={String(val)}>
                      最多 {val} 条
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <button
              type="submit"
              disabled={disabled || search.loading || !search.query.trim()}
              className="inline-flex h-[38px] shrink-0 items-center gap-[6px] rounded-[8px] bg-brand px-[16px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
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
                inputSize="md"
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
                inputSize="md"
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
          <p className="text-xs text-ink-muted">查询内容将发送给 {resolveEmbeddingTarget(settings).label}</p>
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

        {search.result ? (
          <div className="space-y-[10px] border-t border-hairline pt-[14px]" data-testid="kb-search-results">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <div className="flex flex-wrap items-center gap-3 text-ink-secondary">
                <h3 className="text-base font-semibold text-ink-primary">检索结果</h3>
                <span className="font-medium text-status-success">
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

            <p className="break-words text-[13px] text-ink-secondary">
              <span className="mr-3 text-ink-muted">实际检索词</span>
              {search.result.effective_query || search.result.query}
            </p>

            {search.result.hits.length === 0 ? (
              <EmptyState
                compact
                icon={<Search className="h-5 w-5 text-ink-muted" />}
                title="知识库中未找到相关内容"
                description="请尝试调整关键词，或确认目标需求文档已启用并完成索引。"
              />
            ) : (
              <div className="divide-y divide-hairline">
                {search.result.hits.map((hit, idx) => {
                  const citation = `${hit.doc_name}${hit.version ? ` (${hit.version})` : ''} › ${hit.heading_path || '正文'}`;
                  return (
                    <button
                      key={hit.chunk_id}
                      type="button"
                      data-testid={`search-hit-${hit.chunk_id}`}
                      onClick={() => void onOpenHitPreview(hit.doc_id, hit.chunk_id)}
                      className="group block w-full py-5 text-left hover:bg-subtle/50"
                    >
                      <div className="flex items-center gap-2.5">
                        <span className="text-ink-muted">{String(idx + 1).padStart(2, '0')}</span>
                        <FileText size={16} className="shrink-0" />
                        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink-primary" title={citation}>{citation}</span>
                        <span className="shrink-0 text-sm text-brand dark:text-brand-hover group-hover:underline">查看原文 ↗</span>
                      </div>
                      <p className="my-2 line-clamp-3 whitespace-pre-wrap break-words text-sm leading-7 text-ink-secondary">{hit.content}</p>
                      <span className="text-xs tabular-nums text-ink-muted">
                        综合 {hit.score.toFixed(4)}　·　向量 {hit.vector_score.toFixed(3)}　·　BM25 {hit.bm25_score.toFixed(2)}
                      </span>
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
