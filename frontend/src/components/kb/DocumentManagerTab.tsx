import { useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  FileText,
  FileUp,
  Loader2,
  RefreshCw,
  Trash2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import iconSearch from '../../assets/figma/icon-search.svg';
import iconUploadCloud from '../../assets/figma/icon-upload-cloud.svg';
import type { UploadQueueItem } from '../../stores/kbStore';
import { KB_ALLOWED_FILE_DISPLAY, type KbDocumentSummary } from '../../types/contract';
import { getDocumentFormatMeta, renderDocumentFormatIcon } from './docFormatMeta';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  Switch,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';

export interface DocumentManagerTabProps {
  kbId: string | null;
  kbName: string;
  documents: KbDocumentSummary[];
  loadingDocs: boolean;
  docActionMap: Record<string, 'toggling' | 'reparsing' | 'deleting' | undefined>;
  uploadQueue: UploadQueueItem[];
  disabled?: boolean;
  onRequestUpload: () => void;
  onClearFinishedUploads: () => void;
  onToggleEnabled: (docId: string, enabled: boolean) => Promise<void>;
  onPreview: (docId: string) => Promise<void>;
  onReparse: (docId: string) => Promise<void>;
  onDelete: (docId: string) => Promise<void>;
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

function formatDateTime(iso: string): string {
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

function DocumentStatusBadge({ doc }: { doc: KbDocumentSummary }) {
  if (doc.status === 'ready') {
    return (
      <Badge variant="success" size="sm" shape="pill">
        <CheckCircle2 className="h-3 w-3" />
        <span>已就绪</span>
      </Badge>
    );
  }
  if (doc.status === 'processing') {
    return (
      <Badge variant="brand" size="sm" shape="pill">
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>解析中</span>
      </Badge>
    );
  }
  return (
    <Badge
      variant="danger"
      size="sm"
      shape="pill"
      title={doc.error_message || '文档解析失败'}
    >
      <XCircle className="h-3 w-3" />
      <span>解析失败</span>
    </Badge>
  );
}

function UploadStatusBadge({ item }: { item: UploadQueueItem }) {
  switch (item.status) {
    case 'queued':
      return <span className="text-[11px] text-ink-muted">排队中</span>;
    case 'uploading':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-brand dark:text-brand-hover">
          <Loader2 className="h-3 w-3 animate-spin" />
          <span>上传解析中…</span>
        </span>
      );
    case 'conflict':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-amber-700 dark:text-amber-300">
          <AlertCircle className="h-3 w-3" />
          <span>等待冲突处理</span>
        </span>
      );
    case 'done':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          <span>导入完成</span>
        </span>
      );
    case 'cancelled':
      return <span className="text-[11px] text-ink-muted">已取消</span>;
    case 'failed':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-rose-700 dark:text-rose-300">
          <XCircle className="h-3 w-3" />
          <span>导入失败</span>
        </span>
      );
  }
}

export function DocumentManagerTab({
  kbId,
  kbName,
  documents,
  loadingDocs,
  docActionMap,
  uploadQueue,
  disabled = false,
  onRequestUpload,
  onClearFinishedUploads,
  onToggleEnabled,
  onPreview,
  onReparse,
  onDelete,
}: DocumentManagerTabProps) {
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<KbDocumentSummary | null>(
    null,
  );
  const [filterText, setFilterText] = useState('');

  const filteredDocuments = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) {
      return documents;
    }
    return documents.filter(
      (doc) =>
        doc.filename.toLowerCase().includes(q) ||
        (doc.file_ext ?? '').toLowerCase().includes(q) ||
        (doc.version ?? '').toLowerCase().includes(q),
    );
  }, [documents, filterText]);

  const kbQueueItems = kbId
    ? uploadQueue.filter((item) => item.kbId === kbId)
    : uploadQueue;

  const hasFinishedQueueItems = kbQueueItems.some(
    (item) =>
      item.status === 'done' || item.status === 'failed' || item.status === 'cancelled',
  );

  return (
    <div className="space-y-[14px]">
      {/* Screen C Top Search Row & Compact Dropzone Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-[240px] flex-1 max-w-md items-center gap-[8px] rounded-[8px] border border-hairline bg-surface px-[12px] py-[7px] transition-colors focus-within:border-brand">
          <img src={iconSearch} alt="" width={14} height={14} />
          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            aria-label="搜索文档名或格式"
            placeholder="搜索文档名、章节或格式..."
            className="w-full bg-transparent text-[13px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
          />
        </div>

        <span className="tabular-nums-strict text-[12px] text-ink-secondary">
          {kbName || '当前知识库'} · 展示 {filteredDocuments.length} / {documents.length} 篇
        </span>
      </div>

      {/* Screen C Compact Dashed Upload Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-dashed border-border-soft bg-surface px-[16px] py-[11px]">
        <div className="flex min-w-0 items-center gap-[10px] text-[12.5px] text-ink-secondary">
          <img src={iconUploadCloud} alt="" width={16} height={16} />
          <span className="truncate">
            拖拽文件上传 · 支持 .docx / .xlsx / .xls / .pdf / .md / .csv / .txt
          </span>
        </div>
        <button
          type="button"
          disabled={disabled || !kbId}
          onClick={onRequestUpload}
          className="shrink-0 text-[12.5px] font-medium text-brand transition-opacity hover:opacity-80 disabled:opacity-40 dark:text-brand-hover"
        >
          选择文件
        </button>
      </div>
      {/* Compact Upload Queue (only visible when uploading or items exist) */}
      {kbQueueItems.length > 0 ? (
        <div
          data-testid="kb-upload-queue"
          className="rounded-xl border border-hairline bg-surface p-4 shadow-soft"
        >
          <div className="mb-3 flex items-center justify-between">
            <h4 className="text-xs font-semibold text-ink-primary">
              导入队列（{kbQueueItems.length}）
            </h4>
            {hasFinishedQueueItems ? (
              <Button
                variant="ghost"
                size="xs"
                onClick={onClearFinishedUploads}
                className="text-brand hover:text-brand-hover"
              >
                清除已完成/失败项
              </Button>
            ) : null}
          </div>
          <div className="space-y-2">
            {kbQueueItems.map((item) => (
              <div
                key={item.id}
                className="rounded-lg border border-hairline bg-subtle/50 p-2.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex min-w-0 items-center gap-2">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                    <span className="truncate font-medium text-ink-primary">
                      {item.filename}
                    </span>
                    <span className="tabular-nums-strict text-[11px] text-ink-muted">
                      ({formatFileSize(item.fileSize)})
                    </span>
                  </div>
                  <UploadStatusBadge item={item} />
                </div>

                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                  <div
                    className={cn(
                      'h-full rounded-full transition-all',
                      item.status === 'done'
                        ? 'bg-status-success'
                        : item.status === 'failed'
                          ? 'bg-status-danger'
                          : item.status === 'conflict'
                            ? 'bg-status-warning'
                            : 'bg-brand',
                    )}
                    style={{ width: `${item.progress}%` }}
                  />
                </div>

                {item.error ? (
                  <p className="mt-1.5 text-[11px] text-rose-700 dark:text-rose-300">
                    {item.error}
                  </p>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {/* Empty State vs Enterprise Document Table */}
      {loadingDocs && documents.length === 0 ? (
        <div className="flex items-center justify-center gap-2 rounded-xl border border-hairline bg-surface py-16 text-xs text-ink-secondary shadow-soft">
          <Loader2 className="h-4 w-4 animate-spin text-brand" />
          <span>正在加载文档列表…</span>
        </div>
      ) : documents.length === 0 ? (
        <div data-testid="kb-empty-state">
          <EmptyState
            icon={<UploadCloud className="h-5 w-5 text-brand dark:text-brand-hover" />}
            title={`「${kbName || '当前知识库'}」暂无文档`}
            description={`直接拖拽 ${KB_ALLOWED_FILE_DISPLAY} 文档到当前工作区任意位置，或点击下方按钮批量上传（单文件上限 50 MB）。`}
            action={
              <Button
                variant="primary"
                size="sm"
                data-testid="kb-empty-upload-btn"
                disabled={disabled || !kbId}
                onClick={onRequestUpload}
              >
                <FileUp className="h-3.5 w-3.5" />
                <span>上传文档</span>
              </Button>
            }
          />
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-hairline bg-surface shadow-soft">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-4 py-3">
            <div className="flex items-center gap-2">
              <h4 className="text-sm font-semibold text-ink-primary">文档列表</h4>
              <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
                {documents.length}
              </Badge>
            </div>
            <div className="flex items-center gap-2 text-xs text-ink-muted">
              {loadingDocs ? (
                <span className="inline-flex items-center gap-1.5 text-ink-secondary">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
                  <span>同步中…</span>
                </span>
              ) : (
                <span>支持拖拽 Word / PDF / Excel / CSV / MD / TXT 到任意位置上传</span>
              )}
            </div>
          </div>

          <div className="overflow-x-auto">
            <table
              data-testid="kb-document-table"
              className="min-w-full divide-y divide-hairline text-left text-xs"
            >
              <thead className="bg-subtle/70 text-ink-secondary">
                <tr>
                  <th className="px-4 py-2.5 font-medium">文件名</th>
                  <th className="px-3 py-2.5 font-medium">版本</th>
                  <th className="px-3 py-2.5 font-medium">分块数</th>
                  <th className="px-3 py-2.5 font-medium">状态</th>
                  <th className="px-3 py-2.5 font-medium">参与检索</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline bg-surface">
                {filteredDocuments.map((doc) => {
                  const busyAction = docActionMap[doc.id];
                  const isRowBusy = Boolean(busyAction) || disabled;
                  const formatMeta = getDocumentFormatMeta(doc.file_ext, doc.filename);

                  return (
                    <tr
                      key={doc.id}
                      data-testid={`doc-row-${doc.id}`}
                      className="group h-12 transition-colors hover:bg-subtle/50"
                    >
                      <td className="max-w-sm px-4 py-2">
                        <div className="flex items-center gap-2.5">
                          <div
                            className={cn(
                              'flex h-7 w-7 shrink-0 items-center justify-center rounded-lg',
                              formatMeta.iconBoxClass,
                            )}
                          >
                            {renderDocumentFormatIcon(doc.file_ext, doc.filename)}
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => void onPreview(doc.id)}
                                className="block max-w-full truncate text-left text-sm font-medium text-ink-primary transition-colors hover:text-brand dark:hover:text-brand-hover"
                                title={doc.filename}
                              >
                                {doc.filename}
                              </button>
                              <span
                                data-testid={`doc-format-badge-${doc.id}`}
                                className={cn(
                                  'shrink-0 rounded border px-1.5 py-0 text-[10px] font-medium leading-4',
                                  formatMeta.badgeClass,
                                )}
                              >
                                {formatMeta.label}
                              </span>
                            </div>
                            <div className="tabular-nums-strict text-[11px] text-ink-muted">
                              {[
                                doc.file_ext,
                                formatFileSize(doc.file_size),
                                formatDateTime(doc.created_at),
                              ]
                                .filter(Boolean)
                                .join(' · ')}
                            </div>
                            {doc.status === 'failed' && doc.error_message ? (
                              <div className="mt-0.5 text-[11px] text-rose-700 dark:text-rose-300">
                                {doc.error_message}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-3 py-2">
                        {doc.version ? (
                          <Badge variant="brand" size="sm">
                            {doc.version}
                          </Badge>
                        ) : (
                          <span className="text-ink-muted">—</span>
                        )}
                      </td>

                      <td className="tabular-nums-strict whitespace-nowrap px-3 py-2 font-mono text-ink-secondary">
                        {doc.chunk_count}
                      </td>

                      <td className="whitespace-nowrap px-3 py-2">
                        <DocumentStatusBadge doc={doc} />
                      </td>

                      <td className="whitespace-nowrap px-3 py-2">
                        <div className="inline-flex items-center gap-2">
                          <Switch
                            checked={doc.enabled}
                            disabled={isRowBusy}
                            aria-label={`启用文档 ${doc.filename}`}
                            onCheckedChange={(checked) =>
                              void onToggleEnabled(doc.id, checked)
                            }
                          />
                          <span className="text-[11px] text-ink-muted">
                            {doc.enabled ? '已启用' : '已停用'}
                          </span>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-2 text-right">
                        <div className="inline-flex items-center gap-1 opacity-80 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <Button
                                variant="ghost"
                                size="icon-sm"
                                disabled={disabled}
                                onClick={() => void onPreview(doc.id)}
                                aria-label={`预览 ${doc.filename}`}
                              >
                                <Eye className="h-3.5 w-3.5" />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent side="top">预览原文与分块</TooltipContent>
                          </Tooltip>

                          <Tooltip>
                            <TooltipTrigger asChild>
                              <Button
                                variant="ghost"
                                size="icon-sm"
                                disabled={isRowBusy}
                                onClick={() => void onReparse(doc.id)}
                                aria-label={`重解析 ${doc.filename}`}
                              >
                                <RefreshCw
                                  className={cn(
                                    'h-3.5 w-3.5',
                                    busyAction === 'reparsing' && 'animate-spin',
                                  )}
                                />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent side="top">重新解析与构建索引</TooltipContent>
                          </Tooltip>

                          <Tooltip>
                            <TooltipTrigger asChild>
                              <Button
                                variant="ghost"
                                size="icon-sm"
                                disabled={isRowBusy}
                                onClick={() => setConfirmDeleteDoc(doc)}
                                aria-label={`删除文档 ${doc.filename}`}
                                className="text-ink-muted hover:bg-status-danger/10 hover:text-status-danger"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent side="top">删除文档</TooltipContent>
                          </Tooltip>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Delete Document Confirmation Dialog */}
      <Dialog
        open={Boolean(confirmDeleteDoc)}
        onOpenChange={(open) => {
          if (!open) {
            setConfirmDeleteDoc(null);
          }
        }}
      >
        <DialogContent data-testid="delete-doc-dialog" className="max-w-md">
          <DialogHeader>
            <DialogTitle>确认删除文档？</DialogTitle>
            <DialogDescription className="text-xs leading-relaxed">
              将从当前知识库永久移除「{confirmDeleteDoc?.filename}」及其全部分块与向量索引，此操作不可撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setConfirmDeleteDoc(null)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={() => {
                if (!confirmDeleteDoc) return;
                const docId = confirmDeleteDoc.id;
                setConfirmDeleteDoc(null);
                void onDelete(docId);
              }}
            >
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
