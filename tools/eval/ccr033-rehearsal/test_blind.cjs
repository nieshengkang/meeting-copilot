'use strict';
// Only for synthetic QA. Each sheet receives a separate, offline, in-memory context.
const {part,launchExercise}=require('./test_surface.cjs');
const {open}=part('desk.cjs');
const assert=require('node:assert/strict');

async function exercise(browser, projection, answer, probe=false) {
  const ctx=await browser.newContext({offline:true,serviceWorkers:'block',locale:'zh-CN'});
  const page=await ctx.newPage();
  const errors=[];
  page.on('request',()=>errors.push('request'));
  page.on('pageerror',()=>errors.push('page'));
  let submitted;
  const desk=await open(page,projection,{
    scripts:['blind.js'],check:()=>!page.isClosed(),
    submit:async body=>{submitted=body;return true;},
  });
  try {
    const data=projection.items;
    if (probe) {
      const content=await page.locator('main').innerText();
      assert.doesNotMatch(content,/baseline|candidate|snapshot|判断结果|用时|第\d+槽/);
      assert.ok(!content.includes(projection.view));
      if (data.mode==='blind') {
        await page.getByText('提交本卷',{exact:true}).click();
        assert.equal(submitted,undefined);
        assert.ok(!content.includes(data.items[0].id));
      }
    }
    await page.evaluate(({mode,answer:a})=>{
      const button=document.querySelector('main button');
      if (mode==='qualification') {
        document.querySelector('select').value=a.guess;
        document.querySelector('textarea').value=a.basis;
      } else if (mode==='blind') {
        const [choice,reason]=document.querySelectorAll('select');
        choice.value=a.reviewed[0].decision;
        reason.value=a.reviewed[0].reason;
        for (const check of document.querySelectorAll('input[type=checkbox]')) check.click();
      }
      button.click();
    },{mode:data.mode,answer});
    for (let i=0; !submitted && i<100; ++i) await page.waitForTimeout(10);
    assert.deepEqual(submitted,{view:projection.view,answer});
    assert.deepEqual(errors,[]);
    assert.equal(await page.locator('main').innerText(),'');
    return submitted;
  } finally {
    await desk.dispose();
    assert.ok(page.isClosed());
  }
}

async function usingBrowser(job) {
  const browser=await launchExercise();
  try { return await job(browser); }
  finally { await browser.close(); }
}

if (require.main===module && process.argv[2]==='--synthetic') {
  usingBrowser(async browser=>{
    const lines=require('node:readline').createInterface({input:process.stdin,crlfDelay:Infinity});
    for await (const line of lines) {
      const {projection,answer}=JSON.parse(line);
      const reply=await exercise(browser,projection,answer);
      process.stdout.write(JSON.stringify(reply)+'\n');
    }
  }).catch(()=>process.exit(1));
} else if (require.main===module) {
  const test=require('node:test');
  const id='a'.repeat(32),source='b'.repeat(32),view='c'.repeat(32);
  const card=items=>({kind:'blind',view,items});
  const pos={source,version:null,start:0,end:3};
  const desk={mode:'blind',items:[{id,label:'独立复核',detail:'规则核对\n答卷 选段 1\n判据 选段 1'}],
    sources:[{source,label:'选段 1',text:'甲😃乙',version:null}],notes:[],snapshot_ref:null};
  test('33-14-E1 practice and re-numbered choice use separate contexts',()=>usingBrowser(async browser=>{
    await exercise(browser,card({mode:'practice',rows:[{section:'进展',content:'已变更期限'}]}),
      {reviewed:true},true);
    await exercise(browser,card({mode:'qualification',detail:'复核条款',text:'期限已变更',id,source}),
      {id,source,guess:'unknown',basis:'两版均适用'},true);
  }));
  test('33-14-E2 only a single anonymous sheet with readable code-point proof',()=>usingBrowser(async browser=>{
    await exercise(browser,card(desk),
      {reviewed:[{id,decision:'conflict',reason:'scope',positions:[pos]}]},true);
    for (const change of [{arm:'baseline'},{elapsed_ms:12},{result:true},{notes:['reply']},
      {snapshot_ref:'original'},{items:[...desk.items,...desk.items]},
      {sources:[{...desk.sources[0],start:17,end:20}]},{evidence:{}}])
      await assert.rejects(()=>exercise(browser,card({...desk,...change}),{}),/DENIED/);
  }));
}
