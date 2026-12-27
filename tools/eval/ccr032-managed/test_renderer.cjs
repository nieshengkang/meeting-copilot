'use strict';
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {createHash} = require('node:crypto');
const test = require('node:test');

// Separate fixture preparation. Only this test module knows where the QA
// artifacts and historical headless shell live. No participant mode or app.
const {renderer} = require('../ccr030-holdout/host.cjs');
const deliveries = new Map();
function sampleMedia(arm) {
  if (!deliveries.has(arm)) deliveries.set(arm, renderer(arm));
  const {manifest, files} = deliveries.get(arm);
  return {
    manifest: structuredClone(manifest),
    files: new Map([...files].map(([name,body]) => [name, Buffer.from(body)])),
  };
}

const {reader, verify, buildRefs} = require('./assets.cjs');

function media(arm) {
  const {files,manifest} = sampleMedia(arm);
  const proof = {
    source:arm === 'baseline' ? 'v1.15.0-beta.1' : '27dfc95',
    layout:'review', sender:'fixtureA', receiver:'fixtureB',
    sent:buildRefs[arm], received:buildRefs[arm],
    inventory:Object.keys(manifest).sort().map(name => ({
      name, length:files.get(name).length, sha256:manifest[name],
    })),
  };
  return {files,manifest,proof};
}

function exerciseBundle(arm) {
  const {files,manifest,proof} = media(arm);
  return verify(arm,files,manifest,proof);
}

async function launchExercise() {
  const executablePath = process.env.QA_CHROMIUM;
  assert.ok(executablePath && !process.env.PWDEBUG && !process.env.DEBUG && !process.env.PW_TRACE_DIR);
  assert.equal(require('playwright/package.json').version, '1.66.0-alpha-2026-11-18');
  assert.equal(createHash('sha256').update(readFileSync(executablePath)).digest('hex'),
    '28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1');
  const {chromium} = require('playwright');
  const {tmpdir} = require('node:os');
  return chromium.launch({executablePath, headless:true, chromiumSandbox:true,
    env:{SystemRoot:process.env.SystemRoot,WINDIR:process.env.WINDIR,TEMP:tmpdir(),TMP:tmpdir()},
    args:['--disable-background-networking','--disable-breakpad','--disable-crash-reporter',
      '--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND'],
  });
}

function exerciseHost(arm,input,{beforeOpen,authorize=() => true,onLost}={}) {
  const {openRenderer} = require('./renderer.cjs');
  return openRenderer({bundle:exerciseBundle(arm),input,launch:launchExercise,authorize,beforeOpen,onLost});
}

function packet() {
  const meeting = {id:'m',started_at:1000,ended_at:9000,status:'ended',source_mode:'live',
    rows:[{id:'u',speaker:'S',start_ms:12,text:'决定退款期限改为7天。'}]};
  const doc = {id:'d',family:'f',filename:'policy',kb_id:'k',version:'v1',updated_at:300,
    enabled:true,status:'ready',chunks:[{id:'c',chunk_index:0,heading:'',text:'退款期限为3天。'}]};
  return {snapshot_ref:'sample',snapshot:{topic:'',timepoint:10000,meetings:[meeting],documents:[doc]}};
}

module.exports = {exerciseHost, exerciseBundle, launchExercise, packet};

if (require.main === module) {
  const {openRenderer} = require('./renderer.cjs');
  const {checkVisible} = require('./guard.cjs');
  const arms = ['baseline','candidate'];
  test('32-08-E1 both verified deliveries require complete immutable bytes and provenance', () => {
    for (const arm of arms) {
      const {files,manifest,proof} = media(arm);
      const ok = verify(arm,files,manifest,proof);
      assert.equal(ok.buildRef,buildRefs[arm]);
      assert.equal(files.size,11);
      const original = ok.read('/index.html');
      const mutated = ok.read('/index.html');
      mutated[2] ^= 1;
      files.get('/index.html')[0] ^= 1;
      assert.deepEqual(original,ok.read('/index.html'));
      assert.equal(ok.read('/private'),null);
      assert.ok(ok.worker().length > 30000);
      for (const alter of [
        ({files}) => {files.delete('/index.html');},
        ({files}) => {files.set('/extra',Buffer.from('extra'));},
        ({files}) => {files.get('/index.html')[0] ^= 1;},
        ({files}) => {files.get([...files.keys()].find(k => k.includes('engine.worker')))[0] ^= 1;},
        ({files}) => {files.get([...files.keys()].find(k => k.endsWith('.css')))[0] ^= 1;},
        ({manifest}) => {manifest['/splash.html'] = '0'.repeat(64);},
        ({proof}) => {proof.inventory.reverse();},
        ({proof}) => {proof.inventory[0].length++;},
        ({proof}) => {proof.layout='ordinary';},
        ({proof}) => {proof.sender=proof.receiver;},
        ({proof}) => {proof.received=buildRefs[arms.find(v => v !== arm)];},
        ({proof}) => {delete proof.inventory;},
      ]) {
        const sample = media(arm);
        alter(sample);
        assert.throws(() => verify(arm,sample.files,sample.manifest,sample.proof),/environment_gap/);
      }
      const wrong = arms.find(v => v !== arm);
      assert.throws(() => verify(wrong,files,manifest,proof),/environment_gap/);
    }
  });

  test('32-08-E2 exactly five GETs, explicit bootstrap responses and indistinguishable denials', () => {
    const input = packet();
    const origin = 'http://127.0.0.1:52346';
    const read = reader.makeReader(input,origin,'session');
    const get = (route,overrides={}) => read({url:origin+'/api/v1/'+route,
      method:'GET',credential:'session',referer:origin+'/index.html',...overrides});
    const denied = {status:404,kind:'denied',json:null};
    for (const path of ['meetings?limit=50&offset=0','meetings/m/utterances','kbs','kbs/k/documents','documents/d']) {
      assert.equal(get(path).kind,'read');
      for (const bad of [{method:'POST'},{credential:'other'},{referer:origin+'/'},{method:'DELETE'}]) {
        assert.deepEqual(get(path,bad),denied);
      }
      assert.deepEqual(get(path+'?more=1'),denied);
    }
    for (const path of ['settings','terms/active','audio/devices','meetings/m/summary','meetings/m/qas']) {
      assert.equal(get(path).kind,'boot');
    }
    for (const path of ['documents/x','meetings/m/answers','kbs/b/documents','unexpected','meetings?offset=0&limit=50']) {
      assert.deepEqual(get(path),denied);
    }
    input.snapshot.documents[0].chunks.push({id:'c2',text:'two',heading:'',chunk_index:1});
    input.snapshot.documents[0].chunks.reverse();
    assert.throws(() => reader.workerInput(input),/invalid_input/);
    assert.throws(() => reader.validate({...packet(),answer:'not-allowed'}),/invalid_input/);
  });

  test('32-08-E2 both genuine trees load in fresh isolated QA processes and execute their own Worker', async () => {
    let prior;
    for (const arm of arms) {
      const {page,close,counts} = await exerciseHost(arm,packet());
      try {
        assert.ok(counts.read && counts.boot && !counts.errors && !counts.denied);
        assert.equal(counts.workers,0);
        const token = await page.evaluate(async () => {
          const bridge = window.copilotBridge;
          if (localStorage.getItem('testMarker') || navigator.clipboard || bridge.decisionMemory ||
              window.open('about:blank') || window.opener) return null;
          localStorage.setItem('testMarker','test');
          return (await bridge.getBackendConnection()).token;
        });
        assert.ok(token && token !== prior);
        await page.getByRole('button',{name:'生成评审草稿',exact:true}).click();
        await page.locator('section[aria-label="本地需求评审"] article button[title]').first().click();
        await page.getByRole('dialog',{name:'核对原始出处'}).locator('blockquote').waitFor();
        assert.equal(counts.workers,1);
        assert.equal(counts.errors,0);
        assert.equal(counts.denied,0);
        const probe = await page.evaluate(async old => {
          const stale = await fetch('/api/v1/documents/d',{headers:{'X-MC-Token':old}});
          return [stale.status,await fetch('https://blocked.invalid/')
            .then(() => false,() => true)];
        },prior || 'stale');
        assert.deepEqual(probe,[404,true]);
        assert.ok(counts.denied >= 1);
        prior = token;
      } finally {
        await close();
      }
      assert.equal(page.isClosed(),true);
    }
  });

  test('32-08-E3 no executable or real-mode override and no launch before authorization', async () => {
    const bundle = exerciseBundle('candidate');
    let count = 0;
    const options = {bundle,input:packet(),authorize:() => true,launch:() => {count++;}};
    for (const change of [{mode:'holdout'},{headless:true},{executablePath:'external'},
      {bundle:{...bundle}},{authorize:() => false},{input:{...packet(),lane:'holdout'}}]) {
      await assert.rejects(openRenderer({...options,...change}),/environment_gap|invalid_input/);
    }
    assert.equal(count,0);
    const expected = {flavor:'chromium-full',version:'1.2.3.4',playwright:'1.66.0-alpha-2026-11-18',
      executable:'a'.repeat(64),inventory:'b'.repeat(64),tempRef:'controlled'};
    const actual = {...expected, visible:true,sandboxed:true,offline:true,emptyTemp:true,
      exclusive:true,protected:true,headless:false,debug:false,sharedProfile:false,
      environmentPath:false,persistent:false,external:false};
    checkVisible(expected,actual);
    for (const change of [
      {flavor:'headless_shell'},{visible:false},{headless:true},{emptyTemp:false},
      {tempRef:'other'},{environmentPath:true},{sharedProfile:true},{persistent:true},
      {debug:true},{protected:false},{external:true},{inventory:'different'},
    ]) assert.throws(() => checkVisible(expected,{...actual,...change}),/environment_gap/);
    const old = {executable:'28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1'};
    assert.throws(() => checkVisible({...expected,...old},{...actual,...old}),/environment_gap/);
  });

  test('32-08-E3 stopped authorization destroys the window and emits one loss signal', async () => {
    let valid = true, loss = 0;
    const host = await exerciseHost('candidate',packet(),{authorize:() => valid,onLost:() => loss++});
    try {
      valid = false;
      const ended = host.page.waitForEvent('close',{timeout:5000});
      await host.page.evaluate(() => fetch('/api/v1/kbs')).catch(() => {});
      await ended;
      assert.equal(loss,1);
    } finally { await host.close(); }
  });
}
