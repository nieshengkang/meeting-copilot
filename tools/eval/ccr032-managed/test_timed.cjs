'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const {isMainThread, Worker} = require('node:worker_threads');
const {exerciseBundle, launchExercise, packet} = require('./test_renderer.cjs');
const {openTimed} = require('./timed.cjs');

// No role input, ticket, live identity or real data. A wrong-arm denial must
// retire this host, so run that case in an independent JS worker.
function trial(arm='candidate') {
  const bundle = exerciseBundle(arm);
  const input = packet();
  const segment = input.snapshot.meetings[0].rows[0].text = '示例😀待核问题？';
  const view = {mode:'answer', snapshot_ref:null, items:[],
    notes:[{name:'当前任务',value:'核对指定事项'}],
    sources:[{source:'alias1', version:null, label:'主会', text:segment},
      {source:'alias2', version:'v1', label:'资料', text:input.snapshot.documents[0].chunks[0].text}]};
  const fieldSpec = {kind:'question', fields:['object','issue','evidence'],
    statuses:['pending','ordinary','possible','answered','not_question'], reasons:['none']};
  const display = {view, input, fieldSpec, arm, buildRef:bundle.buildRef};
  const log = [], browsers = [], submissions = [];
  const launch = async () => {
    log.push('launch');
    const b = await launchExercise();
    browsers.push(b);
    return b;
  };
  const control = {
    open() { log.push('consume'); return 'hiddenSession'; },
    display(session) {
      assert.equal(session, 'hiddenSession');
      log.push('display');
      return display;
    },
    authorize() {
      if (submissions.length === 2 || log.includes('finish')) {
        log.push('stale-guard');
        return false;
      }
      return true;
    },
    poll: () => 'live',
    submit(session, seq, answer) {
      assert.equal(session, 'hiddenSession');
      assert.equal(seq, submissions.length+1);
      submissions.push(answer);
      return seq === 1 ? 'continue' : 'locked';
    },
    finish() { log.push('finish'); return 'locked'; },
    locked: () => true,
    cleared() {
      assert.ok(browsers.every(b => !b.isConnected()));
      log.push('cleared');
      return true;
    },
    stop() { log.push('stop'); },
  };
  return {options:{control,bundle,launch}, browsers, submissions, display, log};
}

async function wrongArm() {
  const t = trial();
  t.display.arm = 'baseline';
  await assert.rejects(openTimed(t.options));
  assert.deepEqual(t.log, ['consume','display','stop']);
  await assert.rejects(openTimed(t.options));
  assert.deepEqual(t.browsers, []);
}

if (!isMainThread) {
  wrongArm().catch(error => { throw error; });
} else {
  test('32-10-E2 rejects injected data and mismatched arm before launch', async () => {
    const t = trial();
    await assert.rejects(openTimed({...t.options, input:t.display.input}));
    assert.deepEqual(t.log, []);
    const worker = new Worker(__filename);
    assert.equal(await new Promise((resolve,reject) => {
      worker.once('exit',resolve);
      worker.once('error',reject);
    }), 0);
  });

  test('32-10-E1 separate cold windows, neutral retry, Unicode ranges, single lock',
    {timeout:30000}, async t => {
      const x = trial();
      const host = await openTimed(x.options);
      t.after(() => host.interrupt());
      await assert.rejects(openTimed(x.options));
      assert.deepEqual(x.log, ['consume','display','launch','launch']);
      const [product, form] = x.browsers.map(b => b.contexts()[0].pages()[0]);
      assert.notEqual(product.context(), form.context());
      assert.equal(await product.evaluate(() => typeof window.sendAttempt), 'undefined');
      assert.doesNotMatch(await form.locator('body').innerText(), /hiddenSession|baseline|candidate/);
      assert.equal(await form.locator('#answerState').inputValue(), '');
      const send = form.getByRole('button',{name:'提交核查'});
      await send.click();
      assert.equal(x.submissions.length, 0);
      for (const field of x.display.fieldSpec.fields) {
        await form.selectOption('#field', field);
        await form.locator('#passage').evaluate(node => node.setSelectionRange(0,4));
        await form.click('#add');
      }
      await form.selectOption('#answerState','pending');
      await send.click();
      await form.getByText('继续核查', {exact:true}).waitFor({timeout:2000});
      assert.deepEqual(x.submissions[0].object, [{source:'alias1',version:null,start:0,end:3}]);
      await form.selectOption('#answerState','answered');
      await send.click();
      assert.equal(await host.closed, true);
      assert.deepEqual(x.submissions.map(a => a.status), ['pending','answered']);
      assert.deepEqual(x.log, ['consume','display','launch','launch','cleared']);
      assert.ok(x.browsers.every(b => !b.isConnected()));
    });

  test('32-10-E3 explicit exit on baseline leaves no fabricated attempt',
    {timeout:30000}, async t => {
      const x = trial('baseline');
      const host = await openTimed(x.options);
      t.after(() => host.interrupt());
      const form = x.browsers[1].contexts()[0].pages()[0];
      await form.getByRole('button',{name:'结束本题'}).click();
      assert.equal(await host.closed, true);
      assert.deepEqual(x.submissions, []);
      assert.deepEqual(x.log.slice(-2), ['finish','cleared']);
    });

  test('32-10-E1 timeout before first window or with a pending launch is terminal', async () => {
    for (const late of [false,true]) {
      const x = trial();
      let terminal = false;
      let release;
      x.options.control.poll = () => {
        if (late && !release) return 'live';
        terminal = true;
        return 'locked';
      };
      x.options.control.authorize = () => {
        if (terminal) x.log.push('stale-guard');
        return !terminal;
      };
      x.options.control.locked = () => {
        if (release) setTimeout(release, 20);
        return terminal;
      };
      x.options.launch = async () => {
        x.log.push('launch');
        await new Promise(done => { release = done; });
        let awake = true;
        return {close:async () => { x.log.push('closed'); awake = false; }, isConnected:() => awake};
      };
      const host = await openTimed(x.options);
      assert.equal(await host.closed, true);
      assert.deepEqual(x.log, ['consume','display', ...(late ? ['launch','closed'] : []), 'cleared']);
    }
  });

  test('32-10-E1 timeout on product launch prevents opening an answer desk',
    {timeout:30000}, async () => {
      const x = trial();
      x.options.control.poll = () => x.browsers.length ? 'locked' : 'live';
      const host = await openTimed(x.options);
      assert.equal(await host.closed, true);
      assert.deepEqual(x.log, ['consume','display','launch','cleared']);
      assert.equal(x.browsers[0].isConnected(), false);
    });

  test('32-10-E2 unreachable control closes both windows and will not reopen',
    {timeout:30000}, async () => {
      const x = trial();
      const host = await openTimed(x.options);
      x.options.control.authorize = x.options.control.poll = () => new Promise(() => {});
      assert.equal(await host.closed, false);
      assert.deepEqual(x.log.slice(-1), ['stop']);
      assert.ok(x.browsers.every(b => !b.isConnected()));
      await assert.rejects(openTimed(x.options));
    });
}
