'use strict';

const gap = () => { throw new Error('environment_gap'); };
const check = ok => { if (!ok) gap(); };
const contexts = new WeakSet();

async function managedContext(browser) {
  check(browser.isConnected() && browser.contexts().length === 0 && !contexts.has(browser));
  contexts.add(browser);
  return browser.newContext({
    serviceWorkers:'block',acceptDownloads:false,permissions:[],offline:true,
    viewport:{width:1440,height:960},deviceScaleFactor:1,
    locale:'zh-CN',timezoneId:'Asia/Shanghai',reducedMotion:'reduce',
  });
}



const {checkVisible} = require('./guard.cjs');
const ref = value => typeof value === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(value);

function checkProbe(actual) {
  check(actual.language === 'zh-CN' && actual.zone === 'Asia/Shanghai' &&
        actual.width === 1440 && actual.height === 960 && actual.scale === 1 &&
        actual.motion === true && actual.zoom === 1 && actual.visible === 'visible' &&
        actual.focus === true && actual.full === true);
}

// No text, image, key or product data is collected. This projection cannot
// attest the compositor, OS identity or focus routing. Those proofs come from
// the independently supervised owner of this launch and this window.
async function probe(page) {
  const actual = await page.evaluate(() => ({
    language:navigator.language,zone:Intl.DateTimeFormat().resolvedOptions().timeZone,
    width:innerWidth,height:innerHeight,scale:devicePixelRatio,zoom:visualViewport?.scale,
    motion:matchMedia('(prefers-reduced-motion: reduce)').matches,
    visible:document.visibilityState,focus:document.hasFocus(),
    full:window.top === window.self && !window.opener,
  }));
  checkProbe(actual);
  return actual;
}

function identity(plan,facts) {
  if (plan.kind === 'renderer') {
    check(facts.slot === plan.slot && facts.assignment === plan.assignment);
  }
  const inventory = ['task','job','launch','marker','desktop','kind','arm','display'];
  check(inventory.every(k => facts[k] === plan[k]) && facts.owner === process.pid &&
    Number.isSafeInteger(facts.pid) && facts.pid > 0 && facts.pid !== process.pid &&
    ref(facts.activation) && ref(facts.observation) && facts.observation !== facts.activation &&
    facts.coverage === 'entire_job' &&
    facts.version === plan.expected.version && facts.channels === 'private_pipe' &&
    facts.inherited === 'registered' && facts.mode === 'nonpersistent' &&
    facts.contained === 'before_start' && facts.temporary === 'exclusive');
}

function measured(plan,facts) {
  identity(plan,facts);
  checkVisible(plan.expected,facts.actual);
  check(facts.foreground === plan.marker && facts.input === 'routed');
}

// Only a message on an already authenticated in-memory socket can reach
// this check. The assignment pins the same owner, task, slot and both workers.
function coveredPing(plan,facts,initial) {
  identity(plan,facts);
  check(plan.kind === 'renderer' && ref(plan.slot) && facts.slot === plan.slot &&
    typeof plan.assignment === 'string' && /^[a-f0-9]{64}$/.test(plan.assignment) &&
    facts.assignment === plan.assignment && plan.answer.kind === 'answer' &&
    ref(plan.answer.marker) && ref(plan.answer.launch) &&
    plan.answer.marker !== plan.marker && plan.answer.launch !== plan.launch &&
    facts.foreground === plan.answer.marker && facts.input === 'blocked' &&
    Array.isArray(facts.surfaces) && facts.surfaces.length === 2);
  for (const entry of [plan,plan.answer]) {
    const actual = facts.surfaces.find(row => row.marker === entry.marker);
    const front = entry === plan.answer;
    check(actual?.launch === entry.launch &&
      actual.display === (front ? 'foreground' : 'covered') &&
      actual.input === (front ? 'routed' : 'blocked'));
  }
  // Native visibility can differ under the compositor cover. Every other
  // property checked at first display must still match the current evidence.
  check(typeof facts.actual.visible === 'boolean' && initial &&
    Object.keys(initial).every(k => k === 'visible' || initial[k] === facts.actual[k]));
}

async function limited(work, timeout) {
  let timer;
  try {
    return await Promise.race([work(),new Promise((_,reject) => {
      timer = setTimeout(() => reject(new Error('environment_gap')),timeout);
    })]);
  } finally { clearTimeout(timer); }
}

async function marker(browser,plan,managed,onLost) {
  let context, page, pid, closing, stopWatch, stopped = false;
  const notify = () => {
    if (stopped) return;
    stopped = true;
    // Management and the local close are independent. An unresponsive
    // browser must not block shielding or the management-side job kill.
    for (const action of [() => managed.stop('surface'),onLost]) {
      if (action) void Promise.resolve().then(action).catch(() => {});
    }
  };
  const lost = () => {
    if (closing) return;
    notify();
    void close().catch(() => {});
  };
  function close() {
    if (closing) return closing;
    closing = Promise.resolve().then(async () => {
      try {
        await limited(async () => {
          try {
            await stopWatch?.();
            await context?.close();
          }
          finally { await browser.close(); }
          check(!browser.isConnected() && (!page || page.isClosed()));
          const cut = await managed.retire(plan.launch);
          check(cut.launch === plan.launch && cut.job === plan.job && cut.pid === pid &&
            ref(cut.receipt) && cut.contexts === 0 && cut.windows === 0 && cut.handles === 0 &&
            cut.pending === 0 && cut.processes === 0 && cut.caches === 0);
        },plan.closeMs);
      } catch { notify(); gap(); }
    });
    return closing;
  }
  const observations = new Set();
  let initial, awaitingReturn = false;
  const verify = async phase => {
    if (stopped || closing) return false;
    try {
      const facts = await managed.inspect(plan.launch,phase);
      const covered = phase === 'ping' && facts.foreground !== plan.marker;
      if (covered) {
        coveredPing(plan,facts,initial);
        awaitingReturn = true;
      } else {
        measured(plan,facts);
        check(!awaitingReturn || phase === 'return' || phase === 'ping');
      }
      check(facts.version === browser.version() && (!pid || pid === facts.pid) &&
            browser.isConnected() && browser.contexts().length === 1 &&
            context.pages().length === 1 && context.pages()[0] === page);
      pid = facts.pid;
      if (phase !== 'active' && phase !== 'ping') {
        check(!observations.has(facts.observation));
        observations.add(facts.observation);
        const view = await probe(page);
        const ack = await managed.confirm(plan.launch,facts.observation,view);
        check(ack.observation === facts.observation && ack.activation === facts.activation &&
          ack.marker === plan.marker && ref(ack.receipt));
        if (phase === 'marker') initial = structuredClone(facts.actual);
        if (phase === 'return') awaitingReturn = false;
      }
      return !stopped && !closing;
    } catch { lost(); return false; }
  };
  try {
    browser.once('disconnected',lost);
    context = await managedContext(browser);
    context.once('close',lost);
    page = await context.newPage();
    page.setDefaultTimeout(8000);
    context.on('page',lost);
    page.once('close',lost);
    page.once('crash',lost);
    page.on('download',lost);
    page.on('dialog',lost);
    page.on('popup',lost);
    await page.setContent('<!doctype html><meta charset="utf-8"><title></title><main></main>');
    check(page.url() === 'about:blank' && await verify('marker'));
    // A foreground return stays covered until the independent owner has
    // matched the new observation to this same page and checked the probe.
    stopWatch = await managed.watch(plan.launch,() => verify('return'),lost);
    check(typeof stopWatch === 'function' && !stopped && !closing);
    const current = phase => verify(phase === 'ready' ? 'ready' : 'active');
    const heartbeat = () => verify('ping');
    return {context,page,current,heartbeat,lost,close};
  } catch {
    notify();
    await close().catch(() => {});
    gap();
  }
}

module.exports = {managedContext,marker,measured,checkProbe,probe};
