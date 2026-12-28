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
  it.each(['撤回刚才的答复。','上述结论作废。','老客除外。','新客专享。','这个决定未通过。',
    '撤回上面的答复。','这条答复作废。','刚才回答错了。','针对老客。','老客适用。','审批没有通过。','只是还需要审批。'])(
    'B2-02 %s 限定或撤销的回答不关闭原问题',tail=>{
      const result=discuss('会员支持退款吗？','确认会员支持退款。',tail);
      expect(result.resolved).toHaveLength(0);
      expect(result.timeline.some(e=>e.state==='current')).toBe(false);
      expect(result.open).toHaveLength(1);
    },
  );
  it('不把口头求证当成已确认的决定', () => {
    const result = discuss('我再确认一下，确认后发通知。', '确定一下，决定发布时间。', '确认发布时间为周五。');
    expect(result.timeline.map(e => e.atId)).toEqual(['u2']);
  });

  it('忽略单独的语气词，短问句可追溯但不挤占提纲', () => {
    const result = discuss('的吧？', '吗？', '呢？', '谁？', '周五发布吗？', '退款需要审批，对吧？');
    expect(result.open.map(e => e.sourceIds)).toEqual([['u3'], ['u4'], ['u5']]);
    expect(result.brief).toEqual([]);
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
      expect(result.brief).toEqual([]);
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
    expect(result.resolved).toMatchObject([{ sourceIds: ['u0', 'u2', 'u3'], after: '导出格式改为PDF' }]);
    expect(result.open.map((f) => f.sourceIds)).toEqual([['u1']]);
    expect(result.timeline[2]).toMatchObject({ kind: 'decided', state: 'superseded' });
    expect(result.timeline[3]).toMatchObject({ kind: 'changed', sourceIds: ['u2', 'u3'] });
  });
});

describe('B2-01 · 数量、语气与问句位置', () => {
  it.each(['呃，那个什么。', '我还在查呢，稍等。', '那行吧，我稍后再看。'])('口头占位和进度陈述不单列为问题 · %s', text => {
    expect(discuss(text).timeline).toEqual([]);
  });

  it.each(['那个什么？', '我还在排队呢？', '那行吧？', '重试用什么', '我还在查呢，谁来复核？',
    '那行吧，重试几次', '那个什么，退款是否允许撤回？'])('保留真实询问及原始位置 · %s', text => {
    const report = discuss(text);
    expect(report.timeline).toMatchObject([{ kind: 'pending', offset: 0, detail: text }]);
    expect(report.brief).toEqual([]);
  });

  it('口头过渡不能消除显式未决，也不能让原先被阻止的决定生效', () => {
    expect(discuss('待确认，那个什么。').open).toMatchObject([{ detail: '待确认，那个什么' }]);
    expect(discuss('那行吧，确认退款上限为100元。').timeline.some(e => e.state === 'current')).toBe(false);
  });

  it.each(['好几天', '这几项', '十几次', '上周故障持续了好几天。', '我们做了十几次，暂时没有异常。',
    '试音？', '喂，能听到吗？', '大家能看到共享屏幕吗？'])('不生成问题 · %s', text => {
    expect(discuss(text).open).toEqual([]);
  });

  it.each(['最近这几天，需要复核吗？', '最近这几天，需要复核吗', '退款最多重试几次',
    '退款最多重试几次？', '访客能看到共享屏幕吗？', '这几项，谁来审批？'])('保留整句与前提 · %s', text => {
    const report = discuss(text + '。');
    expect(report.open).toMatchObject([{ detail: text, questionOnly: true }]);
    expect(report.timeline).toMatchObject([{ offset: 0, detail: text }]);
    expect(report.brief).toEqual([]);
  });

  it('同一条发言两问的原区间可复查，过滤数量不放开决定资格', () => {
    const text = '同步完成。  退款最多重试几次，发票如何补开？';
    const report = discuss(text, '确认退款上限为100元对吧。', '确认延期好几天。');
    expect(report.timeline.filter(e => e.atId === 'u0').map(e => [e.offset, e.detail])).toEqual([
      [text.indexOf('退款'), '退款最多重试几次'], [text.indexOf('发票'), '发票如何补开？'],
    ]);
    expect(report.timeline.some(e => e.state === 'current')).toBe(false);
    expect(discuss('待确认，试音？').open[0]?.questionOnly).toBeUndefined();
    expect(discuss('待确认，试音？').open).toHaveLength(1);
  });
});

describe('B2-02 · 先核决定资格再匹配答复', () => {
  it.each(['会员支持退款吗？', '会员是否支持退款？'])('肯定和否定都保留双方原话 · %s', question => {
    for (const answer of ['确认会员支持退款', '确认会员不支持退款']) {
      const report = discuss(question, answer + '。');
      expect(report.resolved).toMatchObject([{ before: question, after: answer, sourceIds: ['u0', 'u1'] }]);
      expect(report.open).toEqual([]);
      expect(report.possible).toEqual([]);
    }
  });

  it('否定业务禁令可以销案，但撤回、冲突、限定或异议时不销案', () => {
    const question = '订单是否允许退款？';
    const answer = '确认订单不允许退款。';
    expect(discuss(question, answer).resolved).toMatchObject([{ after: answer.slice(0, -1) }]);
    for (const reply of ['反对允许退款。', '我反对这个决定。', '假设确认订单不允许退款。', '确认订单不允许退款对吧？',
      '确认订单不允许退款，仅限会员。', '好。', '对。']) {
      expect(discuss(question, reply), reply).toMatchObject({ resolved: [], possible: [] });
    }
    for (const tail of ['撤回确认订单不允许退款的决定。', '确认订单允许退款。', '仅限会员。', '刚才说错了。']) {
      const report = discuss(question, answer, tail);
      expect(report.resolved, tail).toEqual([]);
      expect(report.open).toMatchObject([{ sourceIds: ['u0'] }]);
      expect(report.timeline[0].state).toBe('uncertain');
    }
  });

  it('同题归并，答后重开，疑似不关闭或占用决定时间线', () => {
    const report = discuss('会员支持退款吗？', '待确认，会员是否支持退款？', '确认会员支持退款。',
      '会员是否支持退款？', '会员支持退款。');
    expect(report.resolved).toMatchObject([{ sourceIds: ['u0', 'u1', 'u2'] }]);
    expect(report.open).toMatchObject([{ sourceIds: ['u3'], possible: true, questionOnly: true }]);
    expect(report.possible).toMatchObject([{ sourceIds: ['u3', 'u4'], before: '会员是否支持退款？', after: '会员支持退款' }]);
    expect(report.timeline.some(e => e.atId === 'u4')).toBe(false);
  });

  it('同一候选可回答多个问题时不择近配对', () => {
    for (const reply of ['确认会员不支持退款。', '会员不支持退款。']) {
      const report = discuss('会员是否支持退款？', '会员是否不支持退款？', reply);
      expect(report.open).toHaveLength(2);
      expect(report).toMatchObject({ possible: [], resolved: [] });
    }
  });

  it('空值确认和后来被撤回的解决声明不能关闭问题', () => {
    expect(discuss('退款上限待确认。', '确认退款上限。').resolved).toEqual([]);
    const report = discuss('网络超时问题待解决。', '网络超时问题已解决。', '撤回网络超时问题已解决的结论。');
    expect(report.resolved).toEqual([]);
    expect(report.open).toMatchObject([{ sourceIds: ['u0'] }]);
  });

  it.each(['撤回网络超时问题已解决。', '撤销网络超时问题已解决。'])('撤回解决声明不重复销案 · %s', withdrawal => {
    const report = discuss('待解决网络超时问题。', '网络超时问题已解决。', withdrawal);
    expect(report.resolved).toEqual([]);
    expect(report.open).toMatchObject([{ sourceIds: ['u0'] }]);
    expect(report.timeline[1]).toMatchObject({ state: 'uncertain', sourceIds: ['u1', 'u2'] });
    expect(report.timeline[2].kind).toBe('withdrawn');
  });

  it('同会后续两条非空定稿及同条后续分句可提示，疑似回应不补入提纲', () => {
    for (const input of [
      ['会员支持退款吗？会员支持退款。'], ['会员支持退款吗，会员支持退款。'],
      ['会员支持退款吗？', ' ', '接下来。', '会员支持退款。'],
    ]) {
      const report = discuss(...input);
      expect(report.open).toMatchObject([{ possible: true }]);
      expect(report.possible).toMatchObject([{ after: '会员支持退款', detail: expect.stringContaining('确认') }]);
      expect(report.resolved).toEqual([]);
      expect(report.brief).toEqual([]);
    }
    expect(discuss('会员支持退款吗？', '一。', '二。', '会员支持退款。').possible).toEqual([]);
  });

  it('四种分栏的问句互斥，明确未决有回应时保留原问', () => {
    const result = discuss('待确认，会员是否支持退款？', '会员支持退款。', '访客允许下载吗？',
      '访客允许下载。', '订单是否允许退款？', '确认订单不允许退款。', '发票何时开具？');
    expect(result.open.filter(e => !e.questionOnly)).toMatchObject([{ possible: true, sourceIds: ['u0'] }]);
    expect(result.possible.map(e => e.sourceIds)).toEqual([['u0', 'u1'], ['u2', 'u3']]);
    expect(result.open.filter(e => e.questionOnly && !e.possible)).toMatchObject([{ sourceIds: ['u6'] }]);
    expect(result.resolved).toMatchObject([{ sourceIds: ['u4', 'u5'] }]);
    expect(result.brief[0]).toMatchObject({ detail: '待确认，会员是否支持退款？', sourceIds: ['u0'] });
  });
});
