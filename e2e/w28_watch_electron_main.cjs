/**
 * Isolated multi-window Electron E2E test harness for Wave 28 watch relay (W28-10-06).
 *
 * Launched ONLY via `node e2e/w28_watch_windows.cjs --electron-e2e`.
 * Uses real sandboxed BrowserWindows (`sandbox: true, contextIsolation: true, nodeIntegration: false`)
 * loaded with the opt-in `frontend/dist-electron/w28WatchPreload.js` bundle and wired to the
 * compiled `frontend/dist-electron/watchRelay.js` host.
 */

'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { app, BrowserWindow, ipcMain } = require('electron');

const ROOT = path.resolve(__dirname, '..');
const DIST_ELECTRON = path.join(ROOT, 'frontend', 'dist-electron');
const PRELOAD_PATH = path.join(DIST_ELECTRON, 'w28WatchPreload.js');
const RELAY_PATH = path.join(DIST_ELECTRON, 'watchRelay.js');

const HEX32_RE = /^[a-f0-9]{32}$/;

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

let currentStep = 'init';
const watchdog = setTimeout(() => {
  console.error(JSON.stringify({ ok: false, error: 'timeout_25s', step: currentStep }));
  app.exit(1);
}, 25_000);

function waitForEvent(win, predicateExpr, timeoutMs = 4_000) {
  return win.webContents.executeJavaScript(
    `new Promise((resolve, reject) => {
      const start = Date.now();
      const timer = setInterval(() => {
        const list = window.__w28Events || [];
        const hit = list.find(${predicateExpr});
        if (hit) { clearInterval(timer); resolve(hit); }
        else if (Date.now() - start > ${timeoutMs}) { clearInterval(timer); reject(new Error('event_timeout')); }
      }, 20);
    })`,
  );
}

async function run() {
  assert(fs.existsSync(PRELOAD_PATH), 'Missing opt-in w28WatchPreload.js');
  assert(fs.existsSync(RELAY_PATH), 'Missing compiled watchRelay.js');

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w28-watch-e2e-'));
  const htmlPath = path.join(tmpDir, 'index.html');
  fs.writeFileSync(
    htmlPath,
    '<!doctype html><html><head><meta charset="utf-8"><title>w28-e2e</title></head><body>ok</body></html>',
    'utf8',
  );
  const distIndexUrl = pathToFileURL(htmlPath).href;

  const { registerWatchRelay } = require(RELAY_PATH);

  let mainWin = null;
  let floatingWin = null;
  let otherWin = null;
  let host = null;

  try {
    const winOpts = {
      width: 320,
      height: 240,
      show: false,
      webPreferences: {
        preload: PRELOAD_PATH,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        backgroundThrottling: false,
      },
    };

    mainWin = new BrowserWindow(winOpts);
    floatingWin = new BrowserWindow(winOpts);
    otherWin = new BrowserWindow(winOpts);

    host = registerWatchRelay({
      ipcMain,
      getMainWindow: () => mainWin,
      getFloatingWindow: () => floatingWin,
      distIndexUrl,
    });

    floatingWin.on('closed', () => {
      if (host) host.invalidateFloating();
    });

    currentStep = 'loadURL';
    await Promise.all([
      mainWin.loadURL(distIndexUrl),
      floatingWin.loadURL(`${distIndexUrl}?window=floating`),
      otherWin.loadURL(`${distIndexUrl}?window=other`),
    ]);
    currentStep = 'installCollectors';

    // Simulate visible floating window for host visibility check without stealing desktop focus.
    Object.defineProperty(floatingWin, 'isVisible', { value: () => true, configurable: true });

    // Install event collectors inside all three sandboxed renderers using real window.copilotBridge.watch.
    for (const w of [mainWin, floatingWin, otherWin]) {
      await w.webContents.executeJavaScript(`
        window.__w28Events = [];
        if (!window.copilotBridge || !window.copilotBridge.watch) {
          throw new Error('Missing window.copilotBridge.watch in candidate preload');
        }
        window.copilotBridge.watch.onEvent((ev) => window.__w28Events.push(ev));
        true;
      `);
    }

    const meetingId = 'mtg_w28_e2e_001';
    const watchId = 'a'.repeat(32);
    const topicId = 'b'.repeat(32);
    const reqId = 'c'.repeat(32);
    const fakeId = 'd'.repeat(32);

    currentStep = 'otherChecks';
    // 1. Unauthorized third window is rejected on every mutating channel.
    const otherChecks = await otherWin.webContents.executeJavaScript(`(async () => {
      const rBind = await window.copilotBridge.watch.bind({ meetingId: '${meetingId}', watchId: '${watchId}' });
      const rJoin = await window.copilotBridge.watch.join({ meetingId: '${meetingId}' });
      const rPub = await window.copilotBridge.watch.publish({ binding: '${fakeId}', link: '${fakeId}', revision: 1, items: [] });
      const rInt = await window.copilotBridge.watch.sendIntent({ link: '${fakeId}', revision: 1, requestId: '${reqId}', action: 'open_topic', target: '${topicId}' });
      return { rBind, rJoin, rPub, rInt };
    })()`);
    assert(otherChecks.rBind.ok === false && otherChecks.rBind.code === 'invalid', 'other bind must fail invalid');
    assert(otherChecks.rJoin.ok === false && otherChecks.rJoin.code === 'invalid', 'other join must fail invalid');
    assert(otherChecks.rPub.ok === false && otherChecks.rPub.code === 'invalid', 'other publish must fail invalid');
    assert(otherChecks.rInt.ok === false && otherChecks.rInt.code === 'invalid', 'other intent must fail invalid');

    currentStep = 'bindJoin';
    // 2. Main binds active meeting.
    const bindRes = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.bind({ meetingId: '${meetingId}', watchId: '${watchId}' })`,
    );
    assert(bindRes.ok === true && HEX32_RE.test(bindRes.value.binding), 'main bind must return 32-hex binding');
    const binding = bindRes.value.binding;

    // 3. Floating joins active meeting.
    const joinRes = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.join({ meetingId: '${meetingId}' })`,
    );
    assert(joinRes.ok === true && HEX32_RE.test(joinRes.value.link), 'floating join must return 32-hex link');
    const link = joinRes.value.link;
    await waitForEvent(mainWin, `(e) => e.type === 'ready'`);

    currentStep = 'publish';
    // 4. Main publishes snapshot -> floating receives it, third window receives zero events.
    const pubRes = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.publish({
        binding: '${binding}',
        link: '${link}',
        revision: 1,
        items: [{ topicId: '${topicId}', question: '普通订单的付款时限以哪一条为准？', state: 'review' }],
      })`,
    );
    assert(pubRes.ok === true, 'main publish must succeed');
    const snapEv = await waitForEvent(floatingWin, `(e) => e.type === 'snapshot' && e.revision === 1`);
    assert(Array.isArray(snapEv.items) && snapEv.items.length === 1, 'snapshot must carry 1 topic item');
    const otherCount = await otherWin.webContents.executeJavaScript('window.__w28Events.length');
    assert(otherCount === 0, `third window leaked ${otherCount} event(s)`);

    currentStep = 'intent';
    // 5. Floating sends open_topic intent -> main receives it.
    const intRes = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.sendIntent({
        link: '${link}',
        revision: 1,
        requestId: '${reqId}',
        action: 'open_topic',
        target: '${topicId}',
      })`,
    );
    assert(intRes.ok === true, 'floating sendIntent must succeed');
    const intentEv = await waitForEvent(mainWin, `(e) => e.type === 'intent' && e.action === 'open_topic'`);
    assert(intentEv.target === topicId && intentEv.revision === 1, 'intent target/revision mismatch');

    currentStep = 'clear';
    // 6. Main clears binding -> floating receives cleared & subsequent sendIntent fails stale.
    const clearRes = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.clear({ binding: '${binding}' })`,
    );
    assert(clearRes.ok === true, 'main clear must succeed');
    await waitForEvent(floatingWin, `(e) => e.type === 'cleared' && e.link === ${JSON.stringify(link)}`);
    const staleIntRes = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.sendIntent({
        link: '${link}',
        revision: 1,
        requestId: '${'e'.repeat(32)}',
        action: 'open_topic',
        target: '${topicId}',
      })`,
    );
    assert(staleIntRes.ok === false && staleIntRes.code === 'stale', 'cleared link intent must fail stale');

    currentStep = 'hideReopen';
    // 6b. Hide and reopen floating window during the same meeting -> cleared on hide, fresh link & snapshot on reopen, old link stays stale.
    const hideBind = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.bind({ meetingId: '${meetingId}', watchId: '${watchId}' })`,
    );
    const hideJoin1 = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.join({ meetingId: '${meetingId}' })`,
    );
    assert(hideBind.ok && hideJoin1.ok, 'hideReopen initial bind/join must succeed');
    const oldHideLink = hideJoin1.value.link;
    await waitForEvent(mainWin, `(e) => e.type === 'ready' && e.link === ${JSON.stringify(oldHideLink)}`);
    floatingWin.hide();
    host.invalidateFloating();
    await waitForEvent(floatingWin, `(e) => e.type === 'cleared' && e.link === ${JSON.stringify(oldHideLink)}`);
    await waitForEvent(mainWin, `(e) => e.type === 'detached' && e.link === ${JSON.stringify(oldHideLink)}`);
    floatingWin.show();
    Object.defineProperty(floatingWin, 'isVisible', { value: () => true, configurable: true });
    const hideJoin2 = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.join({ meetingId: '${meetingId}' })`,
    );
    assert(hideJoin2.ok && hideJoin2.value.link !== oldHideLink, 'reopen join must issue a new link');
    const newHideLink = hideJoin2.value.link;
    await waitForEvent(mainWin, `(e) => e.type === 'ready' && e.link === ${JSON.stringify(newHideLink)}`);
    const repubRes = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.publish({
        binding: '${hideBind.value.binding}',
        link: '${newHideLink}',
        revision: 1,
        items: [{ topicId: '${topicId}', question: '重开后最新议题快照', state: 'clear' }],
      })`,
    );
    assert(repubRes.ok === true, 'reopen publish must succeed');
    const reopenSnap = await waitForEvent(
      floatingWin,
      `(e) => e.type === 'snapshot' && e.link === ${JSON.stringify(newHideLink)} && e.revision === 1`,
    );
    assert(reopenSnap.items[0].question === '重开后最新议题快照', 'reopen snapshot mismatch');
    const oldLinkIntent = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.sendIntent({
        link: '${oldHideLink}',
        revision: 1,
        requestId: '${'f'.repeat(32)}',
        action: 'open_topic',
        target: '${topicId}',
      })`,
    );
    assert(oldLinkIntent.ok === false && oldLinkIntent.code === 'stale', 'old link after reopen must fail stale');
    const newLinkIntent = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.sendIntent({
        link: '${newHideLink}',
        revision: 1,
        requestId: '${'1'.repeat(32)}',
        action: 'open_topic',
        target: '${topicId}',
      })`,
    );
    assert(newLinkIntent.ok === true, 'new link after reopen must succeed');

    currentStep = 'closeFloating';
    // 7. Re-bind, re-join, then destroy floating window -> main receives detached and old link fails publish.
    const bind2 = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.bind({ meetingId: '${meetingId}', watchId: '${watchId}' })`,
    );
    const join2 = await floatingWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.join({ meetingId: '${meetingId}' })`,
    );
    assert(bind2.ok && join2.ok, 're-bind / re-join must succeed');
    const closedPromise = new Promise((resolve) => floatingWin.once('closed', resolve));
    floatingWin.destroy();
    await closedPromise;
    await waitForEvent(mainWin, `(e) => e.type === 'detached' && e.link === ${JSON.stringify(join2.value.link)}`);
    const deadPubRes = await mainWin.webContents.executeJavaScript(
      `window.copilotBridge.watch.publish({
        binding: '${bind2.value.binding}',
        link: '${join2.value.link}',
        revision: 1,
        items: [],
      })`,
    );
    assert(deadPubRes.ok === false && deadPubRes.code === 'stale', 'publish after floating close must fail stale');

    console.log(
      JSON.stringify({
        ok: true,
        case_id: 'W28-10-06',
        evidence_mode: 'real_electron_sandboxed_multi_window',
        bridge_namespace: 'window.copilotBridge.watch',
        checks: {
          unauthorized_third_window_rejected: true,
          main_bind_floating_join: true,
          snapshot_directed_only: true,
          third_window_events: otherCount,
          intent_routed_to_main: true,
          clear_invalidates_link: true,
          hide_reopen_rejoins_and_stales_old_link: true,
          floating_close_detaches_and_stales: true,
        },
      }),
    );
    clearTimeout(watchdog);
    app.exit(0);
  } finally {
    for (const w of [floatingWin, otherWin, mainWin]) {
      if (w && !w.isDestroyed()) {
        w.destroy();
      }
    }
    try {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore temp cleanup errors
    }
  }
}

app.whenReady().then(
  () => { currentStep = 'run'; return run(); },
  (err) => {
    clearTimeout(watchdog);
    console.error(JSON.stringify({ ok: false, error: String(err) }));
    app.exit(1);
  },
).catch((err) => {
  clearTimeout(watchdog);
  console.error(JSON.stringify({ ok: false, error: String(err && err.stack ? err.stack : err) }));
  app.exit(1);
});
