import { AlertTriangle, CopyPlus, Replace, X } from 'lucide-react';
import type { UploadConflictState } from '../../stores/kbStore';

export interface UploadConflictModalProps {
  conflict: UploadConflictState | null;
  busy?: boolean;
  onResolve: (choice: 'overwrite' | 'keep_new_version' | 'cancel') => void;
}

/**
 * Friendly decision modal for Contract 02 `409 DOC_CONFLICT`.
 * Lets the user choose between overwriting the existing document or keeping as a new version.
 */
export function UploadConflictModal({
  conflict,
  busy = false,
  onResolve,
}: UploadConflictModalProps) {
  if (!conflict) {
    return null;
  }

  return (
    <div
      data-testid="upload-conflict-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="conflict-modal-title"
    >
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h3
                id="conflict-modal-title"
                className="text-base font-bold text-slate-900"
              >
                发现同名文档冲突
              </h3>
              <p className="text-xs text-slate-500">错误码：409 DOC_CONFLICT</p>
            </div>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => onResolve('cancel')}
            aria-label="取消上传"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-sm text-amber-950">
          <p className="font-medium">
            当前知识库中已存在同名文件：
            <span className="font-bold">「{conflict.filename}」</span>
          </p>
          {conflict.existingDocId ? (
            <p className="mt-1 font-mono text-xs text-amber-800">
              已存在文档 ID：{conflict.existingDocId}
            </p>
          ) : null}
          {conflict.message ? (
            <p className="mt-1 text-xs text-amber-800/90">{conflict.message}</p>
          ) : null}
        </div>

        <p className="mt-3 text-xs leading-relaxed text-slate-600">
          请选择处理方式：「覆盖旧文档」将替换原文档并重建其分块与向量；「作为新版本保留」将保留历史版本并自动区分新导入文档。
        </p>

        <div className="mt-5 flex flex-col gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            disabled={busy}
            onClick={() => onResolve('cancel')}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            取消上传
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onResolve('keep_new_version')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
          >
            <CopyPlus className="h-3.5 w-3.5" />
            <span>作为新版本保留</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onResolve('overwrite')}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
          >
            <Replace className="h-3.5 w-3.5" />
            <span>覆盖旧文档</span>
          </button>
        </div>
      </div>
    </div>
  );
}
