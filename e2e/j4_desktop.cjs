// node e2e/j4_desktop.cjs <python.exe>. Test harness never bundled into the candidate.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');
const { strict: assert } = require('node:assert');
const { once } = require('node:events');
const { createInterface } = require('node:readline');

if (!process.versions.electron) {
  const frontend = path.resolve(__dirname, '../frontend');
  const { build } = require(path.join(frontend, 'node_modules/esbuild'));
  const electron = require(path.join(frontend, 'node_modules/electron'));
  async function exercise(mode) {
  // Only the separate legacy test bundles substitute the fixed pause policy.
  const plugins = mode === 'managed' ? [] : [{
    name: 'isolated-legacy-fixture',
    setup(builder) {
      builder.onLoad({filter: /(?:MemoryPanel\.tsx|decisionMemoryTypes\.ts)$/}, ({path:file}) => {
        const original = fs.readFileSync(file,'utf8');
        const contents = original.replace('const pauseNewVersions = true;', 'const pauseNewVersions = false;');
        assert.notEqual(original,contents);
        return {contents, loader:file.endsWith('x') ? 'tsx' : 'ts'};
      });
    },
  }];
  const root = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'mc-j4-test-'));
  const out = path.join(root, 'dist-electron');
  fs.mkdirSync(path.join(root, 'dist'));
  fs.writeFileSync(path.join(root, 'dist/index.html'), '<!doctype html><meta charset="utf-8"><title>J4 合成验收</title><div id="root"></div><script src="panel.js"></script>');
  await build({plugins,
    absWorkingDir: frontend, outdir: out, bundle: true, platform: 'node',
    entryPoints: ['preload', 'decisionMemoryDialogPreload', 'decisionMemoryDesktop', 'decisionMemoryWire']
      .map(s => 'electron/' + s + '.ts'),
    define: { J4_BUILD_ENABLED: 'true' }, inject: ['./electron/decisionMemoryBridge.ts'], external: ['electron'],
  });
  await build({plugins,
    stdin: { contents: [
      "import React from 'react'; import {createRoot} from 'react-dom/client';",
      "import MemoryPanel from './src/review/memory/MemoryPanel';",
      "import { traceDecisions } from './src/review/decisions';",
      "const root = createRoot(document.getElementById('root'));",
      "window.mount = (snapshot, key) => root.render(<MemoryPanel key={key} bridge={window.copilotBridge.decisionMemory}",
      " result={{snapshot, decisions:traceDecisions(snapshot.speeches,snapshot.scope.topic)}} inspect={()=>{}} />);",
    ].join('\n'), loader: 'tsx', resolveDir: frontend },
    bundle: true, outfile: path.join(root,'dist/panel.js'), jsx: 'automatic', define: { 'process.env.NODE_ENV': '"production"' },
  });
  fs.copyFileSync(path.join(frontend, 'electron/decisionMemoryDialog.html'), path.join(out,'decisionMemoryDialog.html'));
  const child = spawn(electron, [__filename, root, path.resolve(process.argv[2]),mode], { stdio: 'inherit', windowsHide: true });
  const [code] = await once(child,'exit');
  assert.equal(code,0);
  }
  exercise('managed').then(()=>exercise('legacy')).catch(e=>{console.error(e);process.exitCode=1;});
} else {
  const { app, BrowserWindow, dialog } = require('electron');
  const [, , root, python, mode] = process.argv;
  const out = path.join(root, 'dist-electron');
  const { bindDecisionWindow } = require(path.join(out, 'decisionMemoryDesktop'));
  const { createWire } = require(path.join(out, 'decisionMemoryWire'));
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const nonce = () => crypto.randomBytes(32).toString('hex');
  app.setPath('userData', root);
  app.disableHardwareAcceleration();
  let stage = 'startup', server;
  const timer = setTimeout(() => finish(1), 90000);
  function finish(code) {
    clearTimeout(timer);
    if (server) server.stdin.end();
    console.log('J4 controlled desktop', code ? 'FAILED' : 'PASS', stage);
    setTimeout(() => app.exit(code), 600);
  }
  async function run() {
    server = spawn(python, ['-B', '-X', 'utf8', path.join(__dirname,'fixtures','ccr030','isolated.py'),mode], {
      stdio: ['pipe','pipe','ignore'], windowsHide: true,
    });
    const lines = createInterface({ input: server.stdout });
    let port, wire, token;
    async function start() {
      const capability = nonce();
      token = nonce();
      server.stdin.write(JSON.stringify({ token, capability }) + '\n');
      port = JSON.parse((await once(lines, 'line'))[0]).port;
      wire = createWire(port, token, capability, () => true);
    }
    await start();
    const windowOptions = {
      webPreferences: { preload: path.join(out, 'preload.js'), sandbox: true, contextIsolation: true,
        nodeIntegration: false, additionalArguments: ['--j4-main'] },
    };
    const win = new BrowserWindow(windowOptions);
    const reset = bindDecisionWindow(win, () => wire);
    const file = path.join(root, 'dist/index.html');
    await win.loadFile(file);
    const js = str => win.webContents.executeJavaScript(str);
    const check = async (test, timeout = 4500) => {
      const until = Date.now() + timeout;
      do {
        if (await test()) return;
        await sleep(45);
      } while (Date.now() < until);
      throw Error('deadline');
    };
    stage = 'secondary rejected';
    const other = new BrowserWindow({ ...windowOptions, show: false });
    await other.loadFile(file);
    const list = "window.copilotBridge.decisionMemory.list({selection:{meeting_ids:['mtg_a'],topic:''},view:'history'})";
    assert.equal(await other.webContents.executeJavaScript(list + '.then(()=>false,()=>true)'), true);
    other.destroy();
    win.show();
    win.focus();
    await check(() => win.isFocused());
    stage = 'session invalidation';
    const first = await js(list);
    await js("window.copilotBridge.decisionMemory.cancel({page_generation:'" + first.page_generation + "'})");
    assert.notEqual((await js(list)).page_generation, first.page_generation);
    let accepted = false, nativeCount = 0, deactivate = false, onActivation;
    const hook = win.hookWindowMessage.bind(win);
    win.hookWindowMessage = (id, callback) => {
      if (id === 0x001c) onActivation = callback;
      return hook(id, callback);
    };
    dialog.showMessageBoxSync = (parent, options) => {
      assert.equal(parent, win);
      assert.equal(options.defaultId, 0);
      assert.equal(options.cancelId, 0);
      nativeCount++;
      if (deactivate) {
        onActivation(Buffer.from([0]));
        onActivation(Buffer.from([1]));
      }
      return accepted ? 1 : 0;
    };
    async function api(suffix, method = 'GET') {
      const response = await fetch('http://127.0.0.1:' + port + '/api/v1/meetings' + suffix, {
        method, headers: { 'X-MC-Token': token },
      });
      assert(response.ok);
      return method === 'GET' ? response.json() : undefined;
    }
    async function mount(ids) {
      stage = 'mount ' + ids;
      const catalog = (await api('?limit=50&offset=0')).items;
      const [current,...prior] = [...ids].map(id => ({ ...catalog.find(m => m.id === 'mtg_' + id), offset: 0 }));
      const speeches = [];
      for (const m of [current, ...prior]) {
        const { items } = await api('/' + m.id + '/utterances');
        for (const r of items) speeches.push({ id: JSON.stringify(['speech',m.id,r.utterance_id]),
          meetingId: m.id, utteranceId: r.utterance_id, speaker: r.speaker_name, startedAt: m.started_at,
          startMs: r.start_ms, meetingTitle: m.title, text: r.text });
      }
      const snapshot = { scope: {current,prior,topic:prior.length ? '退款' : '', documents:[]}, speeches, baseline:[] };
      await js('window.mount(' + JSON.stringify(snapshot) + ',' + JSON.stringify(nonce()) + ')');
      await sleep(120);
    }
    async function click(text) {
      stage = 'click ' + text;
      await check(() => js("[...document.querySelectorAll('button')].some(b=>b.textContent==='" + text + "'&&!b.matches(':disabled') && (b.click(),true))"));
    }
    async function has(text) {
      stage = 'expect ' + text;
      await check(() => js("document.body.innerText.includes('" + text + "')"));
    }
    async function choose(fill = false) {
      stage = 'select evidence';
      await check(() => js("document.querySelector('select')?.options.length===2"));
      await js("(()=>{const el=document.querySelector('select');el.value='0';el.dispatchEvent(new Event('change',{bubbles:true}))})()");
      if (fill) await js("document.querySelectorAll('input').forEach((e,i)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,['退款','上限','新用户'][i]);e.dispatchEvent(new Event('input',{bubbles:true}))})");
    }
    async function panel(cleanup = false, preview = false) {
      stage += ' modal';
      let modal;
      await check(async () => {
        modal = win.getChildWindows()[0];
        if (!modal || !modal.isFocused()) return false;
        return modal.webContents.executeJavaScript("document.querySelectorAll('button').length>1");
      });
      const execute = str => modal.webContents.executeJavaScript(str);
      assert(await execute("!window.copilotBridge && document.activeElement.id==='cancel'"));
      if (cleanup) assert(await execute("!document.body.innerText.includes('100元')&&!document.body.innerText.includes('mtg_')"));
      if (preview) assert(await execute("!!document.querySelector('mark')"));
      await execute("setTimeout(()=>document.querySelectorAll('button')[1].click(),20);true");
      await check(() => modal.isDestroyed());
      await sleep(130);
    }
    await mount('a');
    if (mode === 'managed') {
      await has('已暂停新增确认');
      await has('历史确认仅反映当时的判断');
      assert(await js("!document.querySelector('select,input')"));
      await click('查阅生效决定');
      await has('第 1 版');
      await click('查看版本与证据');
      await has('回到原发言');
      for (const label of ['撤销本人确认','删除整条记忆']) {
        await click('查阅全部历史');
        await has('第 1 版');
        for (accepted of [false,true]) {
          await click(label);
          await panel();
          await has(accepted ? '已完成' : '已取消');
        }
      }
      await has('未找到');
      assert.equal((await js(list)).items.length,0);
      await mount('x');
      await click('查阅生效决定');
      await has('第 1 版');
      await win.loadFile(file);
      const result = js('window.copilotBridge.decisionMemory.openCleanup()');
      await panel(true);
      await panel(true);
      assert.equal(await result,'refresh');
      await mount('x');
      await click('查阅全部历史');
      await has('未找到');
      assert.equal(nativeCount,6);
      stage='managed pause, read, revoke/forget cancel + commit, isolated K8 forget (native dialog simulated)';
      return;
    }
    await choose(true);
    await click('确认决定');
    await panel(false, true);
    assert.equal(nativeCount, 1);
    await has('已取消');
    await has('未找到');
    accepted = true;
    deactivate = true;
    await click('确认决定');
    await panel(false, true);
    await has('已取消');
    await has('未找到');
    deactivate = false;
    await click('确认决定');
    await panel(false, true);
    await has('第 1 版');
    await click('查看版本与证据');
    await has('回到原发言');
    stage = 'restart';
    const old = await js(list);
    reset();
    server.stdin.write('restart\n');
    await start();
    assert(await js("window.copilotBridge.decisionMemory.detail({page_generation:'" + old.page_generation +
      "',decision_id:'" + old.items[0].decision_id + "'}).then(()=>false,()=>true)"));
    await mount('ba');
    await choose();
    await click('查阅生效决定');
    await click('查看版本与证据');
    await click('修订');
    await panel(false,true);
    await has('第 2 版');
    server.stdin.write('stale\n');
    await once(lines,'line');
    await mount('ba');
    await choose();
    await click('查阅全部历史');
    await click('查看版本与证据');
    await click('重新确认');
    await panel(false,true);
    await has('第 3 版');
    await mount('cab');
    await choose();
    await click('查阅生效决定');
    await click('查看版本与证据');
    await click('记录业务撤回');
    await panel(false,true);
    await has('未找到');
    await click('查阅全部历史');
    await has('第 4 版');
    await api('/mtg_b','DELETE');
    await mount('a');
    await click('查阅全部历史');
    await has('仅剩历史');
    stage = 'cleanup';
    await win.loadFile(file);
    const cleanup = js('window.copilotBridge.decisionMemory.openCleanup()').catch(()=>'error');
    await panel(true);
    await panel(true);
    assert.equal(await cleanup, 'refresh');
    assert.equal((await js(list)).items.length, 0);
    assert.equal(nativeCount, 8);
    stage = 'IPC, modal, synthetic confirmation/restart/revision/stale/reconfirmation/withdrawal/cascade/cleanup (native dialog simulated)';
  }
  app.whenReady().then(run).then(() => finish(0), e => {
    console.error(e.name, String(e.stack).split('\n').filter(s => s.includes('j4_desktop.cjs:')).join('\n'));
    finish(1);
  });
}
