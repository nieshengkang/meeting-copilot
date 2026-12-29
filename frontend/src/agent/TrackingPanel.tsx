/**
 * Right-panel 「本场关注」 tracking panel (M28-FE-004).
 *
 * Guarantees (LIVE.md §6):
 * - Counts always reflect the FULL topic list (filters affect only visible rows).
 * - Dual text + color status badges (compatible with light & dark themes).
 * - Verified locate callback (`onLocateEvidence`) never falls back to neighbor sentences.
 * - Explicit `includeSelf` revoke button (cannot re-enable mid-meeting).
 * - Manual/bookmark-proposed topic confirmation (never auto-copies raw_text/explain/LLM text).
 */

import { useEffect, useRef, useState } from 'react';
import { Button } from '../components/ui';
import { MAX_WATCH_TOPICS, validateTopicQuestion } from './briefAdapter';
import {
  useWatchStore,
  type WatchEvidenceRef,
  type WatchProjectionState,
} from './watchStore';

export type WatchFilter = 'all' | WatchProjectionState;

const STATE_META: Record<WatchProjectionState, { label: string; className: string }> = {
  clear: {
    label: '已明确',
    className: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300',
  },
  review: {
    label: '待核对',
    className: 'bg-amber-500/12 text-amber-800 dark:text-amber-200',
  },
  unseen: {
    label: '未提及',
    className: 'bg-slate-500/12 text-slate-700 dark:text-slate-300',
  },
  incomplete: {
    label: '记录不完整',
    className: 'bg-rose-500/12 text-rose-700 dark:text-rose-300',
  },
};

export interface TrackingPanelProps {
  onLocateEvidence?: (ref: WatchEvidenceRef) => boolean;
  onRevokeSelf?: () => void;
  onAddTopic?: (question: string, sourceSegmentId?: string) => void;
  proposedSegmentId?: string | null;
  onClearProposal?: () => void;
  focusTopicRequest?: { topicId: string; seq: number } | null;
}

export function TrackingPanel({
  onLocateEvidence,
  onRevokeSelf,
  onAddTopic,
  proposedSegmentId = null,
  onClearProposal,
  focusTopicRequest = null,
}: TrackingPanelProps) {
  const active = useWatchStore((s) => s.active);
  const revokeIncludeSelf = useWatchStore((s) => s.revokeIncludeSelf);
  const addMidMeetingTopic = useWatchStore((s) => s.addMidMeetingTopic);

  const [filter, setFilter] = useState<WatchFilter>('all');
  const [manualInput, setManualInput] = useState('');
  const [notice, setNotice] = useState('');
  const [highlightedTopicId, setHighlightedTopicId] = useState<string | null>(null);
  const itemRefs = useRef<Record<string, HTMLLIElement | null>>({});
  const lastHandledFocusKeyRef = useRef<string | null>(null);
  const activeWatchId = active?.watchId ?? null;

  useEffect(() => {
    setHighlightedTopicId(null);
    lastHandledFocusKeyRef.current = null;
  }, [activeWatchId]);

  useEffect(() => {
    if (!focusTopicRequest || !active) return;
    const focusKey = `${active.watchId}:${focusTopicRequest.seq}:${focusTopicRequest.topicId}`;
    if (lastHandledFocusKeyRef.current === focusKey) return;
    const targetTopic = active.topics.find((t) => t.topicId === focusTopicRequest.topicId);
    if (!targetTopic) return;
    lastHandledFocusKeyRef.current = focusKey;
    const targetState: WatchProjectionState = active.projections[targetTopic.topicId]?.state ?? 'unseen';
    if (filter !== 'all' && filter !== targetState) {
      setFilter('all');
    }
    setHighlightedTopicId(targetTopic.topicId);
    const focusTarget = () => {
      const el = itemRefs.current[targetTopic.topicId];
      if (el) {
        if (typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ block: 'nearest' });
        }
        el.focus();
      }
    };
    const timer = window.setTimeout(focusTarget, 0);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTopicRequest?.seq, focusTopicRequest?.topicId, active]);

  if (!active) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center p-6 text-center text-xs text-ink-secondary">
        当前没有启用本场关注议题。
      </div>
    );
  }

  const visibleTopics = active.topics.filter((topic) => {
    if (filter === 'all') return true;
    return (active.projections[topic.topicId]?.state ?? 'unseen') === filter;
  });

  function handleLocate(ref: WatchEvidenceRef) {
    if (!onLocateEvidence) return;
    const ok = onLocateEvidence(ref);
    if (!ok) {
      setNotice('原句已变更或不在当前视图，请手动查看转写');
    } else {
      setNotice('');
    }
  }

  function handleAdd() {
    const check = validateTopicQuestion(manualInput);
    if (!check.ok) {
      setNotice(check.message);
      return;
    }
    const res = addMidMeetingTopic({
      question: check.value,
      sourceKind: proposedSegmentId ? 'marked' : 'typed',
      ...(proposedSegmentId ? { sourceSegmentId: proposedSegmentId } : {}),
    });
    if (!res.ok) {
      setNotice(res.message ?? '无法加入本场关注');
      return;
    }
    onAddTopic?.(check.value, proposedSegmentId ?? undefined);
    setManualInput('');
    setNotice(res.message ?? '');
    onClearProposal?.();
  }

  return (
    <div data-testid="w28-tracking-panel" className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pb-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="text-ink-secondary">
          {active.includeSelf ? '已允许我的定稿发言' : '未使用我的发言'}
          {active.paused ? ' · 已暂停' : ''}
        </span>
        {active.includeSelf && (
          <Button
            size="xs"
            variant="ghost"
            onClick={() => {
              if (onRevokeSelf) onRevokeSelf();
              else revokeIncludeSelf();
            }}
          >
            撤销我的发言
          </Button>
        )}
      </div>

      {active.workerError && (
        <p role="alert" className="rounded-lg bg-status-danger/10 px-2.5 py-1.5 text-xs text-status-danger">
          {active.workerError}
        </p>
      )}
      {active.coverageGap && (
        <p role="status" className="rounded-lg bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          记录不完整（{active.gapReason ?? '连接或顺序缺口'}），受影响项不计为「未提及」。
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg bg-subtle px-2.5 py-1.5 text-xs text-ink-secondary">
          {notice}
        </p>
      )}

      {/* Filter pills — counts always reflect FULL topic list */}
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="关注状态筛选">
        {(
          [
            ['all', `全部 ${active.topics.length}`],
            ['clear', `已明确 ${active.counts.clear}`],
            ['review', `待核对 ${active.counts.review}`],
            ['unseen', `未提及 ${active.counts.unseen}`],
            ['incomplete', `记录不完整 ${active.counts.incomplete}`],
          ] as Array<[WatchFilter, string]>
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={filter === key}
            onClick={() => setFilter(key)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
              filter === key
                ? 'bg-brand text-white'
                : 'bg-subtle text-ink-secondary hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <ul className="space-y-2">
        {visibleTopics.map((topic) => {
          const proj = active.projections[topic.topicId];
          const st: WatchProjectionState = proj?.state ?? 'unseen';
          const meta = STATE_META[st];
          const dedupRefs = (proj?.refs ?? []).filter(
            (ref, idx, arr) =>
              arr.findIndex(
                (o) =>
                  o.channel === ref.channel &&
                  o.utterance_id === ref.utterance_id &&
                  o.from16 === ref.from16 &&
                  o.to16 === ref.to16,
              ) === idx,
          );
          return (
            <li
              key={topic.topicId}
              ref={(el) => {
                itemRefs.current[topic.topicId] = el;
              }}
              data-topic-id={topic.topicId}
              data-highlighted={highlightedTopicId === topic.topicId ? 'true' : undefined}
              tabIndex={-1}
              className={`rounded-lg border bg-canvas p-2.5 text-xs outline-none focus:ring-2 focus:ring-brand ${
                highlightedTopicId === topic.topicId ? 'border-brand ring-1 ring-brand/60' : 'border-hairline'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="font-medium text-ink-primary">{topic.question}</span>
                <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${meta.className}`}>
                  {meta.label}
                </span>
              </div>
              {proj?.note && (
                <p className="mt-1 text-[11px] text-ink-muted">{proj.note}</p>
              )}
              {dedupRefs.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {dedupRefs.map((ref) => (
                    <button
                      key={`${ref.channel}-${ref.utterance_id}-${ref.from16}-${ref.to16}`}
                      type="button"
                      onClick={() => handleLocate(ref)}
                      className="rounded border border-border-soft bg-surface px-2 py-0.5 text-[11px] text-brand hover:underline"
                    >
                      关联发言 {ref.utterance_id}
                    </button>
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ul>

      <div className="mt-auto space-y-1.5 border-t border-hairline pt-2">
        {proposedSegmentId && (
          <p className="text-[11px] text-ink-secondary">
            已关联标疑段 {proposedSegmentId}，请亲手输入关注问题（不自动复制原文）：
          </p>
        )}
        <div className="flex items-center gap-1.5">
          <input
            type="text"
            value={manualInput}
            placeholder={`新增关注问题（最多 ${MAX_WATCH_TOPICS} 项）`}
            aria-label="新增本场关注问题"
            onChange={(e) => setManualInput(e.target.value)}
            className="min-w-0 flex-1 rounded-md border border-border-soft bg-canvas px-2 py-1 text-xs text-ink-primary"
          />
          <Button size="xs" variant="outline" onClick={handleAdd}>
            加入
          </Button>
        </div>
      </div>
    </div>
  );
}
