'use strict';

// No executable resolution, environment fallback, real-lane switch or listener.
// E injects its isolated QA launcher from test_renderer; W/B are unavailable.
const {verified,reader} = require('./assets.cjs');
const {isolate} = require('./guard.cjs');

const fail = () => { throw new Error('environment_gap'); };
const used = new WeakSet();
async function openRenderer(options) {
  if (!options || Object.keys(options).some(k => ![
    'bundle','input','launch','authorize','beforeOpen','onLost',
  ].includes(k))) fail();
  const {bundle,input,launch,authorize,beforeOpen,onLost} = options;
  verified(bundle);
  const copy = reader.validate(input);
  if (typeof launch !== 'function' || typeof authorize !== 'function') fail();
  let browser, context, closing, stopped = false;
  const counts = {denied:0,boot:0,read:0,workers:0,ended:0,errors:0};
  function close() {
    if (closing) return closing;
    stopped = true;
    closing = (async () => {
      try {
        await context?.close();
      } finally {
        if (browser) await browser.close();
      }
    })().catch(fail);
    return closing;
  }
  function lost() {
    if (stopped) return;
    stopped = true;
    try { void Promise.resolve(onLost?.()).catch(() => {}); } catch { /* close independently */ }
    void close().catch(() => {});
  }
  async function current() {
    if (stopped) return false;
    try { if (await authorize() === true && !stopped) return true; } catch { /* revoked */ }
    lost();
    return false;
  }
  try {
    if (!await current()) fail();
    await beforeOpen?.();
    if (!await current()) fail();
    browser = await launch();
    if (!await current() || used.has(browser) || !browser.isConnected() || browser.contexts().length) fail();
    used.add(browser);
    browser.once('disconnected',lost);
    context = await browser.newContext({
      serviceWorkers:'block',acceptDownloads:false,permissions:[],offline:true,
      viewport:{width:1440,height:960},deviceScaleFactor:1,
      locale:'zh-CN',timezoneId:'Asia/Shanghai',reducedMotion:'reduce',
    });
    const page = await isolate(context,bundle,copy,counts,current,lost);
    await select(page,copy.snapshot);
    if (!await current() || counts.denied || counts.errors || counts.workers || !counts.boot || !counts.read) fail();
    return {page,snapshot:copy,copy,counts,close};
  } catch {
    await close().catch(() => {});
    fail();
  }
}

async function select(page,snapshot) {
  // Both arms enter the same authorized scope. No generation, prefetch of
  // output, answering, expansion, scoring or source navigation is performed.
  await page.getByTestId('onboarding-modal').waitFor();
  await page.getByTestId('nav-item-history').click();
  await page.getByRole('button',{name:'跳过',exact:true}).click();
  const [principal,...past] = snapshot.meetings;
  await page.getByTestId('history-meeting-item-' + principal.id).click();
  await page.getByTestId('history-sidebar-mode-review').click();
  await page.locator('#review-anchor').selectOption(principal.id);
  await page.locator('#review-topic').fill(snapshot.topic);
  for (const meeting of past) await page.locator('#review-prior').selectOption(meeting.id);
  if (snapshot.documents.length) {
    await page.locator('#review-library').selectOption(snapshot.documents[0].kb_id);
    for (const doc of snapshot.documents) await page.getByLabel('选择对照文档').selectOption(doc.id);
  }
}

module.exports = {openRenderer};
