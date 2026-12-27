'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const path = require('node:path');
const {part, exerciseBundle, exerciseHost, packet} = require('./test_surface.cjs');
const {commitment} = part('capture.cjs');
const {run} = part('observe.cjs');

let bytes;
function material() {
  if (!bytes) {
    const root = path.resolve(__dirname, '../../../frontend');
    const source = path.join(root, 'src/review');
    const sources = Object.fromEntries([
      'decisionPhrases.ts','decisions.ts','engine.worker.ts','model.ts','report.ts',
      'requirementEvidence.ts','requirementScenarios.ts','requirements.ts','run.ts','sources.ts',
    ]
      .map(k => [k, fs.readFileSync(path.join(source,k),'utf8').replaceAll('\r\n','\n')]));
    bytes = {worker:exerciseBundle('candidate').worker(), sources,
      typescript:fs.readFileSync(path.join(root,'node_modules/typescript/lib/typescript.js'),'utf8')};
  }
  return bytes;
}

const domain = {batch:'bat',run:'run',epoch:1,freeze:'F'};
let serial = 0;
function exercise(arm, input, overrides={}) {
  return run({arm, input, domain, commitment:commitment(input),
    material:arm === 'candidate' ? material() : undefined,
    open:exerciseHost, authorize:()=>true, recheck:async()=>true,
    consume:async()=> 'task' + (++serial), seal:async()=>true, ...overrides});
}

module.exports = {exercise,material};

if (require.main === module && process.argv[2] !== "--synthetic") {
  for (const arm of ['baseline','candidate']) {
    test('33-12-E1 '+arm+' genuine first render and source verification', async () => {
      const phases = [];
      let sealed;
      const result = await exercise(arm, packet(), {
        recheck:async (key,phase) => { phases.push(phase); return key.arm===arm; },
        seal:async pair => {sealed = pair; return true;},
      });
      const {raw, seen} = result;
      assert.deepEqual(result,sealed);
      assert.deepEqual(phases,['consume','open','seal']);
      assert.equal(raw.state,'ok',raw.exception_code ?? 'state');
      assert.equal(seen.observation,raw.observation);
      assert.equal(seen.rows.length,raw.rows.length);
      assert.equal(raw.track,'synthetic');
      assert.equal(raw.totals.panels.length,arm==='candidate' ? 15 : 12);
      assert.ok(!JSON.stringify(raw).includes('退款期限'));
      assert.ok(JSON.stringify(seen.rows[0].content).includes('退款期限'));
      assert.ok(seen.rows.every((e,i)=>e.content.title && e.row === raw.rows[i].id));
      if (arm === 'candidate') {
        assert.equal(raw.totals.audit.equivalent,true);
        const drafts = seen.rows.filter((e,i)=>['case','check'].includes(raw.rows[i].kind));
        assert.ok(drafts.length && drafts.every(e => e.content.details.length===3));
      }
    });
  }
}

if (require.main === module && process.argv[2] !== "--synthetic") {
  test('33-12-E1 one durable key, missing host consumes it even in a new queue', async () => {
    const used = new Set();
    let opened = 0;
    const control = {
      consume:async key => {
        assert.deepEqual(Object.keys(key).sort(), ['arm','batch','build_ref','commitment',
          'epoch','freeze','run','snapshot_ref']);
        const binding=JSON.stringify(key);
        if (used.has(binding)) return null;
        used.add(binding);
        return 'reserved';
      },
      open:async () => { opened++; throw new Error('no host'); },
    };
    const first = await exercise('candidate',packet(),control);
    assert.equal(first.raw.state,'missing');
    assert.deepEqual(first.seen.rows,[]);
    await assert.rejects(exercise('candidate',packet(),control), /conflict/);
    assert.equal(opened,1);
    await assert.rejects(exercise('candidate',packet(),{authorize:async()=>true}),/denied/);
    await assert.rejects(exercise('candidate',packet(),{...control,commitment:'0'.repeat(64)}),/conflict/);
  });

  test('33-12-E1 first 10, next 20, final row and minimum order', async () => {
    const data=packet();
    data.snapshot.documents=[];
    data.snapshot.meetings[0].rows=Array.from({length:31},(_,i)=>({
      id:'R'+i,speaker:'A',start_ms:i,text:'合成'+String(i).padStart(4,'0')+'能上线吗？'}));
    const {raw,seen}=await exercise('candidate',data);
    assert.equal(raw.state,'ok');
    const questions=seen.rows.filter(v=>v.tab==='决策追踪' && v.section==='其他问句');
    assert.equal(questions.length,31);
    assert.deepEqual(questions.map(v=>v.ordinal),Array.from({length:31},(_,i)=>i+1));
    assert.equal(new Set(questions.map(v=>v.row)).size,31);
    for (const item of questions) {
      assert.equal(item.row,raw.rows[item.order-1].id);
      assert.ok(item.content.title.length > 0);
    }
  });

  test('33-12-E1 same-name ambiguity and stale evidence are retained on the first pass',async()=>{
    const same=packet();
    const chunks=same.snapshot.documents[0].chunks;
    chunks.push({...chunks[0],id:'copy',chunk_index:1});
    const result=await exercise('candidate',same);
    assert.ok(result.seen.rows.some(item=>item.source==='ambiguous' || item.links.includes('ambiguous')));
    let reads=0;
    const stale=await exercise('candidate',packet(),{open:async (...args)=>{
      const host=await exerciseHost(...args);
      await host.page.route('**/api/v1/documents/d',async route=>{
        if (++reads<=2) return route.fallback();
        await route.fulfill({json:{document:{id:'d',version:'v2'},chunks:[]}});
      });
      return host;
    }});
    assert.equal(stale.raw.exception_code,'stale');
    assert.equal(stale.seen.rows[0].stale,true);
  });

  test('33-12-E2 a blank determination cannot submit, a specific row can',async()=>{
    const browser=await require('./test_surface.cjs').launchExercise();
    const ctx=await browser.newContext();
    const page=await ctx.newPage();
    const submitted=[];
    const item={category:'question',section:'其他问句',order:1,content:{title:'何时退款？',details:[]},
      links:[],expanded:[],targets:['何时退款？'],target_labels:['来源 1 [0，5)'],
      target_semantics:[{object:['来源 1 [0，5) · 何时退款？']}],
      positions:[['何时退款？','何时退款？']],position_labels:[['来源 1 [0，5)','来源 1 [0，5)']],statuses:['ordinary']};
    try {
      const host=await part('desk.cjs').open(page,{kind:'marks',view:'view',items:[item]},{
        scripts:['marks.js'],check:()=>true,submit:message=>{submitted.push(message); return true;}});
      const button=page.getByRole('button',{name:'提交本行判断'});
      await button.click();
      assert.equal(submitted.length,0);
      const picks=['1','match','aligned','ordinary','no','same','same','same','same','1','no'];
      const choices=page.locator('select');
      assert.equal(await choices.count(),picks.length);
      for(const [i,answer] of picks.entries()) await choices.nth(i).selectOption(answer);
      await button.click();
      await page.getByText('已接收，请等待清场。').waitFor({timeout:3000});
      assert.equal(submitted.length,1);
      assert.deepEqual(submitted[0].answer.reply,[false]);
      assert.deepEqual(submitted[0].answer.positions,[1]);
      assert.equal(submitted[0].view,'view');
      assert.ok(!(await page.locator('body').textContent()).includes('何时退款'));
      await host.dispose();
    } finally {await browser.close();}
  });
}

// E only. The fresh isolated Q desk has no product binding, credentials or
// access to the retained source map. Exercise the actual controls for each row.
async function form(browser, projection, answer) {
  const context = await browser.newContext({offline:true,serviceWorkers:'block',
    viewport:{width:1440,height:960},locale:'zh-CN',timezoneId:'Asia/Shanghai'});
  const page = await context.newPage();
  let reply;
  const desk = await part('desk.cjs').open(page, projection, {
    scripts:['marks.js'],check:()=>!page.isClosed(),submit:message=>{reply=message; return true;}});
  try {
    await page.evaluate(({a,semantics})=>{
      const yn = value => value ? 'yes':'no';
      const values=[a.target,a.decision,a.reason,a.status,yn(a.unsupported_quote),
        ...['object','scope','purpose','lifecycle'].map(k=>a.scope[k])];
      a.positions.forEach((v,i)=>{
        values.push(v);
        if (a.reply) values.push(yn(a.reply[i]));
      });
      if (a.criteria) values.push(...['precondition','operation','expected','evidence']
        .map(k=>yn(a.criteria[k])),a.expected);
      if (a.cross_object) values.push(...a.cross_object.map(yn));
      if (a.chain) values.push(a.chain,a.action,yn(a.confirmed));
      const fields = document.querySelectorAll('select');
      if (fields.length!==values.length) throw new Error('field count');
      fields.forEach((field,i)=>{field.value=String(values[i]);});
      fields[0].dispatchEvent(new Event('change'));
      const shown = document.querySelector('[aria-label="所选目标原文"]');
      if (a.target) {
        const selected = semantics[a.target-1];
        if (!fields[0].selectedOptions[0].textContent.includes(selected.object.join(' ／ ')))
          throw new Error('target object missing');
        const rows=[...shown.querySelectorAll('p')].slice(1).map(e=>e.textContent);
        Object.values(selected).forEach((parts,i)=>{
          if (!rows[i].endsWith(parts.join(' ／ ')||'未标注')) throw new Error('target mismatch');
        });
      } else if (shown.textContent) throw new Error('unexpected target');
      document.querySelector('form').requestSubmit();
    },{a:answer,semantics:projection.items[0].target_semantics});
    await page.getByText('已接收，请等待清场。').waitFor({timeout:3000});
    assert.deepEqual(reply,{view:projection.view,answer});
    return reply;
  } finally {await desk.dispose();}
}

async function processRequest(request) {
  if (request.forms) {
    const browser = await require('./test_surface.cjs').launchExercise();
    try {
      const replies=[];
      for (const v of request.forms) replies.push(await form(browser,v.projection,v.answer));
      return replies;
    } finally {await browser.close();}
  }
  const {input,domain}=request;
  const baseline=await exercise('baseline',input,{domain});
  const {raw,seen}=await exercise('candidate',input,{domain});
  return {raw:[raw],seen:[seen],baseline:[baseline]};
}

module.exports.form=form;
if (require.main===module && process.argv[2]==='--synthetic') {
  processRequest(JSON.parse(fs.readFileSync(0,'utf8'))).then(
    result=>process.stdout.write(JSON.stringify(result)),
    ()=>{process.exitCode=1;});
}
