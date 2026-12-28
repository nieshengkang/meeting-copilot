// Serve immutable test assets via browser interception. Application requests go
// through the actual authenticated HTTP endpoints in the temporary FastAPI app.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { buildSync } = require('../frontend/node_modules/esbuild');
const assert = require('node:assert/strict');
const origin = 'http://127.0.0.1:' + process.env.QA_PORT;
const token = process.env.QA_LOCAL_TOKEN;
const mode = process.env.QA_REVIEW_MODE || 'review';
assert.ok(['production', 'review'].includes(mode));
assert.ok(token && /^\d+$/.test(process.env.QA_PORT));
delete process.env.QA_LOCAL_TOKEN;

function bundle(contents) {
  return buildSync({
    stdin: { contents, loader: 'tsx', resolveDir: process.cwd() + '/frontend/src' },
    bundle: true, write: false, format: 'esm', platform: 'browser', jsx: 'automatic',
    loader: { '.svg': 'dataurl', '.png': 'dataurl', '.jpg': 'dataurl', '.css': 'empty' },
    define: { 'import.meta.env': JSON.stringify({ MODE: mode }), 'process.env.NODE_ENV': '"production"' },
  }).outputFiles[0].text;
}

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.QA_CHROMIUM });
  const page = await browser.newPage();
  page.setDefaultTimeout(15000);
  const calls = [], errors = [], external = [];
  let workers = 0;
  page.on('pageerror', e => errors.push(e.message));
  page.on('worker', () => workers++);
  try {
    const main = bundle(`
      import { createRoot } from 'react-dom/client';
      import { HistoryPage } from './pages/HistoryPage';
      import { useConnectionStore } from './stores/connectionStore';
      import { LocalCoreApiClient } from './services/apiClient';
      const apiClient = new LocalCoreApiClient({ baseUrl: location.origin, token: window.fixtureToken });
      useConnectionStore.setState({ apiClient });
      window.copies = [];
      Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => window.copies.push(text) } });
      createRoot(document.getElementById('root')).render(<HistoryPage initialMeetingId="mtg_a" />);
    `);
    const worker = bundle("import './review/engine.worker'");
    await page.addInitScript(key => { window.fixtureToken = key; }, token);
    let release, arrived;
    const hold = new Promise(resolve => { release = resolve; });
    const intercepted = new Promise(resolve => { arrived = resolve; });
    let delaying = false;
    await page.context().route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) { external.push(url.origin); return route.abort(); }
      if (url.pathname === '/fixture') return route.fulfill({
        contentType: 'text/html', body: '<!doctype html><meta charset="UTF-8"><body><main id="root"></main><script type="module" src="/main.js"></script>',
      });
      if (url.pathname === '/main.js' || url.pathname.endsWith('/engine.worker.ts')) {
        return route.fulfill({ contentType: 'text/javascript', body: url.pathname === '/main.js' ? main : worker });
      }
      if (url.pathname.startsWith('/api/v1/')) {
        calls.push(url.pathname);
        if (delaying && url.pathname.endsWith('/mtg_a/utterances')) {
          arrived();
          await hold;
        }
        return route.continue();
      }
      return route.abort();
    });
    const byId = test => page.getByTestId(test);
    const button = name => page.getByRole('button', { name, exact: true });
    const review = byId('history-sidebar-mode-review');
    const anchor = page.locator('#review-anchor');
    const generate = button('生成评审草稿');
    await page.goto(origin + '/fixture');
    await byId('history-meeting-item-mtg_a').waitFor();
    // Optional build-backed layout checks keep the original no-build smoke runnable.
    if (process.env.QA_REVIEW_DIST) {
      const assets = path.join(process.env.QA_REVIEW_DIST, 'assets');
      const styles = fs.readdirSync(assets).filter(name => name.endsWith('.css'));
      assert.ok(styles.length, 'review build must contain styles');
      for (const name of styles) await page.addStyleTag({ path: path.join(assets, name) });
      for (const width of [960, 1280, 1440]) {
        await page.setViewportSize({ width, height: 800 });
        const fits = await review.evaluate(button => {
          const row = button.parentElement;
          const tabs = [...row.querySelectorAll('button')];
          return tabs.length === 3 && row.scrollWidth <= row.clientWidth &&
            tabs.every(tab => tab.scrollWidth <= tab.clientWidth &&
              tab.offsetHeight <= parseFloat(getComputedStyle(tab).lineHeight) + 10);
        });
        assert.ok(fits, 'history tabs must fit on one line at ' + width);
      }
      await page.setViewportSize({ width: 960, height: 720 });
    }
    await review.click();
    if (process.env.QA_REVIEW_DIST) {
      await anchor.waitFor();
      const workspace = page.getByRole('region', { name: '本地需求评审' });
      assert.ok(await workspace.evaluate(el => el.scrollWidth <= el.clientWidth),
        'review workspace must fit the narrow window');
    }
    await anchor.selectOption('mtg_b');
    await byId('history-meeting-item-mtg_a').locator('button[aria-pressed]').click();
    await page.waitForFunction(() => document.querySelector('#review-anchor')?.value === 'mtg_a');
    calls.length = 0;
    delaying = true;
    await generate.click();
    await Promise.race([intercepted, page.waitForTimeout(15000).then(() => { throw Error('no transcript'); })]);
    await button('取消').click();
    delaying = false;
    release();
    await generate.click();
    await button('研发与测试').click();
    assert.ok(calls.includes('/api/v1/meetings/mtg_a/utterances'));
    assert.ok(!calls.includes('/api/v1/meetings/mtg_b/utterances'));
    assert.equal(workers, 1);
    await button('复制草稿').first().click();
    await button('已复制').first().waitFor();
    assert.match(await page.evaluate(() => window.copies[0]), /退款上限.*100元/);
    // Explicit fixture deletion, never the user's database.
    const response = await page.request.delete(origin + '/api/v1/meetings/mtg_a', { headers: { 'X-MC-Token': token } });
    assert.ok(response.ok(), 'synthetic meeting deletion failed');
    await button('复制草稿').last().click();
    await page.getByText(/已清除草稿/).waitFor();
    assert.equal(await page.evaluate(() => window.copies.length), 1);
    await byId('history-sidebar-mode-meetings').click();
    await review.click();
    assert.equal(await button('复制草稿').count(), 0);
    assert.deepEqual(external, []);
    assert.deepEqual(errors, []);
    console.log('PASS HistoryPage + FastAPI + SQLite + Worker, switch, cancel, copy, delete, reopen');
  } catch (error) {
    console.error(errors, (await page.locator('body').innerText()).slice(-600), calls.slice(-12));
    throw error;
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error.message); process.exitCode = 1; });
