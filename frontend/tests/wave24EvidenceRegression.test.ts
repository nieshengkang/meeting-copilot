import { describe, expect, it } from 'vitest';
import type { Baseline, Speech } from '../src/review/model';
import { requirements } from '../src/review/requirementEvidence';
import { reviewRequirements } from '../src/review/requirements';

function say(text: string, id = 's'): Speech {
  return { id, text, speaker: '甲', meetingId: 'm', meetingTitle: '合成', startedAt: '2026-01-01', startMs: 0 };
}

function doc(text: string, heading = '', id = 'd'): Baseline {
  return { id, text, heading, filename: '合成.md', kbId: 'kb', docId: 'doc', version: 'V1' };
}

describe('H04 · 基准范围', () => {
  const old = '退款上限为100元。';
  const member = say('会员退款上限改为200元。');
  it.each([
    ['付费会员', '仅限非付费会员'], ['付费会员', '仅限未付费会员'],
    ['白金会员', '仅限非白金会员'], ['新用户', '仅限非新用户'], ['会员', '仅限未注册会员'],
    ['会员', '只限体验会员'], ['会员', '限定长期会员'],
  ])('不得截断限定对象 %s / %s', (role, heading) => {
    const current = say(role + '退款上限改为200元。');
    for (const source of [doc(old, heading), doc(heading + '。' + old)]) {
      expect(reviewRequirements([current], [source], '退款').changes[0].before).toBeUndefined();
    }
    for (const label of ['仅限' + role, '只对' + role + '生效', '仅对' + role + '开放']) {
      expect(reviewRequirements([current], [doc(old, label)], '退款').changes[0].before).toBe(old);
    }
  });
  it.each([
    [old, '仅限非会员'], [old, '售后 › 非会员'], ['仅限非会员。' + old, ''],
    [old, '不面向会员'], [old, '会员条款，待审批'], [old, '会员不可用'], [old, '仅限白金会员'],
    ['不面向会员。' + old, '会员'], ['会员条款，待审批。' + old, '会员'],
    [old + '仅限非会员。', ''], ['仅限非会员。' + old, '会员'],
    ['仅限会员。仅限首单。' + old, ''], [old, '仅针对特定客群'],
    [old + '已撤回。', '会员'], [old + '上述条款现已作废。', '会员'],
    [old + '撤回退款上限为100元的决定。', '会员'], [old, '会员 › 已撤回条款'],
    [old + '会员除外。', '会员'], ['仅限会员。' + old + '但线下门店除外。', ''],
  ])('不将不适用的条款作为旧值 %s %s', (text, heading) => {
    const [change] = reviewRequirements([member], [doc(text, heading)], '退款上限').changes;
    expect(change.before).toBeUndefined();
    expect(change.sourceIds).toEqual(['s']);
  });

  it.each([
    [old, '仅限会员'], ['仅限会员。' + old, ''], [old + '仅限会员。', ''],
    ['只适用于会员。' + old, '退款'],
  ])('同范围条款保留证据和正文条件 %s %s', (text, heading) => {
    const [change] = reviewRequirements([member], [doc(text, heading)], '退款').changes;
    expect(change.before).toBe(text);
    expect(change.sourceIds).toEqual(['s', 'd']);
  });
});

describe('H09 · 带有等值说明的边界', () => {
  it.each([
    ['100元以下（不含100元）', '<', '仅低于'],
    ['100元以下（100元除外）', '<', '仅低于'],
    ['100元以下（100元不含）', '<', '仅低于'],
    ['100元以下（100元不计入）', '<', '仅低于'],
    ['100元以下（含100元除外）', '', '待确认'],
    ['100元以上（100元除外）', '>', '仅高于'],
    ['100元以下（不包含 100 元）', '<', '仅低于'],
    ['100元（不包括100元）以上', '>', '仅高于'],
    ['100元以上（含100）', '≥', '等于和高于'],
    ['100元以下（含一百元）', '≤', '低于和等于'],
    ['100元以下（不含200元）', '', '待确认'],
    ['100元以下（不含100天）', '', '待确认'],
    ['小于等于100元（不含100元）', '', '待确认'],
  ])('等于时只有一个预期 %s', (condition, operator, expected) => {
    const line = say('退款金额' + condition + '自动通过。');
    const [rule] = requirements([line], '');
    expect(rule.limits).toEqual([expect.objectContaining({ value: 100, base: '元', operator })]);
    const { cases } = reviewRequirements([line], [], '');
    const drafts = cases.filter(c => c.kind === 'boundary');
    expect(drafts).toHaveLength(1);
    expect(drafts[0].then).toContain(expected);
    expect(drafts[0].when).toMatch(/略低于 100元.*恰好 100元.*略高于 100元/);
  });

  it('临界括注不吸收同一句的其他阈值', () => {
    const [rule] = requirements([say('退款金额100元以下（不含100元）自动通过，每日上限为200元。')], '');
    expect(rule.limits.map(l => l.key)).toEqual(['<100元', '≤200元']);
  });
});

describe('H10 · 文档查找范围和输出预算', () => {
  it.each([
    ['1. 退款上限为100元。', ''],
    ['退款上限为100元。', '1. 退款规则'],
    ['２） 退款上限为100元。', '1. 退款规则'],
  ])('列表序号不充当业务编号，引用仍逐字保留 %s / %s', (text, heading) => {
    const [change] = reviewRequirements([say('退款上限调整为200元。')], [doc(text, heading)], '').changes;
    expect(change).toMatchObject({ before: text, sourceIds: ['s', 'd'] });
  });

  it.each([
    ['1. 产品12退款上限为100元。', ''],
    ['1. 退款上限为100元。', '2. 产品12'],
    ['1.2 退款上限为100元。', ''],
    ['1. 退款上限为100元。', 'V2.3.0'],
    ['1. 退款上限为100元。', '2. 仅限企业会员'],
    ['1. 退款上限为100元。2. 已撤回。', ''],
    ['1. 退款上限为100元。2. 撤回退款上限为100元的决定。', ''],
  ])('文档序号不能遮蔽适用边界或撤回说明 %s / %s', (text, heading) => {
    const [change] = reviewRequirements([say('退款上限调整为200元。')], [doc(text, heading)], '').changes;
    expect(change.before).toBeUndefined();
    expect(change.sourceIds).toEqual(['s']);
  });

  it('只有文档行首的序号可忽略，标题及正文中的对象编号仍需一致', () => {
    const speech = say('产品12退款上限调整为200元。');
    const correct = doc('1. 退款上限为100元。', '2. 产品12', 'correct');
    const other = doc('2. 产品13退款上限为80元。');
    const [change] = reviewRequirements([speech], [other, correct], '').changes;
    expect(change).toMatchObject({ before: correct.text, sourceIds: ['s', 'correct'] });
  });

  it.each(['产品线', '应用', '区域', '优惠券', '子系统', '业务对象'])('保留%s的完整数字编号', name => {
    const speech = say(name + '1退款上限改为200元。');
    const baseline = doc(name + '2退款上限为100元。');
    const correct = doc(name + '1退款上限为150元。', '', 'correct');
    const [change] = reviewRequirements([speech], [baseline, correct], '退款上限').changes;
    expect(change.before).toBe(correct.text);
    expect(change.sourceIds).toEqual(['s', 'correct']);
  });

  it('复合多主题只在同一项决策内匹配，禁止跨项拼接分词', () => {
    const input = [say('决定API响应为成功，决定页面下载上限为40次。')];
    expect(reviewRequirements(input, [], 'api 上限').cases).toEqual([]);
    expect(reviewRequirements(input, [], 'API').cases.some(c => c.kind === 'boundary')).toBe(false);
    const found = reviewRequirements(input, [], '页面 上限');
    expect(found.cases.filter(c => c.kind === 'boundary')).toHaveLength(1);
    expect(found.changes[0].after).not.toContain('API');
  });

  it('400 个产品与 1600 条规则严格按产品及适用范围匹配', () => {
    const speech = Array.from({ length: 400 }, (_, i) =>
      say('产品' + i + '单笔退款上限调整为' + (i + 200) + '元。', 's' + i));
    const old = (i: number) => '产品' + i + '单笔退款上限为' + (i + 100) + '元。';
    const documents = Array.from({ length: 40 }, (_, c) =>
      doc(Array.from({ length: 40 }, (_, i) => old(40 * c + i)).join(''), '', 'd' + c));
    const { changes, risks } = reviewRequirements(speech, documents, '');
    expect(changes).toHaveLength(400);
    expect(changes.reduce((sum, item) => sum + (item.before?.length ?? 0), 0)).toBeLessThan(10000);
    for (const [i, item] of changes.entries()) {
      expect(item.before).toBe(old(i));
      expect(item.sourceIds).toEqual(['s' + i, 'd' + Math.floor(i / 40)]);
    }
    expect(risks.some(item => item.title.includes('冲突'))).toBe(false);
  });

  it.each(['产品0', '产品10', '产品012', '产品', '商品12', '产品12-1'])(
    '不把 %s 作为产品12的旧值', (other) => {
      const { changes } = reviewRequirements([say('产品12退款上限改为200元。')], [doc(other + '退款上限为100元。')], '');
      expect(changes[0].before).toBeUndefined();
    },
  );

  it('完整编号可来自标题，同片段重复描述不会耗尽候选数', () => {
    const old = '退款上限为100元。';
    const docs = [doc(old.repeat(10), '产品 12'), doc(old, '产品13', 'other')];
    const { changes } = reviewRequirements([say('产品１２退款上限改为200元。')], docs, '');
    expect(changes[0]).toMatchObject({ before: old, sourceIds: ['s', 'd'] });
  });

  it.each([
    Array.from({ length: 9 }, (_, n) => '退款上限为' + (n + 1) + '元。').join(''),
    '退款上限为100元' + ' '.repeat(2500) + '。',
    '退款上限为100元。'.repeat(150),
  ])('候选数量、正文或扫描预算超限均不选首条作为旧值 %#', (text) => {
    const { changes, cases } = reviewRequirements([say('退款上限为200元。')], [doc(text)], '');
    expect(changes[0]).toMatchObject({ sourceIds: ['s'], level: 'attention' });
    expect(changes[0].before).toBeUndefined();
    expect(cases.every(c => c.then.includes('待确认'))).toBe(true);
  });
});
