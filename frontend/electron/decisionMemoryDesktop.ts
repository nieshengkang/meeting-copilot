import { app, ipcMain, type BrowserWindow, type IpcMainInvokeEvent } from 'electron';
import { existsSync, lstatSync, mkdirSync, realpathSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { DecisionHost } from './decisionMemoryHost';
import { DecisionDialogs } from './decisionMemoryDialog';
import type { DecisionMemory } from './decisionMemoryTypes';
import type { Wire } from './decisionMemoryWire';

export function localOnly(dir: string) {
  const resolved = path.resolve(dir);
  if (!/^[a-z]:\\/i.test(resolved)) throw Error('J4 isolated directory required');
  for (let item = resolved; item !== path.dirname(item); item = path.dirname(item)) {
    if (!existsSync(item)) continue;
    if (lstatSync(item).isSymbolicLink() || realpathSync.native(item).toLowerCase() !== item.toLowerCase()) {
      throw Error('J4 directory alias rejected');
    }
  }
  return resolved;
}

export function isolate() {
  if (process.platform !== 'win32' || process.arch !== 'x64' ||
    ['MC_BACKEND_URL', 'MC_AUTH_TOKEN', 'MC_BACKEND_CWD', 'MC_PYTHON_BIN', 'MC_RENDERER_URL', 'MC_DATA_DIR']
      .some(k => process.env[k] !== undefined) ||
    process.argv.some(arg => /^--(user-data-dir|disk-cache-dir|remote-debugging|inspect)/i.test(arg))) {
    throw Error('J4 managed launch required');
  }
  const root = localOnly(path.join(app.getPath('appData'), 'Meeting Copilot J4'));
  const profile = localOnly(path.join(root, 'profile'));
  const cache = localOnly(path.join(root, 'cache'));
  const dataDir = localOnly(path.join(root, 'j4-candidate'));
  const executable = localOnly(path.join(__dirname, '..', 'backend', 'meeting-copilot-backend.exe'));
  for (const name of ['meeting_copilot.db', 'meeting_copilot.db-wal', 'meeting_copilot.db-shm']) {
    const file = localOnly(path.join(dataDir, name));
    if (existsSync(file) && lstatSync(file).nlink !== 1) throw Error('J4 database alias rejected');
  }
  if (!existsSync(path.join(dataDir, 'meeting_copilot.db')) || !lstatSync(executable).isFile()) {
    throw Error('J4 candidate requires offline initialization');
  }
  for (const dir of [profile, cache]) mkdirSync(dir, { recursive: true });
  app.setName('Meeting Copilot J4');
  app.setPath('userData', profile);
  app.setPath('sessionData', cache);
  return { dataDir, executable, enabled: process.argv.includes('--enable-j4') };
}

export function accepts(event: IpcMainInvokeEvent, win: BrowserWindow, url: string) {
  return !win.isDestroyed() && event.sender === win.webContents && event.senderFrame === win.webContents.mainFrame &&
    event.senderFrame.url === url && win.webContents.getURL() === url;
}

export function bindDecisionWindow(win: BrowserWindow, current: () => Wire | undefined) {
  const url = pathToFileURL(path.resolve(__dirname, '..', 'dist', 'index.html')).href;
  let active: DecisionHost | undefined;
  let connection: Wire | undefined;
  let navigation = 0;
  function reset() {
    navigation++;
    active?.reset();
    active = connection = undefined;
  }
  const methods: (keyof DecisionMemory)[] = ['list', 'detail', 'requestChange', 'cancel', 'checkResult', 'openCleanup'];
  for (const method of methods) {
    ipcMain.handle('j4:' + method, async (event, input) => {
      try {
        const wire = current();
        if (!wire || !accepts(event, win, url) || (method !== 'cancel' && !win.isFocused())) throw Error();
        if (connection !== wire) reset();
        const generation = navigation;
        const live = () => generation === navigation && current() === wire && accepts(event, win, url);
        connection = wire;
        active ??= new DecisionHost(wire, new DecisionDialogs(win), live);
        if (method === 'openCleanup' && input !== undefined) throw Error();
        const value = await active[method](input as never);
        if (live()) return { ok: true, value };
      } catch { /* Never forward process exceptions. */ }
      return { ok: false };
    });
  }
  win.webContents.on('did-start-navigation', (_e, _url, _same, main) => { if (main) reset(); });
  win.webContents.on('render-process-gone', reset);
  win.webContents.on('will-navigate', event => { event.preventDefault(); reset(); });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.on('hide', reset);
  win.once('closed', () => {
    reset();
    for (const method of methods) ipcMain.removeHandler('j4:' + method);
  });
  return reset;
}
