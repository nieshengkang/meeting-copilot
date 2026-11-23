import { AlertTriangle, CopyPlus, Replace } from 'lucide-react';
import type { UploadConflictState } from '../../stores/kbStore';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui';

export interface UploadConflictModalProps {
  conflict: UploadConflictState | null;
  busy?: boolean;
  onResolve: (choice: 'overwrite' | 'keep_new_version' | 'cancel') => void;
}

/**
 * Friendly decision dialog for duplicate document uploads (409 DOC_CONFLICT).
 * Lets the user choose between overwriting the existing document or keeping as a new version.
 */
export function UploadConflictModal({
  conflict,
  busy = false,
  onResolve,
}: UploadConflictModalProps) {
  return (
    <Dialog
      open={Boolean(conflict)}
      onOpenChange={(open) => {
        if (!open && !busy) {
          onResolve('cancel');
        }
      }}
    >
      <DialogContent
        data-testid="upload-conflict-modal"
        className="max-w-md"
        hideCloseButton={busy}
      >
        <DialogHeader>
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-status-warning/15 text-status-warning">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <DialogTitle>发现同名文档冲突</DialogTitle>
              <DialogDescription className="mt-0.5 text-xs">
                知识库中已存在同名文件，请选择处理方式
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {conflict ? (
          <div className="space-y-3">
            <div className="rounded-xl border border-status-warning/30 bg-status-warning/10 p-3.5 text-sm text-ink-primary">
              <p className="font-medium">
                同名文件：
                <span className="font-semibold">「{conflict.filename}」</span>
              </p>
              {conflict.existingDocId ? (
                <p className="mt-1 font-mono text-xs text-ink-secondary">
                  已有文档编号：{conflict.existingDocId}
                </p>
              ) : null}
              {conflict.message ? (
                <p className="mt-1 text-xs text-ink-secondary">{conflict.message}</p>
              ) : null}
            </div>

            <p className="text-xs leading-relaxed text-ink-secondary">
              「覆盖旧文档」将替换原文档并重建其分块与索引；「作为新版本保留」将保留历史版本并自动区分新导入文档。
            </p>
          </div>
        ) : null}

        <DialogFooter className="pt-1">
          <Button
            variant="secondary"
            size="sm"
            disabled={busy}
            onClick={() => onResolve('cancel')}
          >
            取消上传
          </Button>
          <Button
            variant="subtle"
            size="sm"
            disabled={busy}
            onClick={() => onResolve('keep_new_version')}
            className="border border-brand/25 bg-brand-soft text-brand hover:bg-brand/15 dark:text-brand-hover"
          >
            <CopyPlus className="h-3.5 w-3.5" />
            <span>作为新版本保留</span>
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            onClick={() => onResolve('overwrite')}
            className="bg-status-warning text-white hover:opacity-90"
          >
            <Replace className="h-3.5 w-3.5" />
            <span>覆盖旧文档</span>
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
