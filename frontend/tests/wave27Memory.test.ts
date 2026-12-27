import { describe, expect, it } from 'vitest';
import { traceDecisions } from '../src/review/decisions';
import type { Speech } from '../src/review/model';

function line(id: string, day: number, text: string, startMs = 0): Speech {
  return {
    id, text, startMs, meetingId: 'm' + day, meetingTitle: '退款期限评审',
    startedAt: '2026-12-' + String(day).padStart(2, '0') + 'T09:00:00+08:00', speaker: '同事',
  };
}

describe('Wave 27 · 仅从所选会议重建时间线', () => {
  it('主题只在前半句出现时也检查后半句，跨会保留上次批准的期限', () => {
    const report = traceDecisions([
      line('old', 1, '决定退款期限为7天。'),
      line('new', 2, '退款期限改为14天，未定。'),
      line('slip', 3, '退款期限改为21天，刚才口误。'),
      line('cancel', 4, '决定退款期限为28天，已取消。'),
      line('later', 5, '退款期限改为35天，先不执行。'),
    ], '退款期限');
    expect(report.timeline.filter((e) => e.state === 'current').map((e) => e.atId)).toEqual(['old']);
    expect(report.brief.filter((e) => e.level === 'info').map((e) => e.sourceIds)).toEqual([['old']]);
  });
  it('按发言时间重排跨会变更、问题与撤回，按条保留证据', () => {
    const chosen = [
      line('e', 3, '撤回退款期限改为14天的决定。', 800),
      line('d', 3, '确认退款期限包含节假日。', 200),
      line('c', 2, '退款期限改为14天。'),
      line('a', 1, '已决定，退款期限为7天。'),
      line('other', 1, '决定发票期限为2天。', 100),
      line('b', 1, '待确认，退款期限是否包含节假日？', 700),
      line('f', 3, '待确认，退款期限是否包含配送时间？', 900),
    ];
    const result = traceDecisions(Object.freeze(chosen), ' 退款期限 ');
    expect(result.timeline.map((e) => [e.atId, e.kind, e.state])).toEqual([
      ['a', 'decided', 'superseded'], ['b', 'pending', 'closed'], ['c', 'changed', 'withdrawn'],
      ['d', 'decided', 'current'], ['e', 'withdrawn', 'withdrawn'], ['f', 'pending', 'uncertain'],
    ]);
    expect(result.open.map((item) => item.sourceIds)).toEqual([['f']]);
    expect(result.resolved.map((item) => item.sourceIds)).toEqual([['b', 'd']]);
    expect(result.brief.map((item) => item.sourceIds)).toEqual(expect.arrayContaining([['c', 'e'], ['f']]));
    for (const event of result.timeline) expect(event.sourceIds).toContain(event.atId);
    for (const item of [...result.timeline, ...result.brief, ...result.resolved, ...result.open]) {
      expect(item.sourceIds.length).toBeGreaterThan(0);
      expect(item.sourceIds.every((id) => id !== 'other' && chosen.some((s) => s.id === id))).toBe(true);
      expect(new Set(item.sourceIds).size).toBe(item.sourceIds.length);
    }
  });

  it('两次决定不同，不能直接以后一次覆盖，更不能用模糊撤回消掉其中一条', () => {
    const sessions = [
      line('one', 1, '决定导出格式为CSV。'),
      line('two', 2, '确认导出格式为PDF。'),
      line('three', 3, '撤回导出格式的决定。'),
    ];
    const result = traceDecisions(sessions, '导出格式');
    expect(result.timeline.map((e) => e.state)).toEqual(['uncertain', 'uncertain', 'uncertain']);
    expect(result.brief[0]).toMatchObject({
      level: 'attention', before: '决定导出格式为CSV', after: '确认导出格式为PDF', sourceIds: ['one', 'two'],
    });
    const precise = traceDecisions([...sessions, line('four', 4, '撤回导出格式为PDF的决定。')], '');
    expect(precise.timeline.map((e) => e.state)).toEqual(['current', 'withdrawn', 'uncertain', 'withdrawn']);
    expect(precise.timeline.at(-1)?.sourceIds).toEqual(['two', 'four']);
  });

  it('只选部分会议时，不继承上一次的决定、未决项或原文', () => {
    const a = line('a', 1, '决定退款期限为7天。退款期限是否包含工作日？');
    const b = line('b', 2, '退款期限改为14天。');
    const first = traceDecisions([a, b], '');
    expect(first.open).toHaveLength(1);
    expect(first.timeline.at(-1)?.state).toBe('current');
    const second = traceDecisions([b], '');
    expect(second.open).toEqual([]);
    expect(second.timeline[0]).toMatchObject({ state: 'uncertain', sourceIds: ['b'] });
    expect(second.brief[0].sourceIds).toEqual(['b']);
    expect(JSON.stringify(second)).not.toContain('7天');
    expect(traceDecisions([], '')).toEqual({ timeline: [], open: [], resolved: [], possible: [], brief: [] });
  });

  it('同一条件的肯定与否定构成分歧，不会覆盖另一个属性', () => {
    const report = traceDecisions([
      line('a', 1, '确认退款期限包含节假日。'),
      line('b', 1, '决定退款期限为7天。', 100),
      line('c', 2, '确认退款期限不包含节假日。'),
    ], '退款期限');
    expect(report.timeline.map((e) => e.state)).toEqual(['uncertain', 'current', 'uncertain']);
    expect(report.brief[0]).toMatchObject({ level: 'attention', sourceIds: ['a', 'c'] });
  });

  it('仅展示话题所在分句，会议名、相似英文标识和宽泛词命中不补入结果', () => {
    const sessions = [
      line('a', 1, '决定OpenAPI版本为V1。'),
      line('b', 2, '已决定，API版本为V2。确认下载格式为PDF。'),
      line('c', 3, 'API超时待解决，登录方式定为邮箱。'),
    ];
    const report = traceDecisions(sessions, 'ＡＰＩ');
    expect(report.timeline.map((e) => e.detail)).toEqual(['已决定，API版本为V2', 'API超时待解决']);
    expect(traceDecisions(sessions, '退款期限')).toEqual({ timeline: [], open: [], resolved: [], possible: [], brief: [] });
  });

  it('普通问句跨会重提时保留全部原问，不拿来补提纲', () => {
    const original = line('first', 1, '谁来审批？');
    const other = Array.from({ length: 6 }, (_, i) => line('q' + i, 2, '第' + i + '批何时上线？', i * 1000));
    const again = line('again', 3, '谁来审批？');
    const result = traceDecisions([again, ...other, original], '');
    expect(result.open.map(x => x.sourceIds)).toEqual([['first', 'again'], ...other.map(x => [x.id])]);
    expect(result.brief).toEqual([]);
    expect(result.resolved).toEqual([]);
  });

  it('同一句内多项重提按实际顺序排列，不把已解决的旧问题带回提纲', () => {
    const result = traceDecisions([
      line('first', 1, '交付日期待确认。谁来审批？批次何时上线？'),
      line('next', 2, '交付日期已确认。批次何时上线？谁来审批？'),
    ], '');
    expect(result.brief).toEqual([]);
    expect(result.open.map(x => x.sourceIds)).toEqual([['first', 'next'], ['first', 'next']]);
    expect(result.resolved.map(x => x.title)).toEqual(['交付日期']);
  });

  it('B2-06 明确未决按最近明确时间排序，七项只带六项，普通重问不改变优先级', () => {
    const rows = Array.from({ length: 7 }, (_, i) => line('q' + i, 1, '待确认，第' + i + '批何时上线？', i));
    const again = line('again', 2, '待确认，第0批何时上线？');
    const ordinary = line('plain', 3, '第1批何时上线？');
    const report = traceDecisions([ordinary, again, ...rows.reverse()], '');
    expect(report.open.map(e => e.sourceIds)).toEqual([
      ['q0', 'again'], ['q6'], ['q5'], ['q4'], ['q3'], ['q2'], ['q1', 'plain'],
    ]);
    expect(report.brief.map(e => e.sourceIds)).toEqual(report.open.slice(0, 6).map(e => e.sourceIds));
  });

  it('B2-06 提纲优先核冲突、明确未决和待核修订，撤回只询问后续安排', () => {
    const rows = ['决定导出格式为CSV。', '决定导出格式为PDF。', '发票时间待确认。',
      '退款上限改为200元。', '决定重试次数为3次。', '撤回重试次数。', '决定上传上限为10份。']
      .map((text, i) => line('e' + i, 1, text, i));
    const brief = traceDecisions(rows, '').brief;
    expect(brief.map(e => e.sourceIds)).toEqual([['e0', 'e1'], ['e2'], ['e4', 'e5'], ['e3'], ['e6']]);
    expect(brief[2].title).toContain('撤回后的安排');
    expect(brief[2].level).not.toBe('info');
  });

  it('按时区和句子偏移排序。会前只选少量条目，先列未决项并保留全部时间线', () => {
    const speeches = Array.from({ length: 10 }, (_, i) => line('d' + i, 1, '决定字段' + i + '为文本。', i * 1000));
    const earlier = { ...line('q', 1, '上线日期待确认。'), startedAt: '2026-12-01T00:59:55Z' };
    const report = traceDecisions([...speeches.reverse(), earlier], '');
    expect(report.timeline.map((e) => e.atId)).toEqual(['q', 'd0', 'd1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7', 'd8', 'd9']);
    expect(report.brief.length).toBeLessThanOrEqual(6);
    expect(report.brief[0].sourceIds).toEqual(['q']);
  });
});
