// Launch the compiled app against an isolated temporary profile and empty data directory.
// Provide LING_PY (backend Python) and Playwright. Run from the repository root.
const { _electron } = require('playwright');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const assert = require('node:assert/strict');
const production = process.argv.includes('--production-readiness');
const root = process.cwd();
const frontend = path.join(root, 'frontend');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-ling-qa-'));
const profile = path.join(temp, 'profile');
const output = path.join(root, 'tmp', 'sync-shots');
const env = { ...process.env };
for (const k of Object.keys(env)) {
  if (/^(MC_|ELECTRON_|PYTHONPATH$)/i.test(k)) delete env[k];
}
assert.ok(fs.existsSync(env.LING_PY), 'Set LING_PY to backend Python.');
for (const dir of [profile, output]) fs.mkdirSync(dir, {recursive: true});
Object.assign(env, {
  MC_RUNTIME_PROFILE: production ? 'production' : 'development', MC_REAL_AUDIO_CAPTURE: '0', MC_LOG_FILE_ENABLED: '0',
  MC_DATA_DIR: path.join(temp, 'data'), MC_PYTHON_BIN: env.LING_PY,
  MC_BACKEND_CWD: path.join(root, 'backend'), PYTHONUTF8: '1'
});
async function run() {
  const app = await _electron.launch({
    executablePath: path.join(frontend, 'node_modules/electron/dist/electron.exe'),
    args: ['--user-data-dir=' + profile, '--disable-gpu', frontend],
    cwd: frontend, env, timeout: 30000
  });
  const errors = [];
  try {
    assert.equal(path.resolve(await app.evaluate(({app})=>app.getPath('userData'))).toLowerCase(),profile.toLowerCase());
    let win;
    const end = Date.now() + 60000;
    while (Date.now() < end) {
      win = app.windows().find(p=>!p.isClosed() && p.url().includes('/dist/index.html'));
      if (win) break;
      await new Promise(r=>setTimeout(r, 250));
    }
    assert.ok(win, 'Desktop did not reach the bundled renderer.');
    win.setDefaultTimeout(10000);
    win.on('pageerror',e=>errors.push(e.name));
    const id = name=>win.getByTestId(name);
    const visible = name=>id(name).waitFor({state:'visible'});
    const shot = async name=>{
      await win.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()));});
      await win.waitForTimeout(500);
      await win.screenshot({path:path.join(output,'electron-'+name+'.png')});
    };
    await visible('first-launch-welcome');
    assert.ok(await win.evaluate(()=>Boolean(window.copilotBridge)));
    assert.match(await id('bottom-status-bar').innerText(),/就绪|已连接/);
    assert.equal(await id('sidebar-command-palette').count(),0);
    await visible('command-palette-trigger');
    assert.doesNotMatch(await id('command-palette-trigger').innerText(), /Ctrl/);
    await win.keyboard.press('Control+k');
    assert.equal(await id('command-palette-dialog').count(),0);
    await id('command-palette-trigger').click();
    await visible('command-palette-dialog');
    await win.keyboard.press('Escape');
    await id('command-palette-dialog').waitFor({state:'hidden'});
    await shot(production ? 'production-welcome' : 'welcome');
    console.log('PASS isolated profile, bundled main, preload, Python ready and first launch');
    if (production) {
      assert.equal(await id('onboarding-demo-btn').count(), 0);
      await id('onboarding-later-btn').click();
      await visible('meeting-start-readiness-banner');
      assert.ok(await id('meeting-start-btn').isDisabled());
      assert.equal(await id('readiness-try-demo-btn').count(), 0);
      await shot('production-desk');
      await id('meeting-readiness-goto-settings-btn').click();
      await visible('settings-page');
      assert.deepEqual(errors, []);
      console.log('PASS production profile with capture disabled, no demo shortcut, start blocked, settings reachable');
      return;
    }
    await id('onboarding-demo-btn').click();
    await visible('meeting-top-bar');
    await shot('desk');
    for(const [tab,locator] of Object.entries({
      knowledge:'kb-page',history:'history-page',usage:'usage-overview-page',settings:'settings-page',meeting:'meeting-top-bar'
    })){
      await id('nav-item-'+tab).click();
      await visible(locator);
      assert.equal(await id('nav-item-'+tab).getAttribute('aria-current'),'page');
      assert.equal(await id('history-sidebar-mode-review').count(),0);
    }
    console.log('PASS five workspaces, no review entry in default build');
    await id('meeting-start-btn').click();
    await visible('privacy-consent-modal');
    assert.match(await id('privacy-consent-modal').innerText(), /本地模拟/);
    await id('confirm-privacy-consent').click();
    const state = async value=>win.waitForFunction(s=>document.querySelector('[data-testid=meeting-state-value]')?.textContent.trim()===s, value, {timeout:12000});
    await state('listening');
    console.log('PASS test profile only, privacy confirmation, mock start');
    try {
      await id('meeting-pause-resume-btn').click();
      await state('paused');
      await id('nav-item-knowledge').click();
      await visible('global-recording-pill');
      await id('global-recording-pill').click();
      await state('paused');
      await id('meeting-pause-resume-btn').click();
      await state('listening');
      await id('meeting-stop-btn').click();
      await id('cancel-stop-meeting-btn').click();
      await state('listening');
      console.log('PASS pause, cross-page pill, return, resume, cancel stop');
      await id('meeting-floating-btn').click();
      const until=Date.now()+8000;
      let floating;
      while (Date.now()<until) {
        floating=app.windows().find(p=>!p.isClosed()&&p.url().includes('window=floating'));
        if (floating) break;
        await new Promise(r=>setTimeout(r,200));
      }
      assert.ok(floating,'No floating window');
      floating.setDefaultTimeout(7000);
      await floating.getByTestId('floating-collapse-btn').click();
      await floating.getByTestId('floating-expand-btn').click();
      await floating.getByTestId('floating-back-to-main-btn').click();
      console.log('PASS native floating window, collapse, expand and return');
    } finally {
      if (await id('global-recording-pill').isVisible()) await id('global-recording-pill').click();
      if (!await id('confirm-stop-meeting-btn').isVisible()) await id('meeting-stop-btn').click();
      await id('confirm-stop-meeting-btn').click();
      await visible('first-launch-welcome');
      await state('idle');
      await id('onboarding-later-btn').click();
      await visible('meeting-start-btn');
      console.log('PASS confirmed stop');
    }
    await win.keyboard.press('Control+k');
    await visible('command-palette-dialog');
    await id('cmd-theme-dark').click();
    await win.waitForFunction(()=>document.documentElement.classList.contains('dark') || document.documentElement.dataset.theme==='dark');
    assert.equal(await id('app-sidebar').getAttribute('data-collapsed'),'true');
    await id('sidebar-collapse-toggle').click();
    assert.equal(await id('app-sidebar').getAttribute('data-collapsed'),'false');
    await id('sidebar-collapse-toggle').click();
    assert.equal(await id('app-sidebar').getAttribute('data-collapsed'),'true');
    await win.keyboard.press('F1');
    await visible('help-center-modal');
    await shot('help');
    await win.keyboard.press('Escape');
    await id('engine-diagnostic-trigger').click();
    await visible('engine-diagnostic-popover');
    assert.deepEqual(errors,[]);
    console.log('PASS Ctrl+K, dark mode, sidebar collapse, F1, diagnostics, no page errors');
  } catch(e) {
    const p=app.windows().find(p=>!p.isClosed() && p.url().includes('/dist/index.html'));
    if(p) await p.screenshot({path:path.join(output,'electron-debug.png')}).catch(()=>{});
    throw e;
  } finally {
    await app.close();
  }
}
run().catch(e=>{console.error(e.message.slice(0,450));process.exitCode=1;});
