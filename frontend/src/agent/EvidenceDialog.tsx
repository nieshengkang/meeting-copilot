/**
 * Evidence locator modal for Wave 29 Batch III (M29-FE-003).
 *
 * Strict anti-stale guard (`W29-06-03`):
 * Whenever `status !== 'verified'`, raw utterance text and doc quotes are COMPLETELY HIDDEN
 * and replaced with a clear invalidation notice so no stale evidence ever lingers in the DOM.
 */

import { useEffect } from 'react';
import type { ClauseSourceRef } from '../review/agent/clauses';
import type { EvidenceDialogStatus } from './AuditFlow';

export interface EvidenceDialogProps {
  status: EvidenceDialogStatus;
  title: string;
  message?: string | null;
  oldRefs: ClauseSourceRef[];
  meetingRefs: ClauseSourceRef[];
  newRefs: ClauseSourceRef[];
  onClose: () => void;
}

export function EvidenceDialog({
  status,
  title,
  message,
  oldRefs,
  meetingRefs,
  newRefs,
  onClose,
}: EvidenceDialogProps) {
  useEffect(() => {
    if (status === 'closed') return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        ev.stopImmediatePropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [status, onClose]);

  if (status === 'closed') return null;

  const isVerified = status === 'verified';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="presentation"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`原文依据定位：${title}`}
        className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white p-5 text-slate-900 shadow-xl dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-300 px-2 py-1 text-xs text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            关闭
          </button>
        </div>

        {status === 'loading' && (
          <p className="text-xs text-slate-600 dark:text-slate-300">正在复读校验三方原文快照…</p>
        )}

        {(status === 'stale' || status === 'error') && (
          <div
            role="alert"
            className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
          >
            {message || '原文复读失败或任务已失效，已隐藏原话内容，请重新核查'}
          </div>
        )}

        {isVerified && (
          <div className="space-y-3 text-xs">
            <section>
              <h4 className="mb-1 font-medium text-slate-700 dark:text-slate-300">会议原话依据</h4>
              {meetingRefs.length === 0 ? (
                <p className="text-slate-500 dark:text-slate-400">无直接会议原话</p>
              ) : (
                <ul className="space-y-1.5">
                  {meetingRefs.map((ref) => (
                    <li
                      key={`${ref.id}-${ref.row ?? 0}`}
                      className="rounded-md border border-indigo-200 bg-indigo-50/60 p-2 dark:border-indigo-800 dark:bg-indigo-950/40"
                    >
                      <span className="mr-2 font-mono text-[11px] text-indigo-700 dark:text-indigo-300">
                        {ref.timeLabel ?? `#${ref.row ?? 0}`}
                      </span>
                      <span>{ref.quote}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <section>
                <h4 className="mb-1 font-medium text-slate-700 dark:text-slate-300">旧稿章节</h4>
                {oldRefs.length === 0 ? (
                  <p className="text-slate-500 dark:text-slate-400">无直接旧稿切片</p>
                ) : (
                  <ul className="space-y-1">
                    {oldRefs.map((ref) => (
                      <li
                        key={ref.id}
                        className="rounded-md border border-slate-200 bg-slate-50 p-2 dark:border-slate-700 dark:bg-slate-800"
                      >
                        <div className="mb-0.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          {ref.headingPath || ref.id}
                        </div>
                        <p>{ref.quote}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section>
                <h4 className="mb-1 font-medium text-slate-700 dark:text-slate-300">新稿章节</h4>
                {newRefs.length === 0 ? (
                  <p className="text-slate-500 dark:text-slate-400">无直接新稿切片</p>
                ) : (
                  <ul className="space-y-1">
                    {newRefs.map((ref) => (
                      <li
                        key={ref.id}
                        className="rounded-md border border-emerald-200 bg-emerald-50/50 p-2 dark:border-emerald-800 dark:bg-emerald-950/40"
                      >
                        <div className="mb-0.5 font-mono text-[11px] text-emerald-700 dark:text-emerald-300">
                          {ref.headingPath || ref.id}
                        </div>
                        <p>{ref.quote}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
