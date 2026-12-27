import { describe, expect, it } from 'vitest';
import { reviewRequirements } from '../src/review/requirements';

function review(text: string, topic = '') {
  return reviewRequirements([{
    id: '本次发言', text, speaker: '甲', meetingId: 'm', meetingTitle: '验收', startMs: 0, startedAt: '2026-12-26',
  }], [], topic);
}

describe('Wave 26 · 有证据的验收边界', () => {
  it('B2-06 64 项仍完整起草，65 项整次拒绝',()=>{
    const run=(n:number)=>review('退款上限'+Array.from({length:n},(_,i)=>(i+1)+'元').join('、')+'。');
    expect(run(64).cases.filter(row=>row.kind==='boundary')).toHaveLength(64);
    expect(()=>run(65)).toThrow(RangeError);
  });
  it('B2-05 仅按明确输入、操作、预期与前提给出可判定用例',()=>{
    const checks=review('决定会员提交101元退款时显示超限。').cases.filter(c=>c.testable);
    expect(checks).toEqual([expect.objectContaining({
      given:'会员',when:'提交101元退款',then:'显示超限',sourceIds:['本次发言'],
    })]);
    for(const text of ['退款上限100元。','待确认，会员提交101元退款时显示超限。','决定会员提交101元退款时显示超限。仅限海外。',
      '决定会员提交101元退款时显示超限。撤回会员提交101元退款时显示超限。']){
      const drafts=review(text).cases;
      expect(drafts.length).toBeGreaterThan(0);
      expect(drafts.every(d=>!d.testable && d.missing?.length),text).toBeTruthy();
    }
  });
  it('B2-05 相同条件的提议仅显示一次，来源合并且不同输入分开',()=>{
    const cases=reviewRequirements(['决定会员提交101元退款时显示超限。','决定会员提交101元退款时显示超限！',
      '决定会员提交102元退款时显示超限。','决定访客提交101元退款时显示超限。'].map((text,i)=>({
      text,id:'u'+i,startMs:i,meetingId:'m',meetingTitle:'m',speaker:'x',startedAt:'2026-12-01',
    })),[],'').cases.filter(c=>c.testable);
    expect(cases.map(c=>c.sourceIds)).toEqual([['u0','u1'],['u2'],['u3']]);
  });
  it('B2-05 同一条件的互斥结果不能进入可判定栏',()=>{
    for(const topic of ['','超限','成功']) {
      const negative=review('决定会员提交101元退款时显示超限。决定会员提交101元退款时不显示超限。',topic);
      expect(negative.cases.some(c=>c.testable)).toBe(false);
      const cases=review('决定会员提交101元退款时显示超限。决定会员提交101元退款时显示成功。',topic).cases;
      expect(cases.some(c=>c.testable)).toBe(false);
    }
  });
  it.each([
    '的决定无效', '，已取消', '，没定', '，未定', '，刚才口误', '，先不执行', '可以么', '仅举例', '，待审批',
  ])('未确定的上限不能推导出截然确定的等值预期，句尾“%s”', (suffix) => {
    const report = review('退款上限改为200元' + suffix + '。');
    expect(report.changes[0].title).toContain('待核对');
    const boundary = report.cases.find(c => c.kind === 'boundary');
    expect(boundary?.then).toContain('待确认');
    expect(boundary?.then).not.toContain('符合该上限');
  });

  it.each([
    '退款上限改为200元，审批通过。', '已通过审批，退款上限改为200元。',
    '审批未通过时退款上限为200元。', '订单已取消后退款上限为200元。',
  ])('审批结论与真实业务条件不混淆，%s', (text) => {
    expect(review(text).cases.find(c => c.kind === 'boundary')?.then).toContain('符合该上限');
  });

  it.each([
    ['退款金额大于或等于100元。', '100元', '等于和高于'],
    ['退款金额低于或等于100元。', '100元', '低于和等于'],
    ['退款金额100元以下（不含）自动通过。', '100元', '仅低于'],
    ['退款金额100元以上（不含）自动通过。', '100元', '仅高于'],
    ['退款金额大于100元（含）自动通过。', '100元', '等于和高于'],
    ['退款金额不得小于等于100元。', '100元', '仅高于'],
    ['退款金额不得大于或等于100元。', '100元', '仅低于'],
    ['退款金额不能低于100元。', '100元', '等于和高于'],
    ['提现金额超过100元需审核。', '100元', '仅高于'],
    ['提现金额至少100元。', '100元', '等于和高于'],
    ['提现金额不得低于100元。', '100元', '等于和高于'],
    ['退款金额小于100元可以自动通过。', '100元', '仅低于'],
    ['退款金额大于等于100元需要审批。', '100元', '等于和高于'],
    ['优惠比例不得超过12.50%。', '12.50%', '低于和等于'],
    ['单次报销上限为1,000.50元。', '1,000.50元', '低于和等于'],
    ['上传文件大小 ≤ 50 MB。', '50 MB', '低于和等于'],
    ['付款失败最多重试三次。', '三次', '低于和等于'],
  ])('保留临界值和比较方向，%s', (text, value, expected) => {
    const cases = review(text).cases.filter((c) => c.kind === 'boundary');
    expect(cases).toHaveLength(1);
    const [draft] = cases;
    expect(draft.when).toContain(`略低于 ${value}`);
    expect(draft.when).toContain(`恰好 ${value}`);
    expect(draft.when).toContain(`略高于 ${value}`);
    expect(draft.then).toContain(expected);
    expect(draft.sourceIds).toEqual(['本次发言']);
  });

  it.each(['退款金额小于100元以上。', '退款金额大于等于100元（不含）自动通过。'])(
    '前后条件相反时仅提示复核，%s', (text) => {
      const [draft] = review(text).cases.filter((c) => c.kind === 'boundary');
      expect(draft.then).toContain('待确认');
      expect(draft.then).not.toMatch(/符合该|仅低于|仅高于|等于也不满足/);
    },
  );

  it('替换旧值不丢失其他条件，不把旧值当作新边界', () => {
    const { cases } = review('退款每笔上限由1000元改为500元，每日总上限改为2000元，时限改为7个工作日。');
    const boundaries = cases.filter((c) => c.kind === 'boundary');
    expect(boundaries).toHaveLength(3);
    expect(boundaries.map((c) => c.when).join('')).toMatch(/500元.*2000元.*7个工作日/);
    expect(boundaries.map((c) => c.when).join('')).not.toContain('1000元');
    expect(boundaries[0].then).toContain('上限');
    expect(boundaries[2].then).toContain('待确认');
  });

  it.each([
    ['退款上限由100元，调整为200元。', '低于和等于'],
    ['退款下限从 100 元, 改为 200元。', '等于和高于'],
    ['退款上限由100元，调整为200元（不含）。', '仅低于'],
  ])('明确替换值之间的停顿不把旧值变成验收边界 %s', (text, relation) => {
    const cases = review(text).cases.filter(c => c.kind === 'boundary');
    expect(cases).toHaveLength(1);
    expect(cases[0].when).toContain('恰好 200元');
    expect(cases[0].then).toContain(relation);
  });

  it('暂停后的新主语或不同量纲不能消去独立的旧条件', () => {
    for (const text of ['退款每笔上限由100元，每日总上限调整为200元。', '退款最多3次，时限改为14天。']) {
      expect(review(text).cases.filter(c => c.kind === 'boundary')).toHaveLength(2);
    }
  });

  it('共享单位的两个端点均生成用例，未说是否含端点就保留疑问', () => {
    const result = review('退款时限调整为3至5个工作日。');
    const boundaries = result.cases.filter((c) => c.kind === 'boundary');
    expect(boundaries.map((c) => c.when).join('')).toMatch(/3个工作日.*5个工作日/);
    expect(boundaries.every((c) => c.then.includes('待确认'))).toBe(true);
    expect(result.gaps.some((g) => g.title.includes('界值'))).toBe(true);
    expect(result.impacts.some((i) => i.detail.includes('起算'))).toBe(true);
  });

  it('缺少尺度时不发明数值，提问不写成既定验收结论', () => {
    const report = review('退款要尽快处理，是否调整处理时限？');
    expect(report.cases.length).toBeGreaterThan(0);
    expect(report.cases.every((c) => c.then.includes('待确认'))).toBe(true);
    expect(report.cases.some((c) => c.kind === 'boundary')).toBe(false);
    expect(report.gaps.some((g) => g.title.includes('尺度'))).toBe(true);
    expect(JSON.stringify(report.cases)).not.toMatch(/\d/);
  });
});

describe('Wave 26 · 技术影响与多场景验收草稿', () => {
  it('按原句检查主流程、反向条件、权限撤销、并发、失败恢复和重复操作', () => {
    const report = review('仅允许管理员审批超过500元的退款申请，支付超时后可重试。');
    expect(new Set(report.cases.map((c) => c.kind))).toEqual(new Set(['positive', 'boundary', 'negative', 'exception']));
    const actions = report.cases.map((c) => c.when).join('、');
    expect(actions).toContain('撤销');
    expect(actions).toContain('并发提交');
    expect(actions).toContain('未刷新');
    expect(actions).toContain('响应超时');
    const titles = report.impacts.map((i) => i.title).join('、');
    expect(titles).toMatch(/阈值.*权限.*幂等.*异常恢复.*状态流转/);
    for (const draft of report.cases) {
      expect(draft.sourceIds).toEqual(['本次发言']);
      expect(draft.given && draft.when && draft.then).toBeTruthy();
    }
    expect(JSON.stringify(report)).not.toMatch(/Redis|MySQL|SQLite|Kafka|\/api\/|\.tsx/);
  });

  it('禁止操作从反例开始，明确拒绝和恢复语句保留为核查用例', () => {
    const report = review('未授权的普通用户禁止导出手机号。支付失败时提示用户并转人工。');
    expect(report.cases[0]).toMatchObject({ kind: 'negative', then: expect.stringContaining('阻止') });
    expect(report.cases.find((c) => c.title.includes('敏感数据'))?.given).toContain('虚构');
    expect(report.impacts.some((i) => i.title.includes('异常恢复'))).toBe(true);
    expect(report.gaps.some((g) => g.title.includes('异常恢复'))).toBe(false);
    expect(report.gaps.some((g) => g.title.includes('权限与可见范围'))).toBe(false);
  });

  it('字段删除覆盖旧版和存量兼容，明确选择主题时不夹带其他功能场景', () => {
    const report = review('删除报销凭证编号字段。支付失败必须重试。', '报销');
    expect(report.cases.some((c) => c.when.includes('复走原路径'))).toBe(true);
    expect(report.cases.some((c) => c.title.includes('历史兼容'))).toBe(true);
    expect(report.impacts.some((i) => i.title.includes('字段与接口兼容'))).toBe(true);
    expect(JSON.stringify(report)).not.toMatch(/支付失败|异常恢复|幂等与重复执行/);
  });

  it('不同句子的技术检查与验收场景独立引用', () => {
    const report = reviewRequirements(['客户手机号必须脱敏。', '发放优惠券失败后需要重试。'].map((text, index) => ({
      id: `m/${index}`, meetingId: 'm', startedAt: '', speaker: '乙', meetingTitle: '', startMs: index * 1000, text,
    })), [], '');
    for (const row of [...report.cases, ...report.impacts]) {
      expect(row.sourceIds).toEqual(row.title.includes('手机号') ? ['m/0'] : ['m/1']);
    }
    expect(report.cases.some((c) => c.sourceIds[0] === 'm/1' && c.kind === 'exception')).toBe(true);
  });
});
