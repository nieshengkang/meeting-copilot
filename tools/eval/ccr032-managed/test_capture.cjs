'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const test = require('node:test');
const {exerciseHost, exerciseBundle} = require('./test_renderer.cjs');
const {reader, buildRefs} = require('./assets.cjs');
const {prepare, commitment, exhaust} = require('./capture.cjs');
const {catalogOf, locate, position, binding, citation} = require('./locate.cjs');
const {compare, instrument, countAudit} = require('./count.cjs');

function packet(lines = ['决定退款期限改为7天。'], chunks = ['退款期限为3天。']) {
  const rows = lines.map((text, i) => ({id:'U'+i,speaker:'A',start_ms:i,text}));
  const meetings = [{id:'M1',status:'ended',source_mode:'live',started_at:1719999000000,
    ended_at:1719999300000,rows}];
  const documents = chunks.length ? [{id:'D1',kb_id:'K1',family:'F1',version:'V1',filename:'P0',
    updated_at:1719999100000,enabled:true,status:'ready',
    chunks:chunks.map((text, i) => ({id:'C'+i,chunk_index:i,heading:'',text}))}] : [];
  return {snapshot_ref:'S1',snapshot:{timepoint:1720000000000,topic:'',meetings,documents}};
}

// Only the synthetic harness resolves offline development sources.
const frontend = path.resolve(__dirname,'../../../frontend');
function materials() {
  const root = path.join(frontend,'src/review');
  const typescript = fs.readFileSync(path.join(frontend,'node_modules/typescript/lib/typescript.js'),'utf8');
  const worker = exerciseBundle('candidate').worker();
  const sources = Object.fromEntries(fs.readdirSync(root).filter(k => k.endsWith('.ts')).sort()
    .map(k => [k,fs.readFileSync(path.join(root,k),'utf8').replaceAll('\r\n','\n')]));
  return {typescript,worker,sources};
}
function job(input) {
  return {snapshot_ref:input.snapshot_ref,track:'synthetic',commitment:commitment(input)};
}
function exerciseObservation(arm, input, options = {}) {
  const observe = prepare({arm,plan:[job(input)],open:exerciseHost,
    authorize:() => true,consume:() => true,material:arm === 'candidate' ? materials() : undefined,
    ...options});
  return observe(input);
}

module.exports = {packet, exerciseObservation};

if (require.main === module) {
  for (const arm of ['baseline','candidate']) {
    test('32-09-E1 one fresh ' + arm + ' renderer, first report, previews, raw O only', async () => {
      const out = await exerciseObservation(arm,packet());
      assert.equal(out.state,'ok',out.exception_code ?? 'state');
      assert.equal(out.build_ref,buildRefs[arm]);
      assert.equal(out.totals.panels.length,arm === 'candidate' ? 15 : 12);
      assert.equal(out.rows.length,out.totals.panels.reduce((n,p) => n+p.count,0));
      assert.ok(!JSON.stringify(out).includes('退款期限'));
      assert.deepEqual(out.rows[0].links[0],
        {rank:1,direct:true,reason:null,positions:[{source:'C0',version:'V1',start:0,end:8}]});
    });
  }

  test('32-09-E1 one job per selection, first failure retained even for concurrent consumers', async () => {
    const input = packet();
    let attempts = 0;
    const options = {arm:'candidate',plan:[job(input)],authorize:() => true,
      consume:(id,track,build) => {
        assert.deepEqual([id,track,build],[input.snapshot_ref,'synthetic',buildRefs.candidate]);
        return ++attempts === 1;
      },open:() => { throw new Error('unavailable'); }};
    assert.throws(() => prepare({...options,plan:[job(input),job(input)]}),/invalid_input/);
    assert.throws(() => prepare({...options,plan:[{...job(input),track:'holdout'}]}),/invalid_input/);
    await assert.rejects(prepare({...options,authorize:() => false})(input),/denied/);
    const run = prepare(options);
    await assert.rejects(run(packet(['非预封文本。'])),/conflict/);
    const [first,later] = await Promise.allSettled([run(input),run(input)]);
    assert.equal(first.value.state,'missing');
    assert.equal(first.value.exception_code,'environment_gap');
    assert.match(later.reason.message,/conflict/);
    await assert.rejects(run(input),/conflict/);
    assert.equal(attempts,1);
  });

  test('32-09-E1 actual first ten, twenty more, final row, no silent missing panel', async () => {
    const input = packet(Array.from({length:31},(_,i) => '合成'+String(i).padStart(4,'0')+'能上线吗？'),[]);
    const host = await exerciseHost('candidate',input);
    try {
      const {page} = host;
      await page.getByRole('button',{name:'生成评审草稿',exact:true}).click();
      const tabs = page.locator('nav[aria-label="评审视图"]');
      await tabs.getByRole('button',{name:'决策追踪',exact:true}).click();
      const questions = page.locator('section[aria-label="其他问句"]');
      assert.equal(await exhaust(questions,'其他问句'),31);
      assert.equal(await questions.locator('article').count(),31);
      assert.equal(host.counts.workers,1);
      const timeline = page.locator('section[aria-label="决策时间线"]');
      await timeline.locator('h3').evaluate(h => h.append('9'));
      await assert.rejects(exhaust(timeline,'决策时间线'),/missing/);
      await assert.rejects(exhaust(page.locator('#noSuchPanel'),'无此栏'),/missing/);
    } finally {
      await host.close();
    }
  });

  test('32-09-E1 same S serves two questions with independent Unicode positions', async () => {
    let consumed = 0;
    const out = await exerciseObservation('candidate',packet(['计划甲能上线吗？计划乙能上线吗？'],[]),
      {consume:() => ++consumed === 1});
    assert.equal(out.state,'ok');
    assert.equal(consumed,1);
    assert.deepEqual(out.rows.filter(r => r.kind === 'other').map(r => r.positions),
      [[{source:'U0',version:null,start:0,end:8}],[{source:'U0',version:null,start:8,end:16}]]);
    assert.ok(out.rows.some(r => r.kind === 'repeat'));
  });

  for (const action of ['timeout','cancelled']) {
    test('32-09-E1 ' + action + ' terminates the first Worker and retains its state', async () => {
      let requested = 0, counts;
      const open = async (arm, input) => {
        const host = await exerciseHost(arm,input);
        const {page} = host;
        counts = host.counts;
        if (action === 'timeout') await page.clock.install();
        await page.route('**/engine.worker-*.js', async route => {
          requested++;
          if (action === 'timeout') await page.clock.fastForward(30001);
          else await page.getByRole('button',{name:'取消',exact:true}).click();
          await route.fallback().catch(() => {});
        });
        return host;
      };
      const out = await exerciseObservation('candidate',packet(),{open});
      assert.equal(requested,1);
      assert.equal(out.state,action === 'timeout' ? 'timeout' : 'undetermined');
      assert.equal(out.exception_code,action);
      assert.deepEqual(out.rows,[]);
      assert.equal(out.before_merge,null);
      // The script request may be aborted before Chromium emits a live Worker.
      assert.ok(counts.workers <= 1);
      assert.equal(counts.ended,counts.workers);
    });
  }

  test('32-09-E1 a failed Worker is a recorded error, never an empty successful observation', async () => {
    const limits = Array.from({length:65},(_,i) => (i+1)+'元').join('、');
    const out = await exerciseObservation('candidate',packet(['退款上限'+limits+'。'],[]));
    assert.equal(out.state,'error');
    assert.equal(out.exception_code,'worker');
    assert.equal(out.totals.audit.difference,'worker');
    assert.equal(out.before_merge,null);
    assert.deepEqual(out.rows,[]);
  });

  for (const arm of ['baseline','candidate']) {
    test('32-09-E2 ' + arm + ' reaches changed document, retains invalid direct slot', async () => {
      let reads = 0;
      const open = async (arm,input) => {
        const host = await exerciseHost(arm,input);
        await host.page.route('**/api/v1/documents/D1',async route => {
          if (++reads <= 2) return route.fallback();
          await route.fulfill({json:{document:{id:'D1',version:'V2'},chunks:[]}});
        });
        return host;
      };
      const out = await exerciseObservation(arm,packet(),{open});
      assert.equal(reads,3);
      assert.equal(out.state,'no_evidence');
      assert.equal(out.exception_code,'stale');
      assert.deepEqual(out.rows[0].links,[{rank:1,direct:true,reason:'stale',positions:[]}]);
    });
  }


  test('32-09-E2 similar versions, ambiguous labels, duplicate text and exact cross-block spans', async () => {
    const quote = '退款期限为3天。';
    const mixed = packet(undefined,['😃e\u0301开头。'+quote,quote]);
    const [first,last] = reader.workerInput(mixed).baseline;
    assert.deepEqual(binding([first,last],quote),[
      {source:'C0',version:'V1',start:6,end:14},{source:'C1',version:'V1',start:0,end:8}]);
    assert.throws(() => position(first,1,3),/mismatch/);
    assert.throws(() => binding([{...first,text:quote+quote}],quote),/ambiguous/);
    assert.throws(() => binding([first,first],quote),/ambiguous/);
    const triple = reader.workerInput(packet(undefined,['会员。',quote,'限境内。'])).baseline;
    const joined = triple.map(c => c.text).join('');
    assert.deepEqual(binding(triple,joined).map(p => p.source),['C0','C1','C2']);
    for (const missing of triple) {
      const rows = triple.filter(c => c !== missing);
      const link = citation({rows,reason:null},joined,true,1);
      assert.deepEqual(link,{reason:'mismatch',positions:[],direct:true,rank:1});
    }
    const result = citation({rows:[],reason:'missing'},quote,false,2);
    assert.deepEqual(result,{reason:'missing',positions:[],direct:false,rank:2});
    const ambiguous = catalogOf(reader.workerInput(packet(undefined,[quote,quote,quote])));
    assert.throws(() => locate(ambiguous,'P0 · V1',quote),/ambiguous/);
    const versions = packet();
    const [old] = versions.snapshot.documents;
    versions.snapshot.documents.push({...old,id:'D2',version:'V2',chunks:[{...old.chunks[0],id:'C1'}]});
    const catalog = catalogOf(reader.workerInput(versions));
    assert.equal(locate(catalog,'P0 · V2',quote).chunkId,'C1');
    assert.equal(locate(catalog,'P0 · V1',quote).chunkId,'C0');
    assert.throws(() => locate(catalog,'P0',quote),/mismatch/);
    assert.throws(() => locate(catalog,'P0 · V2',quote.slice(1)),/mismatch/);

    const observed = await exerciseObservation('candidate',versions);
    assert.equal(observed.state,'ok');
    const change = observed.rows.find(row => row.kind === 'change');
    assert.equal(change.direct,false);
    assert.deepEqual(change.positions.filter(p => p.version).map(p => [p.source,p.version]),
      [['C0','V1'],['C1','V2']]);
  });

  test('32-09-E2 two actual previews are one direct link with both positions', async () => {
    const input = packet(['会员退款上限改为200元。'],['仅限会员。','退款上限为100元。']);
    const out = await exerciseObservation('candidate',input);
    assert.equal(out.state,'ok');
    const {links} = out.rows.find(row => row.kind === 'change');
    assert.deepEqual(links,[{rank:1,direct:true,reason:null,positions:[
      {source:'C0',version:'V1',start:0,end:5},{source:'C1',version:'V1',start:0,end:10}]}]);
  });

  test('32-09-E2 three visible weak leads take ranks, hidden fourth never counts as a hit', async () => {
    const docs = ['书面明确规定','明确规定','明文约定','具体设定'].map(w => '退款期限'+w+'为7天。');
    const out = await exerciseObservation('candidate',packet(['退款期限改为14天。'],docs));
    assert.equal(out.state,'ok');
    const change = out.rows.find(r => r.kind === 'change');
    assert.equal(change.direct,false);
    assert.deepEqual(change.links.map(l => [l.rank,l.direct,l.reason,l.positions[0]?.source]),
      [[1,false,null,'C1'],[2,false,null,'C2'],[3,false,null,'C3']]);
    assert.equal(change.links.some(l => l.positions.some(p => p.source === 'C0')),false);
  });

  const deletion = '删除这是一条专用合成需求用于核实本地合并测试不同来源的发言记录内容？';
  for (const [lines,before,after,testable] of [
    [[deletion,deletion.replace('记录','记 录')],2,1,0],
    [[deletion,deletion.replace('记录','登记')],2,2,0],
    [['大家好。'],0,0,0],
    [['决定会员提交101元退款时显示超限。'],3,3,1],
  ]) {
    test('32-09-E3 rendered candidate drafts ' + before + ' -> ' + after, async () => {
      const out = await exerciseObservation('candidate',packet(lines,[]));
      assert.equal(out.state,'ok',out.exception_code ?? 'state');
      assert.equal(out.before_merge,before);
      assert.deepEqual(out.totals.audit,{before_merge:before,after_merge:after,testable,
        equivalent:true,difference:null});
      const drafts = out.rows.filter(r => ['case','check'].includes(r.kind));
      assert.equal(drafts.length,after);
      assert.equal(drafts.filter(r => r.kind === 'case').length,testable);
      if (!before) assert.deepEqual(out.rows,[]);
      if (after === 1) assert.deepEqual(drafts[0].references,['U0','U1']);
      if (after === 2) assert.deepEqual(drafts.map(r => r.references),[['U0'],['U1']]);
      if (testable) assert.ok(out.rows.some(r => r.kind === 'impact'));
    });
  }

  test('32-09-E3 reject AST drift and refuse changed bytes before executing a count probe', async () => {
    const ts = require(path.join(frontend,'node_modules/typescript'));
    const material = materials();
    const src = material.sources['requirements.ts'];
    const point = "incorporate(report.cases, review.cases, 'draft', identity);";
    assert.equal(instrument(ts,src).split('__recordCCR32(review.cases.length);').length,2);
    for (const alt of ['',point+point,'// '+point,point.replace('identity','move')]) {
      assert.throws(() => instrument(ts,src.replace(point,alt)),/probe/);
    }
    const input = reader.workerInput(packet());
    for (const changed of [{worker:material.worker+' '},
      {sources:{...material.sources,'requirements.ts':src+' '}},{typescript:material.typescript+' '}]) {
      const audit = await countAudit({...material,...changed},input,{complete:true,drafts:[]});
      assert.equal(audit.equivalent,null);
      assert.equal(audit.difference,'probe');
    }
  });

  test('32-09-E3 incomplete evidence is unverified, divergent reports and visible attributions fail', () => {
    const draft = {kind:'positive',title:'x',given:'y',when:'z',then:'a',testable:true,
      missing:null,sourceIds:['U0','U1']};
    const report = {review:{changes:[{},{}],cases:[draft]},decisions:{timeline:[1,2]}};
    const visible = {complete:true,drafts:[draft]};
    const audit = (n,ui = visible,counted = report) => compare(report,report,counted,n,ui);
    assert.equal(audit([1,1]).equivalent,true);
    for (const partial of [audit([1]),audit([1,0]),audit([1,1],{complete:false})]) {
      assert.equal(partial.equivalent,null);
      assert.equal(partial.before_merge,null);
    }
    for (const sourceIds of [['U0'],['U1','U0'],['U0','U2']]) {
      const changed = audit([1,1],{complete:true,drafts:[{...draft,sourceIds}]});
      assert.equal(changed.equivalent,false);
      assert.equal(changed.difference,'display');
      assert.equal(changed.before_merge,null);
    }
    const drift = {...report,decisions:{timeline:[2,1]}};
    assert.equal(audit([1,1],visible,drift).difference,'report');
    assert.equal(compare(null,report,report,[1,1],visible).equivalent,false);
  });


  test('32-09-E1 a lost authorization cannot be revived, mutated snapshots never reach generate', async () => {
    const input = packet();
    const extra = packet(['另一项任务。']);
    extra.snapshot_ref = 'S2';
    const options = {arm:'candidate',plan:[job(input),job(extra)],consume:() => true,
      authorize:() => true,open:async (_arm,copy) => {
        copy.snapshot.topic = 'changed';
        return {snapshot:copy,close:async () => {}};
      }};
    const invalid = await prepare(options)(input);
    assert.equal(invalid.exception_code,'conflict');
    assert.equal(invalid.state,'missing');
    const abort = new AbortController();
    let closed = false;
    const observe = prepare({...options,signal:abort.signal,open:async (_arm,copy,{authorize}) => {
      assert.ok(authorize());
      abort.abort();
      return {snapshot:copy,close:async () => { closed = true; }};
    }});
    await assert.rejects(observe(input),/denied/);
    assert.equal(closed,true);
    const lost = prepare({...options,open:async (_arm,_copy,{onLost}) => {
      onLost();
      throw new Error('disconnected');
    }});
    await assert.rejects(lost(input),/denied/);
    await assert.rejects(lost(extra),/denied/);
  });

}
