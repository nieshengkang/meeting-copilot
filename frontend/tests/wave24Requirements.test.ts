import { describe, expect, it } from 'vitest';
import type { Baseline, Speech } from '../src/review/model';
import { reviewRequirements } from '../src/review/requirements';

function speech(text: string, id = '句子'): Speech {
  return {
    id, text, meetingId: 'm', meetingTitle: '退款规则', speaker: '甲', startMs: 2000, startedAt: '2026-12-26',
  };
}
function base(text: string, id = '片段', version = 'V1', heading = ''): Baseline {
  return { id, text, version, heading, docId: 'd', kbId: 'k', filename: '规则.md' };
}

describe('Wave 24 · 需求对照与证据边界', () => {
  it('词项重合不足时解释缺口，不把文档当作旧值或线索', () => {
    const [change] = reviewRequirements([speech('财务凭证批量下载上限改为200份。')], [
      base('专用设备采购验收凭证附件审核材料上限为100份。'),
    ], '').changes;
    expect(change.detail).toContain('重合不足以确认是同一条规则');
    expect(change.sourceIds).toEqual(['句子']);
    expect(change.before).toBeUndefined();
    expect(change.weak).toBeUndefined();
  });

  it('不同条件的反向用例各自带上原话，不补造结果', () => {
    const lines = [speech('仅限会员申请退款。', 'a'), speech('仅限管理员下载文件。', 'b')];
    const cases = reviewRequirements(lines, [], '').cases.filter(c => c.title.startsWith('反向分支'));
    expect(cases).toHaveLength(2);
    for (const [i, item] of cases.entries()) {
      expect(item.given).toContain(lines[i].text);
      expect(item.sourceIds).toEqual([lines[i].id]);
      expect(item.testable).toBe(false);
      expect(item.missing).toContain('可观察预期');
    }
  });

  it('B2-04-B 区分未查询、无合格条款、词项不相交、通用词、互斥动作和版本冲突', () => {
    const current = [speech('报销凭证批量下载上限改为200份。')];
    const clauses = [base('报销凭证批量下载上限为100份。'), base('报销凭证批量下载上限为120份。', 'b', 'V2')];
    const inputs = [
      [], [base('已作废。')], [base('退货期限为7天。')], [base('批量查询上限为10份。')],
      [base('报销凭证批量上传上限为100份。')], clauses,
    ];
    const findings = inputs.map(docs => reviewRequirements(current, docs, '').changes[0]);
    expect(findings[0].detail).toContain('未查询');
    for (const finding of findings.slice(1, 5)) expect(finding.detail).toContain('知识库中未找到相关内容');
    expect(findings[5].level).toBe('attention');
    expect(new Set(findings.map(f => f.detail)).size).toBe(6);
    for (const finding of findings) {
      expect(finding.before).toBeUndefined();
      expect(finding.weak).toBeUndefined();
    }
  });

  it('不从孤立的操作词生成变更或用例，保留带有明确对象的原话', () => {
    const result = reviewRequirements([speech('新增的，', 'a'), speech('嗯，新增', 'b'), speech('新增退款入口。', 'c')], [], '');
    expect(result.changes.map(x => x.sourceIds)).toEqual([['c']]);
    expect(result.cases.length).toBeGreaterThan(0);
    expect(result.cases.every(x => x.sourceIds.join() === 'c')).toBe(true);
  });

  it('空材料、闲聊、未命中的主题不产生结论，不能仅凭会议标题匹配', () => {
    const empty = { changes: [], gaps: [], risks: [], impacts: [], cases: [] };
    expect(reviewRequirements([], [base('退款时限为7天。')], '')).toEqual(empty);
    expect(reviewRequirements([speech('喂，能听到吗？会议还有5分钟。')], [], '')).toEqual(empty);
    expect(reviewRequirements([speech('提现上限为100元。')], [], '退款')).toEqual(empty);
  });

  it('按原句筛选多词主题，原封保留正文与跨会议、跨库的复合引用', () => {
    const a = JSON.stringify(['speech', 'meeting', '01']);
    const b = JSON.stringify(['document', 'kb-1', 'doc', 'V1', '01']);
    const after = 'VIP 退款时限由七天调整为 14 天。';
    const before = 'VIP 退款时限为七天。';
    const now = Object.freeze([Object.freeze(speech(`提现上限为 10 元。${after}新增退款入口。`, a))]);
    const old = Object.freeze([base(`会员规则。${before}提现上限为 100 元。`, b)]);
    const report = reviewRequirements(now, old, ' vip  退款 ');
    expect(report.changes).toEqual([expect.objectContaining({ title: '修改提议', before, after, sourceIds: [a, b] })]);
    for (const item of Object.values(report).flat()) {
      expect(item.sourceIds).toContain(a);
      expect(item.sourceIds.every((id: string) => [a, b].includes(id))).toBe(true);
      expect(JSON.stringify(item)).not.toContain('提现');
    }
    expect(reviewRequirements(now, old, ' vip  退款 ')).toEqual(report);
  });

  it('不把通用词、相同数值、不同单位维度或其他适用人群当成历史依据', () => {
    const old = [
      base('会员提现上限为100元。', '提现'),
      base('普通用户退款上限为100元。', '普通'),
      base('会员退款时限为7天。', '时长'),
      base('退款规则', '标题'),
      base('会员退款上限为100元吗？', '提问'),
      base('用户可以提交申请，上限为100元。', '通用'),
    ];
    const report = reviewRequirements([speech('会员退款上限从100元改成200元。')], old, '');
    expect(report.changes[0].sourceIds).toEqual(['句子']);
    expect(report.changes[0]).not.toHaveProperty('before');
    expect(report.changes[0].detail).toContain('知识库中未找到相关内容');
    expect(report.changes[0].title).toContain('修改');
  });

  it('基准章节名可限定无主语的数值条款，正文已有其他对象时不能靠标题嫁接', () => {
    const report = reviewRequirements([speech('退款上限改为200元。')], [
      base('上限为100元。', 'a', 'V1', '退款'),
      base('提现上限为100元。', 'b', 'V1', '退款'),
    ], '');
    expect(report.changes[0]).toMatchObject({ before: '上限为100元。', sourceIds: ['句子', 'a'] });
  });

  it.each([
    ['新增报销凭证上传入口。', '新增'],
    ['删除报销凭证上传入口。', '删除'],
    ['下线旧版导出功能。', '删除'],
    ['提现金额上限调整为五百元。', '修改'],
    ['维持原退款规则不变。', '保留'],
  ])('只用明确措辞标记范围，%s', (text, intent) => {
    const change = reviewRequirements([speech(text)], [], '').changes[0];
    expect(change.title).toContain(intent);
    expect(change.after).toBe(text);
    expect(change.before).toBeUndefined();
  });

  it.each(['不允许删除退款记录。', '取消订单后必须退款。', '是否取消退款审批？', '暂不新增会员入口。'])(
    '不把否定、提问和交易动作当成已确认的产品增删，%s', (text) => {
      const change = reviewRequirements([speech(text)], [], '').changes[0];
      expect(change.title).not.toMatch(/删除提议|新增提议|已确定/);
      expect(change.title).toContain('核对');
    },
  );

  it('重复发言合并来源，重复基准不作为冲突，未变内容明确显示', () => {
    const text = '退款时限为7天。';
    const report = reviewRequirements([speech(text, 'a'), speech(text, 'b'), speech(text, 'b')], [
      base(text, 'v1'), base(text, 'v2', 'V1'),
    ], '');
    expect(report.changes).toEqual([expect.objectContaining({
      title: '与基准原文一致', sourceIds: ['a', 'b', 'v1', 'v2'], before: text, after: text,
    })]);
    expect(report.risks.some((r) => r.title.includes('版本'))).toBe(false);
    expect(report.cases.every((c) => c.sourceIds.join() === 'a,b')).toBe(true);
  });

  it('不同计量口径的版本冲突仅作风险提示，保留可回查的出处', () => {
    const report = reviewRequirements([speech('退款时限改为10天。')], [
      base('退款时限为7天。', 'v2', 'V2'),
      base('退款时限为3个工作日。', 'v1'),
    ], '');
    const [comparison] = report.changes;
    expect(comparison.level).toBe('attention');
    expect(comparison.before).toBeUndefined();
    expect(comparison.detail).toContain('V1');
    expect(comparison.detail).toContain('V2');
    expect(report.risks.find((r) => r.title.includes('版本'))?.sourceIds).toEqual(['句子', 'v1', 'v2']);
    expect(report.cases.every((c) => c.then.includes('待确认'))).toBe(true);
  });
});

describe('CCR-030 B1-06-B · 业务条件与版本', () => {
  it.each(['适用会员。','上述规则仅会员可用。','退款期限不再执行。'])('B2 文末限定不能直接或间接引用 %s', tail=>{
    for(const claim of ['退款期限为7天。','退款期限明确规定为7天。']){
      const change=reviewRequirements([speech('退款期限改为14天。')],[base(claim+tail)],'退款期限').changes[0];
      expect(change.before).toBeUndefined();
      expect(change.weak).toBeUndefined();
    }
  });
  it.each([
    ['余额超过500元时转入上限改为200元。','余额超过300元时转入上限改为100元。',''],
    ['退款上限改为200元。','退款上限为100元。退款上限已撤回。',''],
    ['会员退款上限改为200元。','退款上限为100元。','已签约会员'],
    ['会员退款上限改为200元。','退款上限为100元。','会员且已签约'],
  ])('跨条件或失效旧值禁引 %s / %s / %s',(current,previous,heading)=>{
    expect(reviewRequirements([speech(current)],[base(previous,'doc','V1',heading)],'').changes[0].before).toBeUndefined();
  });
  it('同名异版逐字一致也不代选生效版本',()=>{
    const text='会员退款上限为100元。';
    const result=reviewRequirements([speech('会员退款上限改为200元。')],[base(text,'a'),base(text,'b','V2')],'');
    expect(result.changes[0]).toMatchObject({level:'attention',sourceIds:['句子','a','b']});
    expect(result.changes[0].before).toBeUndefined();
  });
  it.each([
    ['资金账户余额转入上限改为200元。', '资金账户余额转出上限为100元。'],
    ['资金账户余额转出上限改为200元。', '资金账户余额转入上限为100元。'],
    ['报销凭证批量导入上限改为200份。', '报销凭证批量导出上限为100份。'],
    ['报销凭证批量提交上限改为200份。', '报销凭证批量申请上限为100份。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量上限为100份。'],
    ['报销凭证批量下载上限改为200份。', '报销发票批量下载上限为100份。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载上限为100张。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载为100份。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载下限为100份。'],
    ['报销凭证批量下载下限改为200份。', '报销凭证批量下载上限为100份。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载上限为100份，仅限已签约。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载上限为100份，每月不超过300份。'],
    ['余额超过500元时转入上限改为200元。', '余额超过300元时转入上限为100元。'],
    ['会员退款上限改为200元。', '仅限会员且已签约。退款上限为100元。'],
    ['会员退款上限改为200元。', '非会员退款上限为100元。'],
    ['非会员退款上限改为200元。', '会员退款上限为100元。'],
    ['会员退款上限改为200元。', '退款上限为100元。'],
    ['退款时限改为14天。', '退款时限为7个工作日。'],
    ['报销凭证容量上限改为200MB。', '报销凭证容量上限为100GB。'],
    ['允许报销凭证批量下载。', '禁止报销凭证批量下载。'],
    ['禁止报销凭证批量下载。', '允许报销凭证批量下载。'],
  ])('缺失或不相容的条件不能充当旧值，%s / %s', (after, before) => {
    const [change] = reviewRequirements([speech(after)], [base(before)], '').changes;
    expect(change.before).toBeUndefined();
    expect(change.sourceIds).toEqual(['句子']);
    expect(change.title).not.toContain('新增');
  });

  it.each([
    ['资金账户余额转入上限改为200元。', '资金账户余额转入上限为100元。'],
    ['资金账户余额转出上限改为200元。', '资金账户余额转出上限为100元。'],
    ['会员退款上限改为20000元。', '会员退款上限为1万元。'],
    ['非会员退款上限改为200元。', '非会员退款上限为100元。'],
    ['支付超时上限改为2分钟。', '支付超时上限为60秒。'],
    ['支付超时上限改为2000ms。', '支付超时上限为1s。'],
    ['报销凭证批量下载上限改为200份。', '报销凭证批量下载不得超过100份。'],
  ])('保留相同条件及原有等价单位，%s / %s', (after, before) => {
    const [change] = reviewRequirements([speech(after)], [base(before)], '').changes;
    expect(change).toMatchObject({ before, sourceIds: ['句子', '片段'] });
  });

  it('章节动作可限定无主语条款，不能把互斥的标题和正文拼为依据', () => {
    const current = speech('报销凭证批量下载上限改为200份。');
    const correct = base('上限为100份。', '下载', 'V1', '报销凭证批量下载');
    const opposite = base('上限为100份。', '上传', 'V1', '报销凭证批量上传');
    const mixed = base('报销凭证批量下载上限为150份。', '错位', 'V1', '报销凭证批量上传');
    const [change] = reviewRequirements([current], [opposite, mixed, correct], '').changes;
    expect(change).toMatchObject({ before: correct.text, sourceIds: ['句子', '下载'] });
  });

  it.each([
    ['禁止报销凭证批量下载', 'V1'], ['仅限会员且已签约', 'V1'], ['仅限会员', ''],
  ])('不能忽略标题中的否定、附加条件或缺失的版本，%s %s', (heading, version) => {
    const [change] = reviewRequirements([speech('会员报销凭证批量下载上限改为200份。')], [
      base('会员报销凭证批量下载上限为100份。', 'doc', version, heading),
    ], '').changes;
    expect(change.before).toBeUndefined();
    expect(change.sourceIds).toEqual(['句子']);
  });

  it('同名异版按相同范围核对，重复版本冲突不得凭顺序择一', () => {
    const current = speech('会员退款上限改为200元。');
    const one = base('会员退款上限为100元。', 'a', 'V1');
    const two = base('会员退款上限为150元。', 'b', 'V2');
    const excluded = base('非会员退款上限为150元。', 'c', 'V2');
    for (const rows of [[one, two], [two, one]]) {
      const [change] = reviewRequirements([current], rows, '').changes;
      expect(change.before).toBeUndefined();
      expect(change.level).toBe('attention');
      expect(change.sourceIds).toEqual(['句子', 'a', 'b']);
      expect(change.detail).toMatch(/V1.*V2/);
    }
    for (const rows of [[one, excluded], [excluded, one]]) {
      const [change] = reviewRequirements([current], rows, '').changes;
      expect(change).toMatchObject({ before: one.text, sourceIds: ['句子', 'a'] });
    }
  });
});

describe('Wave 24 · 条件和业务风险', () => {
  it('同范围冲突保留双方证据，会员、普通用户以及提问分开处理', () => {
    const report = reviewRequirements([
      speech('会员退款时限为7天。', '甲'), speech('普通用户退款时限为3天。', '乙'),
      speech('会员退款时限为14天。', '丙'), speech('会员退款时限改为30天吗？', '丁'),
    ], [], '');
    const conflicts = report.risks.filter((r) => r.title.includes('冲突'));
    expect(conflicts).toHaveLength(1);
    expect(conflicts[0].sourceIds).toEqual(['甲', '丙']);
    expect(report.cases.filter((c) => c.sourceIds[0] !== '乙').every((c) => c.then.includes('待确认'))).toBe(true);
  });

  it.each([
    ['提现上限为一万元。', '提现上限为10,000元。'],
    ['退款上限为100元。', '退款下限为10元。'],
    ['支付超时上限为1分钟。', '支付超时上限为60秒。'],
    ['每笔退款上限为100元。', '每天退款上限为500元。'],
  ])('等价单位、上下界和不同周期不互相覆盖，%s %s', (left, right) => {
    const report = reviewRequirements([speech(left, '1'), speech(right, '2')], [], '');
    expect(report.changes).toHaveLength(2);
    expect(report.risks.some((r) => r.title.includes('冲突'))).toBe(false);
  });

  it('允许与禁止、工作日与自然日均提示核对', () => {
    const report = reviewRequirements([
      speech('允许退款。', '允许'), speech('禁止退款。', '禁止'),
      speech('退款时限为七个工作日。', '工作'), speech('退款时限为7个自然日。', '自然'),
    ], [], '');
    expect(report.risks.filter((r) => r.title.includes('冲突')).map((r) => r.sourceIds))
      .toEqual([['允许', '禁止'], ['工作', '自然']]);
  });

  it('有反向分支和去重保护时不再追问相同缺口', () => {
    const missing = reviewRequirements([speech('如果审批通过则自动退款。')], [], '');
    expect(missing.gaps.map((g) => g.title).join()).toMatch(/反向分支.*幂等/);
    const present = reviewRequirements([speech('如果审批通过则自动退款，否则人工复核，回调必须幂等。')], [], '');
    expect(present.gaps.map((g) => g.title).join()).not.toMatch(/反向分支|幂等与重复执行/);
    expect(present.impacts.some((i) => i.title.includes('幂等'))).toBe(true);
  });
});

describe('Wave 24 · 复审回归', () => {
  it.each([
    '禁止新增退款功能。',
    '不能下线退款功能。',
    '退款金额上限改为200元，未通过。',
    '撤回退款金额上限改为200元的决定。',
    '退款金额上限改为200元吗。',
    '退款上限能不能改为200元呢！',
    '退款金额上限改为200元的提议已被否决。',
  ])('未生效的发言不推断增删改，也不写入确定的验收结果，%s', (text) => {
    const report = reviewRequirements([speech(text)], [], '');
    expect(report.changes[0].title).toContain('待核对');
    expect(report.changes[0].title).not.toMatch(/新增|修改|删除/);
    for (const row of report.cases) {
      expect(row.then).toContain('待确认');
      expect(row.then).not.toMatch(/符合该|仅低于|仅高于|等于也不满足|是否被阻止/);
    }
  });

  it.each([
    '退款上限为100元的决定已撤回。',
    '退款上限为100元的决定无效。',
    '退款上限为100元，已取消。',
    '退款上限为100元，未定。',
    '退款上限为100元，没定。',
    '退款上限为100元，刚才口误。',
    '退款上限为100元，先不执行。',
    '退款上限为100元可以么。',
    '退款上限为100元仅举例。',
    '退款上限为100元，待审批。',
    '退款上限为100元吗。',
    '退款上限为100元，未通过。',
    '退款上限不能改为100元。',
    '退款上限暂不改为100元。',
    '退款下限为100元。',
    '退款金额至少100元。',
  ])('撤回、疑问、否定变更和下限不作为上限的依据，%s', (old) => {
    const report = reviewRequirements([speech('退款上限改为200元。')], [base(old)], '');
    expect(report.changes[0]).not.toHaveProperty('before');
    expect(report.changes[0].sourceIds).toEqual(['句子']);
    expect(report.changes[0].detail).toContain('知识库中未找到相关内容');
  });

  it('审批通过的条款与被取消的提议同一片段时保留已确认的依据', () => {
    const old = '退款上限为100元。退款上限为150元，已取消。';
    const [change] = reviewRequirements([speech('退款上限改为200元，已获批准。')], [base(old)], '').changes;
    expect(change.before).toBe('退款上限为100元。');
    expect(change.title).toContain('修改');
  });

  it('有效条款与被否决的提议在同一片段时只引用有效原句', () => {
    const old = '退款上限为100元。退款上限改为150元的决定已撤回。';
    const [change] = reviewRequirements([speech('退款上限改为200元。')], [base(old)], '').changes;
    expect(change.before).toBe('退款上限为100元。');
    expect(change.level).toBe('review');
  });

  it('英文关键词按标识符边界查找，兼容中英文混排并检查后续命中', () => {
    const current = [
      speech('OpenAPI上限改为10次。', '1'), speech('APIv2上限改为11次。', '2'),
      speech('内部api上限改为12次。', '3'), speech('OpenAPI和ＡＰＩ均需校验权限。', '4'),
      speech('my_API必须登录。', '5'),
    ];
    expect(reviewRequirements(current, [], 'API').changes.map((c) => c.sourceIds)).toEqual([['3'], ['4']]);
  });
});
