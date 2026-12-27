import { describe, expect, it } from 'vitest';
import { traceDecisions } from '../src/review/decisions';
import type { Speech } from '../src/review/model';

function discuss(...lines: string[]) {
  const speech: Speech[] = lines.map((text, i) => ({
    id: 'u' + i, text, startMs: 1000 * i, speaker: '同事',
    meetingId: 'm', meetingTitle: '需求评审', startedAt: '2026-12-01T08:00:00Z',
  }));
  return traceDecisions(speech, '');
}

describe('Wave 25 · 决定和改口', () => {
  it('不把口头求证当成已确认的决定', () => {
    const result = discuss('我再确认一下，确认后发通知。', '确定一下，决定发布时间。', '确认发布时间为周五。');
    expect(result.timeline.map(e => e.atId)).toEqual(['u2']);
  });

  it('忽略单独的语气词，短问句可追溯但不挤占提纲', () => {
    const result = discuss('的吧？', '吗？', '呢？', '谁？', '周五发布吗？', '退款需要审批，对吧？');
    expect(result.open.map(e => e.sourceIds)).toEqual([['u3'], ['u4'], ['u5']]);
    expect(result.brief.map(e => e.sourceIds)).toEqual([['u5'], ['u4']]);
  });

  it.each(['决定退款期限为14天，已取消。', '确认退款期限为14天，刚才口误。', '已决定，退款期限为14天，未定。'])(
    '后半句已否决或暂缓的“%s”不能留下生效记录', (text) => {
      const report = discuss(text);
      expect(report.timeline.filter((e) => e.state === 'current')).toEqual([]);
      expect(report.brief.filter((e) => e.level === 'info')).toEqual([]);
    },
  );

  it('把建议、决定、修改和撤回分开，并且不自动恢复原方案', () => {
    const result = discuss(
      '我建议退款期限为30天。',
      '已决定，退款期限为7天。',
      '退款期限改为14天。',
      '撤回退款期限改为14天的决定。',
    );
    expect(result.timeline.map((e) => [e.kind, e.state, e.sourceIds])).toEqual([
      ['proposed', 'uncertain', ['u0']],
      ['decided', 'superseded', ['u1']],
      ['changed', 'withdrawn', ['u1', 'u2']],
      ['withdrawn', 'withdrawn', ['u2', 'u3']],
    ]);
    expect(result.timeline[2]).toMatchObject({ before: '已决定，退款期限为7天', after: '退款期限改为14天' });
    expect(result.brief).toEqual([expect.objectContaining({ title: expect.stringContaining('撤回'), sourceIds: ['u2', 'u3'] })]);
  });

  it.each([
    '还没有决定退款期限为14天。',
    '不撤回退款期限的决定。',
    '大家不同意撤销退款期限的决定。',
    '如果上线，退款期限改为14天。',
    '假设退款期限改为14天会如何？',
    '退款期限是否改为14天？',
    '决定退款期限改为14天吗？',
    '请考虑把退款期限改为14天。',
    '只是举例，决定退款期限为14天。',
    '听说退款期限改为14天。',
    '同事说“撤回退款期限的决定”。',
    '建议撤回退款期限的决定。',
    '这只是个建议，退款期限改为14天。',
    '还没定，退款期限改为14天。',
    '退款期限改为14天，可以吗？',
    '退款期限改为14天，还要再考虑。',
    '撤回退款期限改为7天的决定。',
  ])('“%s” 不推翻已有结论', (line) => {
    const result = discuss('决定退款期限为7天。', line);
    expect(result.timeline.filter((e) => e.state === 'current').map((e) => e.atId)).toEqual(['u0']);
    expect(result.timeline.slice(1).every((e) => e.state === 'uncertain')).toBe(true);
  });

  it.each([
    '退款期限改为14天怎么样',
    '退款期限改为14天，没定。',
    '退款期限改为14天，未定。',
    '退款期限改为14天，刚才口误。',
    '退款期限改为14天，先不执行。',
    '退款期限改为14天，先不实施。',
    '退款期限改为14天，先不采纳。',
    '退款期限改为14天，仅举例。',
    '退款期限改为14天，已取消。',
    '退款期限改为14天可以么。',
    '退款期限改为14天未获批准。',
    '退款期限改为14天，没有通过。',
    '退款期限改为14天的决定无效。',
    '退款期限改为14天，未达成共识。',
    '退款期限改为14天，先暂缓执行。',
    '举个例子，退款期限改为14天。',
    '退款期限改为14天，待审批。',
    '退款期限改为14天，已经撤回。',
    '退款期限改为14天的决定被撤销了。',
    '退款期限改为14天，会签未通过。',
    '退款期限改为14天，大家觉得怎么样。',
    '退款期限改为14天，方案被否决了。',
    '退款期限改为14天，暂不生效。',
    '退款期限改为14天，尚需审批。',
    '退款期限改为14天，已作废。',
  ])('整句判断“%s”，不截取前半句作为新结论', (line) => {
    const report = discuss('已决定，退款期限为7天。', line);
    expect(report.timeline.filter((e) => e.state === 'current').map((e) => e.atId)).toEqual(['u0']);
    expect(report.timeline.slice(1).every((e) => e.state === 'uncertain'
      && e.detail === line.replace(/。$/, ''))).toBe(true);
    expect(report.brief.filter((item) => item.level === 'info').map((item) => item.sourceIds)).toEqual([['u0']]);
  });

  it.each(['退款期限改为14天，已获批准。', '已经通过审批，退款期限改为14天。', '退款期限改为14天，已达成共识。'])(
    '明确通过的“%s”可以改口，之后仍可按新值撤回', (line) => {
      const report = discuss('已决定，退款期限为7天。', line, '撤回退款期限改为14天的决定。');
      expect(report.timeline.map((e) => [e.kind, e.state])).toEqual([
        ['decided', 'superseded'], ['changed', 'withdrawn'], ['withdrawn', 'withdrawn'],
      ]);
      expect(report.timeline[2].sourceIds).toEqual(['u1', 'u2']);
    },
  );

  it('变更及撤回要求精确的主题和旧值，匹配不到时保留原记录', () => {
    const result = discuss(
      '退款期限确定为7天。',
      '极速退款期限确定为3天。',
      '退款期限从3天改为14天。',
      '撤销退款期限为3天的决定。',
      '退款改为5天。',
      '撤回退款审批期限的决定。',
      '我们决定将退款期限从7天调整为14天。',
      '撤回退款期限从3天改为14天的决定。',
    );
    expect(result.timeline.map((e) => e.state)).toEqual([
      'superseded', 'current', 'uncertain', 'uncertain', 'uncertain', 'uncertain', 'current', 'uncertain',
    ]);
    expect(result.timeline[6].sourceIds).toEqual(['u0', 'u6']);
    expect(result.timeline[7].sourceIds).toEqual(['u7']);
  });

  it('重复确认后若原话不唯一，不直接选择最近一次同值确认', () => {
    const result = discuss('决定导出格式为 CSV。', '确认导出格式为CSV。', '撤回上次关于导出格式的决定。');
    expect(result.timeline.map((e) => e.state)).toEqual(['uncertain', 'uncertain', 'uncertain']);
    expect(result.timeline[2].sourceIds).toEqual(['u0','u1', 'u2']);
  });

  it.each(['刚才的决定撤回。','撤回这个决定。'])('指代不明不能认定撤回，也不能确认原值 %s', text => {
    const result = discuss('决定退款期限为7天。', text);
    expect(result.timeline[0]).toMatchObject({state:'uncertain',sourceIds:['u0','u1']});
    expect(result.timeline.some(e=>e.state==='withdrawn' || e.state==='current')).toBe(false);
  });
  it('保留数字中的千位分隔符，撤回错误金额不能影响原决定', () => {
    const result = discuss('已决定，退款上限定为1,000元。', '撤回退款上限为1元的决定。');
    expect(result.timeline[0]).toMatchObject({ state: 'current', detail: '已决定，退款上限定为1,000元' });
    expect(result.timeline[1]).toMatchObject({ state: 'uncertain', sourceIds: ['u1'] });
  });
});

describe('Wave 25 · 未决问题', () => {
  it.each(['确认退款上限是多少。', '确认退款失败最多重试几次。', '只允许管理员退款吗？', '仅新用户可以领券吗？'])(
    '完整问句保留为核对线索且不产生决定：%s', text => {
      const result = discuss(text);
      expect(result.open).toMatchObject([{ questionOnly: true, level: 'review', sourceIds: ['u0'] }]);
      expect(result.timeline.map(e => e.kind)).toEqual(['pending']);
      expect(result.brief[0].title).toContain('核对是否已有答复');
    });

  it.each(['退款是否支持原路退回，待确认。', '待澄清，退款是否支持原路退回？'])(
    '显式待办标记不因逗号或问号消失：%s', text => {
      const result = discuss(text);
      expect(result.open).toHaveLength(1);
      expect(result.open[0].questionOnly).toBeUndefined();
      expect(result.brief[0].title).toContain('带到会上确认');
      expect(result.open[0].sourceIds).toEqual(['u0']);
    });

  it('重提未决问题保留明确的原句与全部发言出处，明确答复后才消项', () => {
    const lines = ['退款是否支持原路退回？', '待确认，退款是否支持原路退回？', '退款是否支持原路退回？'];
    const a = discuss(...lines);
    expect(a.open).toMatchObject([{ level: 'review', detail: lines[1], sourceIds: ['u0', 'u1', 'u2'] }]);
    expect(discuss(...lines, '确认退款支持原路退回。').open).toHaveLength(0);
  });

  it('过滤独立的通话检查和口头过渡，保留有具体对象的问句', () => {
    const result = discuss(
      '喂，大家能听见我说话吗？', '你们能看到我共享的屏幕吗？', '然后呢？', '还有呢？',
      '那么，我们下周开会。', '那么，退款是否允许撤回？', '重试呢？', '远端能听到提示音吗？',
      '访客能看到我共享的屏幕吗？', '付款后还要审核，然后呢？',
    );
    expect(result.timeline.map(e => e.atId)).toEqual(['u5', 'u6', 'u7', 'u8', 'u9']);
    expect(result.open.map(e => e.detail)).toEqual([
      '退款是否允许撤回？', '重试呢？', '远端能听到提示音吗？', '访客能看到我共享的屏幕吗？', '付款后还要审核，然后呢？',
    ]);
    expect(result.resolved).toEqual([]);
  });

  it('只用完整回答关闭对应问题，保留重复询问和答复的原句', () => {
    const result = discuss(
      '待确认，退款期限是否包含节假日？',
      '退款期限是否包含工作日？',
      '退款期限是否包含节假日？',
      '已决定，退款期限为7天。',
      '确认退款期限包含节假日。',
    );
    expect(result.open.map((e) => e.sourceIds)).toEqual([['u1']]);
    expect(result.resolved).toEqual([expect.objectContaining({
      sourceIds: ['u0', 'u2', 'u4'], before: '待确认，退款期限是否包含节假日？', after: '确认退款期限包含节假日',
    })]);
    expect(result.timeline.map((e) => e.state)).toEqual(['closed', 'uncertain', 'closed', 'current', 'current']);
  });

  it('否定回答可以明确回复是否问题，但未解决、疑问和假设不能销案', () => {
    const result = discuss(
      '退款期限是否包含节假日？', '确认退款期限不包含节假日。',
      '短信延迟问题待解决。', '短信延迟问题尚未解决。',
      '短信延迟问题已解决吗？', '如果短信延迟问题已解决，决定通过。', '短信延迟统计问题已解决。',
    );
    expect(result.resolved.map((e) => e.sourceIds)).toEqual([['u0', 'u1']]);
    expect(result.open.some((e) => e.sourceIds.includes('u2'))).toBe(true);
  });

  it('显式解决后可再次提出，前一次解决证据不套用到新问题', () => {
    const result = discuss('待解决：网络超时问题。', '网络超时问题已解决。', '网络超时问题待解决。');
    expect(result.open.map((f) => f.sourceIds)).toEqual([['u2']]);
    expect(result.resolved.map((f) => f.sourceIds)).toEqual([['u0', 'u1']]);
  });

  it('存在两个可对应的问题时不代为选择', () => {
    const result = discuss('退款期限待确认。', '退款期限问题待解决。', '退款期限问题已解决。');
    expect(result.resolved).toEqual([]);
    expect(result.open).toHaveLength(2);
  });

  it('已作出的具体选择可以回答同一待定项，不能关闭另一个问题', () => {
    const result = discuss('导出格式待定。', '导出格式兼容问题待解决。', '导出格式定为CSV。', '导出格式改为PDF。');
    expect(result.resolved.map((f) => f.sourceIds)).toEqual([['u0', 'u2']]);
    expect(result.open.map((f) => f.sourceIds)).toEqual([['u1']]);
    expect(result.timeline[2]).toMatchObject({ kind: 'decided', state: 'superseded' });
    expect(result.timeline[3]).toMatchObject({ kind: 'changed', sourceIds: ['u2', 'u3'] });
  });
});
