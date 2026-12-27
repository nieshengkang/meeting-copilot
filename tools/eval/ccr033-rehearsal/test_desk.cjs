'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {part,launchExercise} = require('./test_surface.cjs');

async function exercise(projection, run, {scripts=[],check=()=>true,submit}={}) {
  const browser=await launchExercise();
  const outbound=[], logs=[];
  try {
    const context=await part('surface.cjs').managedContext(browser);
    const page=await context.newPage();
    page.on('console', message=>logs.push(message.text()));
    page.on('pageerror',()=>logs.push('error'));
    const desk=await part('desk.cjs').open(page,projection,{
      scripts,check,submit:async msg=>{outbound.push(msg);return submit ? submit(msg) : true;},
    });
    try {
      await run(page,outbound,logs);
      assert.deepEqual(logs,[]);
    } finally {
      await desk.dispose();
    }
    assert.equal(browser.contexts().length,0);
    return outbound;
  } finally { await browser.close(); }
}

function card(kind,prefix) {
  const sources=[
    {key:prefix+'a',label:'会议 1 · 第 1 句',document:false,text:'🚲同名同名<script>bad()</script>'},
    {key:prefix+'b',label:'文档 1 · 规则 · 初版',document:true,text:'同名'},
    {key:prefix+'c',label:'文档 2 · 规则 · 修订版',document:true,text:'同名'},
  ];
  const extra=kind==='admit'?{reserve:false,version:'revision'}:{};
  return {kind,view:prefix+'v', items:[{key:prefix+'k',topic:'合成演练',timepoint:1000,sources,...extra}]};
}

async function range(page,index,start,end,action) {
  await page.locator('.source').nth(index).evaluate((node,[a,b])=>{
    const range=document.createRange(), selection=window.getSelection();
    range.setStart(node.firstChild,a); range.setEnd(node.firstChild,b);
    selection.removeAllRanges(); selection.addRange(range);
  },[start,end]);
  await page.getByRole('button',{name:action,exact:true}).click();
}

async function drive(packet,answer) {
  const output=await exercise(packet,async(page)=>{
    await page.evaluate(({packet,answer})=>{
      const click=text=>{
        const button=[...document.querySelectorAll('button')].find(b=>b.textContent===text);
        if (!button) throw new Error('missing');
        button.click();
      };
      const choose=(name,value)=>{
        const select=document.querySelector('select[aria-label="'+name+'"]');
        select.value=value;
        select.dispatchEvent(new Event('change'));
      };
      if (packet.kind==='admit') {
        document.querySelectorAll('select').forEach((s,i)=>{s.value=answer[i].decision;});
        click('提交核对');
        return;
      }
      const titles={object:'对象',action:'动作',scope:'范围',condition:'条件',unit:'单位',
        version:'版本',purpose:'目的',lifecycle:'生命周期',
        precondition:'前提',operation:'操作',expected:'预期结果',evidence:'判定依据'};
      for (const [index,entry] of answer.entries()) {
        choose('选区',String(index));
        if (entry.empty) click('标为空集');
        const select=(name,spans)=>{
          for (const span of spans) {
            const i=packet.items[index].sources.findIndex(s=>s.key===span.key);
            const node=document.querySelectorAll('.source')[i].firstChild;
            const range=document.createRange(), selection=window.getSelection();
            range.setStart(node,span.start);range.setEnd(node,span.end);
            selection.removeAllRanges();selection.addRange(range);
            click(name);
          }
        };
        for (const item of entry.events) {
          choose('类型',item.kind);
          choose('状态',item.status);
          select('原始证据',item.evidence);
          for (const [key,spans] of Object.entries(item.semantic)) select(titles[key],spans);
          if (item.kind==='question') {
            choose('明确待办依据',item.explicit?'yes':'no');
            select('回应位置',item.reply_evidence);
          } else if (item.kind==='decision') {
            select('关联位置',item.related);
          } else if (item.kind==='clause') {
            choose('排除理由',item.exclusion||'');
            select('相似干扰',item.distractors);
            item.accepted.forEach((spans,i)=>{
              document.querySelector('input[type=number]').value=String(i+1);
              select('等价组合',spans);
            });
          } else {
            for (const [key,spans] of Object.entries(item.criteria)) select(titles[key],spans);
          }
          click('保存事件');
        }
      }
      click('确认全卷并锁定');
    },{packet,answer});
    await page.getByText('已接收，请等待清场。').waitFor({timeout:5000});
  });
  assert.deepEqual(output,[{view:packet.view,answer}]);
  return output[0];
}

if (process.argv.includes('--exchange')) {
  let input='';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data',data=>{input+=data;});
  process.stdin.on('end',async()=>{
    try {
      const {packet,answer}=JSON.parse(input);
      process.stdout.write(JSON.stringify(await drive(packet,answer)));
    } catch { process.exitCode=1; }
  });
} else if (require.main===module) {
test('D checks anonymous delivery, plain text only, no residual page or duplicate send',async()=>{
  const packet=card('admit','d');
  const output=await exercise(packet,async(page,sent)=>{
    assert.equal(await page.locator('.source script').count(),0);
    assert.match(await page.locator('body').ariaSnapshot(),/合成演练/);
    await page.getByText('提交核对').click();
    assert.deepEqual(sent,[]);
    await page.locator('select').selectOption('verified');
    await page.getByText('提交核对').click();
    await page.getByText('已接收，请等待清场。').waitFor();
    assert.doesNotMatch(await page.locator('body').ariaSnapshot(),/同名|revision/);
    assert.equal(await page.locator('.source').count(),0);
    await assert.rejects(()=>page.evaluate(()=>window.deskMessage({view:'dv',answer:[]})));
    await assert.rejects(()=>page.evaluate(p=>window.Desk.open(p),packet));
  });
  assert.deepEqual(output,[{view:'dv',answer:[{key:'dk',decision:'verified'}]}]);
});

test('A edits repeated locations and locks only after complete explicit coverage',async()=>{
  const packet=card('discover','a');
  packet.items.push(card('discover','next').items[0]);
  const output=await exercise(packet,async(page,sent)=>{
    await page.getByLabel('类型').selectOption('clause');
    await page.getByLabel('状态').selectOption('positive');
    await range(page,0,1,2,'对象'); // Inside a surrogate pair.
    assert.equal(await page.locator('ol li').count(),0);
    for (const action of ['原始证据','对象','动作','范围','目的','生命周期'])
      await range(page,0,4,6,action);
    await range(page,2,0,2,'等价组合');
    await page.getByText('保存事件').click();
    await page.getByText('修改').click();
    await page.getByText('保存事件').click();
    await page.getByText('确认全卷并锁定').click();
    assert.deepEqual(sent,[]);
    await page.getByLabel('选区').selectOption('1');
    await page.getByText('标为空集').click();
    await page.getByText('确认全卷并锁定').click();
    await page.getByText('已接收，请等待清场。').waitFor();
  });
  const [first,second]=output[0].answer;
  assert.equal(first.empty,false);
  assert.deepEqual(first.events[0].evidence,[{key:'aa',start:4,end:6}]);
  assert.deepEqual(first.events[0].accepted,[[{key:'ac',start:0,end:2}]]);
  assert.deepEqual(second,{key:'nextk',events:[],empty:true,history:[]});
  assert.equal(first.history.length,2);
  assert.equal(first.history[1].parent,1);
  assert.doesNotMatch(JSON.stringify(output),/同名|模拟修订|<script>|personA/);
});

test('edits and deletion survive an explicitly empty final ballot',async()=>{
  const packet=card('discover','change');
  const output=await exercise(packet,async page=>{
    await page.getByLabel('类型').selectOption('question');
    await page.getByLabel('状态').selectOption('ordinary');
    await page.getByLabel('明确待办依据').selectOption('no');
    for (const action of ['原始证据','对象','动作','范围','目的','生命周期'])
      await range(page,0,4,6,action);
    await page.getByText('保存事件').click();
    await page.getByText('修改').click();
    await page.getByLabel('状态').selectOption('pending');
    await page.getByLabel('明确待办依据').selectOption('yes');
    await page.getByText('保存事件').click();
    await page.getByText('删除').click();
    await page.getByText('标为空集').click();
    await page.getByText('确认全卷并锁定').click();
    await page.getByText('已接收，请等待清场。').waitFor();
  });
  const line=output[0].answer[0];
  assert.equal(line.empty,true);
  assert.deepEqual(line.events,[]);
  assert.deepEqual(line.history.map(x=>x.parent),[0,1,2]);
  assert.deepEqual(line.history.map(x=>x.event?.status),['ordinary','pending',undefined]);
  assert.equal(line.history[2].event,null);
});

test('uncertain submission is never shown as acknowledged',async()=>{
  for (const reply of [undefined,{}, {status:'OK'}]) {
    await exercise(card('discover','declined'),async page=>{
      await page.getByText('标为空集').click();
      await page.getByText('确认全卷并锁定').click();
      await page.getByText('未能确认交付，请停止操作。').waitFor();
      assert.equal(await page.getByText('已接收，请等待清场。').count(),0);
    },{submit:()=>reply});
  }
});

test('B has a fresh empty event set and cannot send after live permission loss',async()=>{
  let allowed=true;
  const output=await exercise(card('discover','b'),async(page)=>{
    assert.equal(await page.locator('li').count(),0);
    assert.equal(await page.getByLabel('类型').inputValue(),'');
    await page.getByText('标为空集').click();
    const closed=page.waitForEvent('close');
    allowed=false;
    await closed;
    assert.ok(page.isClosed());
  },{check:()=>allowed});
  assert.deepEqual(output,[]);
});

}

module.exports={exercise,range,drive};
