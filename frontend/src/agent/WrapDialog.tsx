/**
 * Pre-wrap review dialog (M28-FE-005, T35-4/T35-5).
 *
 * Guarantees (`LIVE.md §8`):
 * - Displays ONLY `review` / `unseen` / `incomplete` topics (independent of right-panel filter).
 * - Clearly separates `incomplete` from `unseen`; never claims "all resolved" when empty.
 * - Opening never pauses recording or triggers ask/graph requests.
 * - `Esc` closes ONLY this dialog and restores focus to trigger element.
 * - 「回到追问」 sets ask draft ONLY when `askDraft` is completely empty & idle (never sends).
 * - 「结束会议」 closes this dialog first and opens existing `setStopConfirmOpen(true)`.
 */

import { useEffect, useRef, type RefObject } from 'react';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui';
import { useWatchStore, type WatchProjectionState, type WatchTopic } from './watchStore';

const GAP_STATES = new Set<WatchProjectionState>(['review', 'unseen', 'incomplete']);
const STATE_LABEL: Record<WatchProjectionState, string> = {
  clear: '已明确',
  review: '待核对',
  unseen: '未提及',
  incomplete: '记录不完整',
};

export interface WrapDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  canFillAskDraft: boolean;
  onReturnToAsk: (question: string) => boolean;
  onRequestStopMeeting: () => void;
}

export function WrapDialog({
  open,
  onOpenChange,
  triggerRef,
  canFillAskDraft,
  onReturnToAsk,
  onRequestStopMeeting,
}: WrapDialogProps) {
  const active = useWatchStore((s) => s.active);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const restoreFocusRef = useRef(true);
  const prevOpenRef = useRef(open);

  useEffect(() => {
    if (!open) {
      if (prevOpenRef.current && restoreFocusRef.current) {
        const el = triggerRef?.current;
        if (el) {
          window.requestAnimationFrame(() => el.focus());
        }
      }
      prevOpenRef.current = false;
      return;
    }
    prevOpenRef.current = true;
    restoreFocusRef.current = true;
    closeRef.current?.focus();
    const handleKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        restoreFocusRef.current = true;
        onOpenChange(false);
      }
    };
    window.addEventListener('keydown', handleKey, true);
    return () => window.removeEventListener('keydown', handleKey, true);
  }, [open, onOpenChange, triggerRef]);

  const gapTopics: Array<{ topic: WatchTopic; state: WatchProjectionState; note?: string }> = [];
  if (active) {
    for (const topic of active.topics) {
      const proj = active.projections[topic.topicId];
      const st: WatchProjectionState = proj?.state ?? 'unseen';
      if (GAP_STATES.has(st)) {
        gapTopics.push({ topic, state: st, note: proj?.note });
      }
    }
  }

  function handleClose() {
    restoreFocusRef.current = true;
    onOpenChange(false);
  }

  function handleStop() {
    restoreFocusRef.current = false;
    onOpenChange(false);
    onRequestStopMeeting();
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      if (!next) handleClose();
      else onOpenChange(true);
    }}>
      <DialogContent
        className="max-w-[min(560px,92vw)]"
        data-testid="w28-wrap-dialog"
        onCloseAutoFocus={(ev) => {
          if (restoreFocusRef.current && triggerRef?.current) {
            ev.preventDefault();
            triggerRef.current.focus();
          }
        }}
      >
        <DialogTitle>散会前核对</DialogTitle>
        <DialogDescription>
          仅列出本场仍待核对、未提及或记录不完整的关注议题，不阻断正常结束会议。
        </DialogDescription>

        {!active ? (
          <p className="rounded-lg bg-subtle px-3 py-2.5 text-xs text-ink-secondary">
            当前未启用本场关注议题，可直接结束会议。
          </p>
        ) : active.workerError ? (
          <p role="alert" className="rounded-lg bg-status-danger/10 px-3 py-2.5 text-xs text-status-danger">
            关注分析不可用（{active.workerError}），请直接对照转写或正常结束会议。
          </p>
        ) : gapTopics.length === 0 ? (
          <p className="rounded-lg bg-emerald-500/10 px-3 py-2.5 text-xs text-emerald-700 dark:text-emerald-300">
            在当前已选通道与关注范围内暂无缺口项（不代表会中其他业务事项均已解决）。
          </p>
        ) : (
          <>
            {!canFillAskDraft && (
              <p
                data-testid="w28-wrap-draft-preserved-hint"
                className="rounded-lg bg-subtle px-3 py-2 text-[11px] text-ink-secondary"
              >
                当前追问栏已有草稿或上下文，为避免覆盖已暂停自动填入。
              </p>
            )}
            <ul className="max-h-[45vh] space-y-2 overflow-y-auto pr-1">
            {gapTopics.map(({ topic, state, note }) => (
              <li
                key={topic.topicId}
                className="flex flex-col gap-1.5 rounded-lg border border-hairline bg-canvas p-3 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium text-ink-primary">{topic.question}</span>
                  <span className="shrink-0 rounded-full bg-subtle px-2 py-0.5 text-[11px] font-semibold text-ink-secondary">
                    {STATE_LABEL[state]}
                  </span>
                </div>
                {note && <p className="text-[11px] text-ink-muted">{note}</p>}
                <div className="flex justify-end">
                  <Button
                    size="xs"
                    variant="outline"
                    disabled={!canFillAskDraft}
                    title={canFillAskDraft ? '仅填入追问草稿，不会自动发送' : '当前已有追问草稿或上下文，未覆盖'}
                    onClick={() => {
                      const applied = onReturnToAsk(topic.question);
                      if (applied) {
                        restoreFocusRef.current = false;
                        onOpenChange(false);
                      }
                    }}
                  >
                    回到追问
                  </Button>
                </div>
              </li>
            ))}
              </ul>
          </>
        )}

        <div className="mt-2 flex items-center justify-end gap-2">
          <Button ref={closeRef} variant="ghost" size="sm" onClick={handleClose}>
            返回会议
          </Button>
          <Button size="sm" onClick={handleStop}>
            结束会议
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
