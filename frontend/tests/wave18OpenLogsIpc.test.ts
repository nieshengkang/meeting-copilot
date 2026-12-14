// @vitest-environment node
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { IPC_CHANNELS } from '../electron/types';

const electronMocks = vi.hoisted(() => {
  const handlers = new Map<string, (...args: unknown[]) => unknown>();
  const openPath = vi.fn(async () => '');
  const ipcOn = vi.fn();

  class FakeBrowserWindow {
    webContents = { send: vi.fn(), on: vi.fn(), once: vi.fn() };
    isDestroyed = vi.fn(() => false);
    isVisible = vi.fn(() => false);
    loadFile = vi.fn();
    on = vi.fn();
    once = vi.fn();
    show = vi.fn();
    focus = vi.fn();
    setMenuBarVisibility = vi.fn();

    static getAllWindows = vi.fn(() => []);
  }

  return { handlers, openPath, ipcOn, FakeBrowserWindow };
});

vi.mock('electron', () => ({
  app: {
    commandLine: { appendSwitch: vi.fn() },
    setAppUserModelId: vi.fn(),
    setName: vi.fn(),
    setPath: vi.fn(),
    isPackaged: false,
    isReady: () => false,
    requestSingleInstanceLock: () => true,
    on: vi.fn(),
    // Never resolves: bootstrap() (backend spawn / windows) must not run in tests
    whenReady: () => ({ then: () => undefined }),
    getPath: vi.fn((name: string) => `/mock/${name}`),
    getVersion: () => '1.11.0',
    quit: vi.fn(),
  },
  BrowserWindow: electronMocks.FakeBrowserWindow,
  dialog: { showSaveDialog: vi.fn(), showOpenDialog: vi.fn(), showMessageBox: vi.fn() },
  globalShortcut: {
    register: vi.fn(),
    unregisterAll: vi.fn(),
    isRegistered: vi.fn(() => false),
  },
  ipcMain: {
    handle: (channel: string, handler: (...args: unknown[]) => unknown) => {
      electronMocks.handlers.set(channel, handler);
    },
    on: electronMocks.ipcOn,
  },
  Menu: { setApplicationMenu: vi.fn(), buildFromTemplate: vi.fn(() => ({ popup: vi.fn() })) },
  nativeImage: { createFromPath: vi.fn(() => ({})), createEmpty: vi.fn(() => ({})) },
  nativeTheme: { shouldUseDarkColors: false },
  Notification: class {
    static isSupported() {
      return false;
    }
    show() {}
    on() {}
  },
  safeStorage: { isEncryptionAvailable: () => true },
  screen: { getPrimaryDisplay: vi.fn(), getAllDisplays: vi.fn(() => []) },
  session: { defaultSession: {} },
  shell: { openPath: electronMocks.openPath, openExternal: vi.fn() },
  Tray: class {
    setToolTip() {}
    setContextMenu() {}
    on() {}
    destroy() {}
    isDestroyed() {
      return false;
    }
  },
}));

type OpenLogsHandler = () => Promise<{ opened: boolean; path: string; error?: string }>;

describe('main process — OPEN_LOGS_DIRECTORY IPC (M18-FE-001)', () => {
  let openLogsDirectory: (logsDir?: string) => Promise<{
    opened: boolean;
    path: string;
    error?: string;
  }>;
  let ipcHandler: OpenLogsHandler;
  let tmpDir: string;

  beforeAll(async () => {
    const mainModule = await import('../electron/main');
    openLogsDirectory = mainModule.openLogsDirectory;
    mainModule.registerIpcHandlers();
    const registered = electronMocks.handlers.get(IPC_CHANNELS.OPEN_LOGS_DIRECTORY);
    expect(registered).toBeTypeOf('function');
    ipcHandler = registered as OpenLogsHandler;
  });

  beforeEach(() => {
    vi.clearAllMocks();
    electronMocks.openPath.mockResolvedValue('');
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-open-logs-'));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('creates and opens the real logs directory (not the data directory)', async () => {
    const logsDir = path.join(tmpDir, 'logs');
    const result = await openLogsDirectory(logsDir);

    expect(result).toEqual({ opened: true, path: logsDir });
    expect(fs.statSync(logsDir).isDirectory()).toBe(true);
    expect(electronMocks.openPath).toHaveBeenCalledTimes(1);
    expect(electronMocks.openPath).toHaveBeenCalledWith(logsDir);
  });

  it('reports a readable error when the OS refuses to open the folder', async () => {
    electronMocks.openPath.mockResolvedValue('Failed to open path');
    const logsDir = path.join(tmpDir, 'logs');

    const result = await openLogsDirectory(logsDir);

    expect(result.opened).toBe(false);
    expect(result.path).toBe(logsDir);
    expect(result.error).toBe('Failed to open path');
  });

  it('reports a readable error when shell.openPath throws', async () => {
    electronMocks.openPath.mockRejectedValue(new Error('EACCES'));
    const logsDir = path.join(tmpDir, 'logs');

    const result = await openLogsDirectory(logsDir);

    expect(result.opened).toBe(false);
    expect(result.error).toBe('EACCES');
  });

  it('fails closed without touching the OS when the log directory is not initialized', async () => {
    const result = await openLogsDirectory('');

    expect(result.opened).toBe(false);
    expect(result.path).toBe('');
    expect(result.error).toBe('日志目录尚未初始化');
    expect(electronMocks.openPath).not.toHaveBeenCalled();
  });

  it('registers the IPC handler used by the settings page bridge', async () => {
    // bootstrap() never runs in unit tests, so dataDir is still empty here
    const result = await ipcHandler();
    expect(result.opened).toBe(false);
    expect(electronMocks.openPath).not.toHaveBeenCalled();
  });
});
