// Use the project Electron runtime with an isolated profile and a hidden window.
// Load the actual file:// assets without running the installer or desktop main.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');

if (!process.versions.electron) {
  const { spawnSync } = require('node:child_process');
  const runtime = require('../frontend/node_modules/electron');
  const parent = fs.realpathSync(os.tmpdir());
  const tmp = fs.mkdtempSync(path.join(parent, 'mc115-ui-'));
  const target = fs.realpathSync(process.argv[2]);
  const child = spawnSync(runtime, [__filename, target, '--user-data-dir=' + tmp], {
    windowsHide: true, timeout: 80000, stdio: 'inherit',
    env: { ...process.env, APPDATA: tmp, LOCALAPPDATA: tmp, TEST_PROFILE: tmp },
  });
  const finished = fs.existsSync(path.join(tmp, 'passed'));
  if (path.dirname(tmp) === parent && fs.realpathSync(tmp) === tmp) {
    fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 4 });
  }
  assert.equal(child.status, 0);
  assert.ok(finished, 'Electron exited before all checks completed');
} else {
  const { app, BrowserWindow, ipcMain, session } = require('electron');
  const target = process.argv[2];
  const profile = process.env.TEST_PROFILE;
  assert(profile && profile === process.env.APPDATA);
  app.setPath('userData', profile);
  app.setPath('sessionData', profile);
  app.disableHardwareAcceleration();
  app.on('window-all-closed', () => {});
  const timer = setTimeout(() => app.exit(2), 65000);
  app.whenReady().then(async () => {
    const assets = fs.readdirSync(path.join(target, 'dist/assets'));
    const worker = assets.find(n => /^engine\.worker-[\w-]+\.js$/.test(n));
    assert.ok(worker);
    const calls = [];
    session.defaultSession.webRequest.onBeforeRequest((details, cb) => {
      const local = details.url.startsWith('file:') || details.url.startsWith('data:');
      if (!local) calls.push(new URL(details.url).protocol);
      cb({ cancel: !local });
    });
    // No live backend or desktop credentials in this fixture.
    ipcMain.handle('copilot:get-app-version', () => '1.15.2');
    ipcMain.handle('copilot:get-backend-connection', () => ({ state: 'error' }));
    ipcMain.handle('copilot:get-app-status', () => ({ state: 'error' }));
    ipcMain.handle('copilot:get-floating-window-state', () => ({ visible: false }));
    ipcMain.handle('copilot:set-title-bar-theme', () => {});
    ipcMain.handle('copilot:update-meeting-tray-state', () => {});
    for (const [preload, flag, expected] of [
      ['preload', true, false], ['decisionMemoryPreload', false, false], ['decisionMemoryPreload', true, true],
    ]) {
      const win = new BrowserWindow({ show: false, webPreferences: {
        sandbox: true, nodeIntegration: false, contextIsolation: true,
        preload: path.join(target, 'dist-electron', preload + '.js'),
        additionalArguments: flag ? ['--j4-main'] : [],
      } });
      await win.loadFile(path.join(target, 'dist/index.html'));
      const result = await win.webContents.executeJavaScript(`
        (async () => {
          const bridge = window.copilotBridge;
          const report = await new Promise((resolve, reject) => {
            const worker = new Worker(new URL('./assets/${worker}', location.href), {type:'module'});
            worker.onerror = e => reject(Error(e.message || 'Worker unavailable'));
            worker.onmessage = e => { worker.terminate(); resolve(e.data); };
            worker.postMessage({scope:{current:{id:'test'},prior:[],documents:[],topic:'退款'},
              speeches:[{id:'s',meetingId:'test',meetingTitle:'合成',utteranceId:'u',
                speaker:'合成',startMs:5,startedAt:'2026-01-01T11:00:00Z',text:'决定退款上限为100元。'}],
              baseline:[]});
          });
          return [typeof bridge.getAppVersion, !!bridge.decisionMemory,
            typeof window.require, report.decisions.timeline[0].sourceIds.includes('s')];
        })()
      `);
      assert.deepEqual(result, ['function', expected, 'undefined', true]);
      win.destroy();
    }
    assert.deepEqual(calls, []);
    fs.writeFileSync(path.join(profile, 'passed'), 'ok');
    console.log('PASS Electron sandbox file:// worker evidence, three preload cases, no network');
    clearTimeout(timer);
    app.exit(0);
  }).catch(err => { console.error(err); app.exit(1); });
}
