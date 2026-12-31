/**
 * Wave 30 Batch IV cited practice coach UI (`M30-FE-004`).
 *
 * Strictly enforces `planning/ccr/CCR-038/COACH_RULES.md §3`:
 * - Zero LLM calls, zero `localStorage` writes, zero persistent scores or learner profiles.
 * - Selected option and feedback live strictly in ephemeral React component state and reset
 *   immediately on question change, topic/scope change, bookmark removal, reset button, or unmount.
 * - `readonly_no_score` counterexamples (`no_source`, `multiple_answers`, `source_withdrawn`,
 *   `uncertain_or_caution`, `question_only`, `unsupported_template`) disable scoring controls completely.
 * - Decision #27 J4 pause guard: shows `J4_PAUSED_NOTICE` with 0 network/storage/J4 calls.
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { FetchMeetingSegmentsFn, MeetingSegmentsReader, StudySourceUtterance } from './bookmarkAdapter';
import { StudySources } from './StudySources';
import type { LineageLoadedMeeting } from './topicScope';
import { J4_PAUSED_NOTICE, type LineageBuildResult } from '../review/agent/lineage';
import {
  buildStudyQuizCard,
  evaluateQuizAnswer,
  type QuizEvidenceRef,
} from '../review/agent/quiz';

export interface CoachProps {
  selectedMeetings: readonly LineageLoadedMeeting[];
  lineageResult: LineageBuildResult | null;
  topic?: string;
  scopeKey?: string;
  api?: MeetingSegmentsReader | null;
  fetchMeetingSegments?: FetchMeetingSegmentsFn;
  /** Optional controlled study utterance (if omitted, managed by embedded `StudySources`). */
  studyUtterance?: StudySourceUtterance | null;
  requiresExplicitPickPending?: boolean;
  hideStudySources?: boolean;
  onJumpToSource?: (ref: QuizEvidenceRef) => void;
  onVerifySource?: () => Promise<boolean>;
}

function formatOffsetMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export const Coach: React.FC<CoachProps> = ({
  selectedMeetings,
  lineageResult,
  topic = '',
  scopeKey,
  api,
  fetchMeetingSegments,
  studyUtterance,
  requiresExplicitPickPending = false,
  hideStudySources = false,
  onJumpToSource,
  onVerifySource,
}) => {
  const [internalUtterance, setInternalUtterance] = useState<StudySourceUtterance | null>(null);
  const [selectedOption, setSelectedOption] = useState<number | null>(null);
  const [j4Notice, setJ4Notice] = useState<string | null>(null);
  const studyRevision = useRef(0);
  const [checkingKey, setCheckingKey] = useState<string | null>(null);

  const effectiveScopeKey = scopeKey ?? lineageResult?.scopeKey ?? '';
  const activeUtterance = studyUtterance !== undefined ? studyUtterance : internalUtterance;
  const prevScopeRef = useRef(effectiveScopeKey);
  const prevTopicRef = useRef(topic);

  // Immediately clear ephemeral utterance, selection, and notices on scope or topic change.
  useEffect(() => {
    if (prevScopeRef.current !== effectiveScopeKey || prevTopicRef.current !== topic) {
      prevScopeRef.current = effectiveScopeKey;
      prevTopicRef.current = topic;
      studyRevision.current += 1;
      setCheckingKey(null);
      setInternalUtterance(null);
      setSelectedOption(null);
      setJ4Notice(null);
    }
  }, [effectiveScopeKey, topic]);

  const card = useMemo(
    () =>
      buildStudyQuizCard({
        studyUtterance: activeUtterance,
        requiresExplicitPickPending,
        lineageResult,
      }),
    [activeUtterance, requiresExplicitPickPending, lineageResult],
  );

  // Reset ephemeral option/feedback whenever active card changes or component unmounts.
  useEffect(() => {
    setSelectedOption(null);
    setJ4Notice(null);
    return () => {
      setSelectedOption(null);
      setJ4Notice(null);
    };
  }, [card.id]);

  const feedback = useMemo(() => {
    if (selectedOption === null) return null;
    return evaluateQuizAnswer(card, selectedOption);
  }, [card, selectedOption]);

  const handleReset = () => {
    studyRevision.current += 1;
    setCheckingKey(null);
    setSelectedOption(null);
    setJ4Notice(null);
  };

  const handleJ4Attempt = () => {
    // Decision #27 pause guard: zero J4/network/storage calls.
    setJ4Notice(J4_PAUSED_NOTICE);
  };

  return (
    <section
      aria-label="有出处业务复习"
      data-testid="w30-coach"
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-800"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">业务复习（临时内存模式）</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            仅使用本机 3 套受限模板与同源已核证依据，零送模、零历史成绩或画像留存
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="w30-coach-reset-btn"
            onClick={handleReset}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
          >
            换题 / 重置
          </button>
          <button
            type="button"
            data-testid="w30-coach-j4-btn"
            onClick={handleJ4Attempt}
            className="rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-100"
          >
            保存为已确认决定版本
          </button>
        </div>
      </div>

      {j4Notice ? (
        <div
          role="status"
          data-testid="w30-coach-j4-paused-notice"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          {j4Notice}
        </div>
      ) : null}

      {!hideStudySources ? (
        <StudySources
          selectedMeetings={selectedMeetings}
          topic={topic}
          selectedUtteranceKey={checkingKey ?? activeUtterance?.key ?? null}
          api={api ?? undefined}
          fetchMeetingSegments={fetchMeetingSegments}
          onSelectStudyUtterance={async (utt) => {
            const revision = ++studyRevision.current;
            setSelectedOption(null);
            setJ4Notice(null);
            // Keep the pending key under the bookmark subscription while the snapshot is re-read.
            if (utt && onVerifySource) {
              setInternalUtterance(null);
              setCheckingKey(utt.key);
              const verified = await onVerifySource();
              if (revision !== studyRevision.current) return;
              setCheckingKey(null);
              if (!verified) return;
            } else {
              setCheckingKey(null);
            }
            setInternalUtterance(utt);
          }}
        />
      ) : null}

      {card.mode === 'scorable' ? (
        <div
          data-testid="w30-coach-scorable"
          data-template-id={card.templateId ?? ''}
          className="space-y-3 rounded-md border border-sky-200 bg-sky-50/40 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium text-slate-900">{card.title}</span>
            <span className="rounded border border-sky-300 bg-white px-2 py-0.5 text-[11px] text-sky-700">
              唯一核证依据 · 不计入历史得分
            </span>
          </div>
          <p className="text-sm text-slate-800">{card.question}</p>

          <div role="radiogroup" aria-label="练习选项" className="space-y-2">
            {card.options.map((opt, idx) => {
              const checked = selectedOption === idx;
              return (
                <button
                  key={`${card.id}-opt-${idx}`}
                  type="button"
                  role="radio"
                  aria-checked={checked}
                  data-testid={`w30-coach-option-${idx}`}
                  onClick={async () => {
                    const revision = studyRevision.current;
                    if (onVerifySource && !(await onVerifySource())) return;
                    if (revision === studyRevision.current) setSelectedOption(idx);
                  }}
                  className={`block w-full rounded-md border px-3 py-2 text-left text-xs transition ${
                    checked
                      ? 'border-sky-600 bg-sky-100 font-medium text-sky-900'
                      : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {String.fromCharCode(65 + idx)}. {opt}
                </button>
              );
            })}
          </div>

          {feedback ? (
            <div
              role="status"
              data-testid="w30-coach-feedback"
              data-correct={String(feedback.isCorrect)}
              className={`rounded-md border px-3 py-2 text-xs ${
                feedback.isCorrect
                  ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
                  : 'border-amber-300 bg-amber-50 text-amber-900'
              }`}
            >
              <p className="font-semibold">{feedback.heading}</p>
              <p className="mt-1">{feedback.explanation}</p>
            </div>
          ) : null}
        </div>
      ) : (
        <div
          data-testid="w30-coach-readonly"
          data-readonly-reason={card.readonlyReason ?? ''}
          className="space-y-2 rounded-md border border-amber-300 bg-amber-50/70 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium text-amber-950">{card.title}</span>
            <span className="rounded border border-amber-400 bg-white px-2 py-0.5 text-[11px] font-medium text-amber-900">
              只读不判分
            </span>
          </div>
          {card.gapExplanation ? (
            <p data-testid="w30-coach-gap" className="text-xs text-amber-900">
              {card.gapExplanation}
            </p>
          ) : null}
        </div>
      )}

      {card.evidenceRefs.length > 0 ? (
        <div className="space-y-1.5 border-t border-slate-100 pt-2">
          <p className="text-xs font-medium text-slate-700">同源会议依据</p>
          {card.evidenceRefs.map((ref) => (
            <div
              key={`${ref.meeting_id}-${ref.row}-${ref.utterance_id}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700"
            >
              <span className="min-w-0 flex-1 truncate">
                [{ref.meeting_title} · {ref.speaker_name} · {formatOffsetMs(ref.start_ms)}] {ref.text}
              </span>
              {onJumpToSource ? (
                <button
                  type="button"
                  data-testid={`w30-coach-jump-${ref.meeting_id}-${ref.utterance_id}`}
                  onClick={() => onJumpToSource(ref)}
                  className="shrink-0 text-sky-700 hover:underline"
                >
                  回跳原句
                </button>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
};

export default Coach;
