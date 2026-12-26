import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  ListChecks,
  MoreHorizontal,
  Search,
  FileUp,
  Loader2,
  RefreshCw,
  Trash2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import { useSettingsStore } from '../../stores/settingsStore';
import type { UploadQueueItem } from '../../stores/kbStore';
import { KB_ALLOWED_FILE_DISPLAY, type KbDocumentSummary } from '../../types/contract';
import {
  DataSendScopeList,
  resolveEmbeddingTarget,
  resolveLlmTarget,
} from '../meeting/PrivacyConsentModal';
import { DocumentFormat3DIcon, getDocumentFormatMeta } from './docFormatMeta';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DocumentListSkeleton,
  EmptyState,
  Switch,
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuSeparator,
  DropdownMenuItem,
  cn,
} from '../ui';

export interface DocumentManagerTabProps {
  kbId: string | null;
  kbName: string;
  documents: KbDocumentSummary[];
  selectedDocId?: string | null;
  externalFilterText?: string;
  onReindex?: () => Promise<void>;
  reindexing?: boolean;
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
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatShortDate(iso: string): string {
  if (!iso) {
    return '';
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return iso;
  }
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${mm}-${dd}`;
}

function DocumentStatusBadge({ doc }: { doc: KbDocumentSummary }) {
  if (doc.status === 'ready') {
    return null;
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

function buildUploadStageCaption(item: UploadQueueItem, elapsedSec: number): string {
  const formatMeta = getDocumentFormatMeta(undefined, item.filename);
  const elapsedSuffix = elapsedSec >= 2 ? ` · 已耗时 ${elapsedSec}s` : '';
  if (item.status === 'queued') {
    return `排队等待解析中…（可切页后台继续）`;
  }
  if (formatMeta.isSpreadsheet) {
    return item.progress < 40
      ? `正在上传表格文件…${elapsedSuffix}（可切页后台继续）`
      : `正在整行切块并复写表头…${elapsedSuffix}（可切页后台继续）`;
  }
  return item.progress < 40
    ? `正在上传文档文件…${elapsedSuffix}（可切页后台继续）`
    : `正在解析文档章节并建立本地向量索引…${elapsedSuffix}（可切页后台继续）`;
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
  selectedDocId = null,
  externalFilterText,
  onReindex,
  reindexing = false,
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
  const settings = useSettingsStore((state) => state.settings);
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<KbDocumentSummary | null>(
    null,
  );
  const [localFilterText, setLocalFilterText] = useState('');
  const filterText = externalFilterText ?? localFilterText;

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

  const hasActiveUpload = kbQueueItems.some(
    (item) => item.status === 'uploading' || item.status === 'queued',
  );
  const activeStartMapRef = useRef<Record<string, number>>({});
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    const activeIds = new Set<string>();
    const now = Date.now();
    for (const item of kbQueueItems) {
      if (item.status === 'uploading' || item.status === 'queued') {
        activeIds.add(item.id);
        if (!activeStartMapRef.current[item.id]) {
          activeStartMapRef.current[item.id] = now;
        }
      }
    }
    for (const key of Object.keys(activeStartMapRef.current)) {
      if (!activeIds.has(key)) {
        delete activeStartMapRef.current[key];
      }
    }
    if (!hasActiveUpload) {
      return undefined;
    }
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [kbQueueItems, hasActiveUpload]);

  const hasFinishedQueueItems = kbQueueItems.some(
    (item) =>
      item.status === 'done' || item.status === 'failed' || item.status === 'cancelled',
  );

  const [showRecords, setShowRecords] = useState(false);
  const queueOpen = kbQueueItems.length > 0 && (showRecords || hasActiveUpload);
  useEffect(() => {
    if (hasActiveUpload || kbQueueItems.some((item) => item.status === 'failed')) setShowRecords(true);
  }, [hasActiveUpload, uploadQueue, kbId]);
  const enabledCount = documents.filter((doc) => doc.enabled).length;

  return (
    <div className="kb-docs">
      <div className="kb-doc-tools flex min-h-[80px] flex-wrap items-center justify-between gap-3 py-3">
        {externalFilterText === undefined && (
          <label className="flex h-[38px] w-[306px] min-w-[190px] shrink items-center gap-2 rounded-[9px] border border-border-soft bg-surface px-3 focus-within:border-brand">
            <Search size={16} className="shrink-0 text-ink-muted" />
            <input
              type="search"
              value={localFilterText}
              onChange={(e) => setLocalFilterText(e.target.value)}
              aria-label="搜索文档名或格式"
              placeholder="搜索文件名、格式或版本"
              className="min-w-0 flex-1 bg-transparent text-sm text-ink-primary placeholder:text-ink-muted focus:outline-none"
            />
          </label>
        )}
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            disabled={hasActiveUpload || !kbQueueItems.length}
            aria-expanded={queueOpen}
            onClick={() => setShowRecords(!showRecords)}
          >
            <ListChecks size={16} />
            {hasActiveUpload ? '导入中' : queueOpen ? '收起记录' : '导入记录'}
            {kbQueueItems.length > 0 && <span>({kbQueueItems.length})</span>}
          </Button>
          {onReindex && (
            <>
              <span className="h-4 border-l border-hairline" />
              <Button disabled={disabled || reindexing} variant="ghost" onClick={() => void onReindex()}>
                <RefreshCw size={15} className={reindexing ? 'animate-spin' : ''} />
                {reindexing ? '重建中…' : '重建索引'}
              </Button>
            </>
          )}
        </div>
      </div>
      {queueOpen ? (
        <div data-testid="kb-upload-queue" className="mb-6">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="font-semibold">导入队列（{kbQueueItems.length}）</h3>
            {hasFinishedQueueItems && (
              <Button variant="ghost" size="sm" onClick={onClearFinishedUploads}>
                清除已完成和失败的记录
              </Button>
            )}
          </div>
          <div className="kb-queue-row rounded-lg bg-subtle text-xs font-medium text-ink-muted">
            <span>文件</span><span>状态</span><span>处理详情</span>
          </div>
          <div className="divide-y divide-hairline">
            {kbQueueItems.map((item) => {
              const isActiveStage = item.status === 'uploading' || item.status === 'queued';
              const startedAt = activeStartMapRef.current[item.id] ?? nowMs;
              const elapsedSec = Math.max(0, Math.floor((nowMs - startedAt) / 1000));
              return (
                <div
                  key={item.id}
                  data-testid={isActiveStage ? 'kb-upload-active-stage' : undefined}
                  role={isActiveStage ? 'status' : undefined}
                  aria-busy={isActiveStage || undefined}
                  className="kb-queue-row min-h-16 text-[13px]"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <DocumentFormat3DIcon filename={item.filename} />
                    <div className="min-w-0">
                      <p className="truncate font-medium" title={item.filename}>{item.filename}</p>
                      <span className="text-xs text-ink-muted">{formatFileSize(item.fileSize)}</span>
                    </div>
                  </div>
                  <div>
                    <UploadStatusBadge item={item} />
                    {isActiveStage && item.progress > 0 && (
                      <span className="block text-xs tabular-nums text-ink-muted">
                        阶段进度 {Math.round(item.progress)}%
                      </span>
                    )}
                  </div>
                  <p className={cn('break-words text-ink-secondary', item.status === 'failed' && 'text-status-danger')}>
                    {isActiveStage ? buildUploadStageCaption(item, elapsedSec) :
                     item.error || (item.resultDoc ? `已生成 ${item.resultDoc.chunk_count} 个片段` : '文件未导入')}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {loadingDocs && documents.length === 0 ? (
        <div>
          <DocumentListSkeleton rows={4} label="正在加载文档列表…" />
        </div>
      ) : documents.length === 0 ? (
        <div data-testid="kb-empty-state" className="flex min-h-[320px] flex-col items-center justify-center gap-4 py-10 text-center">
          <span className="kb-folder mb-3 scale-125" aria-hidden="true"><span /></span>
          <h2 className="max-w-full break-all text-xl font-semibold">
            {kbId ? `把第一份资料放进「${kbName}」` : '请先新建知识库'}
          </h2>
          <p className="max-w-lg text-sm leading-7 text-ink-secondary">
            将文件拖到这里，或从电脑中批量选择。<br />
            支持 {KB_ALLOWED_FILE_DISPLAY}，单个文件不超过 50 MB。PDF 需包含可复制文字。
          </p>
          <Button
            variant="primary"
            className="kb-import-trigger"
            data-testid="kb-empty-upload-btn"
            disabled={disabled || !kbId}
            onClick={onRequestUpload}
          >
            <FileUp size={16} />选择文件
          </Button>
        </div>
      ) : !filteredDocuments.length ? (
        <EmptyState title="没有匹配的文档" description="试试其他文件名、版本号或文件格式。" />
      ) : (
        <>
          <table data-testid="kb-document-table" className="kb-doc-table w-full table-fixed text-left text-[13px] text-ink-secondary">
            <thead>
              <tr className="bg-subtle text-xs text-ink-muted">
                <th>文档名称</th>
                <th className="kb-wide-column w-[10%]">格式</th>
                <th className="w-[10%]">片段</th>
                <th className="kb-wide-column w-[15%]">更新日期</th>
                <th className="w-[84px]">启用</th>
                <th className="w-[60px] text-right">操作</th>
              </tr>
            </thead>
              <tbody className="divide-y divide-hairline bg-surface">
                {filteredDocuments.map((doc) => {
                  const busyAction = docActionMap[doc.id];
                  const isRowBusy = Boolean(busyAction) || disabled;
                  const formatMeta = getDocumentFormatMeta(doc.file_ext, doc.filename);
                  const isSelected = selectedDocId === doc.id;
                  const shortDate = formatShortDate(doc.updated_at || doc.created_at);
                  const subtitleParts = [formatFileSize(doc.file_size), doc.version].filter(Boolean);

                  return (
                    <tr
                      key={doc.id}
                      data-testid={`doc-row-${doc.id}`}
                      onClick={() => void onPreview(doc.id)}
                      className={cn(
                        'group h-12 cursor-pointer transition-colors',
                        isSelected ? 'bg-brand-soft' : 'bg-surface hover:bg-subtle',
                      )}
                    >
                      <td className="px-[12px] py-[8px]">
                        <div className="flex min-w-0 items-center gap-[9px]">
                          <DocumentFormat3DIcon fileExt={doc.file_ext} filename={doc.filename} />
                          <div className="min-w-0 flex-1">
                            <div className="flex min-w-0 items-center gap-[5px]">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void onPreview(doc.id);
                                }}
                                aria-label={`预览 ${doc.filename}`}
                                className={cn(
                                  'block min-w-0 flex-1 truncate text-left text-sm transition-colors',
                                  isSelected
                                    ? 'font-bold text-brand dark:text-brand-hover'
                                    : 'font-medium text-ink-primary group-hover:text-brand dark:group-hover:text-brand-hover',
                                )}
                                title={doc.filename}
                              >
                                {doc.filename}
                              </button>
                              <DocumentStatusBadge doc={doc} />
                            </div>
                            <div className="truncate text-xs tabular-nums text-ink-muted">
                              {subtitleParts.join(' · ')}
                              <span className="kb-compact-date">{shortDate ? ` · ${shortDate}` : ''}</span>
                            </div>
                            {doc.status === 'failed' && doc.error_message ? (
                              <div className="mt-0.5 text-[11px] text-rose-700 dark:text-rose-300">
                                {doc.error_message}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      </td>

                      <td className="kb-wide-column">
                        <span data-testid={`doc-format-badge-${doc.id}`}>{formatMeta.label}</span>
                      </td>
                      <td className="tabular-nums">{doc.chunk_count}</td>
                      <td className="kb-wide-column tabular-nums">{shortDate}</td>
                      <td onClick={(e) => e.stopPropagation()}>
                          <Switch
                            checked={doc.enabled}
                            disabled={isRowBusy}
                            aria-label={`启用文档 ${doc.filename}`}
                            onCheckedChange={(checked) =>
                              void onToggleEnabled(doc.id, checked)
                            }
                          />
                      </td>
                      <td className="text-right" onClick={(event) => event.stopPropagation()}>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              disabled={isRowBusy}
                              aria-label={`更多操作 ${doc.filename}`}
                              data-testid={`doc-menu-${doc.id}`}
                            >
                              {busyAction ? <Loader2 size={16} className="animate-spin" /> : <MoreHorizontal size={18} />}
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-52">
                            <DropdownMenuItem onSelect={() => void onPreview(doc.id)}>
                              <Eye size={16} /> 预览原文
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              aria-label={`重解析 ${doc.filename}`}
                              onSelect={() => void onReparse(doc.id)}
                            >
                              <RefreshCw size={16} /> 重新解析与索引
                            </DropdownMenuItem>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem
                              aria-label={`删除文档 ${doc.filename}`}
                              onSelect={() => setConfirmDeleteDoc(doc)}
                              className="text-status-danger focus:text-status-danger"
                            >
                              <Trash2 size={16} /> 删除文档
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          <div className="flex flex-wrap items-center justify-between gap-2 py-5 text-xs text-ink-secondary">
            <span className="inline-flex items-center gap-2">
              <UploadCloud size={16} /> 可直接拖入 7 种格式的文档，单个文件不超过 50 MB
            </span>
            <span>已启用 {enabledCount} / {documents.length} 篇</span>
          </div>
        </>
      )}
      <details data-testid="kb-import-scope-card" className="text-xs leading-5 text-ink-secondary">
        <summary className="cursor-pointer text-ink-muted">
          数据发送范围　文档分块 → {resolveEmbeddingTarget(settings).label}　·　术语抽取 → {resolveLlmTarget(settings).label}
        </summary>
        <p className="mt-2">
          导入、重建索引或重新解析会逐块发送文档分块正文和章节路径。自动抽取术语会发送正文摘录。语音热词不含文档正文。
        </p>
        <DataSendScopeList settings={settings} mode="knowledge" testIdPrefix="kb-import-scope" className="mt-2 space-y-2" />
      </details>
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
              将从「{kbName}」永久移除「{confirmDeleteDoc?.filename}」及其 {confirmDeleteDoc?.chunk_count} 个片段和对应的向量索引。删除后无法恢复。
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
