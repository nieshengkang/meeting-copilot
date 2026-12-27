'use strict';
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const {part, launchExercise} = require('./test_surface.cjs');
const {projection,attempts} = part('timed.cjs');
const {neutral,open} = part('answer.cjs');
const digest = raw => createHash('sha256').update(raw).digest('hex');

function packet(data, view='a'.repeat(32)) {
  const raw = Buffer.from(JSON.stringify(data));
  return {raw,control:{schema:'ccr032/1',request:'REQ',view_ref:view,seq:1,payload_ref:digest(raw)}};
}

// QA only. All synthetic keyboard and pointer actions stay on the response page.
async function exercise(browser, data, answers, view) {
  const context = await part('surface.cjs').managedContext(browser);
  const page = await context.newPage();
  const failures = [], received = [];
  page.on('pageerror',e=>failures.push(e.message));
  page.on('request',()=>failures.push('request'));
  const current = async ()=>!page.isClosed() && !failures.length;
  const lost = ()=>failures.push('lost');
  const form = projection(packet(data,view),'REQ');
  const send = attempts(form.view, async bytes=>{
    const record = JSON.parse(bytes.toString());
    received.push(record);
    assert.deepEqual(record, {view:form.view,seq:received.length,answer:answers[received.length-1]});
    return {status:'OK',receipt:'receipt',next:received.length===answers.length?'locked':'continue'};
  });
  try {
    await open({page,context,current,lost},form.data,send);
    assert.equal(await page.locator('h1').textContent(),data.prompt);
    assert.equal(await page.locator('#answerState').inputValue(),'');
    const submit = page.getByText('提交核查',{exact:true});
    await submit.click();
    assert.equal(received.length,0);
    for (const [index,answer] of answers.entries()) {
      if (answer===null) {
        await page.getByText('结束本题',{exact:true}).click();
      } else {
        await page.evaluate(({answer,sources,fields})=>{
          const el = id=>document.getElementById(id);
          for (const button of el('spans').querySelectorAll('button')) button.click();
          el('answerState').value=answer.status;
          el('answerState').dispatchEvent(new Event('change'));
          if (answer.status==='negative') el('answerReason').value=answer.reason;
          for (const key of fields) {
            el('field').value=key;
            for (const pos of answer[key]) {
              const source = sources.findIndex(src=>src.source===pos.source);
              el('source').value=String(source);
              el('source').dispatchEvent(new Event('change'));
              const units = n=>[...sources[source].text].slice(0,n).join('').replaceAll('\r\n','\n').length;
              el('passage').setSelectionRange(units(pos.start),units(pos.end));
              el('add').click();
            }
          }
          el('response').querySelector('.primary').click(); // Untrusted, ignored.
        },{answer,sources:data.sources,fields:data.field_spec.fields});
        assert.equal(received.length,index);
        await submit.click();
      }
      await page.waitForFunction(text=>document.getElementById('status').textContent===text,
        index+1===answers.length?'本题已结束。':'继续核查',{timeout:3000});
    }
    assert.deepEqual(failures,[]);
    assert.deepEqual(received.map(item=>item.answer),answers);
    return received;
  } finally { await context.close(); }
}

async function inBrowser(data,answers,view) {
  const browser = await launchExercise();
  try { return await exercise(browser,data,answers,view); }
  finally { await browser.close(); }
}
module.exports={exercise,inBrowser};

if (require.main===module && process.argv[2]==='--synthetic') {
  const list = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  (async()=>{
    const output = [];
    for (const entry of list) output.push(await inBrowser(entry.data,entry.answers,entry.view));
    process.stdout.write(JSON.stringify(output));
  })().catch(err=>{console.error(err.message.slice(0,200));process.exitCode=1;});
} else if (require.main===module) {
  const test = require('node:test');
  const sources = [
    {source:'1'.repeat(32),label:'发言',text:'甲😃\r\n乙事项',version:null},
    {source:'2'.repeat(32),label:'文档 · 版本甲',text:'甲规则',version:'document'},
  ];
  function data(kind,fields,statuses) {
    return {prompt:'核查文本 <em>示例</em>',sources,field_spec:{kind,fields:fields.split(' '),
      statuses:statuses.split(' '),reasons:kind==='clause'?
        'none object action scope condition unit version timepoint lifecycle purpose'.split(' '):['none']}};
  }
  const forms = [
    data('clause','object condition document evidence','positive negative'),
    data('question','object issue evidence','pending ordinary possible answered not_question'),
    data('case','precondition operation expected evidence','testable incomplete'),
    data('decision','object value evidence','current withdrawn superseded conflict uncertain'),
  ];

  test('33-13-E1 neutral isolated projection, exact original bytes and closed schemas',()=>{
    for (const form of forms) {
      const transfer=packet(form);
      const body=projection(transfer,'REQ').data;
      neutral(body);
      for (const key of ['arm','actor','pair','alternatives','slot','target','duration']) {
        assert.throws(()=>neutral({...body,[key]:'leak'}));
      }
      const changed=packet({...form,prompt:'同样格式'});
      changed.control=transfer.control;
      assert.throws(()=>projection(changed,'REQ'));
      for (const raw of [Buffer.from('{"a":1,"a":2}'),Buffer.from('{}{}'),Buffer.from([0xff])]) {
        assert.throws(()=>projection({raw,control:{...transfer.control,payload_ref:digest(raw)}},'REQ'));
      }
      assert.throws(()=>projection(transfer,'old'));
    }
  });

  test('33-13-E2 four full semantic forms, Unicode offsets, correction and voluntary end',async()=>{
    for (const form of forms) {
      const clause=form.field_spec.kind==='clause';
      const answer={status:clause?'negative':form.field_spec.statuses[0],reason:clause?'scope':'none'};
      for (const key of form.field_spec.fields) {
        const doc=key==='document',src=sources[doc?1:0];
        answer[key]=[{source:src.source,version:src.version,start:doc?0:1,end:doc?2:6}];
      }
      const incorrect=structuredClone(answer);
      incorrect.evidence[0].end=2;
      await inBrowser(form,[incorrect,answer]);
    }
    await inBrowser(forms[0],[null]);
  });

  test('33-13-E3 invalid is separate, no local hints or concurrent, late or resumed submit',async()=>{
    const records = [];
    const send = attempts('id',async bytes=>{
      records.push(JSON.parse(bytes));
      if (records.length===1) return {status:'REJECTED',code:'INVALID'};
      return {status:'OK',receipt:'ok',next:records.length===2?'continue':'locked'};
    });
    assert.equal(await send({}),'continue');
    assert.equal(await send({}),'continue');
    assert.equal(await send(null),'locked');
    assert.deepEqual(records.map(r=>r.seq),[1,1,2]);
    await assert.rejects(send(null));
    const hang = attempts('id',()=>new Promise(()=>{}));
    void hang(null);
    await assert.rejects(hang(null));
    const fail = attempts('id',async()=>({status:'OK',receipt:'ok',next:'continue',hint:'leak'}));
    await assert.rejects(fail({}));
    await assert.rejects(fail({}));
  });
}
