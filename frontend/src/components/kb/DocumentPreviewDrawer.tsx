import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Minimize2 } from 'lucide-react';
import iconCheckCircle from '../../assets/figma/icon-check-circle.svg';
import iconClose from '../../assets/figma/icon-close.svg';
import iconExpand from '../../assets/figma/icon-expand.svg';
import { useDeferredLoading } from '../../hooks/useDeferredLoading';
import type { KbDocumentPreviewResponse } from '../../types/contract';
import {
  DocumentPreviewSkeleton,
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
  mode?: 'sheet' | 'inline';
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
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function extractSheetLabel(headingPath: string): string | null {
  const raw = headingPath.trim();
  if (!raw) {
    return null;
  }
  const firstSegment = raw.split(/\s*[›>/]\s*/)[0]?.trim() ?? '';
  const cleaned = firstSegment.replace(/^(?:Sheet|工作表)\s*[:：]\s*/i, '').trim();
  return cleaned || null;
}

function chunkHasMarkdownTable(content: string): boolean {
  return /(?:^|\n)\|.*\|\s*\n\|\s*:?-{2,}:?\s*\|/.test(content);
}

/**
 * Document preview panel supporting both Figma Screen C's docked 387px right column
 * (`mode="inline"`) and the expandable 65vw Radix Sheet (`mode="sheet"`, default).
 */
export function DocumentPreviewDrawer({
  open,
  loading,
  data,
  highlightChunkId,
  error,
  mode = 'sheet',
  onClose,
  onSelectChunk,
}: DocumentPreviewDrawerProps) {
  const [viewMode, setViewMode] = useState<'chunks' | 'full'>('chunks');
  const [activeSheet, setActiveSheet] = useState<string | null>(null);
  const [expandedToSheet, setExpandedToSheet] = useState(false);
  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const doc = data?.document;
  const docId = doc?.id ?? null;
  const showPreviewSkeleton = useDeferredLoading(loading, {
    delayMs: 240,
    immediate: !data,
  });
  const formatMeta = doc ? getDocumentFormatMeta(doc.file_ext, doc.filename) : null;
  const isSpreadsheet = Boolean(formatMeta?.isSpreadsheet);

  const sheetNames = useMemo(() => {
    if (!data || !isSpreadsheet) {
      return [];
    }
    const seen = new Set<string>();
    const list: string[] = [];
    for (const chunk of data.chunks) {
      const label = extractSheetLabel(chunk.heading_path || '');
      if (label && !seen.has(label)) {
        seen.add(label);
        list.push(label);
      }
    }
    return list;
  }, [data, isSpreadsheet]);

  // Reset view mode & active sheet when document or highlighted chunk changes
  useEffect(() => {
    if (!open) {
      setExpandedToSheet(false);
      return;
    }
    setViewMode('chunks');
    if (highlightChunkId && data) {
      const hitChunk = data.chunks.find((c) => c.id === highlightChunkId);
      const hitSheet = hitChunk ? extractSheetLabel(hitChunk.heading_path || '') : null;
      setActiveSheet(isSpreadsheet && sheetNames.length >= 2 ? hitSheet : null);
    } else if (isSpreadsheet && sheetNames.length >= 2) {
      setActiveSheet(sheetNames[0]);
    } else {
      setActiveSheet(null);
    }
  }, [open, docId, highlightChunkId, isSpreadsheet, sheetNames, data]);

  // Scroll highlighted chunk into view once rendered
  useEffect(() => {
    if (!open || viewMode !== 'chunks' || !highlightChunkId || !data) {
      return;
    }
    const targetEl = chunkRefs.current[highlightChunkId];
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [open, viewMode, highlightChunkId, data, activeSheet]);

  const visibleChunks = useMemo(() => {
    if (!data) {
      return [];
    }
    if (!activeSheet || !isSpreadsheet) {
      return data.chunks;
    }
    const filtered = data.chunks.filter(
      (chunk) => extractSheetLabel(chunk.heading_path || '') === activeSheet,
    );
    return filtered.length > 0 ? filtered : data.chunks;
  }, [data, activeSheet, isSpreadsheet]);

  const renderInnerContent = (isSheetShell: boolean) => {
    const metaParts: string[] = [];
    if (doc) {
      metaParts.push(`${doc.chunk_count} 切片`);
      if (isSpreadsheet && sheetNames.length > 0) {
        metaParts.push(`${sheetNames.length} Sheet`);
      }
      metaParts.push(formatFileSize(doc.file_size));
      if (doc.version) {
        metaParts.push(doc.version);
      }
    }

    return (
      <div className="flex h-full min-h-0 flex-col bg-surface">
        {/* Header (Figma Screen C Column/DocumentPreviewDrawer header) */}
        {isSheetShell ? (
          <SheetHeader className="border-b border-hairline bg-surface px-[20px] py-[16px] pr-12">
            <div className="flex items-center justify-between gap-2">
              <SheetTitle className="truncate text-[15px] font-bold leading-[22px] text-ink-primary">
                {doc?.filename ?? '加载文档原文…'}
              </SheetTitle>
              {mode === 'inline' ? (
                <button
                  type="button"
                  onClick={() => setExpandedToSheet(false)}
                  title="还原为右侧分栏预览"
                  aria-label="还原为右侧分栏预览"
                  className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
                >
                  <Minimize2 className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </div>
            <SheetDescription asChild>
              <div className="mt-[6px] flex flex-wrap items-center gap-[8px] text-[12px] leading-[17px] text-ink-secondary">
                {doc && formatMeta ? (
                  <span
                    className={cn(
                      'inline-flex shrink-0 items-center rounded-[4px] border px-[7px] py-[1px] text-[11px] font-medium leading-[16px]',
                      formatMeta.badgeClass,
                    )}
                  >
                    {formatMeta.label}
                  </span>
                ) : null}
                <span className="tabular-nums-strict">
                  {metaParts.length > 0 ? metaParts.join(' · ') : '查看文档原文与切分片段'}
                </span>
              </div>
            </SheetDescription>
          </SheetHeader>
        ) : (
          <div className="shrink-0 px-[20px] pb-[12px] pt-[18px]">
            <div className="flex items-start justify-between gap-2">
              <h3
                className="min-w-0 flex-1 truncate text-[15px] font-bold leading-[22px] text-ink-primary"
                title={doc?.filename ?? '加载文档原文…'}
              >
                {doc?.filename ?? '加载文档原文…'}
              </h3>
              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => setExpandedToSheet(true)}
                  title="展开宽屏预览"
                  aria-label="展开宽屏预览"
                  className="inline-flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
                >
                  <img
                    src={iconExpand}
                    alt=""
                    width={13}
                    height={13}
                    className="dark:brightness-125"
                  />
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  title="关闭预览"
                  aria-label="关闭预览"
                  className="inline-flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
                >
                  <img
                    src={iconClose}
                    alt=""
                    width={15}
                    height={15}
                    className="dark:brightness-125"
                  />
                </button>
              </div>
            </div>

            <div className="mt-[6px] flex flex-wrap items-center gap-[8px] text-[12px] leading-[17px] text-ink-secondary">
              {doc && formatMeta ? (
                <span
                  className={cn(
                    'inline-flex shrink-0 items-center rounded-[4px] border px-[7px] py-[1px] text-[11px] font-medium leading-[16px]',
                    formatMeta.badgeClass,
                  )}
                >
                  {formatMeta.label}
                </span>
              ) : null}
              <span className="tabular-nums-strict">
                {metaParts.length > 0 ? metaParts.join(' · ') : '查看文档原文与切分片段'}
              </span>
            </div>
          </div>
        )}

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto px-[20px] pb-[20px] pt-[6px]">
          {showPreviewSkeleton ? (
            <DocumentPreviewSkeleton label="正在加载文档原文与分块…" />
          ) : error ? (
            <div className="flex items-start gap-2.5 rounded-[10px] border border-status-danger/30 bg-danger-soft p-4 text-xs text-rose-700 dark:text-rose-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
              <div>
                <div className="font-semibold">无法加载文档预览</div>
                <p className="mt-1">{error}</p>
              </div>
            </div>
          ) : !data ? (
            <div className="py-12 text-center text-xs text-ink-muted">暂无文档内容</div>
          ) : (
            <div className="space-y-[12px]">
              {/* Screen C Green Spreadsheet Notice */}
              {isSpreadsheet ? (
                <div className="flex items-center gap-[8px] rounded-[8px] bg-success-soft px-[12px] py-[9px] text-[12px] font-medium leading-[17px] text-[#059669] dark:text-[#34D399]">
                  <img src={iconCheckCircle} alt="" width={15} height={15} className="shrink-0" />
                  <span>大表已按 1,200 字整行切块，每个子块自动复写表头</span>
                </div>
              ) : null}

              {/* Sheet / View Filter Pills (Single-line crisp filter bar, zero horizontal clip) */}
              <div className="flex flex-nowrap items-center gap-[3.5px] overflow-x-auto whitespace-nowrap pb-0.5">
                {isSpreadsheet && sheetNames.length >= 2 ? (
                  <>
                    {sheetNames.map((sheet) => {
                      const isSelectedSheet = viewMode === 'chunks' && activeSheet === sheet;
                      return (
                        <button
                          key={sheet}
                          type="button"
                          onClick={() => {
                            setViewMode('chunks');
                            setActiveSheet(sheet);
                          }}
                          className={cn(
                            'shrink-0 whitespace-nowrap rounded-full px-[8px] py-[2.5px] text-[11px] leading-[15px] transition-colors',
                            isSelectedSheet
                              ? 'bg-[#EFF6FF] font-semibold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover'
                              : 'bg-subtle font-normal text-ink-secondary hover:text-ink-primary',
                          )}
                        >
                          {sheet}
                        </button>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => {
                        setViewMode('chunks');
                        setActiveSheet(null);
                      }}
                      className={cn(
                        'shrink-0 whitespace-nowrap rounded-full px-[8px] py-[2.5px] text-[11px] leading-[15px] transition-colors',
                        viewMode === 'chunks' && activeSheet === null
                          ? 'bg-[#EFF6FF] font-semibold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover'
                          : 'bg-subtle font-normal text-ink-secondary hover:text-ink-primary',
                      )}
                    >
                      全部
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => setViewMode('chunks')}
                    className={cn(
                      'shrink-0 whitespace-nowrap rounded-full px-[8px] py-[2.5px] text-[11px] leading-[15px] transition-colors',
                      viewMode === 'chunks'
                        ? 'bg-[#EFF6FF] font-semibold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover'
                        : 'bg-subtle font-normal text-ink-secondary hover:text-ink-primary',
                    )}
                  >
                    按分块 ({data.chunks.length})
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => setViewMode('full')}
                  className={cn(
                    'shrink-0 whitespace-nowrap rounded-full px-[8px] py-[2.5px] text-[11px] leading-[15px] transition-colors',
                    viewMode === 'full'
                      ? 'bg-[#EFF6FF] font-semibold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover'
                      : 'bg-subtle font-normal text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  完整原文
                </button>
              </div>

              {/* Body: Full Markdown vs Chunk Cards */}
              {viewMode === 'full' ? (
                <div className="rounded-[8px] border border-hairline bg-canvas p-[14px]">
                  <MarkdownChunkRenderer content={data.content_md} />
                </div>
              ) : visibleChunks.length === 0 ? (
                <div className="py-12 text-center text-xs text-ink-muted">
                  该文档暂无已切分片段
                </div>
              ) : (
                <div className="space-y-[12px]">
                  {visibleChunks.map((chunk, idx) => {
                    const isHighlighted = highlightChunkId === chunk.id;
                    const hasTable = chunkHasMarkdownTable(chunk.content);
                    const isFeaturedTableCard =
                      !highlightChunkId && isSpreadsheet && hasTable && idx === 0;
                    const useBlueCallout = isHighlighted || isFeaturedTableCard;
                    const headingText = chunk.heading_path || '正文';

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
                          'cursor-pointer rounded-[12px] border transition-colors',
                          useBlueCallout
                            ? 'border-[#BFDBFE] bg-[#EFF6FF] p-[13px] dark:border-callout-border dark:bg-callout'
                            : 'border-[#E8EEF8] bg-[#F8FAFC] px-[13px] pb-[13px] pt-[11px] hover:border-[#D5E1F2] dark:border-hairline dark:bg-canvas',
                          isHighlighted && 'ring-1 ring-brand/35',
                        )}
                      >
                        <div className="mb-[8px] flex flex-wrap items-center justify-between gap-2">
                          <span
                            className={cn(
                              'min-w-0 flex-1 truncate text-[12px] leading-[17px]',
                              useBlueCallout
                                ? 'font-bold text-brand dark:text-brand-hover'
                                : 'font-semibold text-ink-secondary',
                            )}
                            title={headingText}
                          >
                            切片 #{chunk.chunk_index + 1} · {headingText}
                          </span>

                          <div className="flex shrink-0 items-center gap-[6px]">
                            {hasTable && isSpreadsheet ? (
                              <span className="rounded-full bg-[#DCFCE7] px-[7px] py-[1px] text-[10.5px] font-semibold leading-[15px] text-[#059669] dark:bg-success-soft dark:text-[#34D399]">
                                表头已复写
                              </span>
                            ) : null}
                            {isHighlighted ? (
                              <span
                                data-testid="highlighted-chunk-badge"
                                className="rounded-full bg-brand px-[8px] py-[1px] text-[10.5px] font-semibold leading-[16px] text-white"
                              >
                                命中片段
                              </span>
                            ) : !hasTable ? (
                              <span className="tabular-nums-strict text-[11px] text-ink-muted">
                                {chunk.char_count} 字
                              </span>
                            ) : null}
                          </div>
                        </div>

                        <MarkdownChunkRenderer
                          content={chunk.content}
                          className="text-[12.5px] leading-[20px]"
                        />
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    );
  };

  if (mode === 'inline' && !expandedToSheet) {
    if (!open) {
      return null;
    }
    return (
      <aside
        data-testid="document-preview-drawer"
        aria-label="文档原文预览"
        className="flex h-full w-full shrink-0 flex-col overflow-hidden rounded-[16px] border border-[#E2E9F5] bg-surface shadow-[0_2px_10px_rgba(37,99,235,0.03)] lg:w-[324px] dark:border-hairline"
      >
        {renderInnerContent(false)}
      </aside>
    );
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          setExpandedToSheet(false);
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
        {renderInnerContent(true)}
      </SheetContent>
    </Sheet>
  );
}
