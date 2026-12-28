// @vitest-environment node
// Exercise main.ts lifecycle with synthetic Windows, no desktop process, profiles or network.
import { EventEmitter } from 'node:events';
import { createRequire } from 'node:module';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { IPC_CHANNELS, SPLASH_ACTION_CHANNEL, SPLASH_STATE_CHANNEL, type SplashStatePayload } from '../electron/types';

const root = path.resolve('synthetic-roaming');
const data = path.join(root, 'Meeting Copilot', 'data');
const ipc = Object.assign(new EventEmitter(), { handle: vi.fn(), removeHandler: vi.fn() });
const app = Object.assign(new EventEmitter(), {
  commandLine: { appendSwitch: vi.fn() }, setAppUserModelId: vi.fn(), setName: vi.fn(), setPath: vi.fn(),
  isPackaged: true, getVersion: () => '1.15.3', requestSingleInstanceLock: () => true, quit: vi.fn(),
  getPath: (key: string) => key === 'appData' ? root : path.join(root, 'Meeting Copilot'),
  whenReady: () => ({ then: (callback: () => Promise<void>) => { boot = callback; } }),
});
let boot: () => Promise<void>;
const prompt = vi.fn();
// main.ts lazily requires the CommonJS provider. A Vite import mock alone
// does not intercept that call in Node, which has no native Electron app.
const cjs = createRequire(import.meta.url);
const updaterPath = cjs.resolve('electron-updater');
const originalUpdater = cjs.cache[updaterPath];
const updaterStarted = vi.fn();
const windows: FakeWindow[] = [];
const states: SplashStatePayload[] = [];
let exists = true;
let official = true;
class FakeWindow extends EventEmitter {
  static getAllWindows() { return windows; }
  webContents = Object.assign(new EventEmitter(), {
    setWindowOpenHandler: vi.fn(),
    send(channel: string, payload: SplashStatePayload) {
      if (channel === SPLASH_STATE_CHANNEL) states.push(payload);
    },
  });
  visible = false;
  destroyed = false;
  constructor() { super(); windows.push(this); }
  setMenuBarVisibility() {}
  loadFile() { return Promise.resolve(); }
  show() { this.visible = true; }
  focus() {}
  isMinimized() { return false; }
  isVisible() { return this.visible; }
  isDestroyed() { return this.destroyed; }
  destroy() { this.destroyed = true; this.visible = false; this.emit('closed'); }
  altF4() {
    const event = { preventDefault: vi.fn() };
    this.emit('close', event);
    if (!event.preventDefault.mock.calls.length) this.destroy();
    return event.preventDefault;
  }
}

const backend = {
  state: 'starting', start: vi.fn(), restart: vi.fn(), onChange: vi.fn(),
  getConnectionInfo() { return { state: this.state }; },
};
const capture = vi.fn();
let settle: (state: 'ready' | 'error') => void;
function pending() {
  return new Promise(resolve => {
    settle = state => { backend.state = state; resolve({ state }); };
  });
}
vi.mock('electron', () => ({
  app, ipcMain: ipc, BrowserWindow: FakeWindow, dialog: { showMessageBoxSync: prompt },
  Menu: { setApplicationMenu: vi.fn(), buildFromTemplate: vi.fn() },
  globalShortcut: { unregisterAll: vi.fn(), register: vi.fn() },
  nativeImage: { createEmpty: vi.fn() }, nativeTheme: { shouldUseDarkColors: false },
  safeStorage: { isEncryptionAvailable: () => false }, screen: { getAllDisplays: () => [] },
  Tray: class extends EventEmitter { setToolTip() {} setContextMenu() {} isDestroyed() { return false; } },
}));
vi.mock('node:fs', async source => ({
  ...await source<typeof import('node:fs')>(),
  existsSync: (file: string) => exists && file === path.join(data, 'meeting_copilot.db'),
}));
vi.mock('../electron/windowPrefs', async source => ({
  ...await source<typeof import('../electron/windowPrefs')>(), loadDesktopPrefs: () => ({}),
}));
vi.mock('../electron/decisionMemoryRelease', async source => ({
  ...await source<typeof import('../electron/decisionMemoryRelease')>(),
  requested: () => official,
  prepareRelease: async () => ({ dataDir: data, executable: 'mock.exe', official: true, enabled: true }),
}));
vi.mock('../electron/backendManager', async source => ({
  ...await source<typeof import('../electron/backendManager')>(),
  BackendManager: class { constructor(options: object) { capture(options); return backend; } },
}));
vi.mock('../electron/updater', async source => ({
  ...await source<typeof import('../electron/updater')>(),
  AppUpdater: class { onStateChange() {} start() { updaterStarted(); } },
}));

beforeEach(() => {
  vi.resetModules();
  cjs.cache[updaterPath] = {
    id: updaterPath, filename: updaterPath, exports: { autoUpdater: {} }, loaded: true,
  } as NodeJS.Module;
  vi.useFakeTimers();
  vi.clearAllMocks();
  windows.length = states.length = 0;
  app.removeAllListeners();
  ipc.removeAllListeners();
  backend.state = 'starting';
  backend.start.mockImplementation(pending);
  backend.restart.mockImplementation(pending);
  exists = official = true;
  vi.stubGlobal('process', Object.create(process, {
    env: { value: { MC_LOG_FILE_ENABLED: 'false' } }, argv: { value: ['mock'] },
    resourcesPath: { value: root },
  }));
});
afterEach(() => {
  if (originalUpdater) cjs.cache[updaterPath] = originalUpdater;
  else delete cjs.cache[updaterPath];
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function launch(signal: 'paint' | 'load' | 'none' = 'paint') {
  await import('../electron/main');
  await boot();
  expect(updaterStarted).not.toHaveBeenCalled();
  const [splash, main] = windows;
  splash.webContents.emit('dom-ready');
  splash.emit('ready-to-show');
  if (signal === 'paint') main.emit('ready-to-show');
  if (signal === 'load') main.webContents.emit('did-finish-load');
  const action = (name: string) => ipc.emit(SPLASH_ACTION_CHANNEL, { sender: splash.webContents }, name);
  const restart = ipc.handle.mock.calls.find(([key]) => key === IPC_CHANNELS.RESTART_BACKEND)![1];
  return { splash, main, action, restart };
}

it.each([false, true])('Alt+F4 preserves visible migration splash and successful handoff, retry=%s', async retry => {
  const { splash, main, action } = await launch();
  expect(splash.altF4()).toHaveBeenCalledOnce();
  expect(prompt).toHaveBeenCalledOnce();
  expect(app.quit).not.toHaveBeenCalled();
  expect(splash.visible).toBe(true);
  if (retry) {
    settle('error');
    await vi.advanceTimersByTimeAsync(1000);
    expect(states.at(-1)?.mode).toBe('error');
    action('retry');
    expect(backend.restart).toHaveBeenCalledOnce();
    expect(splash.altF4()).toHaveBeenCalledOnce();
  }
  settle('ready');
  await vi.advanceTimersByTimeAsync(2000);
  expect(main.visible).toBe(true);
  expect(splash.destroyed).toBe(true);
  expect(updaterStarted).toHaveBeenCalledOnce();
  expect(states.at(-1)?.mode).toBe('ready');
  expect(app.quit).not.toHaveBeenCalled();
});

it('splash load failure bypasses the close guard and does not cancel handoff', async () => {
  const { splash, main } = await launch();
  splash.webContents.emit('did-fail-load', {}, -1, 'synthetic load failure');
  expect(splash.destroyed).toBe(true);
  settle('ready');
  await vi.advanceTimersByTimeAsync(2000);
  expect(main.visible).toBe(true);
  expect(prompt).not.toHaveBeenCalled();
  expect(app.quit).not.toHaveBeenCalled();
});

it('ordinary existing profile gets extended validation time and a slow notice, with normal quit', async () => {
  official = false;
  const { splash, main } = await launch();
  const options = capture.mock.calls[0][0];
  expect(options.readyTimeoutMs).toBeGreaterThan(30000);
  expect(options.candidate).toBeUndefined();
  await vi.advanceTimersByTimeAsync(4000);
  expect(states.at(-1)?.mode).toBe('slow');
  await vi.advanceTimersByTimeAsync(30000);
  expect(main.visible).toBe(false);
  expect(splash.altF4()).not.toHaveBeenCalled();
  expect(app.quit).toHaveBeenCalledOnce();
  expect(prompt).not.toHaveBeenCalled();
});

it.each(['enter-anyway', 'timeout'])('never reports ready on %s before a successful handshake', async reason => {
  if (reason === 'timeout') exists = official = false;
  const { action, main } = await launch();
  if (reason === 'timeout') {
    expect(capture.mock.calls[0][0].readyTimeoutMs).toBeUndefined();
    await vi.advanceTimersByTimeAsync(15000);
  } else {
    settle('error');
    await vi.advanceTimersByTimeAsync(1);
    action('enter-anyway');
  }
  await vi.advanceTimersByTimeAsync(500);
  expect(main.visible).toBe(true);
  expect(states.at(-1)?.status).toContain('服务未就绪');
  expect(states.some(s => s.mode === 'ready' || s.progress === 100 || s.status?.includes('握手成功'))).toBe(false);
});

it('serializes settings and splash restart while stop is pending, releases the gate after failure', async () => {
  const { restart, action } = await launch();
  settle('ready');
  await vi.advanceTimersByTimeAsync(1);
  const first = restart();
  expect(backend.state).toBe('ready');
  await expect(restart()).rejects.toThrow('正在启动或退出');
  action('retry');
  expect(backend.restart).toHaveBeenCalledOnce();
  settle('error');
  await first;
  action('retry');
  expect(backend.restart).toHaveBeenCalledTimes(2);
  await expect(restart()).rejects.toThrow('正在启动或退出');
  settle('ready');
  await vi.advanceTimersByTimeAsync(2000);
});

it.each(['load', 'none'] as const)('existing profile without native paint (%s) waits for validation then opens', async signal => {
  official = false;
  const { splash, main } = await launch(signal);
  const show = vi.spyOn(main, 'show');
  await vi.advanceTimersByTimeAsync(30000);
  expect(main.visible).toBe(false);
  settle('ready');
  await vi.advanceTimersByTimeAsync(signal === 'load' ? 600 : 3200);
  expect(main.visible).toBe(true);
  expect(splash.destroyed).toBe(true);
  main.emit('ready-to-show');
  await vi.advanceTimersByTimeAsync(3000);
  expect(show).toHaveBeenCalledOnce();
});
