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
        className="max-h-[90vh] max-w-[564px] overflow-y-auto"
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
            <div className="break-all rounded-xl border border-hairline bg-subtle p-4">
              <p className="text-sm text-ink-primary">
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

            <div className="divide-y divide-hairline rounded-xl border border-hairline px-4 text-sm text-ink-secondary">
              <div className="py-3">
                <h3 className="mb-1 font-semibold text-ink-primary">保留为新版本</h3>
                新旧两份文档都会保留，可以分别控制是否参与检索。
              </div>
              <div className="py-3">
                <h3 className="mb-1 font-semibold text-ink-primary">覆盖旧文档</h3>
                替换同名文档，重新生成该文档的片段和检索索引。
              </div>
            </div>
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
          <div className="grow" />
          <Button variant="danger" disabled={busy} onClick={() => onResolve('overwrite')}>
            <Replace size={16} />覆盖旧文档
          </Button>
          <Button variant="primary" disabled={busy} onClick={() => onResolve('keep_new_version')}>
            <CopyPlus size={16} />作为新版本保留
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
