'use strict';

// Loaded only by the isolated managed Node entry. The organization supplies
// its frozen Playwright binding and a private channel, never CLI options,
// user paths, a launch callback or a debugging endpoint.
if (require.main === module) {
  process.exitCode = 1;
  process.stdout.write('{"status":"REJECTED","code":"DENIED"}\n');
  return;
}
const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {marker} = require('./surface.cjs');

const check = ok => { if (!ok) throw new Error('environment_gap'); };
const ref = id => typeof id === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(id);
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
let spent = false;
const qa = '28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1';

function policy(plan,kind) {
  check(['surface','desktop','renderer','answer'].includes(kind) && plan.kind === kind &&
    ['task','launch','job','desktop','marker','display'].every(key => ref(plan[key])));
  check(['renderer','surface'].includes(kind) ?
    ['baseline','candidate'].includes(plan.arm) : plan.arm === null);
  if (kind === 'renderer') {
    check(hash(plan.assignment) && ref(plan.slot) && plan.answer?.kind === 'answer' &&
      ref(plan.answer.marker) && ref(plan.answer.launch) && plan.answer.marker !== plan.marker &&
      plan.answer.launch !== plan.launch);
  }
  const expected = plan.expected;
  check(expected.flavor === 'chromium-full' && expected.playwright === '1.66.0-alpha-2026-11-18' &&
    /^\d+(\.\d+){3}$/.test(expected.version) &&
    hash(expected.executable) && expected.executable !== qa && hash(expected.inventory) &&
    ref(expected.tempRef) && Number.isSafeInteger(plan.closeMs) && plan.closeMs > 0 &&
    plan.closeMs <= 30000);
}

function local(file) {
  check(typeof file === 'string' && /^[A-Za-z]:\\[^:/]+$/.test(file) &&
    path.win32.normalize(file) === file && fs.realpathSync.native(file) === file);
  return fs.lstatSync(file);
}

function inspectImage(file,expected) {
  const before = local(file);
  check(path.basename(file) === 'chrome.exe' && before.isFile() && before.nlink === 1);
  const fd = fs.openSync(file,'r');
  try {
    const first = fs.fstatSync(fd,{bigint:true});
    const digest = createHash('sha256').update(fs.readFileSync(fd)).digest('hex');
    const last = fs.fstatSync(fd,{bigint:true});
    check(digest === expected.executable && first.nlink === 1n &&
      ['size','ino','dev','nlink','mtimeNs','ctimeNs'].every(key => first[key] === last[key]));
  } finally { fs.closeSync(fd); }
}

async function managedPage(managed,kind,onLost) {
  let browser;
  try {
    check(!spent);
    spent = true;
    check(process.platform === 'win32' && process.arch === 'x64' &&
      process.versions.node === '22.23.2' && !process.execArgv.length &&
      Object.keys(process.env).every(k => ['WINDIR','SYSTEMROOT','TMP','TEMP'].includes(k.toUpperCase())));
    const plan = structuredClone(await managed.ticket());
    policy(plan,kind);
    check(process.argv.length <= 4 && (!process.argv[2] || process.argv[2] === kind) &&
      (!process.argv[3] || process.argv[3] === plan.launch));
    const {expected,image,temporary,system} = plan;
    const {chromium} = managed;
    check(managed.playwrightVersion === expected.playwright && chromium.name() === 'chromium');
    const receipt = await managed.prepare(plan.launch);
    check(receipt.launch === plan.launch && receipt.job === plan.job &&
      receipt.inventory === expected.inventory && receipt.tempRef === expected.tempRef &&
      receipt.status === 'contained' && receipt.sandbox === 'required' &&
      receipt.network === 'isolated' && receipt.tools === 'pinned' &&
      ref(receipt.reservation) && ref(receipt.receipt));
    check(local(temporary).isDirectory() && !fs.readdirSync(temporary).length &&
      local(system).isDirectory() && process.env.TEMP === temporary && process.env.TMP === temporary &&
      process.env.SystemRoot === system && process.env.WINDIR === system);
    inspectImage(image,expected);
    browser = await chromium.launch({
      executablePath:image,headless:false,chromiumSandbox:true,timeout:30000,
      env:{SystemRoot:system,WINDIR:system,TMP:temporary,TEMP:temporary},
      args:['--disable-background-networking','--disable-breakpad','--disable-crash-reporter',
        '--disable-sync','--disable-extensions','--no-first-run',
        '--host-resolver-rules=MAP * ~NOTFOUND'],
    });
    inspectImage(image,expected);
    const result = await marker(browser,plan,managed,onLost);
    return {...result,arm:plan.arm,launch:plan.launch};
  } catch {
    void Promise.resolve().then(() => managed.stop('startup')).catch(() => {});
    if (browser) void browser.close().catch(() => {});
    throw new Error('environment_gap');
  }
}

async function product(managed,kind,arm,source,authorize,onLost) {
  check(typeof authorize === 'function' && authorize() === true);
  const view = await managedPage(managed,kind,onLost);
  const permitted = verify => async () => {
    try {
      if (authorize() === true && await verify() && authorize() === true) return true;
    } catch { /* withdrawal */ }
    view.lost();
    return false;
  };
  try {
    const current = permitted(view.current);
    const heartbeat = kind === 'renderer' ? permitted(view.heartbeat) : current;
    check(view.arm === arm && await current());
    const {verify} = require('./assets.cjs');
    const {files,manifest,proof} = await managed.delivery(view.launch);
    const bundle = verify(arm,files,manifest,proof);
    check(await current());
    const input = await source(view.launch);
    const result = await require('./renderer.cjs').project(view.context,bundle,input,current,
                                                           view.lost,heartbeat);
    check(await view.current('ready'));
    return {...result,current,close:view.close};
  } catch {
    view.lost();
    await view.close().catch(() => {});
    throw new Error('environment_gap');
  }
}

// Only the isolated first-observation worker receives the page object.
function automation(managed) {
  return (arm,input,{authorize,onLost}) =>
    product(managed,'surface',arm,() => input,authorize,onLost);
}

async function timedProduct(managed,arm,authorize,onLost) {
  const view = await product(managed,'renderer',arm,launch => managed.projection(launch),
                             authorize,onLost);
  return {current:view.current,close:view.close};
}

async function workbench(managed,submit,scripts) {
  const view = await managedPage(managed,'desktop');
  try {
    check(await view.current());
    const data = await managed.projection(view.launch);
    check(await view.current());
    await require('./desk.cjs').open(view.page,data,
      {submit,scripts,check:view.current});
    check(await view.current('ready'));
    return {current:view.current,close:view.close};
  } catch {
    view.lost();
    await view.close().catch(() => {});
    throw new Error('environment_gap');
  }
}

async function answerPage(managed,kind,onLost) {
  check(kind === 'answer');
  return managedPage(managed,kind,onLost);
}

module.exports = {managedPage:answerPage,automation,timedProduct,workbench,policy};
