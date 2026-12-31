/**
 * Three-column side-by-side audit view for Wave 29 Batch III (M29-FE-003).
 *
 * Guarantees (`W29-06-01..04`):
 * - Displays old_doc | meeting | new_doc side-by-side with exact highlighted anchors.
 * - Filters by `all | suspected_expansion | omission | reflected | pending | conflict`.
 * - Weak clues are isolated in a separate tagged block (<= 3, never direct old values).
 * - Local editable suggestion textarea ONLY updates ephemeral in-memory draft (never writes PRD).
 * - Human review actions limited to `reselect`, `keep_pending`, `cancel` (NO force-confirm).
 * - Full light/dark mode contrast styling.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import type { HistoryMeetingItem, KbDocumentSummary, KnowledgeBaseSummary } from '../types/contract';
import type { AuditDiffStatus } from '../review/agent/compare';
import { AuditFlowController, type AuditFlowApi, type AuditFlowState } from './AuditFlow';
import { EvidenceDialog } from './EvidenceDialog';
import { MaterialPicker } from './MaterialPicker';

export interface AuditViewProps {
  api: AuditFlowApi;
  knowledgeBases: KnowledgeBaseSummary[];
  onSelectKb?: (id: string) => void;
  documents: KbDocumentSummary[];
  meetings: Array<HistoryMeetingItem & { offset: number }>;
  darkMode?: boolean;
  initialSelection?: {
    kbId?: string;
    oldDocId?: string;
    meetingId?: string;
    meetingOffset?: number;
    newDocId?: string;
  };
  controllerRef?: { current: AuditFlowController | null };
}

type FilterValue = 'all' | AuditDiffStatus;

const STATUS_LABEL: Record<AuditDiffStatus, string> = {
  suspected_expansion: '疑似扩大',
  omission: '遗漏',
  reflected: '已体现',
  pending: '待核',
  conflict: '冲突',
};

const FILTER_OPTIONS: Array<{ value: FilterValue; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'suspected_expansion', label: '疑似扩大' },
  { value: 'omission', label: '遗漏' },
  { value: 'reflected', label: '已体现' },
  { value: 'pending', label: '待核' },
  { value: 'conflict', label: '冲突' },
];

export function AuditView({
  api,
  knowledgeBases,
  onSelectKb,
  documents,
  meetings,
  darkMode = false,
  initialSelection,
  controllerRef,
}: AuditViewProps) {
  const [selectedKbId, setSelectedKbId] = useState(initialSelection?.kbId ?? '');
  const [oldDocId, setOldDocId] = useState(initialSelection?.oldDocId ?? '');
  const [meetingId, setMeetingId] = useState(initialSelection?.meetingId ?? '');
  const [meetingOffset, setMeetingOffset] = useState(initialSelection?.meetingOffset ?? 0);
  const [newDocId, setNewDocId] = useState(initialSelection?.newDocId ?? '');
  const [filter, setFilter] = useState<FilterValue>('all');

  const flowRef = useRef<AuditFlowController | null>(null);
  const [flowState, setFlowState] = useState<AuditFlowState>({
    generation: 0,
    status: 'idle',
    error: null,
    snapshot: null,
    compareResult: null,
    items: [],
    selectedItemId: null,
    evidenceStatus: 'closed',
    evidenceMessage: null,
    activeTask: null,
    localSuggestions: {},
  });

  if (flowRef.current === null) {
    flowRef.current = new AuditFlowController((next) => setFlowState(next));
  }
  if (controllerRef) {
    controllerRef.current = flowRef.current;
  }

  useEffect(() => {
    const ctrl = flowRef.current;
    return () => {
      ctrl?.invalidateAll('idle', api);
    };
  }, [api]);

  const filteredItems = useMemo(
    () => (filter === 'all' ? flowState.items : flowState.items.filter((i) => i.status === filter)),
    [filter, flowState.items],
  );

  const selectedItem =
    flowState.items.find((i) => i.id === flowState.selectedItemId) ?? filteredItems[0] ?? null;

  const selectedOldIds = new Set((selectedItem?.directOldRefs ?? []).map((r) => r.id));
  const selectedMeetingIds = new Set((selectedItem?.directMeetingRefs ?? []).map((r) => r.id));
  const selectedNewIds = new Set((selectedItem?.directNewRefs ?? []).map((r) => r.id));

  const runAuditFor = (kbId: string, oId: string, mId: string, mOffset: number, nId: string) => {
    if (!kbId || !oId || !mId || !nId || oId === nId) return;
    const oldMeta = documents.find((d) => d.id === oId);
    const newMeta = documents.find((d) => d.id === nId);
    void flowRef.current?.startAudit(api, {
      kb_id: kbId,
      old_doc: {
        doc_id: oId,
        kb_id: kbId,
        version: (oldMeta as { version?: string } | undefined)?.version ?? 'v1',
      },
      meeting: { meeting_id: mId, offset: mOffset },
      new_doc: {
        doc_id: nId,
        kb_id: kbId,
        version: (newMeta as { version?: string } | undefined)?.version ?? 'v3',
      },
    });
  };

  const handleSubmit = () => {
    runAuditFor(selectedKbId, oldDocId, meetingId, meetingOffset, newDocId);
  };

  const handleNewDocChange = (nextDocId: string) => {
    setNewDocId(nextDocId);
    setFilter('all');
    // Atomic invalidation + best-effort backend cancel/release on version switch (e.g. v3 -> v4)
    flowRef.current?.invalidateAll('idle', api);
  };

  const handleOldDocChange = (nextDocId: string) => {
    setOldDocId(nextDocId);
    setFilter('all');
    flowRef.current?.invalidateAll('idle', api);
  };

  const handleMeetingChange = (nextMeetingId: string, nextOffset: number) => {
    setMeetingId(nextMeetingId);
    setMeetingOffset(nextOffset);
    setFilter('all');
    flowRef.current?.invalidateAll('idle', api);
  };

  const handleKbChange = (nextKbId: string) => {
    setSelectedKbId(nextKbId);
    onSelectKb?.(nextKbId);
    setOldDocId('');
    setNewDocId('');
    setFilter('all');
    flowRef.current?.invalidateAll('idle', api);
  };

  return (
    <div
      data-testid="w29-audit-view"
      className={`${darkMode ? 'dark ' : ''}space-y-4 text-slate-900 dark:text-slate-100`}
    >
      <MaterialPicker
        knowledgeBases={knowledgeBases}
        documents={documents}
        meetings={meetings}
        selectedKbId={selectedKbId}
        oldDocId={oldDocId}
        meetingId={meetingId}
        newDocId={newDocId}
        error={flowState.error}
        disabled={flowState.status === 'loading'}
        onKbChange={handleKbChange}
        onOldDocChange={handleOldDocChange}
        onMeetingChange={handleMeetingChange}
        onNewDocChange={handleNewDocChange}
        onSubmit={handleSubmit}
      />

      {flowState.status === 'waiting_input' && (
        <div
          role="region"
          aria-label="人审分流操作"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
        >
          <span>检测到待核或冲突条款，请选择处理方式（禁止强行确认）</span>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void flowRef.current?.resumeAudit(api, 'reselect')}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              重新选材
            </button>
            <button
              type="button"
              onClick={() => void flowRef.current?.resumeAudit(api, 'keep_pending')}
              className="rounded-md border border-amber-400 bg-amber-100 px-2.5 py-1 font-medium text-amber-950 dark:border-amber-600 dark:bg-amber-900 dark:text-amber-100"
            >
              保留待核
            </button>
            <button
              type="button"
              onClick={() => void flowRef.current?.resumeAudit(api, 'cancel')}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              取消
            </button>
          </div>
        </div>
      )}

      {flowState.status === 'kept_pending' && (
        <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
          已保留待核项，未升格为已确认事实。
        </p>
      )}

      {flowState.items.length > 0 && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="核对状态筛选">
            {FILTER_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                role="tab"
                aria-selected={filter === opt.value}
                onClick={() => setFilter(opt.value)}
                className={`rounded-full px-3 py-1 text-xs font-medium ${
                  filter === opt.value
                    ? 'bg-indigo-600 text-white'
                    : 'border border-slate-300 bg-white text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <ul className="space-y-2" aria-label="三方核对清单">
            {filteredItems.map((item) => {
              const isSelected = selectedItem?.id === item.id;
              return (
                <li
                  key={item.id}
                  data-status={item.status}
                  className={`rounded-lg border p-3 text-xs ${
                    isSelected
                      ? 'border-indigo-500 bg-indigo-50/40 dark:border-indigo-400 dark:bg-indigo-950/30'
                      : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => flowRef.current?.selectItem(item.id)}
                      className="text-left font-semibold text-slate-900 dark:text-slate-100"
                    >
                      {item.title}
                    </button>
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        {STATUS_LABEL[item.status]}
                      </span>
                      <button
                        type="button"
                        onClick={() => void flowRef.current?.openEvidenceWithReverify(api, item.id)}
                        className="rounded border border-slate-300 px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
                      >
                        定位原文
                      </button>
                    </div>
                  </div>
                  <p className="mt-1 text-slate-600 dark:text-slate-300">{item.newSummary}</p>
                  {item.gapCodes.length > 0 && (
                    <p className="mt-1 font-mono text-[11px] text-amber-700 dark:text-amber-300">
                      缺口：{item.gapCodes.join(', ')}
                    </p>
                  )}
                  <div className="mt-2">
                    <label className="flex flex-col gap-1 text-[11px] text-slate-600 dark:text-slate-400">
                      <span>局部修改建议（仅修改本次临时草稿 · 不写回 PRD · 不替换判定）</span>
                      <textarea
                        aria-label={`修改建议：${item.title}`}
                        rows={2}
                        value={flowState.localSuggestions[item.id] ?? ''}
                        onChange={(e) => flowRef.current?.updateLocalSuggestion(item.id, e.target.value)}
                        className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
                      />
                    </label>
                  </div>
                </li>
              );
            })}
          </ul>

          {flowState.snapshot && (
            <div
              aria-label="三栏对照视图"
              className="grid grid-cols-1 gap-3 md:grid-cols-3"
            >
              <section
                aria-label="旧稿章节"
                className="rounded-lg border border-slate-200 bg-white p-3 text-xs dark:border-slate-700 dark:bg-slate-900"
              >
                <h4 className="mb-2 font-semibold">旧稿（{flowState.snapshot.oldDoc.version}）</h4>
                <div className="space-y-1.5">
                  {flowState.snapshot.oldDoc.chunks.map((ch) => (
                    <div
                      key={ch.chunk_id}
                      data-highlighted={selectedOldIds.has(ch.chunk_id) ? 'true' : 'false'}
                      className={`rounded border p-2 ${
                        selectedOldIds.has(ch.chunk_id)
                          ? 'border-indigo-500 bg-indigo-50 dark:border-indigo-400 dark:bg-indigo-950/50'
                          : 'border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800'
                      }`}
                    >
                      <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                        {ch.heading_path || ch.chunk_id}
                      </div>
                      <p className="mt-0.5">{ch.content}</p>
                    </div>
                  ))}
                </div>
              </section>

              <section
                aria-label="会议原话上下文"
                className="rounded-lg border border-slate-200 bg-white p-3 text-xs dark:border-slate-700 dark:bg-slate-900"
              >
                <h4 className="mb-2 font-semibold">会议原话</h4>
                <div className="space-y-1.5">
                  {flowState.snapshot.utterances.map((u) => {
                    const hl = selectedMeetingIds.has(u.utterance_id);
                    const timeLabel = (u as { time_label?: string }).time_label;
                    return (
                      <div
                        key={u.utterance_id}
                        data-highlighted={hl ? 'true' : 'false'}
                        className={`rounded border p-2 ${
                          hl
                            ? 'border-amber-500 bg-amber-50 dark:border-amber-400 dark:bg-amber-950/50'
                            : 'border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800'
                        }`}
                      >
                        <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          {timeLabel ?? u.utterance_id} · {u.speaker_name}
                        </div>
                        <p className="mt-0.5">{u.text}</p>
                      </div>
                    );
                  })}
                </div>
              </section>

              <section
                aria-label="新稿章节"
                className="rounded-lg border border-slate-200 bg-white p-3 text-xs dark:border-slate-700 dark:bg-slate-900"
              >
                <h4 className="mb-2 font-semibold">新稿（{flowState.snapshot.newDoc.version}）</h4>
                <div className="space-y-1.5">
                  {flowState.snapshot.newDoc.chunks.map((ch) => (
                    <div
                      key={ch.chunk_id}
                      data-highlighted={selectedNewIds.has(ch.chunk_id) ? 'true' : 'false'}
                      className={`rounded border p-2 ${
                        selectedNewIds.has(ch.chunk_id)
                          ? 'border-emerald-500 bg-emerald-50 dark:border-emerald-400 dark:bg-emerald-950/50'
                          : 'border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800'
                      }`}
                    >
                      <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                        {ch.heading_path || ch.chunk_id}
                      </div>
                      <p className="mt-0.5">{ch.content}</p>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          )}

          {flowState.compareResult && flowState.compareResult.allWeakClues.length > 0 && (
            <section
              aria-label="弱线索参考区"
              className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-xs dark:border-slate-600 dark:bg-slate-800/60"
            >
              <h4 className="mb-1 font-medium text-slate-700 dark:text-slate-300">
                弱线索（最多 3 条，不作为直接旧值）
              </h4>
              <ul className="list-disc pl-4 text-slate-600 dark:text-slate-300">
                {flowState.compareResult.allWeakClues.map((c) => (
                  <li key={c.id}>{c.summary}</li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      <EvidenceDialog
        status={flowState.evidenceStatus}
        title={selectedItem?.title ?? '证据定位'}
        message={flowState.evidenceMessage}
        oldRefs={selectedItem?.directOldRefs ?? []}
        meetingRefs={selectedItem?.directMeetingRefs ?? []}
        newRefs={selectedItem?.directNewRefs ?? []}
        onClose={() => flowRef.current?.closeEvidence()}
      />
    </div>
  );
}
