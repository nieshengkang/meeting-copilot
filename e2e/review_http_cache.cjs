// node e2e/review_http_cache.cjs
// Real Chromium HTTP cache, private temporary profile and synthetic records only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const { spawnSync } = require('node:child_process');
const frontend = path.resolve(__dirname, '../frontend');
const modules = path.join(frontend, 'node_modules');

if (!process.versions.electron) {
  const result = spawnSync(require(path.join(modules, 'electron')), [__filename], {
    stdio: 'inherit', windowsHide: true, timeout: 45000,
  });
  process.exit(result.status ?? 1);
}

const { app, BrowserWindow } = require('electron');
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-cache-fixture-'));
app.setPath('userData', profile);
app.disableHardwareAcceleration();
const counts = new Map();
const token = require('node:crypto').randomBytes(32).toString('hex');
const routes = ['/control', '/api/v1/meetings/m/utterances', '/api/v1/documents/d',
  '/api/v1/meetings/m/summary/export'];
const server = http.createServer((req, res) => {
  if (req.url === '/') {
    res.writeHead(200, { 'Content-Type': 'text/html', 'Cache-Control': 'no-store' });
    return res.end('<!doctype html><title>Local cache fixture</title>');
  }
  if (req.method !== 'GET' || req.headers['x-mc-token'] !== token || !routes.includes(req.url)) {
    res.writeHead(403);
    return res.end();
  }
  const revision = 1 + (counts.get(req.url) ?? 0);
  counts.set(req.url, revision);
  res.writeHead(200, { 'Cache-Control': 'private, max-age=600', 'Content-Type': 'application/json' });
  res.end(JSON.stringify({ items: [{ revision }], revision }));
});

async function run() {
  const { buildSync } = require(path.join(modules, 'esbuild'));
  const source = buildSync({
    absWorkingDir: frontend, entryPoints: ['src/services/apiClient.ts'], write: false,
    platform: 'browser', bundle: true, globalName: 'Client',
  }).outputFiles[0].text;
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const win = new BrowserWindow({ show: false, webPreferences: {
    sandbox: true, nodeIntegration: false, contextIsolation: true,
  } });
  await win.loadURL('http://127.0.0.1:' + server.address().port + '/');
  const result = await win.webContents.executeJavaScript(source + `
    (async () => {
      const token = ${JSON.stringify(token)};
      const api = new Client.LocalCoreApiClient({ baseUrl: location.origin, token });
      const reads = [];
      for (let n = 0; n < 2; n++) {
        const control = await fetch('/control', { headers: { 'X-MC-Token': token } });
        reads.push([(await control.json()).revision,
          (await api.getMeetingUtterances('m'))[0].revision,
          (await api.getDocumentDetail('d')).revision,
          JSON.parse((await api.exportMeetingSummaryMarkdown('m')).content).revision]);
      }
      return reads;
    })()`);
  assert.deepEqual(result, [[1, 1, 1, 1], [1, 2, 2, 2]]);
  assert.deepEqual(routes.map(route => counts.get(route)), [1, 2, 2, 2]);
  console.log('PASS Chromium cached the control and fetched both revisions of each protected resource');
  win.destroy();
}

app.whenReady().then(run).then(() => app.exit(0), err => {
  console.error(err.name, 'cache check failed');
  app.exit(1);
}).finally(() => server.close());
