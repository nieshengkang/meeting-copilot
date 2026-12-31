/**
 * Wave 30 Batch III cross-meeting decision lineage timeline UI (`M30-FE-002`).
 *
 * - Displays Stage A -> Stage B projected entries with status badges, scope qualifiers,
 *   same-name distinct-object warnings, multi-detached cautions, and clickable citations.
 * - Explicitly discloses unselected middle meetings without fabricating evidence.
 * - Atomically clears transient UI state on `scopeKey` changes and notifies `onDerivedReset`.
 * - Enforces Decision #27 J4 pause notice: zero J4 reads/writes, zero `localStorage` access.
 */

import React, { useEffect, useRef, useState } from 'react';
import {
  J4_PAUSED_NOTICE,
  type LineageBuildResult,
  type LineageCitation,
  type LineageTimelineEntry,
} from '../review/agent/lineage';

export interface TimelineProps {
  result: LineageBuildResult | null;
  scopeKey?: string;
  loading?: boolean;
  onJumpToSource?: (citation: LineageCitation) => void;
  onVerifySource?: () => Promise<boolean>;
  onDerivedReset?: () => void;
}

const STATUS_BADGE: Record<
  LineageTimelineEntry['status'],
  { label: string; className: string }
> = {
  active: {
    label: '当前有效',
    className: 'bg-emerald-500/15 text-emerald-700 border-emerald-500/30',
  },
  withdrawn: {
    label: '已撤回',
    className: 'bg-slate-500/15 text-slate-600 border-slate-500/30 line-through',
  },
  superseded: {
    label: '已替代',
    className: 'bg-sky-500/15 text-sky-700 border-sky-500/30',
  },
  ambiguous: {
    label: '待复核（歧义）',
    className: 'bg-amber-500/15 text-amber-800 border-amber-500/30',
  },
  conflict: {
    label: '同刻冲突（待核）',
    className: 'bg-rose-500/15 text-rose-700 border-rose-500/30',
  },
};

function formatOffsetMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export const Timeline: React.FC<TimelineProps> = ({
  result,
  scopeKey,
  loading = false,
  onJumpToSource,
  onVerifySource,
  onDerivedReset,
}) => {
  const effectiveScopeKey = scopeKey ?? result?.scopeKey ?? '';
  const prevScopeKeyRef = useRef<string>(effectiveScopeKey);
  const [selectedEntryId, setSelectedEntryId] = useState<string | null>(null);
  const [j4Notice, setJ4Notice] = useState<string | null>(null);

  useEffect(() => {
    if (prevScopeKeyRef.current !== effectiveScopeKey) {
      prevScopeKeyRef.current = effectiveScopeKey;
      setSelectedEntryId(null);
      setJ4Notice(null);
      onDerivedReset?.();
    }
  }, [effectiveScopeKey, onDerivedReset]);

  const handleSaveDecisionVersionClick = () => {
    // Decision #27 pause guard: strictly ZERO network/J4/storage calls.
    setJ4Notice(J4_PAUSED_NOTICE);
  };

  if (loading) {
    return (
      <section aria-label="跨会决策时间线" data-testid="w30-timeline-loading" className="p-4 text-sm text-slate-600">
        正在重建已选会议的决策脉络…
      </section>
    );
  }

  if (!result) {
    return (
      <section aria-label="跨会决策时间线" data-testid="w30-timeline-empty" className="p-4 text-sm text-slate-500">
        请先选择会议并加载跨会快照，时间线仅在已选会议范围内计算。
      </section>
    );
  }

  return (
    <section
      aria-label="跨会决策时间线"
      data-testid="w30-timeline"
      data-scope-key={result.scopeKey}
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-800"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">跨会决策脉络</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            先在完整选区计算生命周期，再按主题投影
            {result.topicNormalized ? `（当前主题：${result.topicNormalized}）` : '（未限定主题）'}
          </p>
        </div>
        <button
          type="button"
          data-testid="w30-j4-save-btn"
          onClick={handleSaveDecisionVersionClick}
          className="rounded-md border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
        >
          保存为已确认决定版本
        </button>
      </div>

      {j4Notice ? (
        <div
          role="status"
          data-testid="w30-j4-paused-notice"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          {j4Notice}
        </div>
      ) : null}

      <div
        role="note"
        data-testid="w30-timeline-disclosure"
        data-omitted-count={result.omittedMiddleCount}
        className={`rounded-md border px-3 py-2 text-xs ${
          result.middleMeetingsOmitted
            ? 'border-amber-300 bg-amber-50 text-amber-900'
            : 'border-slate-200 bg-slate-50 text-slate-600'
        }`}
      >
        {result.selectionDisclosure}
      </div>

      {result.truncatedCount > 0 ? (
        <div
          role="alert"
          data-testid="w30-timeline-truncated"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          共识别 {result.entries.length + result.truncatedCount} 条事项，超出 64 条上限的 {result.truncatedCount}{' '}
          条未纳入提交槽位。
        </div>
      ) : null}

      {result.entries.length === 0 ? (
        <p data-testid="w30-timeline-no-entries" className="py-4 text-center text-xs text-slate-500">
          当前选区与主题下未识别到可核查的决策或提议事件。
        </p>
      ) : (
        <ol className="space-y-3" aria-label="时间线条目">
          {result.entries.map((entry) => {
            const badge = STATUS_BADGE[entry.status];
            const isExpanded = selectedEntryId === entry.id;
            return (
              <li
                key={entry.id}
                data-testid={`w30-timeline-entry-${entry.slot}`}
                data-status={entry.status}
                data-scope-qualifier={entry.scopeQualifier}
                data-same-name={String(entry.sameNameDistinctObject)}
                className="rounded-md border border-slate-200 p-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${badge.className}`}
                      >
                        {badge.label}
                      </span>
                      <span className="font-medium text-slate-900">{entry.subjectKey}</span>
                      {entry.scopeQualifier ? (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">
                          适用范围：{entry.scopeQualifier}
                        </span>
                      ) : null}
                      {entry.valueText ? (
                        <span className="text-xs font-semibold text-slate-800">{entry.valueText}</span>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {entry.sameNameDistinctObject ? (
                        <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800">
                          同名异对象已隔离
                        </span>
                      ) : null}
                      {entry.hasUnverifiedPremise ? (
                        <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800">
                          含未核实前提
                        </span>
                      ) : null}
                      {entry.multiDetachedAmbiguous ? (
                        <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800">
                          同刻多限定句待核
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={async () => {
                      if (!isExpanded && onVerifySource && !(await onVerifySource())) return;
                      setSelectedEntryId(isExpanded ? null : entry.id);
                    }}
                    className="text-xs text-slate-600 underline hover:text-slate-900"
                  >
                    {isExpanded ? '收起依据' : `查看依据（${entry.citations.length}）`}
                  </button>
                </div>

                {entry.caution ? (
                  <p className="mt-2 rounded bg-amber-50 px-2 py-1 text-xs text-amber-800">
                    {entry.caution}
                  </p>
                ) : null}

                {isExpanded ? (
                  <div className="mt-2 space-y-1 border-t border-slate-100 pt-2">
                    {entry.citations.map((c) => (
                      <div
                        key={`${c.meeting_id}-${c.row}-${c.utterance_id}`}
                        className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600"
                      >
                        <span className="truncate">
                          [{c.meeting_title} · {c.speaker_name} · {formatOffsetMs(c.start_ms)}] {c.text}
                        </span>
                        {onJumpToSource ? (
                          <button
                            type="button"
                            onClick={() => onJumpToSource(c)}
                            className="shrink-0 text-sky-700 hover:underline"
                          >
                            定位原句
                          </button>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
};

export default Timeline;
