'use strict';

// One statically routed, disposable browser per authorized assignment. Launch,
// trusted time and the independent stop watchdog belong to the controller.
// No profile lookup, executable path, native access or command-line entry.
const fs = require('node:fs');
const path = require('node:path');

const base = 'https://desk.invalid';
const sheet = new Map([
  ['/desk.html', 'text/html'], ['/desk.js', 'text/javascript'], ['/desk.css', 'text/css'],
].map(([key, type]) => [base + key, {
  contentType: type + '; charset=utf-8',
  body: fs.readFileSync(path.join(__dirname, key.slice(1))),
  headers: {
    'cache-control': 'no-store', 'x-content-type-options': 'nosniff', 'referrer-policy': 'no-referrer',
    'content-security-policy': "default-src 'none'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    'permissions-policy': 'clipboard-read=(),clipboard-write=(),camera=(),microphone=(),display-capture=()',
  },
}]));
const modes = new Set('check discover align resolve calibrate quality answer blind review'.split(' '));
const denied = () => { throw new Error('DENIED'); };
const requireOk = value => { if (!value) denied(); };
const text = value => typeof value === 'string' && value.length > 0 && value.length <= 600000;
const id = value => text(value) && /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(value);
function keys(obj, list) {
  requireOk(obj && Object.getPrototypeOf(obj) === Object.prototype &&
    Object.keys(obj).sort().join(' ') === list.split(' ').sort().join(' '));
}

function validate(view) {
  keys(view, 'mode sources notes items snapshot_ref');
  requireOk(modes.has(view.mode));
  requireOk(view.mode === 'discover' ? id(view.snapshot_ref) : view.snapshot_ref === null);
  for (const rows of [view.sources,view.notes,view.items]) requireOk(Array.isArray(rows) && rows.length <= 10000);
  const ids = new Set();
  for (const row of view.sources) {
    keys(row, 'source version label text');
    requireOk(id(row.source) && !ids.has(row.source) && (row.version === null || id(row.version)) &&
      text(row.label) && text(row.text));
    ids.add(row.source);
  }
  ids.clear();
  for (const row of view.items) {
    keys(row, 'id label detail');
    requireOk(id(row.id) && !ids.has(row.id) && text(row.label) && text(row.detail));
    ids.add(row.id);
  }
  for (const note of view.notes) {
    keys(note, 'name value');
    requireOk(text(note.name) && text(note.value));
  }
  if (view.mode === 'check') requireOk(view.items.length > 0);
  if (view.mode === 'blind') {
    const disposable = value => /^[0-9a-f]{32}$/.test(value);
    requireOk(!view.notes.length && view.items.length === 1 && view.sources.length > 0 &&
      view.items[0].label === '独立复核' && disposable(view.items[0].id));
    view.sources.forEach((row, i) => requireOk(row.version === null &&
      disposable(row.source) && row.label === '选段 ' + (i+1)));
  }
  if (view.mode === 'discover' || view.mode === 'answer') {
    requireOk(!view.items.length && view.sources.length > 0);
    const primary = view.mode === 'discover' ? '标注规则' : '当前任务';
    const labels = new Set(['选区时点','主题',primary]);
    for (const row of view.notes) requireOk(labels.delete(row.name));
    requireOk(!labels.has(primary));
  }
  return view;
}

class DeskQueue {
  #busy = false;
  #blocked = false;

  async open({browser, view, authorize, submit, stop, cleared}) {
    requireOk(!this.#busy && !this.#blocked);
    this.#busy = true;
    let page, context, finished = false, delivered = false, locked = false, state = 'opening';
    const guard = async () => {
      requireOk(!finished && await authorize() === true && !finished);
    };
    const clean = async expected => {
      if (finished) return false;
      finished = true;
      this.#blocked = true;
      view = null;
      const interrupted = !expected || !locked;
      let cleanExit = !interrupted;
      if (interrupted) {
        // Signal first. Do not make termination wait for UI or write locks.
        try { void Promise.resolve(stop()).catch(() => {}); } catch { /* remain blocked */ }
      }
      try { await context?.close(); } catch { cleanExit = false; }
      try { await browser.close(); } catch { cleanExit = false; }
      try {
        cleanExit = cleanExit && !browser.isConnected() && await cleared() === true;
      } catch { cleanExit = false; }
      if (!cleanExit && !interrupted) {
        try { await stop(); } catch { /* remain blocked */ }
      }
      this.#blocked = !cleanExit;
      this.#busy = false;
      return cleanExit;
    };
    const abort = () => clean(false);
    const lost = () => { if (!finished) void abort(); };
    try {
      await guard();
      view = validate(structuredClone(view));
      requireOk(browser.isConnected() && browser.contexts().length === 0);
      browser.once('disconnected', lost);
      context = await browser.newContext({acceptDownloads:false, serviceWorkers:'block',
        permissions:[], locale:'zh-CN', viewport:{width:1280,height:890}});
      context.once('close', lost);
      const seen = new Set();
      await context.route('**/*', route => {
        const req = route.request();
        const url = req.url();
        if (req.method() !== 'GET' || !sheet.has(url) || seen.has(url)) return route.abort();
        seen.add(url);
        return route.fulfill(sheet.get(url));
      });
      await context.routeWebSocket('**/*', socket => socket.close());
      page = await context.newPage();
      context.on('page', lost);
      page.once('close', lost);
      page.once('crash', lost);
      page.on('download', lost);
      page.on('pageerror', lost);
      page.on('framenavigated', frame => {
        if (frame !== page.mainFrame() || frame.url() !== base + '/desk.html') lost();
      });
      const checkCaller = source => {
        requireOk(source.page === page && source.frame === page.mainFrame() &&
          source.frame.url() === base + '/desk.html' && !finished);
      };
      await page.exposeBinding('receiveDesk', async source => {
        try {
          checkCaller(source);
          requireOk(!delivered);
          delivered = true;
          await guard();
          const current = view;
          view = null;
          state = current.mode;
          return current;
        } catch { lost(); return null; }
      });
      await page.exposeBinding('lockDesk', async (source, payload) => {
        try {
          checkCaller(source);
          requireOk(delivered && !locked && !['answer','opening','submitting'].includes(state));
          state = 'submitting';
          await guard();
          const response = await submit(payload);
          await guard();
          requireOk(id(response?.receipt));
          locked = true;
          return response.receipt;
        } catch { lost(); return null; }
      });
      await page.goto(base + '/desk.html', {waitUntil:'load'});
      await page.locator('main').waitFor({state:'visible', timeout:5000});
      await guard();
      return {
        page, abort, close:() => clean(true),
        // Timed submission is locked through the separate answer controller.
        async finishAnswer(verifyLock) {
          // The active slot is already retired. Authenticate its terminal receipt.
          requireOk(state === 'answer' && !finished && !locked);
          requireOk(await verifyLock() === true);
          locked = true;
          return clean(true);
        },
      };
    } catch {
      await abort();
      denied();
    }
  }
}

const current = new DeskQueue();
module.exports = {DeskQueue, validate, openDesk: options => current.open(options)};
