/**
 * Wave 30 Batch III frontend tests for M30-FE-002 (`W30-04-01` .. `W30-04-04`).
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { extractValidatedCandidateSlots } from '../src/agent/api';
import { Timeline } from '../src/agent/Timeline';
import type { LineageLoadedMeeting } from '../src/agent/topicScope';
import {
  buildCrossMeetingLineage,
  createLineageSessionGuard,
  deriveLineageScopeKey,
  encodeLineageSpeechId,
  J4_PAUSED_NOTICE,
  type LineageCatalogMeetingRef,
} from '../src/review/agent/lineage';
import type { MeetingUtterance } from '../src/types/contract';

afterEach(() => {
  cleanup();
});

function makeUtt(
  meetingId: string,
  utteranceId: string,
  text: string,
  startMs = 0,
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
  offset = 0,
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
      offset,
    },
    utterances,
    utf16: utterances.reduce((sum, u) => sum + u.text.length, 0),
  };
}

function permutations<T>(arr: readonly T[]): T[][] {
  if (arr.length <= 1) return [[...arr]];
  const out: T[][] = [];
  for (let i = 0; i < arr.length; i += 1) {
    const head = arr[i]!;
    const rest = [...arr.slice(0, i), ...arr.slice(i + 1)];
    for (const tail of permutations(rest)) {
      out.push([head, ...tail]);
    }
  }
  return out;
}

describe('M30-FE-002 cross-meeting decision lineage engine and Timeline', () => {
  it.each<[string, string, string | undefined]>([
    ['撤回普通订单付款时限15分钟。', 'current', 'uncertain'],
    ['普通订单付款时限从15分钟改为10分钟。', 'current', 'uncertain'],
    ['决定普通订单付款时限从15分钟改为10分钟。', 'current', 'uncertain'],
    ['普通订单付款时限从30分钟改为10分钟。', 'superseded', 'current'],
    ['撤回普通订单付款时限30分钟。', 'withdrawn', undefined],
  ])('binds an explicit predecessor by value in %s', (text, oldState, newState) => {
    const m = makeLoadedMeeting('m1', '合成会议', '2026-12-28T10:00:00Z', '2026-12-28T10:30:00Z', [
      makeUtt('m1', 'u1', '决定普通订单付款时限为30 分钟。', 1000),
      makeUtt('m1', 'u2', text, 2000),
    ]);
    const {entries} = buildCrossMeetingLineage({selectedMeetings: [m], topic: '', currentMeetingId: 'm1'});
    expect(entries[0]?.state).toBe(oldState);
    expect(entries[1]?.state).toBe(newState);
    if (newState === 'uncertain') {
      expect(entries[1]?.caution).toContain('前驱');
      expect(entries[0]?.citations.map((c) => c.utterance_id)).toEqual(['u1']);
    }
  });

  it('W30-04-01: 6 selection orders x 2 broad/narrow topics keep Dec 21 withdrawn and only Dec 28 active', () => {
    const m21 = makeLoadedMeeting(
      'm-20261221',
      '12月21日订单评审',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [makeUtt('m-20261221', 'u21-1', '提议全量订单付款时限 15 分钟。', 1000)],
    );
    const m22 = makeLoadedMeeting(
      'm-20261222',
      '12月22日复核会',
      '2026-12-22T10:00:00.000Z',
      '2026-12-22T10:30:00.000Z',
      [makeUtt('m-20261222', 'u22-1', '撤回上述方案。', 1000)],
    );
    const m28 = makeLoadedMeeting(
      'm-20261228',
      '12月28日秒杀评审',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [makeUtt('m-20261228', 'u28-1', '本次秒杀订单付款时限定为 15 分钟。', 1000)],
    );

    const allOrders = permutations([m21, m22, m28]);
    expect(allOrders).toHaveLength(6);

    const topics = ['付款时限', '15分钟', '秒杀'];
    const signaturesByTopic = new Map<string, string[]>();

    for (const topic of topics) {
      const sigs: string[] = [];
      for (const order of allOrders) {
        const res = buildCrossMeetingLineage({
          selectedMeetings: order,
          topic,
          currentMeetingId: 'm-20261228',
        });

        // Validate candidate items match strict backend w30.1 schema and 1:1 slot alignment (#7).
        expect(() => extractValidatedCandidateSlots('lineage', res.candidates)).not.toThrow();
        expect(res.candidates.map((c) => c.slot)).toEqual(res.entries.map((e) => e.slot));

        const activeEntries = res.entries.filter((e) => e.status === 'active');
        const withdrawnEntries = res.entries.filter((e) => e.status === 'withdrawn');

        expect(activeEntries).toHaveLength(1);
        expect(activeEntries[0]!.scopeQualifier).toBe('本次秒杀');
        expect(activeEntries[0]!.state).toBe('current');

        if (topic === '秒杀') {
          // Narrow keyword excluding Dec 21/22 must NEVER resurrect Dec 21 as active.
          expect(res.entries.some((e) => e.scopeQualifier === '全量' && e.status === 'active')).toBe(
            false,
          );
        } else {
          expect(withdrawnEntries).toHaveLength(1);
          expect(withdrawnEntries[0]!.scopeQualifier).toBe('全量');
          expect(withdrawnEntries[0]!.state).toBe('withdrawn');
          expect(withdrawnEntries[0]!.endedBy?.meeting_id).toBe('m-20261222');
          expect(withdrawnEntries[0]!.endedBy?.utterance_id).toBe('u22-1');
          expect(withdrawnEntries[0]!.citations.map((c) => c.utterance_id)).toEqual([
            'u21-1',
            'u22-1',
          ]);
        }

        sigs.push(
          JSON.stringify(
            res.entries.map((e) => ({
              slot: e.slot,
              subjectKey: e.subjectKey,
              scopeQualifier: e.scopeQualifier,
              status: e.status,
              state: e.state,
              refs: e.citations.map((c) => [c.meeting_id, c.row, c.utterance_id]),
            })),
          ),
        );
      }
      signaturesByTopic.set(topic, sigs);
      // All 6 permutations for each topic MUST be byte-for-byte identical.
      expect(new Set(sigs).size).toBe(1);
    }

    // Broad and narrow topic keywords also match identically here.
    expect(signaturesByTopic.get('付款时限')![0]).toBe(signaturesByTopic.get('15分钟')![0]);
  });

  it('B-2 regression: zero-padded Speech.id sorts row 9 before row 10 at tied ms and unwraps real IDs', () => {
    const id9 = encodeLineageSpeechId('m-1', 9, 'utt-nine');
    const id10 = encodeLineageSpeechId('m-1', 10, 'utt-ten');
    expect(id9 < id10).toBe(true);

    const utterances: MeetingUtterance[] = [];
    for (let i = 0; i < 11; i += 1) {
      if (i === 9) {
        utterances.push(makeUtt('m-1', 'utt-nine', '决定全量订单付款时限为 20 分钟。', 5000));
      } else if (i === 10) {
        utterances.push(makeUtt('m-1', 'utt-ten', '全量订单付款时限改为 15 分钟。', 5000));
      } else {
        utterances.push(makeUtt('m-1', `utt-${i}`, '背景讨论。', 1000 + i));
      }
    }

    const meeting = makeLoadedMeeting(
      'm-1',
      '同刻行号测试会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      utterances,
    );
    const res = buildCrossMeetingLineage({ selectedMeetings: [meeting], topic: '' });

    // Every citation must be unwrapped to real utterance_id & exact row index.
    for (const c of res.entries.flatMap((e) => e.citations)) {
      expect(c.utterance_id.startsWith('[')).toBe(false);
    }

    // Zero-padded Speech.id ensures row 9 strictly precedes row 10 at tied startMs (never '10' < '9').
    expect(res.entries).toHaveLength(2);
    expect(res.entries[0]!.events[0]?.utterance_id).toBe('utt-nine');
    expect(res.entries[0]!.events[0]?.row).toBe(9);
    expect(res.entries[1]!.events[0]?.utterance_id).toBe('utt-ten');
    expect(res.entries[1]!.events[0]?.row).toBe(10);
    // Same-instant assertions on the same subject/scope remain safely flagged conflict (peers.size > 1)
    // and carry clean conflict caution without misleading `missingBase` wording (#11).
    expect(res.entries.every((e) => e.status === 'conflict')).toBe(true);
    expect(res.entries.every((e) => e.caution?.includes('同刻发言'))).toBe(true);
    expect(res.entries.every((e) => !e.caution?.includes('缺少被修改的在先决定'))).toBe(true);

    // When timestamps strictly advance (5000ms -> 6000ms), row 9 transitions cleanly to superseded.
    const orderedUtts = utterances.map((u) =>
      u.utterance_id === 'utt-ten' ? { ...u, start_ms: 6000, end_ms: 8000 } : u,
    );
    const orderedRes = buildCrossMeetingLineage({
      selectedMeetings: [
        makeLoadedMeeting(
          'm-1',
          '同会顺序更正测试会',
          '2026-12-21T10:00:00.000Z',
          '2026-12-21T10:30:00.000Z',
          orderedUtts,
        ),
      ],
      topic: '',
    });
    const superseded = orderedRes.entries.find((e) => e.status === 'superseded');
    const active = orderedRes.entries.find((e) => e.status === 'active');
    expect(superseded?.citations[0]?.utterance_id).toBe('utt-nine');
    expect(superseded?.citations[0]?.row).toBe(9);
    expect(superseded?.endedBy?.utterance_id).toBe('utt-ten');
    expect(superseded?.endedBy?.row).toBe(10);
    expect(active?.endedBy).toBeNull();
  });

  it('B-2 regression: >=2 detached qualifiers in same (time, meetingId) group stay ambiguous with caution', () => {
    const meeting = makeLoadedMeeting(
      'm-det',
      '多限定句测试会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-det', 'u-1', '决定普通订单付款时限为 30 分钟。', 2000),
        makeUtt('m-det', 'u-2', '仅限新客', 2000),
        makeUtt('m-det', 'u-3', '审批未通过', 2000),
      ],
    );

    const res = buildCrossMeetingLineage({ selectedMeetings: [meeting], topic: '' });
    expect(res.entries).toHaveLength(1);
    const entry = res.entries[0]!;
    expect(entry.multiDetachedAmbiguous).toBe(true);
    expect(entry.status).toBe('ambiguous');
    expect(entry.state).toBe('uncertain');
    expect(entry.caution).toContain('多条补充限定');
    expect(entry.citations.map((c) => c.utterance_id)).toEqual(['u-1', 'u-2', 'u-3']);
  });

  it('W30-04-02: narrow topic never resurrects withdrawn proposal and omitted middle meeting is disclosed without fabrication', () => {
    const m21 = makeLoadedMeeting(
      'm-20261221',
      '12月21日订单评审',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [makeUtt('m-20261221', 'u21-1', '提议全量订单付款时限 15 分钟。', 1000)],
    );
    const m22 = makeLoadedMeeting(
      'm-20261222',
      '12月22日复核会',
      '2026-12-22T10:00:00.000Z',
      '2026-12-22T10:30:00.000Z',
      [makeUtt('m-20261222', 'u22-1', '撤回上述方案。', 1000)],
    );
    const m28 = makeLoadedMeeting(
      'm-20261228',
      '12月28日秒杀评审',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [makeUtt('m-20261228', 'u28-1', '本次秒杀订单付款时限定为 15 分钟。', 1000)],
    );

    // Narrow to "秒杀" (absent from Dec 22 withdrawal sentence) — Dec 21 MUST NOT resurrect as active.
    const narrowRes = buildCrossMeetingLineage({
      selectedMeetings: [m21, m22, m28],
      topic: '秒杀',
    });
    expect(narrowRes.entries.filter((e) => e.status === 'active').map((e) => e.scopeQualifier)).toEqual([
      '本次秒杀',
    ]);
    expect(narrowRes.entries.some((e) => e.scopeQualifier === '全量' && e.status === 'active')).toBe(
      false,
    );

    // Omit Dec 22 while providing it in catalogMeetings.
    const catalog: LineageCatalogMeetingRef[] = [
      { id: m21.meeting.id, started_at: m21.meeting.started_at, status: 'ended', source_mode: 'live', utterance_count: 1 },
      { id: m22.meeting.id, started_at: m22.meeting.started_at, status: 'ended', source_mode: 'live', utterance_count: 1 },
      { id: m28.meeting.id, started_at: m28.meeting.started_at, status: 'ended', source_mode: 'live', utterance_count: 1 },
    ];
    const omittedRes = buildCrossMeetingLineage({
      selectedMeetings: [m21, m28],
      topic: '付款时限',
      catalogMeetings: catalog,
    });

    expect(omittedRes.middleMeetingsOmitted).toBe(true);
    expect(omittedRes.omittedMiddleCount).toBe(1);
    expect(omittedRes.omittedMiddleMeetingIds).toEqual(['m-20261222']);
    expect(omittedRes.selectionDisclosure).toContain('中间 1 场会议未纳入核查');
    // Must NEVER fabricate Dec 22 withdrawal evidence!
    const allCitationMeetingIds = new Set(
      omittedRes.entries.flatMap((e) => e.citations.map((c) => c.meeting_id)),
    );
    expect(allCitationMeetingIds.has('m-20261222')).toBe(false);

    render(<Timeline result={omittedRes} />);
    expect(screen.getByTestId('w30-timeline-disclosure').textContent).toContain(
      '中间 1 场会议未纳入核查',
    );
  });

  it('W30-04-03: isolates distinct (subject_key, scope_qualifier), flags unqualified same-name collisions, and marks same-instant conflicts', () => {
    // 1) Distinct non-empty qualifiers stay strictly isolated without overwriting.
    const distinctMeeting = makeLoadedMeeting(
      'm-scope',
      '作用域隔离会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-scope', 'u-norm', '决定普通订单付款时限为 30 分钟。', 1000),
        makeUtt('m-scope', 'u-flash', '决定本次秒杀订单付款时限为 15 分钟。', 2000),
      ],
    );
    const distinctRes = buildCrossMeetingLineage({ selectedMeetings: [distinctMeeting], topic: '' });
    expect(distinctRes.entries).toHaveLength(2);
    expect(distinctRes.entries.every((e) => e.status === 'active')).toBe(true);
    expect(distinctRes.entries.every((e) => e.hasDistinctScopeSiblings)).toBe(true);
    expect(distinctRes.entries.find((e) => e.scopeQualifier === '普通')?.valueText).toBe('30 分钟');
    expect(distinctRes.entries.find((e) => e.scopeQualifier === '本次秒杀')?.valueText).toBe('15 分钟');

    // 2) Same-name unqualified + scoped collision sets sameNameDistinctObject=true & ambiguous.
    const collisionMeeting = makeLoadedMeeting(
      'm-col',
      '同名冲突会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-col', 'u-unqual', '决定订单付款时限为 30 分钟。', 1000),
        makeUtt('m-col', 'u-scoped', '决定秒杀订单付款时限为 15 分钟。', 2000),
      ],
    );
    const colRes = buildCrossMeetingLineage({ selectedMeetings: [collisionMeeting], topic: '' });
    expect(colRes.entries).toHaveLength(2);
    expect(colRes.entries.every((e) => e.sameNameDistinctObject)).toBe(true);
    expect(colRes.entries.every((e) => e.status === 'ambiguous')).toBe(true);
    expect(colRes.entries.every((e) => e.state === 'uncertain')).toBe(true);

    // 3) Same-instant conflict (peers.size > 1).
    const conflictMeeting = makeLoadedMeeting(
      'm-conf',
      '同刻冲突会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-conf', 'u-a', '决定普通订单付款时限为 15 分钟。', 3000, '张三'),
        makeUtt('m-conf', 'u-b', '决定普通订单付款时限为 30 分钟。', 3000, '李四'),
      ],
    );
    const confRes = buildCrossMeetingLineage({ selectedMeetings: [conflictMeeting], topic: '' });
    expect(confRes.entries.length).toBeGreaterThanOrEqual(2);
    expect(confRes.entries.every((e) => e.status === 'conflict')).toBe(true);
    expect(confRes.entries.every((e) => e.caution?.includes('同刻发言'))).toBe(true);
  });

  it('W30-04-04: reply-only/missing predecessor stays pending, scope switches invalidate atomically, and J4 save is paused with 0 writes', () => {
    // 1) Missing predecessor and reply-only remain ambiguous/pending.
    const orphanMeeting = makeLoadedMeeting(
      'm-orphan',
      '缺失前驱会',
      '2026-12-28T10:00:00.000Z',
      '2026-12-28T10:30:00.000Z',
      [
        makeUtt('m-orphan', 'u-chg', '付款时限改成 20 分钟。', 1000),
        makeUtt('m-orphan', 'u-rep', '同意，按这个走。', 2000),
      ],
    );
    const orphanRes = buildCrossMeetingLineage({ selectedMeetings: [orphanMeeting], topic: '' });
    expect(orphanRes.entries.length).toBeGreaterThanOrEqual(1);
    expect(orphanRes.entries.every((e) => e.status === 'ambiguous')).toBe(true);
    expect(orphanRes.entries.some((e) => e.caution?.includes('缺少被修改的在先决定'))).toBe(true);
    expect(orphanRes.entries.some((e) => e.caution?.includes('仅有疑似回应'))).toBe(true);

    // 2) Atomic generation guard drops late async commits across scope/topic switches.
    const resetSpy = vi.fn();
    const guard = createLineageSessionGuard<string>(resetSpy);
    const key1 = deriveLineageScopeKey('m-20261228', ['m-20261221'], '付款时限');
    const gen1 = guard.updateScope(key1);
    const key2 = deriveLineageScopeKey('m-20261228', ['m-20261221'], '秒杀');
    const gen2 = guard.updateScope(key2);

    expect(guard.commit(gen1, key1, 'stale-value')).toBe(false);
    expect(guard.getData()).toBeNull();
    expect(guard.commit(gen2, key2, 'fresh-value')).toBe(true);
    expect(guard.getData()).toBe('fresh-value');
    expect(resetSpy).toHaveBeenCalledTimes(2);

    // 3) Timeline UI resets derived state on scopeKey change and pauses J4 with 0 storage/network calls.
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');
    const removeItemSpy = vi.spyOn(Storage.prototype, 'removeItem');
    const clearSpy = vi.spyOn(Storage.prototype, 'clear');
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const onDerivedReset = vi.fn();

    const { rerender } = render(
      <Timeline result={orphanRes} scopeKey={key1} onDerivedReset={onDerivedReset} />,
    );
    // Citations start collapsed and expand/collapse genuinely toggles DOM & aria-expanded (#8).
    const toggleBtn = screen.getAllByRole('button', { name: /查看依据/ })[0]!;
    expect(toggleBtn.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText(/付款时限改成 20 分钟/)).toBeNull();
    fireEvent.click(toggleBtn);
    expect(toggleBtn.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByText(/付款时限改成 20 分钟/)).toBeTruthy();
    fireEvent.click(toggleBtn);
    expect(toggleBtn.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText(/付款时限改成 20 分钟/)).toBeNull();

    fireEvent.click(screen.getByTestId('w30-j4-save-btn'));
    expect(screen.getByTestId('w30-j4-paused-notice').textContent).toBe(J4_PAUSED_NOTICE);

    rerender(<Timeline result={orphanRes} scopeKey={key2} onDerivedReset={onDerivedReset} />);
    expect(onDerivedReset).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('w30-j4-paused-notice')).toBeNull();

    expect(setItemSpy).not.toHaveBeenCalled();
    expect(removeItemSpy).not.toHaveBeenCalled();
    expect(clearSpy).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();

    setItemSpy.mockRestore();
    removeItemSpy.mockRestore();
    clearSpy.mockRestore();
    fetchSpy.mockRestore();
  });

  it('Round 1 review regressions (#1/#2/#3/#4/#6/#7): intra-word splits, interrogative/blocked guards, exact scope withdrawal, same-instant withdraw conflict, business cancel, and slot alignment', () => {
    // #1: Chinese intra-word `为`/`是` must NOT split words into bogus active decisions.
    const wordTrapMeeting = makeLoadedMeeting(
      'm-trap',
      '中文分词防护会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-trap', 'u-1', '认为需要增加校验。', 1000),
        makeUtt('m-trap', 'u-2', '本次是否包含节假日。', 2000),
        makeUtt('m-trap', 'u-3', '前提是审批通过。', 3000),
        makeUtt('m-trap', 'u-4', '订单超时的行为改为记录日志。', 4000),
        makeUtt('m-trap', 'u-5', '方案因为系统限制改为 15 分钟。', 5000),
      ],
    );
    const trapRes = buildCrossMeetingLineage({ selectedMeetings: [wordTrapMeeting], topic: '' });
    expect(trapRes.entries.some((e) => e.subjectKey === '认')).toBe(false);
    expect(trapRes.entries.some((e) => e.subjectKey === '本次')).toBe(false);
    expect(trapRes.entries.some((e) => e.subjectKey === '前提')).toBe(false);
    expect(trapRes.entries.some((e) => e.subjectKey === '订单超时的行')).toBe(false);
    expect(trapRes.entries.some((e) => e.subjectKey === '方案因')).toBe(false);

    // #2: Questions and blocked/rejected statements NEVER become active; mixed sentences keep pending!
    const guardMeeting = makeLoadedMeeting(
      'm-guard',
      '疑问与驳回防护会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-guard', 'g-1', '我们决定付款时限定为 15 分钟吗？', 1000),
        makeUtt('m-guard', 'g-2', '撤回上述方案吗？', 2000),
        makeUtt('m-guard', 'g-3', '决定付款时限为 15 分钟，审批没有通过。', 3000),
        makeUtt('m-guard', 'g-4', '普通订单付款时限待确认。决定秒杀订单付款时限 15 分钟。', 4000),
      ],
    );
    const guardRes = buildCrossMeetingLineage({ selectedMeetings: [guardMeeting], topic: '' });
    // g-1, g-2, g-3 MUST NOT produce any active entry.
    const activeGuard = guardRes.entries.filter((e) => e.status === 'active');
    expect(activeGuard.map((e) => e.citations[0]?.utterance_id)).toEqual(['g-4']);
    expect(activeGuard[0]!.scopeQualifier).toBe('秒杀');
    // g-4 sentence 1 (`pending`) MUST NOT be swallowed!
    expect(
      guardRes.entries.some(
        (e) =>
          e.status === 'ambiguous' &&
          e.citations.some((c) => c.utterance_id === 'g-4') &&
          e.scopeQualifier === '普通',
      ),
    ).toBe(true);

    // #3: Withdrawing `会员` MUST NOT withdraw `非会员`.
    const scopeWithdrawMeeting = makeLoadedMeeting(
      'm-mem',
      '会员作用域撤回会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-mem', 'mem-1', '决定非会员订单付款时限为 30 分钟。', 1000),
        makeUtt('m-mem', 'mem-2', '决定会员订单付款时限为 60 分钟。', 2000),
        makeUtt('m-mem', 'mem-3', '撤回会员订单付款时限。', 3000),
      ],
    );
    const memRes = buildCrossMeetingLineage({ selectedMeetings: [scopeWithdrawMeeting], topic: '' });
    expect(memRes.entries.find((e) => e.scopeQualifier === '非会员')?.status).toBe('active');
    expect(memRes.entries.find((e) => e.scopeQualifier === '会员')?.status).toBe('withdrawn');

    // #4: Same-instant decision + withdrawal flags conflict rather than silently withdrawing.
    const sameMsWithdraw = makeLoadedMeeting(
      'm-sw',
      '同刻撤回冲突会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-sw', 'sw-1', '决定全量订单付款时限为 20 分钟。', 5000),
        makeUtt('m-sw', 'sw-2', '撤回全量订单付款时限。', 5000),
      ],
    );
    const swRes = buildCrossMeetingLineage({ selectedMeetings: [sameMsWithdraw], topic: '' });
    expect(swRes.entries.length).toBeGreaterThanOrEqual(2);
    expect(swRes.entries.every((e) => e.status === 'conflict')).toBe(true);

    // #6: Business-domain "取消订单" / "超时未支付订单自动取消" must NOT create withdrawal events.
    const cancelBizMeeting = makeLoadedMeeting(
      'm-cancel',
      '业务取消规则会',
      '2026-12-21T10:00:00.000Z',
      '2026-12-21T10:30:00.000Z',
      [
        makeUtt('m-cancel', 'c-1', '超时未支付订单自动取消。', 1000),
        makeUtt('m-cancel', 'c-2', '取消订单后释放库存。', 2000),
      ],
    );
    const cancelBizRes = buildCrossMeetingLineage({ selectedMeetings: [cancelBizMeeting], topic: '' });
    expect(cancelBizRes.entries.some((e) => e.status === 'withdrawn')).toBe(false);
    expect(cancelBizRes.entries).toHaveLength(0);

    // #7: Entries with row > 5999 are filtered before slot assignment so slots never drift.
    const hugeUtts: MeetingUtterance[] = [];
    for (let r = 0; r <= 6000; r += 1) {
      if (r === 6000) {
        hugeUtts.push(makeUtt('m-row', 'u-6000', '决定秒杀订单付款时限为 10 分钟。', 7000));
      } else {
        hugeUtts.push(makeUtt('m-row', `u-${r}`, '背景。', 1000));
      }
    }
    const rowRes = buildCrossMeetingLineage({
      selectedMeetings: [
        makeLoadedMeeting(
          'm-row',
          '超长行号会',
          '2026-12-21T10:00:00.000Z',
          '2026-12-21T10:30:00.000Z',
          hugeUtts,
        ),
      ],
      topic: '',
    });
    expect(rowRes.entries.map((e) => e.slot)).toEqual(rowRes.candidates.map((c) => c.slot));
  });
});
