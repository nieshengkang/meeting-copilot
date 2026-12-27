'use strict';
// Only this offline E driver may fill forms. No bindings are installed in a product page.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {open} = require('./desk.cjs');

async function exercise(browser, projection, answer, {invalid=false}={}) {
  const context = await browser.newContext({offline:true,viewport:{width:1440,height:960},
    deviceScaleFactor:1,locale:'zh-CN',timezoneId:'Asia/Shanghai',serviceWorkers:'block'});
  const page = await context.newPage();
  let reply;
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>errors.push('unexpected request'));
  const desk = await open(page,projection,{scripts:['calibrate.js'],submit:async r=>{ reply=r; return true },
    check:()=>!page.isClosed()});
  try {
    await page.evaluate(({projection:p,answer:a})=>{
      const byName = (name, root=document) => root.querySelector('[aria-label="'+name+'"]');
      const click = (s, root=document) => [...root.querySelectorAll('button')]
        .find(b=>b.textContent===s).click();
      const select = (f,positions) => {
        const menu = f.querySelector('select'), text=f.querySelector('textarea');
        for (const pos of positions) {
          const label = p.items.sources.find(s=>s.key===pos.key).label;
          menu.value = [...menu.options].find(o=>o.text===label).value;
          menu.dispatchEvent(new Event('change'));
          const original = p.items.sources.find(s=>s.key===pos.key).text;
          const offset = n => original.slice(0,n).replaceAll('\r\n','\n').length;
          text.setSelectionRange(offset(pos.start),offset(pos.end));
          f.querySelector('button').click();
        }
      };
      if (p.kind==='align') return click(a.decision==='agree'?'语义与位置一致':'交由裁决');
      if (p.kind==='resolve') {
        byName('处理').value=a.disposition;
        byName('裁决理由').value=a.reason;
        select(document.querySelector('fieldset'),a.positions);
      } else {
        byName('中性题面').value=a.prompt;
        byName('时限（毫秒）').value=String(a.cap_ms);
        byName('校准理由').value=a.rationale;
        for (const solution of a.alternatives) {
          click('添加完整答案组合');
          const container = [...document.querySelectorAll('[aria-label="判断状态"]')].at(-1).closest('section');
          byName('判断状态',container).value=solution.status;
          byName('排除原因',container).value=solution.reason;
          [...container.querySelectorAll('fieldset')].forEach((box,i) =>
            select(box,solution[p.items.form.fields[i]]));
        }
      }
      click('提交本项');
    }, {projection,answer});
    if (invalid) {
      assert.match(await page.locator('[role=alert]').last().textContent(),/检查/);
      assert.equal(reply,undefined);
    } else {
      for (let i=0; !reply && i<100; ++i) await new Promise(resolve=>setTimeout(resolve,10));
      assert.deepEqual(reply,{view:projection.view,answer});
    }
    assert.deepEqual(errors,[]);
    return reply;
  } finally {
    await desk.dispose();
    assert.ok(page.isClosed());
  }
}

async function withQA(fn) {
  assert.ok(process.env.QA_CHROMIUM);
  const browser=await chromium.launch({headless:true,executablePath:process.env.QA_CHROMIUM});
  try { return await fn(browser); } finally { await browser.close(); }
}

async function roundtrip(entries) {
  return withQA(async browser=>{
    const replies=[];
    for(const {projection,answer} of entries) replies.push(await exercise(browser,projection,answer));
    return replies;
  });
}
module.exports={exercise,roundtrip};

if (require.main===module && process.argv[2]==='--synthetic') {
  roundtrip(JSON.parse(require('node:fs').readFileSync(0,'utf8'))).then(
    out=>process.stdout.write(JSON.stringify(out)),
    error=>{console.error(error.message.slice(0,240));process.exitCode=1});
} else if (require.main===module) {
  const test = require('node:test');
  const key='anonymousScope', source={key,label:'第 1 句',document:false,text:'需😃核对。'};
  const position={key,start:1,end:3};
  const pair={sources:[source],differences:[],proposals:[[{evidence:[position]}],[]]};
  test('Q alignment and C ruling bind anonymous ranges',async()=>withQA(async browser=>{
    await exercise(browser,{kind:'align',view:'view1',items:pair},{decision:'agree'});
    const crlf={...pair,sources:[{...source,text:'甲\r\n乙😃丙'}]};
    await exercise(browser,{kind:'resolve',view:'windows',items:crlf},
      {disposition:'excluded',reason:'duplicate',positions:[{key,start:4,end:6},{key,start:6,end:7}],events:[]});
    await exercise(browser,{kind:'resolve',view:'view2',items:pair},
      {disposition:'excluded',reason:'duplicate',positions:[position],events:[]});
  }));
  test('Q requires whole combinations, positive cap and a reason',async()=>withQA(async browser=>{
    const form={kind:'question',fields:['object','issue','evidence'],
      statuses:['pending','answered'],reasons:['none']};
    const item={kind:'calibrate',view:'view3',items:{sources:[source],positions:[position],
      form,status:'pending',accepted:[],criteria:[],distractors:[]}};
    const alternative={status:'pending',reason:'none',object:[position],
      issue:[{key,start:3,end:5}],evidence:[{key,start:0,end:5}]};
    const answer={prompt:'核对该事项',cap_ms:12000,rationale:'核实范围',
      alternatives:[alternative,{...alternative,object:[{key,start:0,end:1}]}]};
    for(const bad of [{cap_ms:0},{cap_ms:'1.2'},{rationale:''},{alternatives:[]}])
      await exercise(browser,item,{...answer,...bad},{invalid:true});
    await exercise(browser,item,answer);
  }));
}
