import { useSettingsStore } from '../../stores/settingsStore';
import { resolveEmbeddingTarget } from '../meeting/PrivacyConsentModal';
import {
  AlertTriangle,
  Loader2,
  RefreshCw,
  Search,
  ArrowUpRight,
  SlidersHorizontal,
  Tag,
} from 'lucide-react';
import { parseSearchTerms, type SearchPanelState } from '../../stores/kbStore';
import type { KnowledgeBaseSummary } from '../../types/contract';
import { DocumentFormatIcon } from './docFormatMeta';
import { Ling } from '../Ling';
import { MockModeBadge } from '../MockModeBadge';
import {
  Badge,
  Button,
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

  const scope = search.selectedKbIds.length
    ? search.selectedKbIds.map(id => kbs.find(kb => kb.id === id)?.name ?? id).join('、')
    : '全部已启用知识库';
  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!disabled) {
      void onRunSearch();
    }
  };

  return (
    <div className="ling-kb-search text-sm">
      <div className="ling-kb-bar flex items-center justify-between gap-2">
        <h3 className="shrink-0 text-base font-bold text-ink-primary">检索测试</h3>
        <span className="truncate text-xs text-ink-muted" title={scope}>
          {scope} · 向量 + BM25 {search.result?.is_mock ? '模拟' : '混合'}检索
        </span>
      </div>
      <form onSubmit={handleSubmit}>
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative min-w-[170px] flex-1">
              <Search className="absolute left-3 top-3 text-ink-muted" size={16} />
              <input
              id="kb-search-query"
              data-testid="kb-search-query-input"
              aria-label="测试问题 / 检索语句"
              value={search.query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder="输入文档中的关键词"
              className="h-10 w-full rounded-[8px] border border-hairline bg-subtle pl-9 pr-3 text-[13px] text-ink-primary placeholder:text-ink-muted transition-colors focus:border-brand focus:bg-surface focus:outline-none"
            />
            </label>

            <button
              type="submit"
              disabled={disabled || search.loading || !search.query.trim()}
              className="inline-flex h-9 shrink-0 items-center gap-[6px] rounded-[8px] bg-brand px-[16px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              {search.loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : null}
              <span>{search.loading ? '检索中…' : '发起检索'}</span>
            </button>
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2">
            <Input id="kb-search-topic" inputSize="sm" value={search.meetingTopic}
              aria-label="会议主题（可选，用于查询扩写）" placeholder="会议主题（可选）"
              onChange={(e) => onMeetingTopicChange(e.target.value)} className="bg-subtle" />
            <Input id="kb-search-terms" inputSize="sm" value={search.termsInput}
              aria-label="业务术语（可选，逗号分隔）" placeholder="业务术语，逗号分隔（可选）"
              onChange={(e) => onTermsInputChange(e.target.value)} className="bg-subtle" />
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

          <details className="mt-4">
            <summary className="flex cursor-pointer items-center gap-3 text-xs text-ink-muted">
              <span className="inline-flex shrink-0 items-center gap-1 font-medium text-brand">
                <SlidersHorizontal size={14} /> 高级筛选{search.topK !== 5 || search.selectedKbIds.length > 0 ? ' · 已设置' : ''}
              </span>
              <span className="break-all">查询内容将发送给 {resolveEmbeddingTarget(settings).label}</span>
            </summary>
            <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl bg-subtle p-3">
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

          {/* Knowledge base scope selector */}
          <div className="flex flex-wrap items-center flex-1 gap-[6px] text-[12px]">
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
            </div>
          </details>
        </form>
        {!search.result && !search.error && !search.loading && !search.reindexRequired && (
          <div className="ling-kb-blank flex flex-col items-center justify-center gap-2.5 text-sm text-ink-muted">
            <Ling pose="study" size={95} />
            输入关键词，查看对应的文档和原文。
          </div>
        )}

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
          <div className="mt-4 border-t border-hairline pt-[22px]" data-testid="kb-search-results">
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-ink-secondary">
              {search.result.hits.length > 0 && (
                <span className="break-all">“{search.result.query}”　命中 {search.result.hits.length} 条</span>
              )}
              <details className="min-w-0 text-xs text-ink-muted">
                <summary className="cursor-pointer">检索详情</summary>
                <span className="break-all">耗时 {search.result.latency_ms} ms · {search.result.embedding_provider} / {search.result.embedding_model}</span>
              </details>
              {search.result.is_mock && <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />}
            </div>
            {(search.result.hits.length > 0 || (search.result.effective_query && search.result.effective_query !== search.result.query)) && (
              <p className="break-all text-xs text-ink-secondary">扩写词　{search.result.effective_query || search.result.query}</p>
            )}
            {search.result.hits.length === 0 ? (
              <div className="ling-kb-blank flex flex-col items-center justify-center gap-2.5 text-sm text-ink-muted">
                <Ling pose="listen" size={96} />
                <strong className="text-[17px] text-ink-primary">知识库中未找到相关内容</strong>
                换个更短的关键词，或切换知识库再试。
                <Button onClick={() => {
                  onQueryChange('');
                  document.getElementById('kb-search-query')?.focus();
                }}>重新检索</Button>
              </div>
            ) : (
              <div className="divide-y divide-hairline">
                {search.result.hits.map((hit) => {
                  const citation = `${hit.doc_name}${hit.version ? ` (${hit.version})` : ''} › ${hit.heading_path || '正文'}`;
                  return (
                    <button
                      key={hit.chunk_id}
                      type="button"
                      data-testid={`search-hit-${hit.chunk_id}`}
                      onClick={() => void onOpenHitPreview(hit.doc_id, hit.chunk_id)}
                      className="group block w-full rounded-[10px] px-3 py-[18px] text-left transition-colors hover:bg-subtle"
                    >
                      <span className="flex items-center gap-2 text-ink-primary">
                        <DocumentFormatIcon filename={hit.doc_name} />
                        <strong className="min-w-0 flex-1 break-words group-hover:text-brand">{citation}</strong>
                        <ArrowUpRight size={16} className="shrink-0" />
                      </span>
                      <span className="mt-2 line-clamp-3 whitespace-pre-wrap break-words leading-[1.8] text-ink-secondary">
                        {hit.content}
                      </span>
                      <span className="mt-2 flex flex-wrap items-center gap-[10px] text-[13px] text-ink-secondary">
                        <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs text-brand">
                          综合 {hit.score.toFixed(4)}
                        </span>
                        向量 {hit.vector_score.toFixed(3)}　·　BM25 {hit.bm25_score.toFixed(2)}
                      </span>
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
