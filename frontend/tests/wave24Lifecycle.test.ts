import { describe, expect, it } from 'vitest';
import { reviewRequirements } from '../src/review/requirements';
import { analyze } from '../src/review/report';
import type { ReviewScope, TranscriptSource } from '../src/review/sources';

function rows(...texts: string[]): TranscriptSource[] {
  return texts.map((text, i) => ({
    id: 's' + i, utteranceId: 'u' + i, meetingId: 'm', meetingTitle: '评审', speaker: '测试',
    startedAt: '2026-01-01T00:00:00Z', startMs: i * 10, text,
  }));
}

function report(...lines: string[]) {
  const scope = { current: { id: 'm' }, topic: '' } as ReviewScope;
  return analyze({ scope, baseline: [], speeches: rows(...lines) });
}

describe('同一决定在时间线和验收草稿中的最终状态', () => {
  const initial = '决定退款上限为100元。';
  const revoke = '撤回退款上限为100元的决定。';
  it('明确撤回后，原决定的所有用例都需重审并指向两条原话', () => {
    const { review, decisions } = report(initial, revoke);
    expect(decisions.timeline.map(e => e.state)).toEqual(['withdrawn', 'withdrawn']);
    expect(review.cases.some(c => c.kind === 'boundary')).toBe(true);
    for (const draft of review.cases) {
      expect(draft.then).toContain('待确认');
      if (draft.sourceIds.includes('s0')) expect(draft.sourceIds).toEqual(['s0', 's1']);
    }
    expect(review.changes[0].sourceIds).toEqual(['s0', 's1']);
    expect(JSON.stringify(review.cases)).not.toContain('符合该上限');
  });
  it('同一发言中的另一个决定仍可用', () => {
    const { review } = report(initial + '决定提现上限为500元。', revoke);
    const find = (value: string) => review.cases.find(c => c.kind === 'boundary' && c.title.includes(value));
    expect(find('100元')?.then).toContain('待确认');
    expect(find('500元')?.then).toContain('符合该上限');
    expect(find('500元')?.sourceIds).toEqual(['s0']);
  });
  it('无明确对象不撤回，生效的变更只让旧值失效', () => {
    const ambiguous = report(initial, '撤回这个决定。');
    expect(ambiguous.decisions.timeline[0].state).toBe('uncertain');
    expect(ambiguous.review.cases.find(c => c.kind === 'boundary')?.then).toContain('待确认');
    expect(ambiguous.review.cases[0].sourceIds).toEqual(['s0','s1']);
    const { review } = report(initial, '退款上限改为200元，已获批准。');
    const limits = review.cases.filter(c => c.kind === 'boundary');
    expect(limits[0].then).toContain('待确认');
    expect(limits[1].then).toContain('符合该上限');
    expect(limits[0].sourceIds).toEqual(['s0', 's1']);
  });
});

describe('可比较边界的冲突不依赖发言次序', () => {
  const statements = rows('退款下限为50元。', '退款上限为100元。', '退款上限为200元。');
  for (const order of ['012', '021', '102', '120', '201', '210']) {
    it(order, () => {
      const review = reviewRequirements([...order].map(id => statements[Number(id)]), [], '退款');
      const risks = review.risks.filter(r => r.title.includes('冲突'));
      expect(risks).toHaveLength(1);
      expect([...risks[0].sourceIds].sort()).toEqual(['s1', 's2']);
      for (const draft of review.cases.filter(c => c.kind === 'boundary')) {
        expect(draft.then.includes('待确认')).toBe(draft.sourceIds[0] !== 's0');
      }
    });
  }
  it.each([
    ['退款下限为100元。', '退款上限为100元。', false],
    ['退款下限为101元。', '退款上限为100元。', true],
    ['退款下限为2万元。', '退款上限为15000元。', true],
    ['退款金额大于100元。', '退款金额小于等于100元。', true],
  ] as const)('空区间判断 %s %s', (a, b, expected) => {
    for (const current of [rows(a, b), rows(b, a)]) {
      const review = reviewRequirements(current, [], '');
      expect(review.risks.some(r => r.title.includes('冲突'))).toBe(expected);
    }
  });
});
