'use strict';

// Synthetic renderer QA only. Neither application is installed or run. The
// historical installer is a static container. Its NSIS payload, inner archive
// and renderer tree must all match, even if a same-version build is available.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { createHash, randomBytes, randomInt } = require('node:crypto');
const { validate, makeReader } = require('./reader.cjs');
const root = path.resolve(__dirname, '../../..');
const deps = path.join(root, 'frontend/node_modules');
const buildRefs = Object.freeze({
  baseline: '23dd87800a284fab535d01bc8eef5c3e66bad44d7390c3467afbc620dbc44d3a',
  candidate: 'f61cf24d60b069c228637caf85d42b25344b7e968f2104624766267bed742c1c',
});
const sha = body => createHash('sha256').update(body).digest('hex');
function check(ok) {
  if (!ok) throw new Error('environment_gap');
}
function verify(file, expected) {
  check(fs.lstatSync(file).isFile() && sha(fs.readFileSync(file)) === expected);
}

function baselineFiles() {
  const installer = path.resolve(root, '../wt-beta115/dist/beta115-local-20261227/Meeting-Copilot-Beta-Setup-1.15.0-beta.1-x64.exe');
  const tool = path.join(deps, 'electron-winstaller/vendor/7z-x64.exe');
  verify(installer, 'b8dcfa9098c4506d3149121fb9472406e45330eec0f52905522bb4c0305ef950');
  verify(tool, 'c7245e21a7553d9e52d434002a401c77a7ca7d0f245f2311b0ddf16f8f946c6f');
  verify(tool.replace('.exe', '.dll'), '9ed007aa82e440ceb39a6e105bb1d602a9bc59a4946267ba8de2f220aa15bc06');
  const asar = require(path.join(deps, '@electron/asar'));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ccr031-renderer-'));
  const archive = path.join(dir, 'app-64.7z');
  const app = path.join(dir, 'app.asar');
  const extract = (from, name) => execFileSync(tool, ['e', '-bd', '-o' + dir, from, name],
    { cwd: dir, stdio: 'ignore', windowsHide: true });
  try {
    extract(installer, '$PLUGINSDIR\\app-64.7z');
    verify(archive, 'aaba5d88a1daf99ca521b91e87eea6b79c6ba3d0c2b351d6b8d00aa0e43e3654');
    extract(archive, 'resources\\app.asar');
    verify(app, 'fa7e0e8316b629d5115499b076c037fdbdc00e0bc192f358f178618eb16f6226');
    return asar.listPackage(app).filter(p => p.startsWith('\\dist\\') && p !== '\\dist\\assets')
      .map(p => [p.slice(5).replaceAll('\\', '/'), asar.extractFile(app, p.slice(1))]);
  } finally {
    for (const file of [archive, app]) if (fs.existsSync(file)) fs.unlinkSync(file);
    fs.rmdirSync(dir);
  }
}

function candidateFiles() {
  const base = path.join(root, 'tools/eval/out/ccr031/candidate/dist');
  const files = [];
  function visit(dir) {
    check(fs.lstatSync(dir).isDirectory());
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) visit(file);
      else {
        check(entry.isFile());
        files.push(['/' + path.relative(base, file).replaceAll('\\', '/'), fs.readFileSync(file)]);
      }
    }
  }
  visit(base);
  return files;
}

function renderer(arm) {
  try {
    check(typeof arm === 'string' && Object.hasOwn(buildRefs, arm));
    const files = new Map(arm === 'baseline' ? baselineFiles() : candidateFiles());
    const manifest = Object.fromEntries([...files].map(([name, body]) => [name, sha(body)]).sort());
    check(sha(JSON.stringify(manifest)) === buildRefs[arm]);
    return { manifest, files };
  } catch {
    throw new Error('environment_gap');
  }
}

const mime = { '.html': 'text/html', '.css': 'text/css', '.png': 'image/png', '.js': 'text/javascript' };
function bridge(connection) {
  // No fs, clipboard, J4, Electron or privileged bridge APIs.
  Object.defineProperty(navigator, 'clipboard', { value: undefined });
  Object.defineProperty(window, 'open', { value: () => null });
  for (const event of ['copy', 'cut', 'paste']) {
    window.addEventListener(event, e => e.preventDefault(), { capture: true });
  }
  Object.defineProperty(window, 'copilotBridge', { value: Object.freeze({
    getBackendConnection: async () => ({ ...connection }),
    getAppStatus: async () => ({ backendReady: true, backendState: 'ready' }),
    getSecretStatus: async () => null,
    onBackendStatusChange: () => () => {},
  }) });
}

async function syntheticHost(arm, input, { headless = true, beforeOpen } = {}) {
  const copy = validate(input);
  const s = copy.snapshot;
  const { files } = renderer(arm);
  const token = randomBytes(32).toString('hex');
  const origin = 'http://127.0.0.1:' + randomInt(49152, 65536);
  const wsUrl = origin.replace('http:', 'ws:') + '/ws';
  const read = makeReader(copy, origin, token);
  const counts = { denied: 0, boot: 0, read: 0, workers: 0, ended: 0, errors: 0 };
  let browser, context;
  async function close() {
    try {
      if (context) await context.close();
    } finally {
      if (browser) await browser.close();
    }
  }
  try {
    check(!process.env.PWDEBUG && !process.env.DEBUG && !process.env.PW_TRACE_DIR);
    const { chromium } = require('playwright');
    const executablePath = process.env.QA_CHROMIUM || path.join(process.env.LOCALAPPDATA,
      'ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe');
    verify(executablePath, '28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1');
    check(require('playwright/package.json').version === '1.66.0-alpha-2026-11-18');
    // Identity checks and static NSIS extraction are not part of either timed task.
    beforeOpen?.();
    browser = await chromium.launch({
      headless, executablePath, chromiumSandbox: true,
      env: { SystemRoot: process.env.SystemRoot, WINDIR: process.env.WINDIR,
        TEMP: os.tmpdir(), TMP: os.tmpdir() },
      args: ['--disable-background-networking', '--disable-breakpad', '--disable-crash-reporter',
        '--disable-sync', '--host-resolver-rules=MAP * ~NOTFOUND'],
    });
    context = await browser.newContext({
      serviceWorkers: 'block', acceptDownloads: false, permissions: [], offline: true,
      viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1, locale: 'zh-CN',
      timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce',
    });
    await context.routeWebSocket('**/*', ws => {
      const reject = () => { counts.denied++; void ws.close().catch(() => {}); };
      if (ws.url() !== wsUrl + '?token=' + token) return reject();
      ws.onMessage(data => {
        try {
          const { type, payload, seq } = JSON.parse(data);
          if (type !== 'ping' || !Number.isSafeInteger(seq) || !Number.isSafeInteger(payload.client_ts_ms)) return reject();
          ws.send(JSON.stringify({ type: 'pong', ts_ms: Date.now(), seq,
            payload: { client_ts_ms: payload.client_ts_ms } }));
        } catch { reject(); }
      });
    });
    await context.addInitScript(bridge, { baseUrl: origin, token, wsUrl, state: 'ready' });
    const page = await context.newPage();
    page.setDefaultTimeout(6500);
    context.on('page', other => { counts.denied++; void other.close().catch(() => {}); });
    page.on('pageerror', () => { counts.errors++; });
    page.on('download', download => { counts.denied++; void download.cancel().catch(() => {}); });
    page.on('worker', worker => {
      counts.workers++;
      worker.once('close', () => { counts.ended++; });
    });
    let navigated = false;
    await context.route('**/*', async route => {
      const r = route.request();
      const url = r.url();
      const file = url.slice(origin.length);
      const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
      const deny = () => { counts.denied++; return route.abort('blockedbyclient'); };
      try {
        if (!url.startsWith(origin + '/') || r.method() !== 'GET') return await deny();
        if (r.isNavigationRequest()) {
          if (navigated || file !== '/index.html' || r.frame() !== page.mainFrame()) return await deny();
          navigated = true;
        }
        if (files.has(file)) {
          return await route.fulfill({ headers, body: files.get(file), contentType: mime[path.extname(file)] });
        }
        const reply = read({ method: r.method(), url, referer: r.headers().referer,
          credential: r.headers()['x-mc-token'] });
        counts[reply.kind]++;
        await route.fulfill({ headers, status: reply.status, contentType: 'application/json',
          body: JSON.stringify(reply.json) });
      } catch {
        if (!page.isClosed()) counts.errors++;
        await route.abort().catch(() => {});
      }
    });
    await page.goto(origin + '/index.html');
    await page.getByTestId('onboarding-modal').waitFor();
    await page.getByTestId('nav-item-history').click();
    await page.getByRole('button', { name: '跳过', exact: true }).click();
    await page.getByTestId('history-meeting-item-' + s.meetings[0].id).click();
    await page.getByTestId('history-sidebar-mode-review').click();
    await page.locator('#review-anchor').selectOption(s.meetings[0].id);
    await page.locator('#review-topic').fill(s.topic);
    for (const m of s.meetings.slice(1)) await page.locator('#review-prior').selectOption(m.id);
    if (s.documents.length) {
      await page.locator('#review-library').selectOption(s.documents[0].kb_id);
      for (const d of s.documents) await page.getByLabel('选择对照文档').selectOption(d.id);
    }
    check(!counts.denied && !counts.errors);
    return { page, close, counts, snapshot: copy };
  } catch {
    await close().catch(() => {});
    throw new Error('environment_gap');
  }
}
module.exports = { syntheticHost, renderer, buildRefs };
