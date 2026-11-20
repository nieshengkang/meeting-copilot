import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  FileText,
  Hash,
  Layers,
  Loader2,
  Sparkles,
  X,
} from 'lucide-react';
import type { KbDocumentPreviewResponse } from '../../types/contract';
import { MarkdownChunkRenderer } from './MarkdownChunkRenderer';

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
 * Right-side document preview drawer with chunk-level highlighting & auto-scroll.
 * Designed for direct reuse in both M2 Knowledge Base and M4 citation click-through.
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

  // When highlightChunkId is provided, ensure chunk view is active
  useEffect(() => {
    if (open && highlightChunkId) {
      setViewMode('chunks');
    }
  }, [open, highlightChunkId]);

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

  // Close drawer on Escape key
  useEffect(() => {
    if (!open) {
      return;
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  const doc = data?.document;

  return (
    <div
      data-testid="document-preview-drawer"
      className="fixed inset-0 z-40 flex justify-end bg-slate-900/35 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="文档原文预览"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <FileText className="h-4 w-4 shrink-0 text-indigo-600" />
              <h2 className="truncate text-base font-bold text-slate-900">
                {doc?.filename ?? '加载文档原文...'}
              </h2>
              {doc?.version ? (
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-semibold text-indigo-700">
                  {doc.version}
                </span>
              ) : null}
            </div>
            {doc ? (
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                <span>分块：{doc.chunk_count}</span>
                <span>大小：{formatFileSize(doc.file_size)}</span>
                <span>更新：{formatTimestamp(doc.updated_at)}</span>
                <span>状态：{doc.enabled ? '已启用' : '已停用'}</span>
              </div>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭原文预览"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* View mode toggle & highlight indicator */}
        {data ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-5 py-2.5">
            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setViewMode('chunks')}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors ${
                  viewMode === 'chunks'
                    ? 'bg-indigo-600 text-white'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Layers className="h-3.5 w-3.5" />
                <span>按分块视图 ({data.chunks.length})</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode('full')}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors ${
                  viewMode === 'full'
                    ? 'bg-indigo-600 text-white'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <BookOpen className="h-3.5 w-3.5" />
                <span>完整 Markdown 原文</span>
              </button>
            </div>

            {highlightChunkId ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                <Sparkles className="h-3.5 w-3.5 text-amber-600" />
                <span>已高亮定位命中分块</span>
              </span>
            ) : null}
          </div>
        ) : null}

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-5 py-4">
          {loading ? (
            <div className="flex h-48 flex-col items-center justify-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
              <span>正在加载文档原文与分块...</span>
            </div>
          ) : error ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
              <div>
                <div className="font-semibold">无法加载文档预览</div>
                <p className="mt-1 text-xs">{error}</p>
              </div>
            </div>
          ) : !data ? (
            <div className="py-12 text-center text-sm text-slate-400">暂无文档内容</div>
          ) : viewMode === 'full' ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
              <MarkdownChunkRenderer content={data.content_md} />
            </div>
          ) : data.chunks.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-500">
              该文档暂无已切分片段
            </div>
          ) : (
            <div className="space-y-3">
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
                    className={`rounded-xl border p-4 transition-all ${
                      isHighlighted
                        ? 'border-amber-400 bg-amber-50/70 shadow-sm ring-2 ring-amber-300/80'
                        : 'border-slate-200 bg-white hover:border-slate-300'
                    }`}
                  >
                    <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${
                            isHighlighted
                              ? 'bg-amber-200 text-amber-950'
                              : 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          <Hash className="h-3 w-3" />
                          {chunk.chunk_index + 1}
                        </span>
                        <span
                          className="truncate text-xs font-semibold text-indigo-700"
                          title={chunk.heading_path || '正文'}
                        >
                          {chunk.heading_path || '正文'}
                        </span>
                      </div>

                      <div className="flex items-center gap-2">
                        {isHighlighted ? (
                          <span
                            data-testid="highlighted-chunk-badge"
                            className="rounded-full bg-amber-500 px-2 py-0.5 text-[11px] font-semibold text-white"
                          >
                            命中片段
                          </span>
                        ) : null}
                        <span className="text-[11px] text-slate-400">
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
      </div>
    </div>
  );
}
