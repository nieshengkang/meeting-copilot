'use strict';

const {randomBytes, randomInt} = require('node:crypto');
const {extname} = require('node:path');
const {reader} = require('./assets.cjs');

const types = Object.freeze({'.html':'text/html', '.css':'text/css', '.png':'image/png', '.js':'text/javascript'});
const headers = {'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff',
  'Permissions-Policy':'clipboard-read=(),clipboard-write=(),camera=(),microphone=(),display-capture=()'};
const shellHash = '28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1';
const isRef = ref => typeof ref === 'string' && /^[a-f0-9]{64}$/.test(ref);

// Compare the *independent* management inventory with process evidence. Pure
// policy only. Success is never permission to start a W/B device from E.
function checkVisible(expected, actual) {
  if (!expected || !actual || actual.flavor !== 'chromium-full' ||
      actual.playwright !== '1.66.0-alpha-2026-11-18' ||
      typeof actual.version !== 'string' || !/^\d+(\.\d+){3}$/.test(actual.version) ||
      !isRef(actual.executable) || actual.executable === shellHash || !isRef(actual.inventory) ||
      typeof actual.tempRef !== 'string' || !actual.tempRef ||
      ['executable','inventory','playwright','version','flavor','tempRef'].some(k => actual[k] !== expected[k]) ||
      ['visible','sandboxed','offline','emptyTemp','exclusive','protected'].some(k => actual[k] !== true) ||
      ['headless','debug','sharedProfile','environmentPath','persistent','external'].some(k => actual[k] !== false)) {
    throw new Error('environment_gap');
  }
}

// This is the only script the launch adapter adds to the product page.
function connect(config) {
  Object.defineProperty(navigator,'clipboard',{value:undefined});
  Object.defineProperty(window,'open',{value:() => null});
  for (const name of ['copy','cut','paste','dragstart','drop','contextmenu']) {
    window.addEventListener(name, e => e.preventDefault(), {capture:true});
  }
  Object.defineProperty(window,'copilotBridge',{value:Object.freeze({
    getBackendConnection: async () => ({...config}),
    getAppStatus: async () => ({backendReady:true,backendState:'ready'}),
    getSecretStatus: async () => null,
    onBackendStatusChange: () => () => {},
  })});
}

async function isolate(context, bundle, input, counts, current, lost) {
  const baseUrl = 'http://127.0.0.1:' + randomInt(49152,65536);
  const home = baseUrl + '/index.html';
  const token = randomBytes(32).toString('hex');
  const wsUrl = baseUrl.replace('http:','ws:') + '/ws';
  const read = reader.makeReader(input,baseUrl,token);

  await context.addInitScript(connect,{baseUrl,wsUrl,token,state:'ready'});
  await context.routeWebSocket('**/*', async socket => {
    const deny = () => { counts.denied++; void socket.close().catch(() => {}); };
    if (!await current() || socket.url() !== wsUrl + '?token=' + token) return deny();
    socket.onMessage(async text => {
      try {
        if (!await current() || typeof text !== 'string' || text.length > 1024) return deny();
        const {type,payload,seq} = JSON.parse(text);
        if (type !== 'ping' || !Number.isSafeInteger(seq) || !Number.isSafeInteger(payload?.client_ts_ms)) return deny();
        socket.send(JSON.stringify({type:'pong',ts_ms:Date.now(),seq,payload:{client_ts_ms:payload.client_ts_ms}}));
      } catch { deny(); }
    });
  });

  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  context.on('page', other => {
    counts.denied++;
    void other.close().catch(() => {});
  });
  context.once('close',lost);
  page.once('close',lost);
  page.once('crash',lost);
  page.on('pageerror',() => { counts.errors++; });
  page.on('download',file => { counts.denied++; void file.cancel().catch(() => {}); });
  page.on('worker',worker => {
    counts.workers++;
    worker.once('close',() => { counts.ended++; });
  });
  let opening = true;
  await context.route('**/*', async route => {
    const reject = () => { counts.denied++; return route.abort('blockedbyclient').catch(() => {}); };
    try {
      if (!await current()) return reject();
      const r = route.request();
      const url = r.url();
      if (!url.startsWith(baseUrl + '/')) return reject();
      if (r.isNavigationRequest()) {
        if (!opening || url !== home || r.frame() !== page.mainFrame() || r.method() !== 'GET') return reject();
        opening = false;
      }
      const name = url.slice(baseUrl.length);
      const body = bundle.read(name);
      if (body && r.method() === 'GET') {
        return await route.fulfill({body,headers,contentType:types[extname(name)]});
      }
      const reply = read({method:r.method(),url,referer:r.headers().referer,
        credential:r.headers()['x-mc-token']});
      counts[reply.kind]++;
      await route.fulfill({headers,status:reply.status,contentType:'application/json',
        body:JSON.stringify(reply.json)});
    } catch {
      if (!page.isClosed()) counts.errors++;
      await route.abort().catch(() => {});
    }
  });
  await page.goto(home);
  return page;
}

module.exports = {checkVisible,isolate};
