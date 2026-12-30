/**
 * Wave 30 Batch II accessible cross-meeting lineage picker (`PriorPicker`) (M30-FE-001).
 *
 * Strictly enforces:
 * - 1 primary meeting (`主会`) + `0..7` prior meetings (`前序会议`) = `1..8` total.
 * - Duplicate titles are disambiguated with `title · started_at · id`.
 * - Ineligible meetings explicitly display their Chinese exclusion reason.
 * - Live NFKC Unicode code-point topic validation (`1..60` when prior non-empty, `0..60` when empty).
 * - Any selection or topic change immediately triggers atomic invalidation via `onInvalidate`.
 * - Read-only: zero `localStorage` access.
 */

import React, { useMemo } from 'react';
import {
  classifyCandidateMeeting,
  LINEAGE_MAX_PRIOR,
  LINEAGE_MAX_TOPIC_CODE_POINTS,
  normalizeLineageTopic,
  type LineageMeetingChoice,
} from './topicScope';

export interface PriorPickerProps {
  meetings: LineageMeetingChoice[];
  currentMeetingId: string;
  selectedPriorIds: string[];
  topic: string;
  nowMs?: number;
  error?: string | null;
  disabled?: boolean;
  onCurrentMeetingChange: (meetingId: string, offset: number) => void;
  onPriorIdsChange: (priorIds: string[]) => void;
  onTopicChange: (topic: string) => void;
  onInvalidate?: () => void;
  onSubmit: () => void;
}

function formatMeetingLabel(meeting: LineageMeetingChoice, isDuplicateTitle: boolean): string {
  const title = (meeting.title ?? '').trim() || '未命名会议';
  if (isDuplicateTitle) {
    return `${title} · ${meeting.started_at ?? '无时间'} · ${meeting.id}`;
  }
  return `${title}（${meeting.utterance_count} 句）`;
}

export const PriorPicker: React.FC<PriorPickerProps> = ({
  meetings,
  currentMeetingId,
  selectedPriorIds,
  topic,
  nowMs,
  error,
  disabled = false,
  onCurrentMeetingChange,
  onPriorIdsChange,
  onTopicChange,
  onInvalidate,
  onSubmit,
}) => {
  const effectiveNow = nowMs ?? Date.now();

  const duplicateTitles = useMemo(() => {
    const counts = new Map<string, number>();
    for (const m of meetings) {
      const key = (m.title ?? '').trim() || '未命名会议';
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    const dups = new Set<string>();
    for (const [k, count] of counts) {
      if (count > 1) dups.add(k);
    }
    return dups;
  }, [meetings]);

  const currentMeeting = useMemo(
    () => meetings.find((m) => m.id === currentMeetingId) ?? null,
    [meetings, currentMeetingId],
  );

  const primaryClassifications = useMemo(
    () =>
      meetings.map((meeting) => ({
        meeting,
        result: classifyCandidateMeeting(meeting, null, [], effectiveNow),
      })),
    [meetings, effectiveNow],
  );

  const priorClassifications = useMemo(
    () =>
      meetings.map((meeting) => ({
        meeting,
        selected: selectedPriorIds.includes(meeting.id),
        result: classifyCandidateMeeting(meeting, currentMeeting, selectedPriorIds, effectiveNow),
      })),
    [meetings, currentMeeting, selectedPriorIds, effectiveNow],
  );

  const topicCheck = useMemo(() => {
    try {
      const { normalized, codePoints } = normalizeLineageTopic(topic);
      if (selectedPriorIds.length > 0 && codePoints < 1) {
        return {
          valid: false,
          normalized,
          codePoints,
          message: `选择前序会议时必须填写主题关键词（1–${LINEAGE_MAX_TOPIC_CODE_POINTS} 码点）`,
        };
      }
      if (codePoints > LINEAGE_MAX_TOPIC_CODE_POINTS) {
        return {
          valid: false,
          normalized,
          codePoints,
          message: `主题关键词超出上限（${codePoints}/${LINEAGE_MAX_TOPIC_CODE_POINTS} 码点）`,
        };
      }
      return { valid: true, normalized, codePoints, message: null as string | null };
    } catch {
      return {
        valid: false,
        normalized: '',
        codePoints: 0,
        message: '主题关键词包含非法字符',
      };
    }
  }, [topic, selectedPriorIds.length]);

  const currentEligible = Boolean(
    currentMeeting && classifyCandidateMeeting(currentMeeting, null, [], effectiveNow).eligible,
  );
  const allPriorsValid =
    selectedPriorIds.length <= LINEAGE_MAX_PRIOR &&
    new Set(selectedPriorIds).size === selectedPriorIds.length &&
    selectedPriorIds.every((id) => {
      const m = meetings.find((item) => item.id === id);
      if (!m || !currentMeeting) return false;
      return classifyCandidateMeeting(m, currentMeeting, selectedPriorIds, effectiveNow).eligible;
    });

  const canSubmit = !disabled && currentEligible && allPriorsValid && topicCheck.valid;

  const handleCurrentChange = (nextId: string) => {
    const found = meetings.find((m) => m.id === nextId);
    onInvalidate?.();
    onCurrentMeetingChange(nextId, found?.offset ?? 0);
  };

  const handlePriorToggle = (meetingId: string, checked: boolean) => {
    const next = checked
      ? Array.from(new Set([...selectedPriorIds, meetingId]))
      : selectedPriorIds.filter((id) => id !== meetingId);
    onInvalidate?.();
    onPriorIdsChange(next);
  };

  const handleTopicInput = (nextTopic: string) => {
    onInvalidate?.();
    onTopicChange(nextTopic);
  };

  return (
    <section
      aria-label="跨会决策脉络选区"
      className="rounded-xl border border-slate-200 bg-white p-4 text-slate-900 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">选择跨会核查范围</h2>
        <span className="text-xs text-slate-500 dark:text-slate-400">
          1 场主会 + 0–{LINEAGE_MAX_PRIOR} 场前序会（最多 8 场）· 仅限已结束真实会议
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium">主会（1 场）</span>
          <select
            aria-label="主会"
            value={currentMeetingId}
            disabled={disabled}
            onChange={(e) => handleCurrentChange(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          >
            <option value="">请选择已结束真实主会</option>
            {primaryClassifications.map(({ meeting, result }) => {
              const titleKey = (meeting.title ?? '').trim() || '未命名会议';
              const label = formatMeetingLabel(meeting, duplicateTitles.has(titleKey));
              return (
                <option key={meeting.id} value={meeting.id} disabled={!result.eligible}>
                  {result.eligible ? label : `${label} — ${result.reason}`}
                </option>
              );
            })}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-medium">
              主题关键词{selectedPriorIds.length > 0 ? '（必填）' : '（可选）'}
            </span>
            <span
              data-testid="lineage-topic-count"
              className={
                topicCheck.valid
                  ? 'text-slate-500 dark:text-slate-400'
                  : 'text-rose-600 dark:text-rose-400'
              }
            >
              {topicCheck.codePoints}/{LINEAGE_MAX_TOPIC_CODE_POINTS}
            </span>
          </div>
          <input
            type="text"
            aria-label="主题关键词"
            value={topic}
            disabled={disabled}
            placeholder={selectedPriorIds.length > 0 ? '例如：付款时限' : '留空则仅分析主会'}
            onChange={(e) => handleTopicInput(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-600 dark:bg-slate-800"
          />
        </label>
      </div>

      <fieldset className="mt-4" aria-label="前序会议">
        <legend className="mb-2 text-xs font-medium">
          前序会议（已选 {selectedPriorIds.length}/{LINEAGE_MAX_PRIOR}）
        </legend>
        <div className="flex max-h-56 flex-col gap-1.5 overflow-y-auto rounded-lg border border-slate-200 p-2 dark:border-slate-700">
          {meetings.length === 0 ? (
            <p className="text-xs text-slate-500 dark:text-slate-400">暂无可选会议</p>
          ) : (
            priorClassifications.map(({ meeting, selected, result }) => {
              const titleKey = (meeting.title ?? '').trim() || '未命名会议';
              const label = formatMeetingLabel(meeting, duplicateTitles.has(titleKey));
              const inputId = `lineage-prior-${meeting.id}`;
              const isDisabled = disabled || (!selected && !result.eligible);
              return (
                <label
                  key={meeting.id}
                  htmlFor={inputId}
                  className={`flex items-start gap-2 rounded px-2 py-1 text-xs ${
                    isDisabled
                      ? 'text-slate-400 dark:text-slate-500'
                      : 'text-slate-800 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800'
                  }`}
                >
                  <input
                    id={inputId}
                    type="checkbox"
                    checked={selected}
                    disabled={isDisabled}
                    onChange={(e) => handlePriorToggle(meeting.id, e.target.checked)}
                    className="mt-0.5"
                  />
                  <span className="flex-1">
                    <span className="font-medium">{label}</span>
                    {!result.eligible && (
                      <span className="ml-2 text-amber-700 dark:text-amber-400">
                        （不可选：{result.reason}）
                      </span>
                    )}
                  </span>
                </label>
              );
            })
          )}
        </div>
      </fieldset>

      {topicCheck.message && (
        <p role="alert" className="mt-2 text-xs text-rose-600 dark:text-rose-400">
          {topicCheck.message}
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
          加载跨会脉络
        </button>
      </div>
    </section>
  );
};
