import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  FileText,
  FileUp,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Trash2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import iconSearch from '../../assets/figma/icon-search.svg';
import iconUploadCloud from '../../assets/figma/icon-upload-cloud.svg';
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
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';

export interface DocumentManagerTabProps {
  kbId: string | null;
  kbName: string;
  documents: KbDocumentSummary[];
  selectedDocId?: string | null;
  externalFilterText?: string;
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
    return (
      <span className="ling-kb-ready inline-flex shrink-0 items-center gap-1 text-xs text-status-success">
        <CheckCircle2 size={13} />已就绪
      </span>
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

  return (
    <div className="space-y-[12px]">
      <details
        data-testid="kb-import-scope-card"
        className="rounded-[10px] border border-hairline bg-subtle/45 px-3 py-2 text-[11.5px] leading-[18px] text-ink-secondary"
      >
        <summary className="cursor-pointer text-xs font-medium text-ink-secondary">
          <ShieldCheck size={14} className="mr-1 inline-block text-brand" />
          导入前请知悉（数据发送范围）
          <span className="ml-1">文档分块发送至 {resolveEmbeddingTarget(settings).label}，术语抽取发送摘录至 {resolveLlmTarget(settings).label}。</span>
        </summary>
        <p className="mt-0.5">
          导入、重建索引或重新解析会逐块发送文档分块正文（含章节路径）至当前 Embedding 服务；自动抽取术语会发送文档分块摘录至当前解释大模型。热词不发送文档正文，不代表其它链路也不发送。
        </p>
        <p className="mt-0.5 text-[11px] text-ink-muted">
          当前目标：向量模型 {resolveEmbeddingTarget(settings).label} · 解释大模型 {resolveLlmTarget(settings).label}
        </p>
        <DataSendScopeList
          settings={settings}
          mode="knowledge"
          testIdPrefix="kb-import-scope"
          className="mt-1.5 space-y-1.5"
        />
      </details>
      {externalFilterText === undefined ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex h-[34px] w-full items-center gap-[8px] rounded-[8px] border border-border-soft bg-surface px-[12px] transition-colors focus-within:border-brand sm:w-[290px]">
            <img
              src={iconSearch}
              alt=""
              width={14}
              height={14}
              className="shrink-0 dark:brightness-125"
            />
            <input
              type="text"
              value={localFilterText}
              onChange={(e) => setLocalFilterText(e.target.value)}
              aria-label="搜索文档名或格式"
              placeholder="搜索文档名、章节或格式..."
              className="w-full bg-transparent text-[13px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
            />
          </div>

          <span className="tabular-nums-strict text-[12px] leading-[18px] text-ink-secondary">
            {kbName || '当前知识库'} · 展示 {filteredDocuments.length} / {documents.length} 篇
          </span>
        </div>
      ) : null}

      {/* The entire workspace also accepts dropped documents. */}
      <div className="flex items-center justify-between gap-2 rounded-[12px] border border-dashed border-[#BFDBFE] bg-[#F8FAFF] px-[13px] py-[8.5px] dark:border-callout-border dark:bg-surface">
        <div className="flex min-w-0 flex-1 items-center gap-[8px] text-[12px] leading-[17px] text-ink-secondary">
          <img src={iconUploadCloud} alt="" width={16} height={16} className="shrink-0" />
          <span className="truncate">
            拖拽文件上传 · 支持 {KB_ALLOWED_FILE_DISPLAY} · ≤ 50 MB
          </span>
        </div>
        <button
          type="button"
          disabled={disabled || !kbId}
          onClick={onRequestUpload}
          className="shrink-0 whitespace-nowrap rounded-full bg-[#EFF6FF] px-[10px] py-[3px] text-[11.5px] font-semibold leading-[16px] text-brand transition-opacity hover:opacity-85 disabled:opacity-40 dark:bg-brand-soft dark:text-brand-hover"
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
          <div className="space-y-2.5">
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
                  className={cn(
                    'rounded-[10px] border px-[14px] py-[12px] transition-colors',
                    isActiveStage
                      ? 'border-brand bg-surface dark:border-brand-hover'
                      : 'border-hairline bg-subtle/50',
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex min-w-0 items-center gap-2">
                      <FileText
                        className={cn(
                          'h-3.5 w-3.5 shrink-0',
                          isActiveStage
                            ? 'text-brand dark:text-brand-hover'
                            : 'text-ink-muted',
                        )}
                      />
                      <span className="truncate font-bold text-ink-primary">
                        {item.filename}
                      </span>
                      <span className="tabular-nums-strict text-[11px] text-ink-muted">
                        ({formatFileSize(item.fileSize)})
                      </span>
                    </div>
                    {isActiveStage ? (
                      <span className="tabular-nums-strict text-[11.5px] font-semibold text-brand dark:text-brand-hover">
                        {Math.max(0, Math.min(100, Math.round(item.progress)))}%
                      </span>
                    ) : (
                      <UploadStatusBadge item={item} />
                    )}
                  </div>

                  <div className="mt-[8px] h-[4px] w-full overflow-hidden rounded-full bg-subtle">
                    <div
                      className={cn(
                        'h-full rounded-full transition-all duration-300',
                        item.status === 'done'
                          ? 'bg-status-success'
                          : item.status === 'failed'
                            ? 'bg-status-danger'
                            : item.status === 'conflict'
                              ? 'bg-status-warning'
                              : 'bg-brand',
                      )}
                      style={{ width: `${Math.max(isActiveStage ? 8 : 0, item.progress)}%` }}
                    />
                  </div>

                  {isActiveStage ? (
                    <p className="mt-[8px] text-[10.5px] leading-[15px] text-ink-secondary">
                      {buildUploadStageCaption(item, elapsedSec)}
                    </p>
                  ) : null}

                  {item.error ? (
                    <p className="mt-1.5 text-[11px] text-rose-700 dark:text-rose-300">
                      {item.error}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Empty State vs Enterprise Document Table */}
      {loadingDocs && documents.length === 0 ? (
        <div>
          <DocumentListSkeleton rows={4} label="正在加载文档列表…" />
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
        <div className="ling-kb-docs">
          <div className="w-full overflow-x-auto">
            <table
              data-testid="kb-document-table"
              className="w-full table-fixed divide-y divide-hairline text-left text-xs"
            >
              <thead className="bg-[#F8FAFD] text-[11.5px] font-semibold leading-[17px] text-ink-secondary dark:bg-canvas">
                <tr>
                  <th className="px-[12px] py-[9px] font-semibold">文档名称</th>
                  <th className="w-[84px] px-[4px] py-[9px] font-semibold">格式</th>
                  <th className="w-[46px] px-[4px] py-[9px] font-semibold">切片</th>
                  <th className="w-[48px] px-[8px] py-[9px] text-right font-semibold">启用</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline bg-surface">
                {filteredDocuments.map((doc) => {
                  const busyAction = docActionMap[doc.id];
                  const isRowBusy = Boolean(busyAction) || disabled;
                  const formatMeta = getDocumentFormatMeta(doc.file_ext, doc.filename);
                  const isSelected = selectedDocId === doc.id;
                  const shortDate = formatShortDate(doc.updated_at || doc.created_at);
                  const subtitleParts = [
                    shortDate ? `更新于 ${shortDate}` : '',
                    doc.version || '',
                    formatFileSize(doc.file_size),
                  ].filter(Boolean);

                  return (
                    <tr
                      key={doc.id}
                      data-testid={`doc-row-${doc.id}`}
                      onClick={() => void onPreview(doc.id)}
                      className={cn(
                        'group h-12 cursor-pointer transition-colors',
                        isSelected
                          ? 'bg-[#EFF6FF]/90 dark:bg-callout'
                          : 'bg-surface hover:bg-[#F8FAFD] dark:hover:bg-subtle/45',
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
                                className={cn(
                                  'block min-w-0 flex-1 truncate text-left text-[14px] leading-5 transition-colors',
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
                            <div className="mt-[1px] tabular-nums-strict truncate text-[10.5px] leading-[14px] text-ink-muted">
                              {subtitleParts.join(' · ')}
                            </div>
                            {doc.status === 'failed' && doc.error_message ? (
                              <div className="mt-0.5 text-[11px] text-rose-700 dark:text-rose-300">
                                {doc.error_message}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-[4px] py-[8px]">
                        <span
                          data-testid={`doc-format-badge-${doc.id}`}
                          className={cn(
                            'inline-flex items-center rounded-full border px-[6px] py-[1.5px] text-[10px] font-semibold leading-[14px]',
                            formatMeta.badgeClass,
                          )}
                        >
                          {formatMeta.label}
                        </span>
                      </td>

                      <td className="tabular-nums-strict whitespace-nowrap px-[4px] py-[8px] text-[11.5px] leading-[16px] text-ink-secondary">
                        {doc.chunk_count} 块
                      </td>

                      <td
                        className="relative whitespace-nowrap px-[8px] py-[8px] text-right"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center justify-end gap-[4px]">
                          <div className="hidden items-center gap-0.5 rounded-full border border-[#DCE5F2] bg-surface/95 px-1 py-0.5 shadow-sm backdrop-blur-sm group-hover:inline-flex group-focus-within:inline-flex dark:border-border-soft absolute right-[48px] top-1/2 -translate-y-1/2 z-10">
                            <Tooltip>
                              <TooltipTrigger asChild>
                                <Button
                                  variant="ghost"
                                  size="icon-sm"
                                  disabled={disabled}
                                  onClick={() => void onPreview(doc.id)}
                                  aria-label={`预览 ${doc.filename}`}
                                  className="h-6 w-6 text-ink-muted hover:text-brand"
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
                                  className="h-6 w-6 text-ink-muted hover:text-brand"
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
                                  className="h-6 w-6 text-ink-muted hover:bg-status-danger/10 hover:text-status-danger"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              </TooltipTrigger>
                              <TooltipContent side="top">删除文档</TooltipContent>
                            </Tooltip>
                          </div>

                          <Switch
                            checked={doc.enabled}
                            disabled={isRowBusy}
                            aria-label={`启用文档 ${doc.filename}`}
                            onCheckedChange={(checked) =>
                              void onToggleEnabled(doc.id, checked)
                            }
                          />
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {filteredDocuments.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-10 text-center text-sm text-ink-muted">
                      当前知识库没有匹配的文档，请尝试其他名称、版本或格式。
                    </td>
                  </tr>
                )}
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
