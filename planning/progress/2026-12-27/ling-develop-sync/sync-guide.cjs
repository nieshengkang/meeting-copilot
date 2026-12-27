// Launch the compiled app against an isolated temporary profile and empty data directory.
// Provide LING_PY (backend Python) and Playwright. Run from the repository root.
const { _electron } = require('playwright');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const assert = require('node:assert/strict');
const production = true;
const root = process.cwd();
const frontend = path.join(root, 'frontend');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-ling-qa-'));
const profile = path.join(temp, 'profile');
const output = path.join(root, 'tmp', 'sync-guide-shots');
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
      await win.waitForTimeout(250);
      await win.screenshot({path:path.join(output,'electron-'+name+'.png')});
    };
    await visible('first-launch-welcome');
    assert.ok(await win.evaluate(()=>Boolean(window.copilotBridge)));
    assert.match(await id('bottom-status-bar').innerText(),/就绪|已连接/);
    assert.equal(await id('sidebar-command-palette').count(),0);
    const btn = name => win.getByRole('button',{name,exact:true});
    const press = key => win.keyboard.press(key);
    const openHelp = async () => {
      await press('F1');
      await visible('help-replay-tour-btn');
    };
    const fit = async name => {
      const b = await id(name).boundingBox();
      const size=await win.evaluate(()=>[innerWidth,innerHeight]);
      assert.ok(b && b.x>=-1 && b.y>=-1 && b.x+b.width<=size[0]+1 && b.y+b.height<=size[1]+1, name+' outside viewport '+JSON.stringify(b));
    };
    const runTour = async theme => {
      await openHelp();
      await fit('help-replay-tour-btn');
      await shot('help-'+theme);
      await id('help-replay-tour-btn').click();
      await visible('product-tour-modal');
      for (let n=1;n<=6;n++) {
        const title = await id('product-tour-title').innerText();
        await fit(n===6?'product-tour-finish-btn':'product-tour-next-btn');
        assert.match(await id('product-tour-modal').innerText(),/操作示例/);
        assert.equal(await id('product-tour-modal').locator('img[src*=".svg"]').count(),0);
        const overflow = await win.locator('[data-testid^=product-tour-image-]').evaluate(el =>
          [...el.querySelectorAll('*')].filter(x=>x.clientWidth>0 && (x.scrollWidth>x.clientWidth+2 || x.scrollHeight>x.clientHeight+3) && getComputedStyle(x).overflow!=='visible').map(x=>[x.tagName,x.scrollWidth-x.clientWidth,x.scrollHeight-x.clientHeight]));
        assert.deepEqual(overflow,[],title+' overflow');
        console.log(theme,n,title,'PASS');
        await shot(theme+'-'+n);
        if(n===1){
          await press('Control+k');await press('F1');
          assert.equal(await id('command-palette-dialog').count(),0);
          assert.equal(await id('help-center-modal').count(),0);
          await press('ArrowRight');
        }else if(n!==6)await id('product-tour-next-btn').click();
      }
      await id('product-tour-finish-btn').click();
      await id('product-tour-modal').waitFor({state:'hidden'});
    };
    await openHelp();
    await id('help-tab-privacy').click();
    await visible('help-send-scope-action-extraction');
    await btn('查看各项发送范围').click();
    await visible('settings-data-send-scope');
    await win.waitForTimeout(250);
    assert.equal(await id('product-tour-modal').count(),0);
    const atAnchor=async name=>{
      const box=await id(name).boundingBox();
      assert.ok(box && box.y>0 && box.y<350,name+' top='+box?.y);
    };
    await atAnchor('settings-data-send-scope');
    await openHelp();
    await id('help-tab-shortcuts').click();
    await shot('shortcuts');
    await btn('修改全局快捷键').click();
    await visible('global-shortcuts-card');
    await atAnchor('global-shortcuts-card');
    await id('nav-item-meeting').click();
    await press('Control+k');
    await id('command-palette-input').fill('产品介绍');
    await id('cmd-open-help').click();
    await id('help-open-welcome-btn').click();
    await id('first-launch-audio-btn').click();
    await visible('settings-panel-audio');
    console.log('PASS privacy, shortcuts, Ctrl+K search, welcome and audio settings');
    await id('nav-item-meeting').click();
    await runTour('light');
    await press('Control+k');
    await id('cmd-theme-dark').click();
    await app.evaluate(({BrowserWindow})=>{
      const w=BrowserWindow.getAllWindows().find(x=>x.webContents.getURL().includes('/dist/index.html'));
      w.setSize(960,640);
    });
    await win.waitForTimeout(300);
    console.log('narrow window',await win.evaluate(()=>[innerWidth,innerHeight]));
    await runTour('dark');
    assert.deepEqual(errors,[]);
    console.log('PASS both tours and visible controls');
  } catch(e) {
    const p=app.windows().find(p=>!p.isClosed() && p.url().includes('/dist/index.html'));
    if(p) await p.screenshot({path:path.join(output,'electron-debug.png')}).catch(()=>{});
    throw e;
  } finally {
    await app.close();
  }
}
run().catch(e=>{console.error(e.stack.slice(0,700));process.exitCode=1;});
