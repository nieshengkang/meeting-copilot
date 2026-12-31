/**
 * Wave 30 Batch IV frontend tests for M30-FE-004 (`W30-06-01` .. `W30-06-04`).
 */

import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { LineageCapabilities } from '../src/agent/api';
import type { StudySourceUtterance } from '../src/agent/bookmarkAdapter';
import { Coach } from '../src/agent/Coach';
import { getRegisteredAgentViews } from '../src/agent/registry';
import type { LineageLoadedMeeting } from '../src/agent/topicScope';
import { AgentPrepareWorkspace } from '../src/agent/Workspace';
import { buildCrossMeetingLineage, J4_PAUSED_NOTICE } from '../src/review/agent/lineage';
import { buildStudyQuizCard, evaluateQuizAnswer } from '../src/review/agent/quiz';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  useMeetingStore,
} from '../src/stores/meetingStore';
import type { MeetingSegment, MeetingUtterance } from '../src/types/contract';

const W30_CAP: LineageCapabilities = {
  version: 'w30.1',
  prepare: true,
  watch: true,
  max_topics: 6,
  audit: true,
  audit_max_clauses: 120,
  audit_max_weak_clues: 3,
  lineage: true,
  coach: true,
  lineage_max_meetings: 8,
  lineage_max_slots: 64,
};

function makeUtt(
  meetingId: string,
  utteranceId: string,
  text: string,
  startMs = 1000,
  speaker = '产品负责人',
): MeetingUtterance {
  return {
    utterance_id: utteranceId,
    meeting_id: meetingId,
    speaker_id: 'spk-1',
    speaker_name: speaker,
    speaker_color: '#2563eb',
    channel: 'loopback',
    text,
    start_ms: startMs,
    end_ms: startMs + 2000,
  };
}

function makeLoadedMeeting(
  id: string,
  title: string,
  startedAt: string,
  endedAt: string,
  utterances: MeetingUtterance[],
): LineageLoadedMeeting {
  return {
    meeting: {
      id,
      title,
      started_at: startedAt,
      ended_at: endedAt,
      status: 'ended',
      source_mode: 'live',
      duration_s: 1800,
      speaker_count: 1,
      segment_count: 1,
      utterance_count: utterances.length,
      has_summary: false,
      offset: 0,
    },
    utterances,
    utf16: utterances.reduce((sum, u) => sum + u.text.length, 0),
  };
}

function makeStudyUtt(
  meeting: LineageLoadedMeeting,
  segmentId: string,
  utt: MeetingUtterance,
  row = 0,
): StudySourceUtterance {
  return {
    key: `${meeting.meeting.id}\0${segmentId}\0${utt.utterance_id}`,
    meetingId: meeting.meeting.id,
    meetingTitle: meeting.meeting.title ?? '未命名会议',
    meetingStartedAt: meeting.meeting.started_at ?? null,
    segmentId,
    utteranceId: utt.utterance_id,
    row,
    speakerId: utt.speaker_id,
    speakerName: utt.speaker_name,
    startMs: utt.start_ms,
    endMs: utt.end_ms,
    text: utt.text,
    isMergedSegment: false,
  };
}

function snapshotStorage(): string {
  const keys: string[] = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const k = window.localStorage.key(i);
    if (k !== null) keys.push(k);
  }
  keys.sort();
  return JSON.stringify(keys.map((k) => [k, window.localStorage.getItem(k)]));
}

beforeEach(() => {
  window.localStorage.clear();
  useMeetingStore.setState({ bookmarkedSegmentIds: {} });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('M30-FE-004 Coach, restricted-template quiz, and dual-gate Workspace mount', () => {
  it.each([
    '决定支付回调延迟时先查支付状态。',
    '决定先查支付状态再关单。',
    '决定支付回调延迟时禁止先查支付状态再关单。',
    '决定发起关单后释放锁定库存。',
    '决定关单成功后禁止释放库存。',
  ])('retains the citation without scoring an unsupported sequence: %s', (text) => {
    const u = makeUtt('m1', 'u1', text);
    const m = makeLoadedMeeting('m1', '合成会议', '2026-12-28T10:00:00Z', '2026-12-28T10:30:00Z', [u]);
    const card = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(m, 's1', u),
      lineageResult: buildCrossMeetingLineage({selectedMeetings: [m], currentMeetingId: 'm1', topic: ''}),
    });
    expect(card.mode).toBe('readonly_no_score');
    expect(card.evidenceRefs[0]?.text).toBe(text);
  });

  it('W30-06-01: supports 3 restricted scorable templates with right/wrong same-source feedback and citation jump', () => {
    const uPay = makeUtt('m-28', 'u-pay', '决定支付回调延迟时先查支付状态再关单。', 1000);
    const uInv = makeUtt('m-28', 'u-inv', '决定关单成功后释放锁定库存。', 2000);
    const uScope = makeUtt('m-28', 'u-scope', '本次秒杀订单付款时限定为 15 分钟。', 3000);

    const meeting = makeLoadedMeeting(
      'm-28',
      '12月28日秒杀评审',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [uPay, uInv, uScope],
    );
    const lineage = buildCrossMeetingLineage({
      selectedMeetings: [meeting],
      topic: '',
      currentMeetingId: 'm-28',
    });

    const payCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(meeting, 'seg-pay', uPay, 0),
      lineageResult: lineage,
    });
    const invCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(meeting, 'seg-inv', uInv, 1),
      lineageResult: lineage,
    });
    const scopeCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(meeting, 'seg-scope', uScope, 2),
      lineageResult: lineage,
    });

    expect(payCard.mode).toBe('scorable');
    expect(payCard.templateId).toBe('payment_callback');
    expect(payCard.evidenceRefs[0]?.utterance_id).toBe('u-pay');

    expect(invCard.mode).toBe('scorable');
    expect(invCard.templateId).toBe('inventory_lock');
    expect(invCard.evidenceRefs[0]?.utterance_id).toBe('u-inv');

    expect(scopeCard.mode).toBe('scorable');
    expect(scopeCard.templateId).toBe('scope_applicability');
    expect(scopeCard.evidenceRefs[0]?.utterance_id).toBe('u-scope');

    // Wrong option triggers "再看看会议依据" with same-source explanation.
    const wrongFb = evaluateQuizAnswer(payCard, 1);
    expect(wrongFb.scored).toBe(true);
    expect(wrongFb.isCorrect).toBe(false);
    expect(wrongFb.heading).toBe('再看看会议依据');
    expect(wrongFb.explanation).toContain('先查支付状态再关单');

    // UI interaction test for wrong -> right -> citation jump.
    const onJump = vi.fn();
    render(
      <Coach
        selectedMeetings={[meeting]}
        lineageResult={lineage}
        studyUtterance={makeStudyUtt(meeting, 'seg-pay', uPay, 0)}
        hideStudySources
        onJumpToSource={onJump}
      />,
    );

    expect(screen.getByTestId('w30-coach-scorable')).toBeTruthy();
    fireEvent.click(screen.getByTestId('w30-coach-option-1'));
    expect(screen.getByTestId('w30-coach-feedback').textContent).toContain('再看看会议依据');

    fireEvent.click(screen.getByTestId('w30-coach-option-0'));
    expect(screen.getByTestId('w30-coach-feedback').getAttribute('data-correct')).toBe('true');

    fireEvent.click(screen.getByTestId('w30-coach-jump-m-28-u-pay'));
    expect(onJump).toHaveBeenCalledTimes(1);
    expect(onJump.mock.calls[0]?.[0]?.meeting_id).toBe('m-28');
    expect(onJump.mock.calls[0]?.[0]?.utterance_id).toBe('u-pay');
  });

  it('W30-06-02: dual-gate mounts history-line/coach tabs with keyboard ArrowRight/Escape; disabled build hides both with 0 W30 requests', async () => {
    const meeting = makeLoadedMeeting(
      'm-28',
      '12月28日秒杀评审',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [makeUtt('m-28', 'u-1', '本次秒杀订单付款时限定为 15 分钟。', 1000)],
    );

    // Dual-gate disabled (default / non-W30): hides history-line & coach, 0 W30 requests.
    expect(
      getRegisteredAgentViews(W30_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: false,
      }),
    ).toEqual(['prepare', 'audit']);

    const fetchSegmentsSpy = vi.fn(async (): Promise<MeetingSegment[]> => []);
    const onClose = vi.fn();
    const triggerRef = createRef<HTMLButtonElement>();

    const { rerender } = render(
      <div>
        <button ref={triggerRef} type="button">
          打开工作区
        </button>
        <AgentPrepareWorkspace
          capabilities={W30_CAP}
          triggerRef={triggerRef}
          onClose={onClose}
          agentBuildEnabled
          auditBuildEnabled
          lineageBuildEnabled={false}
          w30Props={{
            loadedMeetings: [meeting],
            fetchMeetingSegments: fetchSegmentsSpy,
          }}
        />
      </div>,
    );

    expect(screen.queryByTestId('agent-tab-history-line')).toBeNull();
    expect(screen.queryByTestId('agent-tab-coach')).toBeNull();
    expect(fetchSegmentsSpy).not.toHaveBeenCalled();

    // Dual-gate enabled: mounts both tabs, supports keyboard navigation & Escape focus restore.
    expect(
      getRegisteredAgentViews(W30_CAP, {
        agentBuildEnabled: true,
        auditBuildEnabled: true,
        lineageBuildEnabled: true,
      }),
    ).toEqual(['prepare', 'audit', 'history-line', 'coach']);

    rerender(
      <div>
        <button ref={triggerRef} type="button">
          打开工作区
        </button>
        <AgentPrepareWorkspace
          capabilities={W30_CAP}
          triggerRef={triggerRef}
          onClose={onClose}
          agentBuildEnabled
          auditBuildEnabled
          lineageBuildEnabled
          w30Props={{
            meetings: [meeting.meeting],
            loadedMeetings: [meeting],
            initialCurrentMeetingId: 'm-28',
            initialTopic: '秒杀',
            fetchMeetingSegments: fetchSegmentsSpy,
          }}
        />
      </div>,
    );

    const prepareTab = screen.getByTestId('agent-tab-prepare');
    const historyTab = screen.getByTestId('agent-tab-history-line');
    const coachTab = screen.getByTestId('agent-tab-coach');
    expect(historyTab).toBeTruthy();
    expect(coachTab).toBeTruthy();

    prepareTab.focus();
    fireEvent.keyDown(prepareTab, { key: 'ArrowRight' }); // -> audit
    fireEvent.keyDown(screen.getByTestId('agent-tab-audit'), { key: 'ArrowRight' }); // -> history-line
    expect(screen.getByTestId('w30-workspace-history-line')).toBeTruthy();
    fireEvent.keyDown(historyTab, { key: 'ArrowRight' }); // -> coach
    expect(screen.getByTestId('w30-workspace-coach')).toBeTruthy();
    fireEvent.keyDown(coachTab, { key: 'ArrowLeft' }); // -> history-line
    expect(screen.getByTestId('w30-workspace-history-line')).toBeTruthy();
    fireEvent.keyDown(historyTab, { key: 'Home' }); // -> prepare
    expect(document.activeElement).toBe(prepareTab);
    fireEvent.keyDown(prepareTab, { key: 'End' }); // -> coach
    expect(document.activeElement).toBe(coachTab);
    expect(screen.getByTestId('w30-workspace-coach')).toBeTruthy();

    // Escape closes workspace and restores focus to trigger button.
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(triggerRef.current);
  });

  it('W30-06-03: enforces readonly_no_score for no_source, multiple_answers, source_withdrawn, uncertain/caution, and question_only', () => {
    const m21 = makeLoadedMeeting(
      'm-21',
      '12月21日评审',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-21', 'u-wd', '提议全量订单付款时限 15 分钟。', 1000),
        makeUtt('m-21', 'u-col-a', '决定订单付款时限为 30 分钟。', 2000),
        makeUtt('m-21', 'u-col-b', '决定秒杀订单付款时限为 15 分钟。', 3000),
        makeUtt('m-21', 'u-q', '秒杀库存锁定是否要延迟释放？', 4000),
        makeUtt('m-21', 'u-prop', '建议付款时限设为 20 分钟。', 5000),
      ],
    );
    const m22 = makeLoadedMeeting(
      'm-22',
      '12月22日复核',
      '2026-12-22T10:00:00.000Z',
      '2026-12-22T10:30:00.000Z',
      [makeUtt('m-22', 'u-22', '撤回上述提议。', 1000)],
    );
    const lineage = buildCrossMeetingLineage({
      selectedMeetings: [m21, m22],
      topic: '',
      currentMeetingId: 'm-22',
    });

    // 1) no_source
    const noSrc = buildStudyQuizCard({ studyUtterance: null, lineageResult: lineage });
    expect(noSrc.mode).toBe('readonly_no_score');
    expect(noSrc.readonlyReason).toBe('no_source');

    // 2) multiple_answers (same-name unqualified + scoped collision)
    const multi = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(m21, 'seg-a', m21.utterances[1]!, 1),
      lineageResult: lineage,
    });
    expect(multi.mode).toBe('readonly_no_score');
    expect(multi.readonlyReason).toBe('multiple_answers');

    // 3) source_withdrawn (isolated single-proposal lifecycle so anaphoric withdrawal is unambiguous)
    const m21Wd = makeLoadedMeeting(
      'm-21-wd',
      '12月21日单一提议会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [makeUtt('m-21-wd', 'u-wd-only', '提议全量订单付款时限 15 分钟。', 1000)],
    );
    const m22Wd = makeLoadedMeeting(
      'm-22-wd',
      '12月22日撤回会',
      '2026-12-22T10:00:00.000Z',
      '2026-12-22T10:30:00.000Z',
      [makeUtt('m-22-wd', 'u-22-wd', '撤回上述提议。', 1000)],
    );
    const withdrawnLineage = buildCrossMeetingLineage({
      selectedMeetings: [m21Wd, m22Wd],
      topic: '',
      currentMeetingId: 'm-22-wd',
    });
    const withdrawn = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(m21Wd, 'seg-wd', m21Wd.utterances[0]!, 0),
      lineageResult: withdrawnLineage,
    });
    expect(withdrawn.mode).toBe('readonly_no_score');
    expect(withdrawn.readonlyReason).toBe('source_withdrawn');

    // 4) question_only
    const qonly = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(m21, 'seg-q', m21.utterances[3]!, 3),
      lineageResult: lineage,
    });
    expect(qonly.mode).toBe('readonly_no_score');
    expect(qonly.readonlyReason).toBe('question_only');

    // 5) uncertain_or_caution (proposal without confirmation)
    const uncertain = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(m21, 'seg-prop', m21.utterances[4]!, 4),
      lineageResult: lineage,
    });
    expect(uncertain.mode).toBe('readonly_no_score');
    expect(uncertain.readonlyReason).toBe('uncertain_or_caution');

    // UI renders NO option buttons and shows "只读不判分".
    render(
      <Coach
        selectedMeetings={[m21Wd, m22Wd]}
        lineageResult={withdrawnLineage}
        studyUtterance={makeStudyUtt(m21Wd, 'seg-wd', m21Wd.utterances[0]!, 0)}
        hideStudySources
      />,
    );
    expect(screen.getByTestId('w30-coach-readonly').getAttribute('data-readonly-reason')).toBe(
      'source_withdrawn',
    );
    expect(screen.queryByTestId('w30-coach-option-0')).toBeNull();
    expect(screen.getByTestId('w30-coach-readonly').textContent).toContain('只读不判分');
  });

  it('Final review regressions: directMatches[1] caution guard, polarity guards, unsupported_template, and single-source scorableRefs', () => {
    const uPayInv = makeUtt('m-pol', 'u-pay-inv', '决定支付回调延迟时不查支付状态直接关单。', 1000);
    const uInvInv = makeUtt('m-pol', 'u-inv-inv', '决定订单取消前提前释放锁定库存。', 2000);
    const uOther = makeUtt('m-pol', 'u-other', '决定周报截止时间为周五下午。', 3000);
    const mPol = makeLoadedMeeting(
      'm-pol',
      '极性与边界会',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [uPayInv, uInvInv, uOther],
    );
    const polLineage = buildCrossMeetingLineage({
      selectedMeetings: [mPol],
      topic: '',
      currentMeetingId: 'm-pol',
    });

    // Reversed polarity utterances MUST downgrade to readonly_no_score instead of scoring opposite rule.
    const payInvCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(mPol, 'seg-1', uPayInv, 0),
      lineageResult: polLineage,
    });
    expect(payInvCard.mode).toBe('readonly_no_score');
    expect(payInvCard.readonlyReason).toBe('uncertain_or_caution');

    const invInvCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(mPol, 'seg-2', uInvInv, 1),
      lineageResult: polLineage,
    });
    expect(invInvCard.mode).toBe('readonly_no_score');
    expect(invInvCard.readonlyReason).toBe('uncertain_or_caution');

    // Active verified rule outside the 3 restricted templates -> unsupported_template readonly.
    const otherCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(mPol, 'seg-3', uOther, 2),
      lineageResult: polLineage,
    });
    expect(otherCard.mode).toBe('readonly_no_score');
    expect(otherCard.readonlyReason).toBe('unsupported_template');

    // Multi-entry directMatches where [0] is clean and [1] carries caution/unverified premise MUST stay readonly.
    const uClean = makeUtt('m-pol', 'u-clean', '决定支付回调延迟时先查支付状态再关单。', 4000);
    const synthLineage = {
      ...polLineage,
      allStageAEntries: [
        {
          id: 'e-clean',
          slot: 1,
          subjectKey: '支付回调',
          scopeQualifier: '',
          valueText: '先查后关',
          summary: 'ok',
          status: 'active' as const,
          state: 'current' as const,
          caution: null,
          questionOnly: false,
          hasUnverifiedPremise: false,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: false,
          endedBy: null,
          citations: [
            {
              meeting_id: 'm-pol',
              meeting_title: '极性与边界会',
              row: 0,
              utterance_id: 'u-clean',
              speaker_name: '产品负责人',
              start_ms: 4000,
              end_ms: 6000,
              started_at: '2026-12-28T10:00:00.000Z',
              abs_time_ms: Date.parse('2026-12-28T10:00:04.000Z'),
              text: uClean.text,
            },
          ],
          events: [],
        },
        {
          id: 'e-caution',
          slot: 2,
          subjectKey: '支付回调',
          scopeQualifier: '',
          valueText: '先查后关',
          summary: 'caution',
          status: 'ambiguous' as const,
          state: 'uncertain' as const,
          caution: '同刻存在多条补充限定句',
          questionOnly: false,
          hasUnverifiedPremise: true,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: true,
          endedBy: null,
          citations: [
            {
              meeting_id: 'm-pol',
              meeting_title: '极性与边界会',
              row: 0,
              utterance_id: 'u-clean',
              speaker_name: '产品负责人',
              start_ms: 4000,
              end_ms: 6000,
              started_at: '2026-12-28T10:00:00.000Z',
              abs_time_ms: Date.parse('2026-12-28T10:00:04.000Z'),
              text: uClean.text,
            },
          ],
          events: [],
        },
      ],
    };
    const multiGuardCard = buildStudyQuizCard({
      studyUtterance: makeStudyUtt(mPol, 'seg-c', uClean, 0),
      lineageResult: synthLineage,
    });
    expect(multiGuardCard.mode).toBe('readonly_no_score');
    expect(multiGuardCard.readonlyReason).toBe('uncertain_or_caution');
  });

  it('W30-06-04: resets ephemeral state on reset/topic/bookmark removal, pauses J4 with 0 calls, and keeps localStorage byte-for-byte identical', async () => {
    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({ 'seg-1': true }));
    window.localStorage.setItem('existing.pref', 'unchanged');
    const before = snapshotStorage();

    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');
    const removeItemSpy = vi.spyOn(Storage.prototype, 'removeItem');
    const clearSpy = vi.spyOn(Storage.prototype, 'clear');
    const fetchSpy = vi.spyOn(globalThis, 'fetch');

    useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });

    const uPay = makeUtt('m-28', 'u-pay', '决定支付回调延迟时先查支付状态再关单。', 1000);
    const meeting = makeLoadedMeeting(
      'm-28',
      '12月28日秒杀评审',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [uPay],
    );
    const lineage = buildCrossMeetingLineage({
      selectedMeetings: [meeting],
      topic: '支付回调',
      currentMeetingId: 'm-28',
    });
    const fetchSegments = vi.fn(async (): Promise<MeetingSegment[]> => [
      {
        segment_id: 'seg-1',
        meeting_id: 'm-28',
        seq_num: 1,
        speaker_id: 'spk-1',
        speaker_name: '产品负责人',
        speaker_color: '#2563eb',
        start_ms: 1000,
        end_ms: 3000,
        raw_text: uPay.text,
        utterance_ids: ['u-pay'],
        is_merged: false,
        status: 'done',
        explanation: null,
      },
    ]);

    const { rerender, unmount } = render(
      <Coach
        selectedMeetings={[meeting]}
        lineageResult={lineage}
        topic="支付回调"
        fetchMeetingSegments={fetchSegments}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-28-seg-1-u-pay')).toBeTruthy();
    });
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-28-seg-1-u-pay'));
    fireEvent.click(screen.getByTestId('w30-coach-option-0'));
    expect(screen.getByTestId('w30-coach-feedback')).toBeTruthy();

    // Reset button clears ephemeral selection & feedback.
    fireEvent.click(screen.getByTestId('w30-coach-reset-btn'));
    expect(screen.queryByTestId('w30-coach-feedback')).toBeNull();

    // J4 button shows pause notice with zero calls.
    fireEvent.click(screen.getByTestId('w30-coach-j4-btn'));
    expect(screen.getByTestId('w30-coach-j4-paused-notice').textContent).toBe(J4_PAUSED_NOTICE);

    // Removing bookmark immediately clears quiz card back to readonly `no_source`.
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: {} });
    });
    await waitFor(() => {
      expect(screen.getByTestId('w30-coach-readonly').getAttribute('data-readonly-reason')).toBe(
        'no_source',
      );
    });

    // Topic switch clears J4 notice as well.
    rerender(
      <Coach
        selectedMeetings={[meeting]}
        lineageResult={lineage}
        topic="库存锁定"
        fetchMeetingSegments={fetchSegments}
      />,
    );
    expect(screen.queryByTestId('w30-coach-j4-paused-notice')).toBeNull();

    unmount();

    expect(setItemSpy).not.toHaveBeenCalled();
    expect(removeItemSpy).not.toHaveBeenCalled();
    expect(clearSpy).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(snapshotStorage()).toBe(before);
    expect(window.localStorage.getItem('quiz_score')).toBeNull();
    expect(window.localStorage.getItem('learning_profile')).toBeNull();
  });
});
