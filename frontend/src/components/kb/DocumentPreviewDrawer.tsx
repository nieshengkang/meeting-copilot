import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  FileText,
  Hash,
  Layers,
  Loader2,
  Sparkles,
} from 'lucide-react';
import type { KbDocumentPreviewResponse } from '../../types/contract';
import {
  Badge,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  cn,
} from '../ui';
import { MarkdownChunkRenderer } from './MarkdownChunkRenderer';
import { getDocumentFormatMeta } from './docFormatMeta';

export interface DocumentPreviewDrawerProps {
  open: boolean;
  loading: boolean;
  data: KbDocumentPreviewResponse | null;
  highlightChunkId: string | null;
  error: string | null;
  onClose: () => void;
  onSelectChunk?: (chunkId: string) => void;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTimestamp(iso: string): string {
  if (!iso) {
    return '-';
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return iso;
  }
  return d.toLocaleString('zh-CN', {
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/**
 * Right-side Radix Sheet document preview drawer with chunk-level highlighting & auto-scroll.
 * Reused across Knowledge Base document/search views and citation click-throughs.
 */
export function DocumentPreviewDrawer({
  open,
  loading,
  data,
  highlightChunkId,
  error,
  onClose,
  onSelectChunk,
}: DocumentPreviewDrawerProps) {
  const [viewMode, setViewMode] = useState<'chunks' | 'full'>('chunks');
  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const doc = data?.document;
  const docId = doc?.id ?? null;

  // Reset to chunk view when opening a different document or jumping to a highlighted chunk
  useEffect(() => {
    if (open) {
      setViewMode('chunks');
    }
  }, [open, docId, highlightChunkId]);

  // Scroll highlighted chunk into view once chunks are rendered
  useEffect(() => {
    if (!open || viewMode !== 'chunks' || !highlightChunkId || !data) {
      return;
    }
    const targetEl = chunkRefs.current[highlightChunkId];
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [open, viewMode, highlightChunkId, data]);

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onClose();
        }
      }}
    >
      <SheetContent
        side="right"
        data-testid="document-preview-drawer"
        aria-label="文档原文预览"
        className="w-[95vw] max-w-none gap-0 p-0 sm:w-[65vw]"
      >
        {/* Header */}
        <SheetHeader className="border-b border-hairline bg-surface px-5 py-4 pr-12">
          <div className="flex flex-wrap items-center gap-2">
            <FileText className="h-4 w-4 shrink-0 text-brand dark:text-brand-hover" />
            <SheetTitle className="truncate text-base font-semibold text-ink-primary">
              {doc?.filename ?? '加载文档原文…'}
            </SheetTitle>
            {doc ? (
              <span
                className={cn(
                  'shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-4',
                  getDocumentFormatMeta(doc.file_ext, doc.filename).badgeClass,
                )}
              >
                {getDocumentFormatMeta(doc.file_ext, doc.filename).label}
              </span>
            ) : null}
            {doc?.version ? (
              <Badge variant="brand" size="sm" shape="pill">
                {doc.version}
              </Badge>
            ) : null}
          </div>
          <SheetDescription className="text-xs text-ink-secondary">
            {doc ? (
              <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1 tabular-nums-strict">
                <span>分块：{doc.chunk_count}</span>
                <span>大小：{formatFileSize(doc.file_size)}</span>
                <span>更新：{formatTimestamp(doc.updated_at)}</span>
                <span>状态：{doc.enabled ? '已启用' : '已停用'}</span>
              </span>
            ) : (
              '查看文档原文与切分片段'
            )}
          </SheetDescription>
        </SheetHeader>

        {/* View mode toggle & highlight indicator */}
        {data ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-subtle/60 px-5 py-2.5">
            <div className="inline-flex rounded-lg bg-subtle p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setViewMode('chunks')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-all',
                  viewMode === 'chunks'
                    ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                    : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Layers className="h-3.5 w-3.5" />
                <span>按分块视图 ({data.chunks.length})</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode('full')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-all',
                  viewMode === 'full'
                    ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                    : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <BookOpen className="h-3.5 w-3.5" />
                <span>完整 Markdown 原文</span>
              </button>
            </div>

            {highlightChunkId ? (
              <Badge variant="warning" size="sm" shape="pill">
                <Sparkles className="h-3 w-3 text-status-warning" />
                <span>已高亮定位命中分块</span>
              </Badge>
            ) : null}
          </div>
        ) : null}

        {/* Body */}
        <div className="flex-1 overflow-y-auto bg-canvas/50 px-5 py-4">
          {loading ? (
            <div className="flex h-48 flex-col items-center justify-center gap-2 text-sm text-ink-secondary">
              <Loader2 className="h-6 w-6 animate-spin text-brand" />
              <span>正在加载文档原文与分块…</span>
            </div>
          ) : error ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-status-danger/30 bg-status-danger/10 p-4 text-sm text-rose-700 dark:text-rose-300">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-status-danger" />
              <div>
                <div className="font-semibold">无法加载文档预览</div>
                <p className="mt-1 text-xs">{error}</p>
              </div>
            </div>
          ) : !data ? (
            <div className="py-12 text-center text-sm text-ink-muted">暂无文档内容</div>
          ) : viewMode === 'full' ? (
            <div className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
              <MarkdownChunkRenderer content={data.content_md} />
            </div>
          ) : data.chunks.length === 0 ? (
            <div className="py-12 text-center text-sm text-ink-muted">
              该文档暂无已切分片段
            </div>
          ) : (
            <div className="space-y-3">
              {doc && getDocumentFormatMeta(doc.file_ext, doc.filename).isSpreadsheet ? (
                <div className="flex items-center gap-2 rounded-xl border border-status-success/25 bg-status-success/10 px-3.5 py-2 text-xs font-medium text-emerald-800 dark:text-emerald-200">
                  <Sparkles className="h-3.5 w-3.5 shrink-0 text-status-success" />
                  <span>电子表格已按整行智能切块（&gt; 1,200 字子块自动复写表头），可直接点击分块核对命中原文</span>
                </div>
              ) : null}
              {data.chunks.map((chunk) => {
                const isHighlighted = highlightChunkId === chunk.id;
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
                      'cursor-pointer rounded-xl border p-4 transition-all',
                      isHighlighted
                        ? 'border-status-warning bg-status-warning/10 shadow-soft ring-2 ring-status-warning/35'
                        : 'border-hairline bg-surface hover:border-border-soft',
                    )}
                  >
                    <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className={cn(
                            'tabular-nums-strict inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold',
                            isHighlighted
                              ? 'bg-status-warning/20 text-amber-800 dark:text-amber-200'
                              : 'bg-subtle text-ink-secondary',
                          )}
                        >
                          <Hash className="h-3 w-3" />
                          {chunk.chunk_index + 1}
                        </span>
                        <span
                          className="truncate text-xs font-semibold text-brand dark:text-brand-hover"
                          title={chunk.heading_path || '正文'}
                        >
                          {chunk.heading_path || '正文'}
                        </span>
                      </div>

                      <div className="flex items-center gap-2">
                        {isHighlighted ? (
                          <span
                            data-testid="highlighted-chunk-badge"
                            className="rounded-full bg-status-warning px-2 py-0.5 text-[11px] font-semibold text-white"
                          >
                            命中片段
                          </span>
                        ) : null}
                        <span className="tabular-nums-strict text-[11px] text-ink-muted">
                          {chunk.char_count} 字
                        </span>
                      </div>
                    </div>

                    <MarkdownChunkRenderer content={chunk.content} />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
