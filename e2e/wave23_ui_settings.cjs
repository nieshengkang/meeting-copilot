// Offline: two Chromium file windows with an in-memory settings endpoint, no Electron or services.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const { buildSync } = require('../frontend/node_modules/esbuild');

async function check() {
  const script = buildSync({
    stdin: {
      contents: `
        import { LocalCoreApiClient } from './services/apiClient';
        import { DEFAULT_APP_SETTINGS } from './types/contract';
        window.defaults = DEFAULT_APP_SETTINGS;
        window.client = new LocalCoreApiClient({
          baseUrl: 'http://127.0.0.1:1234', token: 'fixture',
          fetchFn: async (_, init) => new Response(JSON.stringify(
            await window.handleSettings(init.method, init.body ? JSON.parse(init.body) : null)
          )),
        });
      `,
      resolveDir: path.resolve(__dirname, '../frontend/src'),
    },
    bundle: true, write: false, format: 'iife', platform: 'browser',
  }).outputFiles[0].text;
  const browser = await chromium.launch({ headless: true, executablePath: process.env.QA_CHROMIUM });
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-settings-'));
  const fixture = path.join(directory, 'index.html');
  try {
    fs.writeFileSync(fixture, '<!doctype html><meta charset="UTF-8">');
    const context = await browser.newContext();
    const external = [];
    await context.route(/^https?:/, route => {
      external.push(route.request().method());
      return route.abort();
    });
    const calls = [];
    let settings, release, signalRead;
    const held = new Promise(resolve => { release = resolve; });
    const reading = new Promise(resolve => { signalRead = resolve; });
    async function open(name, query) {
      const page = await context.newPage();
      await page.exposeFunction('handleSettings', async (method, payload) => {
        calls.push(name + '-' + method);
        if (method === 'PUT') settings = payload;
        const snapshot = settings;
        if (method === 'GET') {
          signalRead();
          await held;
        }
        return snapshot;
      });
      await page.goto(pathToFileURL(fixture).href + query);
      await page.addScriptTag({ content: script });
      return page;
    }
    const main = await open('main', '');
    const overlay = await open('overlay', '?window=floating');
    settings = await main.evaluate(() => window.defaults);
    const edit = overlay.evaluate(() => window.client.updateOverlayVerbosity('concise'));
    await Promise.race([reading, edit]);
    const save = main.evaluate(() => window.client.updateSettings({
      ...window.defaults,
      embedding: { ...window.defaults.embedding, base_url: 'http://127.0.0.1:11434' },
    }));
    // The main PUT must queue behind the overlay's pending GET in the other window.
    try {
      await main.waitForFunction(async () => (await navigator.locks.query()).pending.length === 1,
        null, { timeout: 5000 });
    } finally {
      release();
    }
    await Promise.all([edit, save]);
    assert.deepEqual(calls, ['overlay-GET', 'overlay-PUT', 'main-PUT']);
    const latest = settings;
    await overlay.evaluate(() => window.client.updateOverlayVerbosity('detailed'));
    assert.deepEqual(settings, { ...latest, explain: { ...latest.explain, verbosity: 'detailed' } });
    assert.deepEqual(external, []);
    console.log('PASS shared file-window lock, concurrent saves, fresh target, zero network');
  } finally {
    await browser.close();
    fs.rmSync(fixture, { force: true });
    fs.rmdirSync(directory);
  }
}

check().catch(error => { console.error(error.message); process.exitCode = 1; });
