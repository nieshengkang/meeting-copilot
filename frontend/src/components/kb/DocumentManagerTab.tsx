import { useRef, useState } from 'react';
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
import type { UploadQueueItem } from '../../stores/kbStore';
import type { KbDocumentSummary } from '../../types/contract';

export interface DocumentManagerTabProps {
  kbId: string | null;
  kbName: string;
  documents: KbDocumentSummary[];
  loadingDocs: boolean;
  docActionMap: Record<string, 'toggling' | 'reparsing' | 'deleting' | undefined>;
  uploadQueue: UploadQueueItem[];
  disabled?: boolean;
  onUploadFiles: (files: File[]) => Promise<void>;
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
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
        <CheckCircle2 className="h-3 w-3" />
        已就绪
      </span>
    );
  }
  if (doc.status === 'processing') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700">
        <Loader2 className="h-3 w-3 animate-spin" />
        解析中
      </span>
    );
  }
  return (
    <span
      title={doc.error_message || '文档解析失败'}
      className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700"
    >
      <XCircle className="h-3 w-3" />
      解析失败
    </span>
  );
}

function UploadStatusBadge({ item }: { item: UploadQueueItem }) {
  switch (item.status) {
    case 'queued':
      return <span className="text-[11px] text-slate-500">排队中</span>;
    case 'uploading':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-700">
          <Loader2 className="h-3 w-3 animate-spin" />
          上传解析中...
        </span>
      );
    case 'conflict':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-700">
          <AlertCircle className="h-3 w-3" />
          等待冲突处理
        </span>
      );
    case 'done':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700">
          <CheckCircle2 className="h-3 w-3" />
          导入完成
        </span>
      );
    case 'cancelled':
      return <span className="text-[11px] text-slate-400">已取消</span>;
    case 'failed':
      return (
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-rose-700">
          <XCircle className="h-3 w-3" />
          导入失败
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
  onUploadFiles,
  onClearFinishedUploads,
  onToggleEnabled,
  onPreview,
  onReparse,
  onDelete,
}: DocumentManagerTabProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [confirmDeleteDocId, setConfirmDeleteDocId] = useState<string | null>(null);

  const handleFilesSelected = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || disabled || !kbId) {
      return;
    }
    const files = Array.from(fileList);
    void onUploadFiles(files);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setDragging(false);
    if (disabled || !kbId) {
      return;
    }
    const files = Array.from(e.dataTransfer.files ?? []);
    if (files.length > 0) {
      void onUploadFiles(files);
    }
  };

  const kbQueueItems = kbId
    ? uploadQueue.filter((item) => item.kbId === kbId)
    : uploadQueue;

  const hasFinishedQueueItems = kbQueueItems.some(
    (item) =>
      item.status === 'done' || item.status === 'failed' || item.status === 'cancelled',
  );

  return (
    <div className="space-y-5">
      {/* Drag & Drop upload zone */}
      <div
        data-testid="kb-upload-dropzone"
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled && kbId) {
            setDragging(true);
          }
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          setDragging(false);
        }}
        onDrop={handleDrop}
        className={`rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
          dragging
            ? 'border-indigo-500 bg-indigo-50/70'
            : 'border-slate-300 bg-slate-50/60 hover:border-indigo-300 hover:bg-indigo-50/20'
        } ${disabled || !kbId ? 'pointer-events-none opacity-60' : ''}`}
      >
        <input
          ref={fileInputRef}
          data-testid="kb-file-input"
          type="file"
          multiple
          accept=".docx,.md"
          disabled={disabled || !kbId}
          onChange={(e) => {
            handleFilesSelected(e.target.files);
            // Reset value so uploading the same filename again triggers onChange
            e.target.value = '';
          }}
          className="hidden"
        />

        <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-100 text-indigo-600">
          <UploadCloud className="h-6 w-6" />
        </div>
        <h3 className="mt-3 text-sm font-semibold text-slate-900">
          拖拽 PRD 文档到此处，或点击批量导入至「{kbName || '当前知识库'}」
        </h3>
        <p className="mt-1 text-xs text-slate-500">
          仅支持 <code className="rounded bg-slate-200/70 px-1 py-0.5">.docx</code> /{' '}
          <code className="rounded bg-slate-200/70 px-1 py-0.5">.md</code>
          ，单文件上限 50 MB；保留标题层级与表格结构，自动按语义分块并构建混合索引
        </p>
        <div className="mt-4">
          <button
            type="button"
            disabled={disabled || !kbId}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
          >
            <FileUp className="h-4 w-4" />
            <span>选择文件批量上传</span>
          </button>
        </div>
      </div>

      {/* Upload Queue */}
      {kbQueueItems.length > 0 ? (
        <div
          data-testid="kb-upload-queue"
          className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
        >
          <div className="mb-3 flex items-center justify-between">
            <h4 className="text-xs font-bold text-slate-700">
              导入队列（{kbQueueItems.length}）
            </h4>
            {hasFinishedQueueItems ? (
              <button
                type="button"
                onClick={onClearFinishedUploads}
                className="text-xs font-medium text-indigo-600 hover:text-indigo-800"
              >
                清除已完成/失败项
              </button>
            ) : null}
          </div>
          <div className="space-y-2.5">
            {kbQueueItems.map((item) => (
              <div
                key={item.id}
                className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex min-w-0 items-center gap-2">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span className="truncate font-medium text-slate-800">
                      {item.filename}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      ({formatFileSize(item.fileSize)})
                    </span>
                  </div>
                  <UploadStatusBadge item={item} />
                </div>

                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className={`h-full rounded-full transition-all ${
                      item.status === 'done'
                        ? 'bg-emerald-500'
                        : item.status === 'failed'
                          ? 'bg-rose-500'
                          : item.status === 'conflict'
                            ? 'bg-amber-500'
                            : 'bg-indigo-500'
                    }`}
                    style={{ width: `${item.progress}%` }}
                  />
                </div>

                {item.error ? (
                  <p className="mt-1.5 text-[11px] text-rose-700">{item.error}</p>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {/* Document List */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <h4 className="text-sm font-bold text-slate-900">
            文档列表（{documents.length}）
          </h4>
          {loadingDocs ? (
            <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600" />
              加载中...
            </span>
          ) : null}
        </div>

        {documents.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <FileText className="mx-auto h-8 w-8 text-slate-300" />
            <p className="mt-2 text-sm font-medium text-slate-600">
              当前知识库暂无文档
            </p>
            <p className="mt-1 text-xs text-slate-400">
              将历史需求 PRD（.docx / .md）拖入上方区域即可解析分块并用于混合检索
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">文件名</th>
                  <th className="px-3 py-2.5 font-semibold">版本</th>
                  <th className="px-3 py-2.5 font-semibold">分块</th>
                  <th className="px-3 py-2.5 font-semibold">状态</th>
                  <th className="px-3 py-2.5 font-semibold">导入时间</th>
                  <th className="px-3 py-2.5 font-semibold">启用</th>
                  <th className="px-4 py-2.5 text-right font-semibold">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {documents.map((doc) => {
                  const busyAction = docActionMap[doc.id];
                  const isRowBusy = Boolean(busyAction) || disabled;
                  const isConfirmingDelete = confirmDeleteDocId === doc.id;

                  return (
                    <tr
                      key={doc.id}
                      data-testid={`doc-row-${doc.id}`}
                      className="hover:bg-slate-50/70"
                    >
                      <td className="max-w-xs px-4 py-3">
                        <div className="flex items-center gap-2">
                          <FileText className="h-4 w-4 shrink-0 text-indigo-500" />
                          <div className="min-w-0">
                            <button
                              type="button"
                              onClick={() => void onPreview(doc.id)}
                              className="truncate text-left font-semibold text-slate-900 hover:text-indigo-600"
                              title={doc.filename}
                            >
                              {doc.filename}
                            </button>
                            <div className="text-[11px] text-slate-400">
                              {doc.file_ext || ''} · {formatFileSize(doc.file_size)}
                            </div>
                            {doc.status === 'failed' && doc.error_message ? (
                              <div className="mt-0.5 text-[11px] text-rose-600">
                                {doc.error_message}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-3 py-3">
                        {doc.version ? (
                          <span className="rounded bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                            {doc.version}
                          </span>
                        ) : (
                          <span className="text-slate-400">-</span>
                        )}
                      </td>

                      <td className="whitespace-nowrap px-3 py-3 font-mono text-slate-700">
                        {doc.chunk_count}
                      </td>

                      <td className="whitespace-nowrap px-3 py-3">
                        <DocumentStatusBadge doc={doc} />
                      </td>

                      <td className="whitespace-nowrap px-3 py-3 text-slate-500">
                        {formatDateTime(doc.created_at)}
                      </td>

                      <td className="whitespace-nowrap px-3 py-3">
                        <label className="inline-flex cursor-pointer items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={doc.enabled}
                            disabled={isRowBusy}
                            aria-label={`启用文档 ${doc.filename}`}
                            onChange={(e) =>
                              void onToggleEnabled(doc.id, e.target.checked)
                            }
                            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                          />
                          <span className="text-[11px] text-slate-600">
                            {doc.enabled ? '参与检索' : '已停用'}
                          </span>
                        </label>
                      </td>

                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        {isConfirmingDelete ? (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteDocId(null)}
                              className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              disabled={isRowBusy}
                              onClick={() => {
                                setConfirmDeleteDocId(null);
                                void onDelete(doc.id);
                              }}
                              className="rounded bg-rose-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                            >
                              确认删除
                            </button>
                          </div>
                        ) : (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              disabled={disabled}
                              onClick={() => void onPreview(doc.id)}
                              title="预览原文与分块"
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:border-indigo-300 hover:text-indigo-700 disabled:opacity-40"
                            >
                              <Eye className="h-3.5 w-3.5" />
                              <span>预览</span>
                            </button>
                            <button
                              type="button"
                              disabled={isRowBusy}
                              onClick={() => void onReparse(doc.id)}
                              title="基于本地原文件重新解析与向量化"
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:border-indigo-300 hover:text-indigo-700 disabled:opacity-40"
                            >
                              <RefreshCw
                                className={`h-3.5 w-3.5 ${
                                  busyAction === 'reparsing' ? 'animate-spin' : ''
                                }`}
                              />
                              <span>重解析</span>
                            </button>
                            <button
                              type="button"
                              disabled={isRowBusy}
                              onClick={() => setConfirmDeleteDocId(doc.id)}
                              title="删除文档"
                              aria-label={`删除文档 ${doc.filename}`}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-rose-600 hover:border-rose-300 hover:bg-rose-50 disabled:opacity-40"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              <span>删除</span>
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
