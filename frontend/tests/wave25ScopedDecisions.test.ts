import { describe, expect, it } from 'vitest';
import { sentenceStatus } from '../src/review/decisionPhrases';
import { traceDecisions } from '../src/review/decisions';
import type { Speech } from '../src/review/model';
import { reviewRequirements } from '../src/review/requirements';

function speech(text: string, i: number): Speech {
  return {
    text, id: 's' + i, meetingId: 'm' + i, meetingTitle: '合成评审', speaker: '甲',
    startedAt: '2026-01-01T08:00:00Z', startMs: i * 1000,
  };
}

const old = '决定退款上限为100元。';

describe('交付复审 H05 · 审批结论在决定、提纲和草稿中保持一致', () => {
  it.each(['并未获批', '尚未获批', '没能获批', '未获准', '未获领导批准', '没有获批', '待审批', '审批未通过',
    '尚未核准', '还没核准', '尚未会签', '尚未完成最终审批'])(
    '%s 不能替换已有决定', (verdict) => {
      const update = '退款上限改为200元，' + verdict + '。';
      const batch = [old, update].map(speech);
      const { timeline, brief } = traceDecisions(batch, '退款上限');
      expect(sentenceStatus(update).approved).toBe(false);
      expect(sentenceStatus(update).blocked).toBe(true);
      expect(timeline.filter((e) => e.state === 'current').map((e) => e.atId)).toEqual(['s0']);
      expect(brief.map((item) => item.sourceIds)).toEqual([['s0']]);
      const drafts = reviewRequirements([batch[1]], [], '退款上限').cases;
      expect(drafts.length).toBeGreaterThan(0);
      expect(drafts.every((row) => row.then.includes('待确认'))).toBe(true);
    },
  );

  it.each(['已获批', '已获核准', '已获得批准', '已通过审批', '审批通过', '已达成共识'])('保留批准原话和来源 · %s', (approval) => {
    const update = '退款上限改为200元，' + approval;
    const { timeline, brief } = traceDecisions([old, update].map(speech), '退款上限');
    expect(sentenceStatus(update).approved).toBe(true);
    expect(timeline[0]).toMatchObject({ state: 'superseded', endedBy: 's1', sourceIds: ['s0'] });
    expect(timeline[1]).toMatchObject({ state: 'current', detail: update, sourceIds: ['s0', 's1'] });
    expect(brief[0].detail).toBe(update);
  });

  it.each(['审批未通过时退款上限为100元。', '申请尚未核准时退款上限为100元。', '退款金额不能低于100元。'])(
    '保留业务条件本身 · %s', text => {
      expect(sentenceStatus(text).blocked).toBe(false);
      expect(reviewRequirements([speech(text, 0)], [], '').cases.some(row => row.then.includes('符合'))).toBe(true);
    },
  );

  it.each(['我们撤销了', '我撤回了', '我们刚刚取消了', '已经收回了'])(
    '完成态动词保留精确撤回对象 · %s', verb => {
      const batch = [old, verb + '退款上限为100元的决定。'].map(speech);
      const { timeline } = traceDecisions(batch, '退款上限');
      expect(timeline.map((event) => event.state)).toEqual(['withdrawn', 'withdrawn']);
      expect(timeline[0].endedBy).toBe('s1');
      const cases = reviewRequirements(batch, [], '退款上限').cases;
      expect(cases.some(row => row.sourceIds.includes('s0') && row.sourceIds.includes('s1'))).toBe(true);
      expect(cases.every(row => row.then.includes('待确认'))).toBe(true);
    },
  );

  it.each(['审批没过', '还在审批', '仍在审核', '审批没有过', '尚未核准'])('无逗号时仍需识别审批状态 · %s', suffix => {
    const update = '退款上限改为200元' + suffix + '。';
    expect(sentenceStatus(update).blocked).toBe(true);
    expect(traceDecisions([old, update].map(speech), '退款上限').timeline.map(e => e.state)).toEqual(['current']);
    const drafts = reviewRequirements([speech(update, 1)], [], '退款上限').cases;
    expect(drafts.length).toBeGreaterThan(0);
    expect(drafts.every(row => row.then.includes('待确认'))).toBe(true);
  });
});

describe('交付复审 H06 · 匹配原有范围才能替换或销案', () => {
  it.each([
    '退款上限改为200元，仅限新用户',
    '仅限新用户，退款上限改为200元',
    '退款上限改为200元（仅限新用户）',
    '退款上限改为200元仅限新用户',
    '退款上限改为200元，只对新用户生效',
    '退款上限改为200元，仅限新用户，已获批',
    '退款上限改为200元，老用户除外',
  ])('全局与局部不得互相覆盖 · %s', (text) => {
    const { timeline, brief } = traceDecisions([old, text].map(speech), '退款上限');
    expect(timeline.map((event) => event.state)).toEqual(['current', 'uncertain']);
    expect(timeline[1]).toMatchObject({ detail: text, scope: expect.stringContaining('用户') });
    expect(brief.filter((item) => item.level === 'info').map((item) => item.sourceIds)).toEqual([['s0']]);
  });

  it('只有同一群体的前后决定共享替代和撤回证据', () => {
    const { timeline } = traceDecisions([
      '仅限会员，决定退款上限为100元。', '决定退款上限为100元，仅限非会员。',
      '退款上限改为200元，仅限会员。', '仅限会员，撤回退款上限改为200元的决定。',
    ].map(speech), '退款上限');
    expect(timeline.map((event) => [event.state, event.endedBy])).toEqual([
      ['superseded', 's2'], ['current', undefined], ['withdrawn', 's3'], ['withdrawn', undefined],
    ]);
    expect(timeline[2].sourceIds).toEqual(['s0', 's2']);
    expect(timeline[3].sourceIds).toEqual(['s2', 's3']);
  });

  it.each(['仅新客可用', '面向新用户', '新用户除外', '首单专享', '线下自营门店试点'])(
    '数值后方的限定也要保留，不能用局部变更替代全局 · %s', suffix => {
      const update = '退款上限改为200元' + suffix + '。';
      const batch = [old, update].map(speech);
      const decisions = traceDecisions(batch, '退款上限');
      expect(decisions.timeline[0].state).toBe('current');
      expect(decisions.timeline[1]).toMatchObject({ state: 'uncertain', scope: suffix });
      const drafts = reviewRequirements([batch[1]], [], '退款上限', decisions).cases;
      expect(drafts.length).toBeGreaterThan(0);
      expect(drafts.every(row => row.then.includes('待确认'))).toBe(true);
    },
  );

  it.each(['确认退款期限包含节假日，仅限会员', '仅限会员，确认退款期限包含节假日'])(
    '只关闭被回答的问题 · %s', (answer) => {
      const { open, resolved } = traceDecisions([
        '退款期限是否包含节假日？', '仅限非会员，退款期限是否包含节假日？',
        '退款期限是否包含节假日，仅限会员？', answer,
      ].map(speech), '退款期限');
      expect(open.map((item) => item.sourceIds)).toEqual([['s0'], ['s1']]);
      expect(resolved).toMatchObject([{ sourceIds: ['s2', 's3'], after: answer }]);
    },
  );
});

describe('交付复审 M02 · 按所有词筛选同一分句', () => {
  it('汉字空格不等于连续子串，保留跨会议替代证据', () => {
    const batch = ['决定退款金额上限为100元。', '退款金额上限改为200元。', '决定提现上限为50元。'].map(speech);
    const decisions = traceDecisions(batch, '  退款　上限  ');
    expect(decisions.timeline.map((entry) => entry.state)).toEqual(['superseded', 'current']);
    expect(decisions.brief[0].sourceIds).toEqual(['s0', 's1']);
    expect(reviewRequirements(batch, [], '  退款　上限  ').changes).toHaveLength(2);
  });

  it('英文按独立标识符且所有词必须出自同一条', () => {
    const batch = [
      '决定OpenAPI下载上限为10次。', '决定APIv2下载上限为20次。', '决定ＡＰＩ下载上限为30次。',
      '决定API响应为成功，决定页面下载上限为40次。', '决定my_API下载上限为50次。',
    ].map(speech);
    expect(traceDecisions(batch, 'api 上限').timeline.map((e) => e.atId)).toEqual(['s2']);
  });
});

describe('B2-02 · 作用域与时间界限', () => {
  it.each(['确认会员不支持退款。', '会员不支持退款。'])('同刻的另一问争用答复时不按发言 ID 配对 · %s', reply => {
    const initial = { ...speech('待确认会员是否支持退款？', 0), meetingId: 'm' };
    const response = { ...speech(reply, 1), id: 'mid', meetingId: 'm' };
    for (const id of ['a', 'z']) {
      const competing = { ...speech('会员是否不支持退款？', 1), id, meetingId: 'm' };
      for (const rows of [[initial, competing, response], [response, competing, initial]]) {
        const result = traceDecisions(rows, '');
        expect(result, id).toMatchObject({ possible: [], resolved: [] });
        expect(result.open.map(q => q.sourceIds)).toEqual([['s0'], [id]]);
      }
      const unrelated = { ...competing, text: '订单是否允许退款？' };
      const control = traceDecisions([initial, unrelated, response], '');
      expect(reply.startsWith('确认') ? control.resolved : control.possible).toMatchObject([{ sourceIds: ['s0', 'mid'] }]);
    }
  });

  it('同一发言按原句位置销案并重开问题', () => {
    const result = traceDecisions([speech('会员是否支持退款？确认会员不支持退款。会员是否不支持退款？', 0)], '');
    expect(result.resolved).toMatchObject([{ before: '会员是否支持退款？', after: '确认会员不支持退款' }]);
    expect(result.open).toMatchObject([{ detail: '会员是否不支持退款？' }]);
  });

  it.each(['非会员支持退款。', '会员支持退货。', '会员不支持退款，仅限新客。', '确认非会员支持退款。',
    '确认会员支持退款，仅限首单。', '确认V2会员支持退款。', '会员支持退款吗？', '反对会员支持退款。'])(
    '对象、动作或条件不一致均不配对 · %s', reply => {
      const rows = ['会员支持退款吗？', reply].map((text, i) => ({ ...speech(text, i), meetingId: 'm' }));
      expect(traceDecisions(rows, '')).toMatchObject({ possible: [], resolved: [] });
    },
  );

  it('不同版本、先答后问、跨会疑似、同刻先后不明均不配对', () => {
    const q = speech('会员是否支持退款？', 1);
    const informal = speech('会员支持退款。', 2);
    const strict = speech('确认会员支持退款。', 2);
    for (const rows of [[q, informal], [q, { ...strict, startMs: 0 }], [q, { ...strict, startMs: q.startMs }],
      [q, { ...informal, startMs: q.startMs, meetingId: q.meetingId }],
      [speech('V1会员是否支持退款？', 1), speech('确认V2会员支持退款。', 2)]]) {
      expect(traceDecisions(rows, '')).toMatchObject({ possible: [], resolved: [] });
    }
    expect(traceDecisions([strict, q], '').resolved).toHaveLength(1);
  });

  it('窄主题不能漏掉回答被撤回或限定的证据', () => {
    for (const tail of ['撤回会员支持退款的决定。', '仅限老客。', '刚才说错了。']) {
      const rows = ['待确认，会员是否支持退款？', '确认会员支持退款。', tail]
        .map((text, i) => ({ ...speech(text, i), meetingId: 'm' }));
      for (const topic of ['退款', '待确认 退款']) {
        const result = traceDecisions(rows, topic);
        expect(result.resolved).toEqual([]);
        expect(result.open).toMatchObject([{ sourceIds: ['s0'] }]);
      }
    }
  });
});
