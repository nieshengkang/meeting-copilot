'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { packet } = require('./test_host.cjs');
const { syntheticHost } = require('./host.cjs');
const { workerInput } = require('./reader.cjs');
const { packagedWorker, run } = require('./count-audit.cjs');
const { runSynthetic, collect, span, binding, labels, locate, link, exhaust, sections } = require('./observe.cjs');
const group = (n, text) => Array.from({length:n},(_,i) => text.replace('XXX',String(i).padStart(4,'0')));
const generate = page => page.getByRole('button',{name:'生成评审草稿',exact:true}).click();
const nav = page => page.locator('nav[aria-label="评审视图"]');

test('R3-02-A first 10, next 20, collapsed panels and repetitions on real screens', async () => {
  for (const n of [0,10,11,30,31]) {
    const lines = [...group(n,'合成XXX能上线吗？'),...group(n,'合成XXX退款上限100元。'),
      ...group(n,'待确认合成计划XXX。')];
    const host = await syntheticHost('candidate',packet(lines.length ? lines : ['合成问候。'],[]));
    try {
      const { page } = host;
      await generate(page);
      await nav(page).waitFor();
      const tabs = nav(page).getByRole('button');
      const actual = [];
      for (const [i,panels] of sections.candidate.entries()) {
        if (i) await tabs.nth(i).click();
        for (const [title] of panels) actual.push(await exhaust(page.locator('section[aria-label="'+title+'"]'),title));
      }
      // The brief is capped at six in the product. Some categories have
      // multiple entries per rule. Always check the actual declared counts.
      assert.deepEqual(actual,[n,0,n,n,0,n,2*n,0,0,3*n,0,Math.min(n,6),n,0,n]);
      await assert.rejects(exhaust(page.locator('section[aria-label="missing"]'),'missing'),/missing/);
      assert.equal(host.counts.workers,1);
      assert.equal(host.counts.ended,1);
    } finally { await host.close(); }
  }
});

test('R3-02-B code points, ambiguous full previews, equivalent sources and missing qualifiers', () => {
  const input = packet(['大家好。'],['😃e\u0301开头。退款期限为3天。','退款期限为3天。']);
  const [a,b] = workerInput(input).baseline;
  const q = b.text;
  const positions = binding([a,b],q);
  assert.deepEqual(positions,[
    {source:'C0',version:'V1',start:6,end:14},{source:'C1',version:'V1',start:0,end:8},
  ]);
  assert.throws(() => span(a,1,3),/mismatch/);
  assert.throws(() => binding([{...b,text:q+q}],q),/ambiguous/);
  assert.throws(() => binding([b],'仅限会员。'+q),/mismatch/);
  const [pre,body,after] = workerInput(packet(['大家好。'],['仅限会员。',q,'仅在境内。'])).baseline;
  assert.deepEqual(binding([pre,body,after],pre.text+q+after.text).map(p => p.source),['C0','C1','C2']);
  assert.throws(() => binding([pre,after],pre.text+q+after.text),/mismatch/);
  const missing = link({opened:[null],reason:'missing'},true,q,1);
  assert.deepEqual(missing,{rank:1,direct:true,positions:[],reason:'missing'});
  const same = packet(['大家好。'],[q,q]);
  assert.throws(() => locate(labels(same),'P0 · V1',q),/ambiguous/);
  const versions = packet(['大家好。'],[q]);
  versions.snapshot.documents.push({...versions.snapshot.documents[0],id:'D2',version:'V2',
    chunks:[{...versions.snapshot.documents[0].chunks[0],id:'C1'}]});
  assert.equal(locate(labels(versions),'P0 · V2',q).chunkId,'C1');
});

test('R3-02-B two independent questions in one turn keep their own code-point ranges', async () => {
  const out = await runSynthetic('candidate',packet(['计划甲能上线吗？计划乙能上线吗？'],[]));
  assert.equal(out.state,'ok',out.exception_code || 'result');
  const questions = out.rows.filter(row => row.kind === 'other');
  assert.deepEqual(questions.map(row => row.positions.map(p => [p.source,p.start,p.end])),
    [[['U0',0,8]],[['U0',8,16]]]);
  assert.equal(out.rows.filter(row => row.kind === 'high').length,0);
  assert.ok(out.rows.some(row => row.kind === 'repeat'));
});

test('R3-02-B cross-block antecedent and body consume one rank after opening both sources', async () => {
  const input = packet(['会员退款上限改为200元。'],['仅限会员。','退款上限为100元。']);
  input.snapshot.documents[0].chunks.reverse();
  const out = await runSynthetic('candidate',input);
  assert.equal(out.state,'ok',out.exception_code || 'result');
  const row = out.rows.find(r => r.kind === 'change');
  assert.ok(row.direct);
  assert.equal(row.links.length,1);
  assert.equal(row.links[0].reason,null);
  assert.deepEqual(row.links[0].positions.map(p=>p.source),['C0','C1']);
});

test('R3-02-B visible weak rank 3 is opened, hidden rank 4 never enters the ledger', async () => {
  const docs = ['书面明确规定','明确规定','明文约定','具体设定'].map(w => '退款期限'+w+'为7天。');
  const out = await runSynthetic('candidate',packet(['退款期限改为14天。'],docs));
  assert.equal(out.state,'ok',out.exception_code || 'result');
  const row = out.rows.find(r => r.kind === 'change');
  assert.equal(row.direct,false);
  assert.deepEqual(row.links.map(l => [l.rank,l.direct,l.reason,l.positions[0]?.source]),
    [[1,false,null,'C1'],[2,false,null,'C2'],[3,false,null,'C3']]);
});

for (const arm of ['baseline','candidate']) {
test('R3-02-C changed document clears UI but keeps the failed direct rank: '+arm, async () => {
  const host = await syntheticHost(arm,packet());
  try {
    const { page } = host;
    let reads = 0;
    await page.route('**/api/v1/documents/D1',async route => {
      if (++reads <= 2) return route.fallback();
      await route.fulfill({ json:{ document:{ id:'D1',version:'V2' },chunks:[] } });
    });
    const output = {rows:[],totals:{panels:[]}};
    await assert.rejects(collect(host,arm,output),/stale/);
    assert.equal(reads,3);
    assert.equal(output.rows[0].direct,true);
    assert.equal(output.rows[0].links[0].reason,'stale');
    assert.equal(await nav(page).count(),0);
    assert.equal(await page.locator('blockquote').count(),0);
  } finally { await host.close(); }
});

for (const action of ['cancel','timeout']) {
  test('R3-02-C Worker ended after ' + action + ', no late report: '+arm, async () => {
    const host = await syntheticHost(arm,packet());
    let resume;
    try {
      const { page } = host;
      if (action === 'timeout') await page.clock.install();
      const gate = new Promise(resolve => { resume = resolve; });
      const intercepted = Promise.withResolvers();
      await page.route('**/engine.worker-*.js', async route => {
        intercepted.resolve();
        await gate;
        await route.fallback().catch(() => {});
      });
      await generate(page);
      const signal = AbortSignal.timeout(6500);
      await Promise.race([intercepted.promise,new Promise((_,reject) => {
        signal.addEventListener('abort',() => reject(new Error('worker_missing')),{once:true});
      })]);
      if (action === 'cancel') await page.getByRole('button',{name:'取消',exact:true}).click();
      else {
        await page.clock.fastForward(30001);
        await page.getByRole('alert').filter({hasText:'超时'}).waitFor();
      }
      resume();
      await page.getByRole('button',{name:'生成评审草稿',exact:true}).waitFor();
      await page.waitForFunction(() => !document.querySelector('nav[aria-label="评审视图"]'));
      assert.equal(await nav(page).count(),0);
      assert.equal(host.counts.ended,host.counts.workers);
    } finally { resume?.(); await host.close(); }
  });
}

}

test('R3-02-C first worker error is distinct from an empty successful run and carries no fabricated count', async () => {
  const limits = Array.from({length:65},(_,i) => (i+1)+'元').join('、');
  const out = await runSynthetic('candidate',packet(['退款上限'+limits+'。'],[]));
  assert.equal(out.state,'error');
  assert.equal(out.exception_code,'worker');
  assert.equal(out.totals.audit.difference,'worker');
  assert.equal(out.before_merge,null);
  assert.deepEqual(out.rows,[]);
});

test('R3-02-C unchanged candidate Worker rejects 65 limits and enforces all serialized budgets exactly', () => {
  const worker = packagedWorker();
  const evaluate = lines => run(worker,workerInput(packet(lines,[])));
  const limits = n => evaluate(['退款上限'+Array.from({length:n},(_,i) => (i+1)+'元').join('、')+'。']);
  assert.equal(limits(64).review.cases.filter(c => c.kind === 'boundary').length,64);
  assert.equal(limits(65),null);

  // These are genuine synthetic input lengths. No patch to JSON.stringify,
  // output or a product limit. The last sentence contributes one code unit.
  const filler = n => '删除这是一条专用合成需求用于核实本地合并测试不同来源的发言记录内容'+'甲'.repeat(n)+'？';
  const rules = n => group(n,'合成XXX退款上限100元。');
  const perRule = n => evaluate([...rules(1980),filler(n)]);
  const { review } = perRule(994);
  const groups = new Map(review.changes.map(c => [c.sourceIds[0],[c,{gaps:[],risks:[],impacts:[],cases:[]}]]));
  for (const key of ['gaps','risks','impacts','cases']) {
    for (const item of review[key]) groups.get(item.sourceIds[0])[1][key].push(item);
  }
  assert.equal([...groups.values()].reduce((sum,g) => sum+JSON.stringify(g).length,0),2000000);
  assert.equal(perRule(995),null);
  const paired = rules(933).flatMap(s => [s,s.replace('100元','200元')]);
  const combined = n => evaluate([...paired,filler(n)]);
  assert.equal(JSON.stringify(combined(1771).review).length,2000000);
  assert.equal(combined(1772),null);
  const report = k => evaluate([...rules(1950),'仅限合成专项'+'甲'.repeat(20+k)+'。',
    '新增指定内容'+'乙'.repeat(16-k)+'。',...group(3168,'合成XXX计划能上线吗？')]);
  assert.equal(JSON.stringify(report(0)).length,3000000);
  assert.equal(report(1),null);
});
