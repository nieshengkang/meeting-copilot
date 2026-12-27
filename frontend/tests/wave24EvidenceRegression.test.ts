import { describe, expect, it } from 'vitest';
import type { Baseline, Speech } from '../src/review/model';
import { requirements } from '../src/review/requirementEvidence';
import { reviewRequirements } from '../src/review/requirements';
import { checkSnapshot, readSnapshot, ScopeError, type ReviewReader, type ReviewScope } from '../src/review/sources';

function say(text: string, id = 's'): Speech {
  return { id, text, speaker: '甲', meetingId: 'm', meetingTitle: '合成', startedAt: '2026-01-01', startMs: 0 };
}

function doc(text: string, heading = '', id = 'd'): Baseline {
  return { id, text, heading, filename: '合成.md', kbId: 'kb', docId: 'doc', version: 'V1' };
}

function chunks(...lines: string[]): Baseline[] {
  return lines.map((text, chunkIndex) => ({ ...doc(text, '售后', 'p' + chunkIndex), chunkIndex }));
}

describe('CCR-030 B2-03 · 文档顺序与局部例外', () => {
  const old = '退款上限为100元。';
  const excluded = '物流查询不适用境外订单。';
  const after = '关于退款上限，今天决定改为200元。';
  const now = say('退款上限改为200元。');
  const review = (sources: Baseline[]) => reviewRequirements([now], sources, '退款').changes[0];

  it.each([
    [excluded + old, old], ['1. ' + excluded + '\n2. ' + old, '2. ' + old], [old, old],
  ])('只恢复独立对象的原始条款，保留口语原句和序号 %s', (text, before) => {
    const [change] = reviewRequirements([say(after)], [doc(text)], '退款').changes;
    expect(change).toMatchObject({ before, after, sourceIds: ['s', 'd'] });
  });

  it('按同文档序号恢复上下文，不用片段 ID 或输入位置定序', () => {
    const ordered = chunks(excluded, old);
    expect(review([...ordered].reverse())).toMatchObject({ before: old, sourceIds: ['s', 'p1'] });
    const qualified = chunks('仅限会员。', old).reverse();
    const [change] = reviewRequirements([say('会员退款上限改为200元。')], qualified, '退款').changes;
    expect(change).toMatchObject({ before: '仅限会员。' + old, sourceIds: ['s', 'p0', 'p1'] });
  });

  it('同级独立列表项可恢复，孤立换行和同对象换序号都不清除例外', () => {
    const input = [say('积分上限改为200个。')];
    for (const [text, expected] of [
      ['1. 运费不适用境外订单。\n2. 积分上限为100个。', '2. 积分上限为100个。'],
      ['运费不适用境外订单。\n积分上限为100个。', undefined],
      ['1. 积分不适用境外订单。\n2. 积分上限为100个。', undefined],
    ] as const) {
      const [change] = reviewRequirements(input, [doc(text)], '').changes;
      expect(change.before).toBe(expected);
    }
  });

  it.each([
    [doc(excluded + old, '仅限会员')], [doc('退款不适用境外订单。' + old)],
    [doc('退款查询不适用境外订单。\n' + old)], [doc('以下条款不适用境外订单。' + old)],
    chunks('仅限会员。', old), chunks('退款不适用境外订单。', old),
    chunks('退款上限为100元。', '上述条款已作废。'), chunks(old, '退款上限已撤回。'),
    chunks(old, '备注：以上条款作废。'), chunks(old, '上述规则仅限会员。'),
    chunks(old, '撤回上述条款。'), chunks(old, '本组规则已废除。'),
    chunks(old, '提现上限为30元。', '上述条款另有规定。'),
  ].map(sources => ({ sources })))('不得因换对象、换块或换行丢失条件 %#', ({ sources }) => {
    for (const rows of [sources, [...sources].reverse()]) {
      const change = review(rows);
      expect(change.before).toBeUndefined();
      expect(change.weak).toBeUndefined();
      expect(change.sourceIds).toEqual(['s']);
    }
  });

  it('前置限定按原文计 300 字，超过一字不直引也不提示', () => {
    for (const n of [300, 301]) {
      const prefix = '仅限会员'.padEnd(n - 1) + '。';
      const [change] = reviewRequirements([say('会员退款上限改为200元。')], chunks(prefix, old), '').changes;
      expect(change.before).toBe(n === 300 ? prefix + old : undefined);
      expect(change.weak).toBeUndefined();
    }
  });

  it.each([
    '退款期限已废除。', '已废除退款期限。', '退款期限的规定已被废止。', '退款期限已失效。',
    '退款期限不生效。', '退款期限暂不生效。', '退款期限尚未生效。', '撤销上述规定。',
    '以上条款不生效。', '上述规则已失效。', '废除以上条款。', '备注：已废除。',
  ])('前后两种语序及片段倒序都阻断直引和弱项 %s', note => {
    for (const phrase of ['退款期限为7天。', '退款期限明确规定为7天。']) {
      for (const rows of [chunks(phrase, note), chunks(note, phrase)]) {
        for (const docs of [rows, [...rows].reverse()]) {
          const [change] = reviewRequirements([say('退款期限改为14天。')], docs, '').changes;
          expect(change.before).toBeUndefined();
          expect(change.weak).toBeUndefined();
          expect(change.sourceIds).toEqual(['s']);
        }
      }
    }
  });

  it.each(['上述条款撤回。', '撤销上述规定。', '以上条款仅限会员。'])('跨章回指阻断旧值和弱线索 %s', note => {
    for (const rule of ['退款期限为7天。', '退款期限明确规定为7天。']) {
      const [prior, remark, after] = chunks(rule, note, '提现上限为10元。');
      const docs = [prior, {...remark, heading:'备注'}, {...after, heading:'提现'}];
      for (const sources of [docs, [...docs].reverse()]) {
        const [change] = reviewRequirements([say('退款期限改为14天。')], sources, '').changes;
        expect(change.before).toBeUndefined();
        expect(change.weak).toBeUndefined();
        expect(reviewRequirements([say('提现上限改为20元。')],sources,'').changes[0].before).toBe(after.text);
      }
    }
  });

  it('废除对象明确时，只撤掉对应条款', () => {
    const sources = chunks(old, '提现上限为120元。', '退款上限已废除。');
    expect(review(sources).before).toBeUndefined();
    const [change] = reviewRequirements([say('提现上限改为200元。')], sources, '').changes;
    expect(change).toMatchObject({ before: '提现上限为120元。', sourceIds: ['s', 'p1'] });
  });

  it.each(['限华东地区', '仅在双十一期间', '售后 › 限华东', '适用区域：华北', '只在周末', '限时活动', '仅限满100元'])(
    '未能完整核对的限定标题或前置条件不透传直引和弱线索 %s', heading => {
      for (const phrase of ['退款期限为7天。', '退款期限明确规定为7天。']) {
        for (const docs of [[doc(phrase, heading)], chunks(heading + '。', phrase)]) {
          const [change] = reviewRequirements([say('退款期限改为14天。')], docs, '').changes;
          expect(change.before).toBeUndefined();
          expect(change.weak).toBeUndefined();
          expect(change.sourceIds).toEqual(['s']);
        }
      }
    },
  );

  it('暂不和否定留在原话中，既非通用变更，也不生成弱线索', () => {
    for (const text of ['关于退款上限，今天决定暂不改为200元。', '关于退款上限，今天决定不改为200元。']) {
      const [change] = reviewRequirements([say(text)], chunks(old), '').changes;
      expect(change.after).toBe(text);
      expect(change.title).toContain('待核对');
      expect(change.before).toBeUndefined();
      expect(change.weak).toBeUndefined();
    }
  });

  function snapshotFixture(indices: (number | undefined)[]) {
    const current = {
      id: 'm', status: 'ended', source_mode: 'live', title: '合成', offset: 0, utterance_count: 1,
      started_at: '2025-01-01T10:00:00Z', ended_at: '2025-01-01T11:00:00Z',
      duration_s: 3600, speaker_count: 1, segment_count: 1, has_summary: false,
    };
    const selected = {
      id: 'd', kb_id: 'k', status: 'ready' as const, enabled: true, version: 'V1', filename: '规则.md', chunk_count: 2,
      file_ext: '.md', file_size: 100, error_message: '', created_at: '1', updated_at: '2',
    };
    const rows = indices.map((chunk_index, i) => ({
      id: 'c' + i, chunk_index: chunk_index as number, content: i ? '仅限会员。' : old, heading_path: '退款',
      char_count: i ? 5 : old.length,
    }));
    const scope: ReviewScope = { current, documents: [selected], prior: [], topic: '' };
    const api: ReviewReader = {
      listMeetings: async () => ({ items: [current], total: 1 }),
      getMeetingUtterances: async () => [{
        meeting_id: 'm', utterance_id: 'u', text: after, start_ms: 0, end_ms: 1000,
        channel: 'loopback', speaker_id: 'a', speaker_name: '甲', speaker_color: '#111',
      }],
      listKnowledgeBases: async () => ({
        items: [{
          id: 'k', enabled: true, name: '合成', description: '', doc_count: 1, chunk_count: 2,
          embedding_provider: '', embedding_model: '', embedding_dim: 1, needs_reindex: false,
          created_at: '1', updated_at: '2',
        }],
        active_embedding: { provider: '', model: '', is_mock: true },
      }),
      listKbDocuments: async () => [selected],
      getDocumentDetail: async () => ({ document: selected, chunks: rows, content_md: '' }),
    };
    return { api, scope, rows, signal: new AbortController().signal };
  }

  it('读取时按序号排序，复读时序号与片段对应关系变更使快照失效', async () => {
    const { api, scope, rows, signal } = snapshotFixture([1, 0]);
    const snapshot = await readSnapshot(api, scope, signal);
    expect(snapshot.baseline.map(r => [r.chunkIndex, r.chunkId])).toEqual([[0, 'c1'], [1, 'c0']]);
    rows.reverse();
    await checkSnapshot(api, snapshot, signal);
    rows.forEach((r, i) => { r.chunk_index = 1 - i; });
    await expect(checkSnapshot(api, snapshot, signal)).rejects.toThrow(ScopeError);
  });

  it.each([[0, 2], [0, 0], [1, 2], [0, undefined], [-1, 0], [0, 0.5]])(
    '拒绝不连续或不可校验的片段序号 %s %s', async (first, last) => {
      const { api, scope, signal } = snapshotFixture([first, last]);
      await expect(readSnapshot(api, scope, signal)).rejects.toThrow(ScopeError);
    },
  );
});

describe('CCR-030 B2-04 · 独立弱线索', () => {
  const input = [say('退款期限改为14天。', 'a'), say('提现期限改为5天。', 'b')];
  const variants = (object: string) => ['书面明确规定', '明确规定', '明文约定', '具体设定']
    .map(word => object + '期限' + word + '为7天。');
  const rows = chunks(...variants('退款'), ...variants('提现'), variants('退款')[1]);

  it('逐项按重合率、原始位置排序，等分稳定，同版同条款保留全部出处', () => {
    const result = reviewRequirements(input, rows, '');
    expect(reviewRequirements(input, [...rows].reverse(), '')).toEqual(result);
    const [a, b] = result.changes;
    expect(a.weak?.map(item => item.sourceIds)).toEqual([['p1', 'p8'], ['p2'], ['p3']]);
    expect(b.weak?.map(item => item.sourceIds)).toEqual([['p5'], ['p6'], ['p7']]);
    for (const [i, change] of result.changes.entries()) {
      expect(change.sourceIds).toEqual([input[i].id]);
      expect(change.before).toBeUndefined();
      expect(change.detail).toContain('未找到可直接对照的条款');
      expect(change.title).not.toContain('新增');
      for (const lead of change.weak!) {
        const clause = rows.find(row => row.id === lead.sourceIds[0])!;
        expect(lead.title).toBe('可能相关，需核对');
        expect(lead.detail).toContain(clause.text);
        expect(lead.detail).toContain('合成.md V1');
        expect(lead.detail).toContain('第 ' + (clause.chunkIndex! + 1) + ' 段');
        expect(lead.detail).toMatch(/重合.*不足/);
      }
    }
    const added = [...rows, { ...doc('退款期限为7天。', '售后', 'direct'), chunkIndex: rows.length }];
    const [direct, other] = reviewRequirements(input, added, '').changes;
    expect(direct).toMatchObject({ before: '退款期限为7天。', sourceIds: ['a', 'direct'] });
    expect(direct.weak).toBeUndefined();
    expect(other).toEqual(b);
  });

  it('同一片段按原句位置排序，未选项、其他文档和相邻句不能进入线索正文', () => {
    const texts = variants('退款').slice(1);
    const order = [texts[2], texts[0], texts[1]];
    const [change] = reviewRequirements(input, [doc('这是背景。' + order.join(''))], '').changes;
    expect(change.weak).toHaveLength(3);
    for (const [i, lead] of change.weak!.entries()) {
      expect(lead.detail).toContain(order[i]);
      expect(lead.detail).toContain('第 ' + (i + 2) + ' 句');
      expect(lead.detail).not.toContain('这是背景');
    }
  });

  it('没有直引时，移除弱候选不改变风险、缺口、影响、用例或直接来源', () => {
    const { changes, ...withLeads } = reviewRequirements(input, rows, '');
    const { changes: plain, ...without } = reviewRequirements(input, [doc('验证码上限为5次。')], '');
    expect(changes[0].weak).toHaveLength(3);
    expect(withLeads).toEqual(without);
    const facts = (items: typeof changes) => items.map(({ before, after, sourceIds, title, level }) =>
      ({ before, after, sourceIds, title, level }));
    expect(facts(changes)).toEqual(facts(plain));
  });

  it('有条件冲突、已撤销、无适用范围或互斥动作都不能降格为弱证据', () => {
    const lead = variants('退款')[1];
    const now = say('报销凭证批量下载上限改为200份。', 'c');
    for (const docs of [
      chunks('仅限会员。', lead), chunks(lead, '撤回退款期限。'), chunks(lead, '上述规定作废。'),
      chunks('退款不适用境外订单。', lead), chunks('会员' + lead), chunks('暂不' + lead),
      chunks('退款期限明确规定为7个工作日。'), chunks('报销凭证批量上传上限为100份。'),
      [doc(lead, '仅限会员')], [doc(lead, '', 'v1'), { ...doc(lead, '', 'v2'), version: 'V2' }],
    ]) {
      for (const change of reviewRequirements([...input, now], docs, '').changes) {
        expect(change.weak).toBeUndefined();
        expect(change.before).toBeUndefined();
      }
    }
  });

  it('128 条检查完成后才可选弱项，129 条或正文过长整项放弃', () => {
    const lead = variants('退款')[1];
    const [one] = reviewRequirements(input, [doc(lead.repeat(128))], '').changes;
    expect(one.weak).toHaveLength(1);
    for (const text of [lead.repeat(129), lead.slice(0, -1).padEnd(2400) + '。']) {
      const [change] = reviewRequirements(input, [doc(text)], '').changes;
      expect(change).toMatchObject({ level: 'attention', sourceIds: ['a'] });
      expect(change.before).toBeUndefined();
      expect(change.weak).toBeUndefined();
    }
  });

  it('先检查同名异版的口径冲突，不能过滤工作日后只给天数版本的弱项', () => {
    const one = doc('退款期限明确规定为7天。', '', 'one');
    const two = { ...doc('退款期限明确规定为3个工作日。', '', 'two'), version: 'V2' };
    for (const docs of [[one, two], [two, one]]) {
      const [change] = reviewRequirements(input, docs, '').changes;
      expect(change.weak).toBeUndefined();
      expect(change.before).toBeUndefined();
      expect(change.detail).toContain('版本');
      expect(change.sourceIds).toEqual(['a']);
    }
    const other = { ...two, heading: '仅限会员' };
    const [change] = reviewRequirements(input, [one, other], '').changes;
    expect(change.weak?.map(item => item.sourceIds)).toEqual([['one']]);
  });

  it('弱线索合并后的每个出处计入 8 条上限，溢出不裁成前八条', () => {
    const repeated = Array<string>(8).fill(variants('退款')[1]);
    const [within] = reviewRequirements(input, chunks(...repeated), '').changes;
    expect(within.weak?.[0].sourceIds).toHaveLength(8);
    const [over] = reviewRequirements(input, chunks(...repeated, repeated[0]), '').changes;
    expect(over.weak).toBeUndefined();
    expect(over.detail).toContain('8 条');
    expect(over.sourceIds).toEqual(['a']);
  });
});

describe('CCR-030 B1-06-A · P1-03 原句及同对象对照', () => {
  const current = say('报销凭证批量下载上限改为200份。');
  const upload = doc('报销凭证批量上传上限为100份。', '', 'upload');
  const download = doc('报销凭证批量下载上限为100份。', '', 'download');

  it.each([
    ['仅上传', [upload], undefined, ['s']],
    ['仅下载', [download], download.text, ['s', 'download']],
    ['上传在前', [upload, download], download.text, ['s', 'download']],
    ['下载在前', [download, upload], download.text, ['s', 'download']],
  ] as const)('%s时只引用范围一致的原句', (_, baseline, before, sourceIds) => {
    const [change] = reviewRequirements([current], baseline, '报销凭证').changes;
    expect(change.after).toBe(current.text);
    expect(change.before).toBe(before);
    expect(change.sourceIds).toEqual(sourceIds);
    expect(change.title).not.toContain('新增');
  });
});

describe('CCR-030 B1-06-C · 引用与检查上限', () => {
  const current = say('退款上限改为200元。');
  const text = '退款上限为100元。';

  it.each([
    ['可引用条款', 8, (n: number) => Array.from({ length: n }, (_, i) => doc(text, '', 'd' + i))],
    ['引用字符', 2400, (n: number) => [doc(text.slice(0, -1).padEnd(n - 1) + '。')]],
    ['检查候选', 128, (n: number) => [doc(text.repeat(n))]],
  ] as const)('%s恰好 %i 时仍可核对，超过一项放弃全部旧值并注明原因', (_, max, make) => {
    const within = make(max);
    const [accepted] = reviewRequirements([current], within, '').changes;
    expect(accepted.before).toBe(max === 2400 ? within[0].text : text);
    expect(accepted.sourceIds).toEqual(['s', ...within.map(row => row.id)]);
    const { changes: [blocked], cases } = reviewRequirements([current], make(max + 1), '');
    expect(blocked.before).toBeUndefined();
    expect(blocked).toMatchObject({ sourceIds: ['s'], level: 'attention' });
    expect(blocked.detail).toContain(String(max));
    expect(cases.every(c => c.then.includes('待确认'))).toBe(true);
  });

  it('累计预算包含需展示的冲突版本', () => {
    const one = doc('退款时限为7天。');
    const two = { ...doc('退款时限为3个工作日' + ' '.repeat(2390) + '。', '', 'other'), version: 'V2' };
    for (const docs of [[one, two], [two, one]]) {
      const [change] = reviewRequirements([say('退款时限改为14天。')], docs, '').changes;
      expect(change).toMatchObject({ sourceIds: ['s'], level: 'attention' });
      expect(change.before).toBeUndefined();
      expect(change.detail).toContain('2400');
    }
  });
});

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
