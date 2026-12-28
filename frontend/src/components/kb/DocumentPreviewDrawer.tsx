import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, ArrowUpRight, BookOpen, Minimize2, ScanText } from 'lucide-react';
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
import { DocumentFormatIcon, getDocumentFormatMeta } from './docFormatMeta';

/** Keep the original Markdown for every section, including text before the first heading. */
function FullDocument({ content, wide }: { content: string; wide: boolean }) {
  const sections = useMemo(() => {
    if (!wide) return [];
    const pieces = content.split(/(?=^#{1,4}\s+\S)/m);
    return pieces.map((body) => {
      const heading = /^(#{1,4})\s+(.+)/.exec(body);
      return { body, title: heading?.[2] ?? '正文', depth: heading?.[1].length ?? 1 };
    });
  }, [content, wide]);
  const sectionRefs = useRef<(HTMLElement | null)[]>([]);
  const [activeIndex, setActiveIndex] = useState(0);

  if (sections.length < 2) {
    return <MarkdownChunkRenderer content={content} className="kb-wide-preview min-w-0 flex-1 break-words" />;
  }
  return (
    <>
      <nav aria-label="文档目录" className="sticky top-0 max-h-[65vh] w-[190px] shrink-0 overflow-y-auto border-r border-hairline pr-4">
        <h4 className="mb-2 px-3 text-xs font-medium text-ink-muted">文档目录</h4>
        {sections.map(({ title, depth }, index) => (
          <button
            key={index}
            type="button"
            title={title}
            onClick={() => {
              setActiveIndex(index);
              sectionRefs.current[index]?.scrollIntoView({ block: 'start', behavior: 'auto' });
            }}
            aria-current={activeIndex === index ? 'location' : undefined}
            className={cn('block w-full truncate rounded-lg py-2 pr-3 text-left text-sm',
              activeIndex === index ? 'bg-brand-soft font-semibold text-brand dark:text-brand-hover' : 'text-ink-secondary hover:bg-subtle')}
            style={{ paddingLeft: 12 * depth }}
          >
            {title}
          </button>
        ))}
      </nav>
      <div className="min-w-0 flex-1 space-y-6">
        {sections.map(({ body }, index) => (
          <section key={index} ref={(node) => { sectionRefs.current[index] = node; }}>
            <MarkdownChunkRenderer content={body} className="kb-wide-preview break-words" />
          </section>
        ))}
      </div>
    </>
  );
}

export interface DocumentPreviewDrawerProps {
  open: boolean;
  loading: boolean;
  data: KbDocumentPreviewResponse | null;
  highlightChunkId: string | null;
  error: string | null;
  mode?: 'sheet' | 'inline';
  onClose: () => void;
  onSearch?: () => void;
  actionsRef?: React.RefCallback<HTMLDivElement>;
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
  onSearch,
  actionsRef,
  onSelectChunk,
}: DocumentPreviewDrawerProps) {
  const [viewMode, setViewMode] = useState<'chunks' | 'full' | 'excerpt'>('chunks');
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
    setViewMode(mode === 'inline' && !isSpreadsheet && !highlightChunkId ? 'excerpt' : 'chunks');
    if (highlightChunkId && data) {
      const hitChunk = data.chunks.find((c) => c.id === highlightChunkId);
      const hitSheet = hitChunk ? extractSheetLabel(hitChunk.heading_path || '') : null;
      setActiveSheet(isSpreadsheet && sheetNames.length >= 2 ? hitSheet : null);
    } else if (isSpreadsheet && sheetNames.length >= 2) {
      setActiveSheet(sheetNames[0]);
    } else {
      setActiveSheet(null);
    }
  }, [open, docId, highlightChunkId, isSpreadsheet, sheetNames, data, mode]);

  // Scroll highlighted chunk into view once rendered
  useEffect(() => {
    if (!open || viewMode !== 'chunks' || !highlightChunkId || !data) {
      return;
    }
    const targetEl = chunkRefs.current[highlightChunkId];
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [open, expandedToSheet, viewMode, highlightChunkId, data, activeSheet]);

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
      metaParts.push(`${doc.chunk_count} 个片段`);
      if (isSpreadsheet && sheetNames.length > 0) {
        metaParts.push(`${sheetNames.length} 个工作表`);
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
          <div className="shrink-0 px-4 pb-3">
            <div className="ling-kb-preview-heading">
              <BookOpen size={18} className="text-brand" />
              <span className="flex-1 font-semibold">原文预览</span>
              {actionsRef && <div ref={actionsRef} />}
              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    if (viewMode === 'excerpt') setViewMode('chunks');
                    setExpandedToSheet(true);
                  }}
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

            <div className="ling-kb-byline flex items-center gap-3" title={metaParts.join(' · ')}>
              {doc && <DocumentFormatIcon fileExt={doc.file_ext} filename={doc.filename} />}
              <div className="min-w-0">
                <h3 className="truncate font-semibold" title={doc?.filename}>
                  {doc?.filename ?? '加载文档原文…'}
                </h3>
                {doc && <p className="mt-1.5 text-xs text-ink-secondary">
                  更新于 {(doc.updated_at || doc.created_at).slice(0, 10)}　·　{doc.chunk_count} 个切片
                </p>}
              </div>
            </div>
          </div>
        )}

        {/* Scrollable Body */}
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-5 pt-2">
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
            <div className="space-y-5">
              {isSpreadsheet && viewMode === 'chunks' ? (
                <div className="flex items-center gap-[8px] rounded-[8px] bg-success-soft px-[12px] py-[9px] text-[12px] font-medium leading-[17px] text-[#059669] dark:text-[#34D399]">
                  <img src={iconCheckCircle} alt="" width={15} height={15} className="shrink-0" />
                  <span>大表按整行切分，每个片段都带有列名。</span>
                </div>
              ) : null}

              {isSheetShell && <div className="flex flex-wrap gap-2">
                <div role="group" aria-label="文档显示模式" className="inline-flex gap-1 rounded-lg bg-subtle p-[3px]">
                  {(['chunks', 'full'] as const).map((id) => (
                    <button
                      key={id} type="button"
                      aria-pressed={viewMode === id}
                      onClick={() => setViewMode(id)}
                      className={cn('rounded-md px-3 py-1.5 text-[13px]', viewMode === id
                        ? 'bg-surface font-medium text-ink-primary shadow-xs' : 'text-ink-muted hover:text-ink-primary')}
                    >
                      {id === 'chunks' ? '按片段查看' : '完整原文'}
                    </button>
                  ))}
                </div>
              </div>}
              <div className={cn('min-w-0', isSheetShell && 'flex gap-8')}>
                {viewMode === 'chunks' && sheetNames.length >= 2 && (
                  <nav aria-label="工作表" className={cn('flex gap-1', isSheetShell
                    ? 'sticky top-0 max-h-[65vh] w-[180px] shrink-0 flex-col self-start overflow-y-auto border-r border-hairline pr-3'
                    : 'mb-4 flex-wrap')}>
                    {[null, ...sheetNames].map((sheet) => (
                      <button
                        key={sheet ?? ''}
                        type="button"
                        aria-pressed={activeSheet === sheet}
                        onClick={() => setActiveSheet(sheet)}
                        className={cn('max-w-full truncate rounded-lg px-3 py-2 text-left text-[13px]',
                          activeSheet === sheet ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover' : 'text-ink-secondary hover:bg-subtle')}
                      >
                        {sheet ?? '全部工作表'}
                      </button>
                    ))}
                  </nav>
                )}

              {/* Body: Full Markdown vs Chunk Cards */}
              {viewMode === 'full' ? (
                <FullDocument key={docId} content={data.content_md} wide={isSheetShell} />
              ) : visibleChunks.length === 0 ? (
                <div className="py-12 text-center text-xs text-ink-muted">
                  该文档暂无已切分片段
                </div>
              ) : (
                <div className="min-w-0 flex-1 space-y-5">
                  {visibleChunks.map((chunk) => {
                    const isHighlighted = highlightChunkId === chunk.id;
                    const hasTable = chunkHasMarkdownTable(chunk.content);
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
                        role={onSelectChunk ? 'button' : undefined}
                        tabIndex={onSelectChunk ? 0 : undefined}
                        onKeyDown={(event) => {
                          if (onSelectChunk && (event.key === 'Enter' || event.key === ' ')) {
                            event.preventDefault();
                            onSelectChunk(chunk.id);
                          }
                        }}
                        className={cn(
                          'rounded-xl border py-3 transition-colors',
                          onSelectChunk && 'cursor-pointer',
                          isHighlighted
                            ? 'border-callout-border bg-brand-soft px-4'
                            : 'border-transparent hover:border-hairline',
                        )}
                      >
                        {viewMode !== 'excerpt' && (
                        <div className="mb-[8px] flex flex-wrap items-center justify-between gap-2">
                          <span className="text-xs text-ink-muted">片段 {chunk.chunk_index + 1} / {doc?.chunk_count || data.chunks.length}</span>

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
                        )}
                        <h3 className="mb-2 break-words text-[15px] font-semibold leading-6 text-ink-primary">{headingText}</h3>
                        <MarkdownChunkRenderer content={chunk.content} className="kb-preview-chunk break-words" />
                      </div>
                    );
                  })}
                </div>
              )}
              </div>
            </div>
          )}
        </div>
        {!isSheetShell && data && (
          <footer className="flex shrink-0 items-center justify-between border-t border-hairline px-5 py-4 text-[13px] text-brand">
            <button type="button" className="inline-flex items-center gap-1"
              onClick={() => setViewMode(viewMode === 'chunks' ? 'full' : 'chunks')}>
              <ScanText size={16} />{viewMode === 'chunks' ? '完整原文' : '按分块查看'}
            </button>
            {onSearch && <button type="button" className="inline-flex items-center gap-1" onClick={onSearch}>
              检索测试 <ArrowUpRight size={15} />
            </button>}
          </footer>
        )}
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
        className="ling-kb-panel ling-kb-preview"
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
