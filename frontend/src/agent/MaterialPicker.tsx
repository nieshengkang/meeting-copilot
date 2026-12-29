/**
 * Wave 29 Batch II three-role material picker (`old_doc / meeting / new_doc`) (M29-FE-001).
 *
 * Strictly enforces:
 * - Same enabled non-mock KB for both `old_doc` and `new_doc`.
 * - Mutual exclusion: `old_doc.id !== new_doc.id` (prevents same-file overwrite inference).
 * - Only ended `live` non-mock meetings with `utterance_count > 0` selectable.
 * - Changing any role immediately triggers atomic invalidation via `onSelectionChange`.
 */

import React from 'react';
import type { HistoryMeetingItem, KbDocumentSummary, KnowledgeBaseSummary } from '../types/contract';
import { eligibleDocument, eligibleMeeting } from '../review/sources';

export interface MaterialPickerProps {
  knowledgeBases: KnowledgeBaseSummary[];
  documents: KbDocumentSummary[];
  meetings: Array<HistoryMeetingItem & { offset: number }>;
  selectedKbId: string;
  oldDocId: string;
  meetingId: string;
  newDocId: string;
  error?: string | null;
  disabled?: boolean;
  onKbChange: (kbId: string) => void;
  onOldDocChange: (docId: string) => void;
  onMeetingChange: (meetingId: string, offset: number) => void;
  onNewDocChange: (docId: string) => void;
  onSubmit: () => void;
}

export const MaterialPicker: React.FC<MaterialPickerProps> = ({
  knowledgeBases,
  documents,
  meetings,
  selectedKbId,
  oldDocId,
  meetingId,
  newDocId,
  error,
  disabled = false,
  onKbChange,
  onOldDocChange,
  onMeetingChange,
  onNewDocChange,
  onSubmit,
}) => {
  const validKbs = knowledgeBases.filter((kb) => kb.enabled === true && (kb as { is_mock?: boolean }).is_mock !== true);
  const validDocs = selectedKbId ? documents.filter((d) => eligibleDocument(d, selectedKbId)) : [];
  const validMeetings = meetings.filter(
    (m) => eligibleMeeting(m) && (m as { is_mock?: boolean }).is_mock !== true,
  );
  const sameDocConflict = Boolean(oldDocId && newDocId && oldDocId === newDocId);
  const selectionsValid =
    validKbs.some((k) => k.id === selectedKbId) &&
    validDocs.some((d) => d.id === oldDocId) &&
    validDocs.some((d) => d.id === newDocId) &&
    validMeetings.some((m) => m.id === meetingId);
  const canSubmit = !disabled && selectionsValid && !sameDocConflict;

  return (
    <section
      aria-label="三方核查材料选择"
      className="rounded-xl border border-slate-200 bg-white p-4 text-slate-900 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold">选择三方核查材料（同库版本隔离）</h2>
        <span className="text-xs text-slate-500 dark:text-slate-400">旧稿 ≠ 新稿 · 仅限已结束真实会议</span>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium">知识库</span>
          <select
            aria-label="知识库"
            value={selectedKbId}
            disabled={disabled}
            onChange={(e) => onKbChange(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          >
            <option value="">请选择知识库</option>
            {validKbs.map((kb) => (
              <option key={kb.id} value={kb.id}>
                {kb.name}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium">主会定稿（1 场）</span>
          <select
            aria-label="主会定稿"
            value={meetingId}
            disabled={disabled}
            onChange={(e) => {
              const found = validMeetings.find((m) => m.id === e.target.value);
              onMeetingChange(e.target.value, found?.offset ?? 0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          >
            <option value="">请选择已结束真实会议</option>
            {validMeetings.map((m) => (
              <option key={m.id} value={m.id}>
                {m.title}（{m.utterance_count} 句）
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium">会前旧稿（old_doc）</span>
          <select
            aria-label="会前旧稿"
            value={oldDocId}
            disabled={disabled || !selectedKbId}
            onChange={(e) => onOldDocChange(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          >
            <option value="">请选择旧稿</option>
            {validDocs.map((d) => (
              <option key={d.id} value={d.id} disabled={d.id === newDocId}>
                {d.filename}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium">会后新稿（new_doc）</span>
          <select
            aria-label="会后新稿"
            value={newDocId}
            disabled={disabled || !selectedKbId}
            onChange={(e) => onNewDocChange(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          >
            <option value="">请选择新稿</option>
            {validDocs.map((d) => (
              <option key={d.id} value={d.id} disabled={d.id === oldDocId}>
                {d.filename}
              </option>
            ))}
          </select>
        </label>
      </div>

      {sameDocConflict && (
        <p role="alert" className="mt-2 text-xs text-rose-600 dark:text-rose-400">
          旧稿与新稿不能为同一份文档，请重新选择。
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-xs text-rose-600 dark:text-rose-400">
          {error}
        </p>
      )}

      <div className="mt-3 flex justify-end">
        <button
          type="button"
          disabled={!canSubmit}
          onClick={onSubmit}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          开始三方核查
        </button>
      </div>
    </section>
  );
};
