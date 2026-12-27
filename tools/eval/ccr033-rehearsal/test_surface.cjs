'use strict';

// E only. The sealed package never contains this bootstrap or this QA shell.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const temp = fs.mkdtempSync(path.join(os.tmpdir(),'ccr033-'));
const lib = path.join(temp,'modules');
const legacy = path.join(temp,'ccr030-holdout');
process.once('exit',() => fs.rmSync(temp,{recursive:true,force:true,maxRetries:2}));
fs.mkdirSync(lib);
fs.mkdirSync(legacy);
for (const item of ['assets.cjs','guard.cjs','locate.cjs','capture.cjs','count.cjs','response.js']) {
  fs.copyFileSync(path.resolve(__dirname,'../ccr032-managed',item),path.join(lib,item));
}
for (const item of ['launch.cjs','surface.cjs','renderer.cjs','desk.cjs','desk.html','desk.css',
  'desk.js','calibrate.js','observe.cjs','marks.js','timed.cjs','answer.cjs','blind.js']) {
  const file = path.join(__dirname,item);
  if (fs.existsSync(file)) fs.copyFileSync(file,path.join(lib,item));
}
fs.copyFileSync(path.resolve(__dirname,'../ccr030-holdout/reader.cjs'),path.join(legacy,'reader.cjs'));
function part(name) {
  assert.match(name,/^[a-z_]+\.cjs$/);
  return require(path.join(lib,name));
}

const delivered = new Map();
function media(arm) {
  if (!delivered.has(arm)) delivered.set(arm, require('../ccr030-holdout/host.cjs').renderer(arm));
  const {files,manifest} = delivered.get(arm);
  const ref = part('assets.cjs').buildRefs[arm];
  return {
    files:new Map([...files].map(([key,data]) => [key,Buffer.from(data)])),
    manifest:{...manifest},
    proof:{source:arm === 'baseline' ? 'v1.15.0-beta.1' : '27dfc95', layout:'review',
      sender:'sender',receiver:'receiver',sent:ref,received:ref,
      inventory:Object.keys(manifest).sort().map(name => ({
        name,length:files.get(name).length,sha256:manifest[name],
      }))},
  };
}
function exerciseBundle(arm) {
  const {files,manifest,proof} = media(arm);
  return part('assets.cjs').verify(arm,files,manifest,proof);
}

const qaHash = '28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1';
async function launchExercise() {
  const executablePath = process.env.QA_CHROMIUM;
  assert.ok(executablePath && !process.env.PWDEBUG && !process.env.DEBUG && !process.env.PW_TRACE_DIR);
  assert.equal(require('playwright/package.json').version,'1.66.0-alpha-2026-11-18');
  assert.equal(digest(fs.readFileSync(executablePath)),qaHash);
  return require('playwright').chromium.launch({executablePath,headless:true,chromiumSandbox:true,
    env:{SystemRoot:process.env.SystemRoot,WINDIR:process.env.WINDIR,TEMP:temp,TMP:temp},
    args:['--disable-background-networking','--disable-breakpad','--disable-crash-reporter',
      '--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND']});
}

function packet() {
  const meeting = {id:'m',started_at:1000,ended_at:9000,status:'ended',source_mode:'live',
    rows:[{id:'u',speaker:'S',start_ms:12,text:'决定退款期限改为7天。'}]};
  const doc = {id:'d',family:'f',filename:'policy',kb_id:'k',version:'v1',updated_at:300,
    enabled:true,status:'ready',chunks:[{id:'c',chunk_index:0,heading:'',text:'退款期限为3天。'}]};
  return {snapshot_ref:'sample',snapshot:{topic:'',timepoint:10000,meetings:[meeting],documents:[doc]}};
}

async function exerciseHost(arm,input,{beforeOpen,authorize=() => true,onLost,heartbeat}={}) {
  const bundle = exerciseBundle(arm);
  const copy = part('assets.cjs').reader.validate(input);
  assert.equal(await authorize(),true);
  await beforeOpen?.();
  const browser = await launchExercise();
  let context, closed, closing;
  const close = () => {
    closed = true;
    return closing ??= (async () => {
      try { await context?.close(); } finally { await browser.close(); }
    })();
  };
  const lost = () => {
    if (!closed) {
      onLost?.();
      void close().catch(() => {});
    }
  };
  try {
    context = await part('surface.cjs').managedContext(browser);
    await context.newPage();
    const current = async () => {
      if (!closed && await authorize() === true) return true;
      lost();
      return false;
    };
    const result = await part('renderer.cjs').project(context,bundle,copy,current,lost,heartbeat);
    return {...result,context,close};
  } catch (error) {
    await close();
    throw error;
  }
}

module.exports = {part,lib,media,exerciseBundle,exerciseHost,launchExercise,packet};


if (require.main === module) {
  const test = require('node:test');
  const {EventEmitter} = require('node:events');
  const {verify,buildRefs,reader} = part('assets.cjs');
  const {policy,managedPage} = part('launch.cjs');
  const {marker,checkProbe,measured,probe} = part('surface.cjs');
  const arms = ['baseline','candidate'];

  test('33-11-E1 source, sender/receiver and all eleven original files are immutable per arm', () => {
    for (const arm of arms) {
      const bundle = exerciseBundle(arm);
      assert.equal(bundle.buildRef,buildRefs[arm]);
      assert.equal(media(arm).files.size,11);
      const old = bundle.read('/index.html');
      bundle.read('/index.html')[0] ^= 1;
      assert.deepEqual(bundle.read('/index.html'),old);
      for (const change of [
        ({files}) => files.delete('/index.html'),
        ({files}) => files.set('/extra',Buffer.from('extra')),
        ({files}) => {files.get([...files.keys()].find(n => n.includes('engine.worker')))[3] ^= 1;},
        ({proof}) => {proof.source = 'current';},
        ({proof}) => {proof.receiver = proof.sender;},
        ({proof}) => {proof.inventory.reverse();},
        ({proof}) => {proof.inventory[3].length++;},
        ({proof}) => {proof.received = buildRefs[arms.find(a => a !== arm)];},
      ]) {
        const example = media(arm);
        change(example);
        assert.throws(() => verify(arm,example.files,example.manifest,example.proof),/environment_gap/);
      }
      const wrong = media(arms.find(a => a !== arm));
      assert.throws(() => verify(arm,wrong.files,wrong.manifest,wrong.proof),/environment_gap/);
    }
  });

  test('33-11-E2 only five authorized GET families and the approved empty bootstrap', () => {
    const base = 'http://127.0.0.1:52911';
    const read = reader.makeReader(packet(),base,'current');
    const req = (route,override) => read({url:base+'/api/v1/'+route,method:'GET',
      credential:'current',referer:base+'/index.html',...override});
    const denied = {kind:'denied',status:404,json:null};
    for (const route of ['meetings?limit=50&offset=0','meetings/m/utterances','kbs',
      'kbs/k/documents','documents/d']) {
      assert.equal(req(route).kind,'read');
      for (const option of [{method:'POST'},{method:'PUT'},{credential:'old'},{referer:base+'/other'},
        {url:'https://outside.invalid/'+route}]) assert.deepEqual(req(route,option),denied);
    }
    for (const route of ['settings','terms/active','audio/devices','meetings/m/summary','meetings/m/qas']) {
      assert.equal(req(route).kind,'boot');
    }
    for (const route of ['meetings/m/answers','documents/missing','meetings/m/export','mcp','memory']) {
      assert.deepEqual(req(route),denied);
    }
  });

  test('33-11-E2 two offline QA shells, exact viewport and independent sessions, no authority', async () => {
    let prior = 'stale';
    for (const arm of arms) {
      const host = await exerciseHost(arm,packet());
      const {counts,page} = host;
      try {
        await probe(page); // DOM probe alone is not a visible W attestation.
        assert.ok(counts.read > 0 && counts.boot > 0);
        assert.equal(counts.workers + counts.denied + counts.errors,0);
        const token = await page.evaluate(async () => {
          if (window.opener || navigator.clipboard || window.copilotBridge.decisionMemory ||
              localStorage.getItem('old') || window.open('about:blank')) return null;
          localStorage.setItem('old','test-only');
          return (await window.copilotBridge.getBackendConnection()).token;
        });
        assert.ok(token && token !== prior);
        await page.getByRole('button',{name:'生成评审草稿',exact:true}).click();
        await page.locator('section[aria-label="本地需求评审"] article button[title]').first().waitFor();
        assert.equal(counts.workers,1);
        const blocked = await page.evaluate(async previous => [
          (await fetch('/api/v1/documents/d',{headers:{'X-MC-Token':previous}})).status,
          await fetch('https://outside.invalid/').then(() => false,() => true),
        ],prior);
        assert.deepEqual(blocked,[404,true]);
        assert.ok(counts.denied > 0);
        prior = token;
      } finally { await host.close(); }
      assert.equal(page.isClosed(),true);
    }
  });

  // Disconnected E event sources exercise supervisor evidence and forced
  // close. They never receive product bytes or a Playwright launcher.
  function fixture() {
    const expected = {flavor:'chromium-full',playwright:'1.66.0-alpha-2026-11-18',
      version:'111.0.1.3',executable:'a'.repeat(64),inventory:'b'.repeat(64),tempRef:'tmp'};
    const id = {job:'job',marker:'right',launch:'launch',arm:null,desktop:'desk',
      task:'task',kind:'answer',display:'display'};
    const plan = {...id,expected,closeMs:100};
    const actual = {...expected,visible:true,sandboxed:true,offline:true,emptyTemp:true,
      exclusive:true,protected:true,headless:false,debug:false,sharedProfile:false,
      environmentPath:false,persistent:false,external:false};
    const geometry = {language:'zh-CN',zone:'Asia/Shanghai',width:1440,height:960,scale:1,
      motion:true,zoom:1,visible:'visible',focus:true,full:true};
    const facts = {...id,owner:process.pid,pid:process.pid+1,activation:'lease',observation:'reading',
      foreground:'right',input:'routed',coverage:'entire_job',version:expected.version,
      channels:'private_pipe',inherited:'registered',mode:'nonpersistent',contained:'before_start',
      temporary:'exclusive',actual};
    const events = [];
    let closed = false, disconnected = false, context, returned, lost;
    const page = Object.assign(new EventEmitter(),{
      setDefaultTimeout() {}, url:() => 'about:blank', isClosed:() => closed,
      async setContent() { events.push('marker'); },
      async evaluate() { events.push('geometry'); return geometry; },
    });
    const browser = Object.assign(new EventEmitter(),{
      contexts:() => context ? [context] : [],isConnected:() => !disconnected,
      version:() => expected.version,
      async newContext(options) {
        assert.ok(options.offline && !options.acceptDownloads && options.serviceWorkers === 'block');
        context = Object.assign(new EventEmitter(),{pages:() => [page],newPage:async () => page,
          async close() {closed = true; page.emit('close');}});
        return context;
      },
      async close() { disconnected = true; browser.emit('disconnected'); },
    });
    const managed = {
      async inspect(launch,phase) {
        events.push(phase);
        return {...facts,observation:'read_'+events.length};
      },
      async confirm(launch,observation) {
        events.push('confirm');
        return {marker:'right',observation,activation:'lease',receipt:'permit'};
      },
      async watch(launch,recheck,stop) {
        returned = recheck; lost = stop;
        return () => events.push('unsubscribed');
      },
      stop(reason) {events.push(reason);},
      async retire(launch) {
        return {launch,pid:facts.pid,job:'job',receipt:'removed',contexts:0,windows:0,handles:0,
          processes:0,caches:0,pending:0};
      },
    };
    return {plan,browser,managed,facts,events,geometry,returned:() => returned(),lost:() => lost()};
  }

  test('33-11-E1/E2 unknown programs, debugger, QA shell and display substitutions rejected', async () => {
    const {plan,facts,geometry} = fixture();
    policy(plan,'answer');
    measured(plan,facts);
    assert.throws(() => policy(plan,'renderer'));
    for (const change of [{flavor:'shell'},{version:'old'},{executable:qaHash},{inventory:'other'}]) {
      assert.throws(() => policy({...plan,expected:{...plan.expected,...change}},'answer'));
    }
    for (const change of [{executable:qaHash},{headless:true},{visible:false},{sandboxed:false},
      {offline:false},{protected:false},{sharedProfile:true},{environmentPath:true},{debug:true}]) {
      assert.throws(() => measured(plan,{...facts,actual:{...facts.actual,...change}}));
    }
    for (const change of [{width:1280},{language:'en-US'},{scale:2},{focus:false},{zone:'UTC'}]) {
      assert.throws(() => checkProbe({...geometry,...change}));
    }
    await assert.rejects(managedPage({},'surface'),/environment_gap/);
    await assert.rejects(managedPage({},'answer'),/environment_gap/);
  });

  test('33-11-E3 marker first and foreground returns rechecked, independent loss cuts', async () => {
    const f = fixture();
    const view = await marker(f.browser,f.plan,f.managed);
    assert.deepEqual(f.events,['marker','marker','geometry','confirm']);
    assert.equal(await f.returned(),true);
    assert.equal(f.events.filter(name => name === 'confirm').length,2);
    f.facts.desktop = 'old';
    assert.equal(await f.returned(),false);
    await view.close();
    assert.ok(f.events.includes('surface'));
    assert.equal(await view.current(),false);
  });

  function timedSurface() {
    const f = fixture();
    const scope = {slot:'slot',assignment:'e'.repeat(64),kind:'renderer',arm:'candidate'};
    Object.assign(f.plan,scope,{answer:{marker:'left',launch:'answers',kind:'answer'}});
    Object.assign(f.facts,scope);
    policy(f.plan,'renderer');
    f.cover = () => {
      f.facts.foreground = 'left';
      f.facts.input = 'blocked';
      f.facts.actual.visible = false;
      f.facts.surfaces = [
        {marker:'left',launch:'answers',display:'foreground',input:'routed'},
        {marker:'right',launch:'launch',display:'covered',input:'blocked'},
      ];
    };
    f.front = () => {
      f.facts.foreground = 'right';
      f.facts.input = 'routed';
      f.facts.actual.visible = true;
      delete f.facts.surfaces;
    };
    return f;
  }

  test('33-11-E3 covered product survives its own in-memory ping and rechecks on return', async () => {
    const f = timedSurface();
    const view = await marker(f.browser,f.plan,f.managed);
    let pulse, timer;
    const first = new Promise(resolve => {pulse = resolve;});
    // Keep management observations synthetic. Run the product's actual timer
    // and the exact pinned ping handler in the offline QA process.
    const host = await exerciseHost('candidate',packet(),{
      authorize:view.current,
      heartbeat:async () => {
        const status = await view.heartbeat();
        if (f.facts.foreground === 'left') pulse(status);
        return status;
      },
    });
    try {
      const probes = f.events.filter(e => e === 'geometry').length;
      f.cover();
      const result = await Promise.race([first,new Promise(resolve => {
        timer = setTimeout(() => resolve(false),25000);
      })]);
      assert.equal(result,true);
      assert.equal(f.events.filter(e => e === 'geometry').length,probes);
      assert.equal(f.events.includes('surface'),false);
      assert.equal(host.page.isClosed(),false);
      assert.equal(host.counts.denied,0);
      f.front();
      assert.equal(await f.returned(),true);
      assert.equal(f.events.filter(e => e === 'geometry').length,probes+1);
      const status = await host.page.evaluate(async () => {
        const {token} = await window.copilotBridge.getBackendConnection();
        return (await fetch('/api/v1/kbs',{headers:{'X-MC-Token':token}})).status;
      });
      assert.equal(status,200);
    } finally {
      clearTimeout(timer);
      await host.close();
      await view.close();
    }
  });

  test('33-11-E3 background permission excludes GETs, probes, foreign and uncontrolled windows', async () => {
    for (const bad of ['active','ready','unknown','unblocked','extra','routed',
                       'different_slot','wrong_launch','missing_cover','debug','before_return']) {
      const f = timedSurface();
      const view = await marker(f.browser,f.plan,f.managed);
      f.cover();
      if (bad === 'unknown') f.facts.foreground = 'unknown';
      if (bad === 'unblocked') f.facts.surfaces[1].input = 'routed';
      if (bad === 'extra') f.facts.surfaces.push({...f.facts.surfaces[0],marker:'extra'});
      if (bad === 'routed') f.facts.input = 'routed';
      if (bad === 'different_slot') f.facts.slot = 'different';
      if (bad === 'wrong_launch') f.facts.surfaces[0].launch = 'different';
      if (bad === 'missing_cover') f.facts.surfaces[1].display = 'visible';
      if (bad === 'debug') f.facts.actual.debug = true;
      if (bad === 'before_return') {
        assert.equal(await view.heartbeat(),true);
        f.front();
      }
      const request = ['active','ready','before_return'].includes(bad) ?
        view.current(bad) : view.heartbeat();
      assert.equal(await request,false,bad);
      await view.close();
      assert.ok(f.events.includes('surface'),bad);
    }
  });

  test('33-11-E3 incomplete closure is never a clean receipt', async () => {
    for (const mode of ['hang','handles','windows','caches','processes','pending']) {
      const f = fixture();
      f.plan.closeMs = 40;
      const view = await marker(f.browser,f.plan,f.managed);
      if (mode === 'hang') view.context.close = () => new Promise(() => {});
      else {
        const retire = f.managed.retire;
        f.managed.retire = async ref => ({...await retire(ref),[mode]:1});
      }
      await assert.rejects(view.close(),/environment_gap/);
      assert.ok(f.events.includes('surface'));
    }
  });
}
