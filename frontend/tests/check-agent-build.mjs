// node --experimental-vm-modules frontend/tests/check-agent-build.mjs [mode ...]
// Test the emitted main module and its lazy imports in a fresh, offline DOM per mode.
import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import { JSDOM, VirtualConsole } from 'jsdom';
import { build, resolveConfig } from 'vite';

if (!vm.SourceTextModule) throw new Error('Run node with --experimental-vm-modules');
process.chdir(fileURLToPath(new URL('..', import.meta.url)));
// Match the Vite build CLI even when resolving the config before building.
process.env.NODE_ENV = 'production';
const modes = ['w29', 'w30', 'w31', 'w31-files', 'w32', 'w32-files', 'review', 'production', 'j4'];
const flags = ['W28_AGENT', 'W29_AUDIT', 'W30_LINEAGE', 'W31_VALIDATION', 'W31_LOCAL_FILES', 'W32_HANDOFF'];
for (const name of [...flags, 'W28_WATCH_RELAY']) delete process.env[name + '_BUILD'];
delete process.env.J4_BUILD_ENABLED;

function capabilities(wave) {
  return {
    version: 'w' + wave + '.1', prepare: true, watch: true, max_topics: 6,
    audit: true, audit_max_clauses: 120, audit_max_weak_clues: 3,
    ...(wave >= 30 && { lineage: true, coach: true, lineage_max_meetings: 8, lineage_max_slots: 64 }),
    ...(wave >= 31 && { checks: true, impact: true, validation_max_cases: 64 }),
    ...(wave >= 32 && { handoff: true, handoff_max_items: 64, handoff_permit_ttl_sec: 10 }),
  };
}

function expectedTabs(wave) {
  if (!wave) return [];
  const tabs = ['prepare', 'audit'];
  if (wave >= 30) tabs.push('history-line', 'coach');
  if (wave >= 31) tabs.push('checks', 'impact');
  if (wave >= 32) tabs.push('handoff');
  return tabs;
}

const baseUrl = 'http://127.0.0.1:18432';
function installFixture(window, wave, assets, requests) {
  window.localStorage.setItem('mc.ui.tourSeenVersion', '1.15.3');
  window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  window.ResizeObserver = class { observe() {} disconnect() {} unobserve() {} };
  window.Element.prototype.scrollIntoView = () => {};
  Object.defineProperty(window, 'crypto', { value: webcrypto });
  Object.assign(window, { TextEncoder, TextDecoder, structuredClone, Response, Headers });
  window.copilotBridge = {
    onBackendStatusChange: () => () => {},
    getAppStatus: async () => ({ backendReady: true, backendState: 'ready' }),
    getBackendConnection: async () => ({
      state: 'ready', baseUrl, token: 'synthetic-only', wsUrl: 'ws://127.0.0.1:18432/ws',
    }),
    getSecretStatus: async () => null,
  };
  window.WebSocket = class { close() {} };
  window.fetch = async (input, init) => {
    const url = new URL(String(input), window.location.href);
    if (assets.has(url.href)) return new Response(assets.get(url.href).code);
    requests.push({ url, method: init?.method, token: init?.headers?.['X-MC-Token'] });
    if (url.origin !== baseUrl || init?.method !== 'GET') return new Response(null, { status: 403 });
    switch (url.pathname) {
      case '/api/v1/settings':
        return Response.json({
          audio: { mic_enabled: true, input_device_id: 'default', output_device_id: 'default' },
          asr: { provider: 'mock' }, embedding: { provider: 'mock' },
          llm: { profiles: [], primary_profile_id: null }, network: { mode: 'auto' },
          explain: { auto_explain: false, verbosity: 'standard' },
        });
      case '/api/v1/audio/devices': return Response.json({ inputs: [], outputs: [], devices: [] });
      case '/api/v1/agent/capabilities': return Response.json(capabilities(wave || 32));
      default: return Response.json({ items: [], total: 0 });
    }
  };
  // jsdom does not load stylesheets. Acknowledge only links to actual emitted assets.
  new window.MutationObserver((records) => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (node.tagName === 'LINK' && node.rel === 'stylesheet' && assets.has(node.href)) {
          node.dispatchEvent(new window.Event('load'));
        }
      }
    }
  }).observe(window.document.head, { childList: true });
}

async function boot(dom, assets) {
  const modules = new Map();
  const context = dom.getInternalVMContext();
  function load(href) {
    if (modules.has(href)) return modules.get(href);
    const chunk = assets.get(href);
    assert.equal(chunk?.type, 'chunk', 'Missing emitted dependency ' + href);
    const mod = new vm.SourceTextModule(chunk.code, {
      identifier: href, context,
      initializeImportMeta(meta) { meta.url = href; },
      async importModuleDynamically(name, ref) {
        const child = link(name, ref);
        if (child.status === 'unlinked') await child.link(link);
        await child.evaluate();
        return child;
      },
    });
    modules.set(href, mod);
    return mod;
  }
  const link = (name, ref) => load(new URL(name, ref.identifier).href);
  const main = load(dom.window.document.querySelector('script[type="module"]').src);
  await main.link(link);
  await main.evaluate();
}

async function smoke(output, wave) {
  const assets = new Map(output.map(asset => [new URL(asset.fileName, baseUrl).href, asset]));
  const errors = [];
  const requests = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on('jsdomError', (err) => errors.push(err.message));
  const dom = new JSDOM(assets.get(baseUrl + '/index.html').source, {
    url: baseUrl + '/index.html', pretendToBeVisual: true, runScripts: 'outside-only', virtualConsole,
  });
  const { window } = dom;
  const find = selector => window.document.querySelector(selector);
  async function waitFor(check, label) {
    const deadline = Date.now() + 5000;
    while (!check()) {
      if (errors.length) throw new Error(errors.join(', '));
      if (Date.now() >= deadline) throw new Error('Timed out waiting for ' + label);
      await delay(15);
    }
    return check();
  }
  try {
    installFixture(window, wave, assets, requests);
    await boot(dom, assets);
    await waitFor(() => find('[data-welcome="true"]'), 'ready renderer');
    find('[data-testid="nav-item-history"]').click();
    (await waitFor(() => find('[data-testid="history-sidebar-mode-review"]'), 'history review button')).click();
    await waitFor(() => find('[aria-label="本地需求评审"]'), 'lazy review module');
    const trigger = () => Array.from(window.document.querySelectorAll('button'))
      .find(node => node.textContent.trim() === '本场关注准备');
    if (wave) {
      (await waitFor(trigger, 'agent entry')).click();
      await waitFor(() => find('[data-testid="agent-tab-prepare"]'), 'agent tabs');
    } else {
      await delay(100);
      assert.equal(Boolean(trigger()), false);
    }
    const tabs = Array.from(window.document.querySelectorAll('[data-testid^="agent-tab-"]'),
      node => node.dataset.testid.slice('agent-tab-'.length));
    assert.deepEqual(tabs, expectedTabs(wave));
    for (const tab of tabs) {
      const element = find('[data-testid="agent-tab-' + tab + '"]');
      element.click();
      await waitFor(() => element.getAttribute('aria-selected') === 'true', tab);
    }
    assert.deepEqual(errors, []);
    const agentCalls = requests.filter(r => r.url.pathname.startsWith('/api/v1/agent/'));
    for (const request of requests) {
      assert.equal(request.url.origin, baseUrl);
      assert.equal(request.method, 'GET');
    }
    for (const request of agentCalls) {
      assert.equal(request.url.pathname, '/api/v1/agent/capabilities');
      assert.equal(request.token, 'synthetic-only');
    }
    assert.equal(agentCalls.length, wave ? 1 : 0);
    return { renderer: 'jsdom', synthetic: true, historyReview: true,
      agentProbes: agentCalls.length, clickedTabs: tabs };
  } finally {
    window.close();
  }
}

async function check(mode) {
  assert(modes.includes(mode));
  const wave = Number(/^w(\d+)/.exec(mode)?.[1] ?? 0);
  const options = { mode, logLevel: 'error', build: { write: false, sourcemap: false } };
  const config = await resolveConfig(options, 'build', mode, 'production');
  assert(config.isProduction);
  const bits = flags.map(name => config.define['__' + name + '_BUILD__'] === 'true');
  assert.deepEqual(bits, [!!wave, wave >= 29, wave >= 30, wave >= 31, mode.endsWith('-files'), wave >= 32]);
  const { output } = await build(options);
  const chunks = output.filter(item => item.type === 'chunk');
  const moduleIds = chunks.flatMap(chunk => Object.keys(chunk.modules));
  const contains = suffix => moduleIds.some(name => name.replaceAll('\\', '/').endsWith(suffix));
  const row = {
    mode, agentFlag: bits[0], auditFlag: bits[1], lineageFlag: bits[2],
    validationFlag: bits[3], localFilesFlag: bits[4], handoffFlag: bits[5],
    reviewWorkspace: contains('/review/ReviewWorkspace.tsx'),
    agentWorkspace: contains('/agent/Workspace.tsx'),
    handoffPreview: contains('/agent/HandoffPreview.tsx'),
    copyControl: chunks.some(chunk => chunk.code.includes('handoff-preview-btn')),
  };
  assert(row.reviewWorkspace);
  assert.equal(row.agentWorkspace, Boolean(wave));
  if (!wave) assert(!row.handoffPreview && !row.copyControl);
  if (wave >= 32) assert(row.handoffPreview && row.copyControl);
  return { ...row, ...await smoke(output, wave), passed: true };
}

for (const mode of process.argv.length > 2 ? process.argv.slice(2) : modes) {
  try {
    console.log(JSON.stringify(await check(mode)));
  } catch (error) {
    console.error(mode, String(error.stack).slice(0, 900));
    console.log(JSON.stringify({ mode, passed: false }));
    process.exitCode = 1;
  }
}
