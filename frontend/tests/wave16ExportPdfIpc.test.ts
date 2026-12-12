// @vitest-environment node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { beforeAll, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';
import { IPC_CHANNELS } from '../electron/types';

const electronMocks = vi.hoisted(() => {
  const handlers = new Map<string, (...args: unknown[]) => unknown>();
  const printToPDF = vi.fn();
  const loadFile = vi.fn();
  const destroy = vi.fn();
  const isDestroyed = vi.fn(() => false);
  const setWindowOpenHandler = vi.fn();
  const webContentsOn = vi.fn();
  const showSaveDialog = vi.fn();
  const getPath = vi.fn((name: string) => `/mock/${name}`);
  const windowOptions: unknown[] = [];

  class FakeBrowserWindow {
    webContents = { printToPDF, setWindowOpenHandler, on: webContentsOn };
    loadFile = loadFile;
    destroy = destroy;
    isDestroyed = isDestroyed;

    constructor(options: unknown) {
      windowOptions.push(options);
    }

    static getAllWindows = vi.fn(() => []);
  }

  return {
    handlers,
    printToPDF,
    loadFile,
    destroy,
    isDestroyed,
    setWindowOpenHandler,
    webContentsOn,
    showSaveDialog,
    getPath,
    windowOptions,
    FakeBrowserWindow,
  };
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
    getPath: electronMocks.getPath,
    getVersion: () => '1.9.0',
    quit: vi.fn(),
  },
  BrowserWindow: electronMocks.FakeBrowserWindow,
  dialog: { showSaveDialog: electronMocks.showSaveDialog },
  globalShortcut: {
    register: vi.fn(),
    unregisterAll: vi.fn(),
    isRegistered: vi.fn(() => false),
  },
  ipcMain: {
    handle: (channel: string, handler: (...args: unknown[]) => unknown) => {
      electronMocks.handlers.set(channel, handler);
    },
    on: vi.fn(),
  },
  Menu: { setApplicationMenu: vi.fn(), buildFromTemplate: vi.fn(() => ({ popup: vi.fn() })) },
  nativeImage: { createFromPath: vi.fn(() => ({})) },
  nativeTheme: { shouldUseDarkColors: false },
  Notification: class {
    show() {}
  },
  safeStorage: { isEncryptionAvailable: () => true },
  screen: { getPrimaryDisplay: vi.fn() },
  session: { defaultSession: {} },
  shell: { openExternal: vi.fn() },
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

type ExportPdfHandler = (event: unknown, req: unknown) => Promise<unknown>;

const HTML = '<!doctype html><html><body><h1>会议纪要：会员积分V3评审</h1></body></html>';

describe('main process — EXPORT_SUMMARY_PDF IPC (M16-FE-001)', () => {
  let exportPdfHandler: ExportPdfHandler;
  let writeFileSpy: MockInstance<typeof fs.promises.writeFile>;
  let rmSpy: MockInstance<typeof fs.promises.rm>;

  beforeAll(async () => {
    const mainModule = await import('../electron/main');
    mainModule.registerIpcHandlers();
    const registered = electronMocks.handlers.get(IPC_CHANNELS.EXPORT_SUMMARY_PDF);
    expect(registered).toBeTypeOf('function');
    exportPdfHandler = registered as ExportPdfHandler;
  });

  beforeEach(() => {
    // Hoisted electron mocks are not covered by the global `clearMocks` config
    vi.clearAllMocks();
    electronMocks.windowOptions.length = 0;
    electronMocks.printToPDF.mockResolvedValue(Buffer.from('%PDF-1.4 mock'));
    electronMocks.loadFile.mockResolvedValue(undefined);
    electronMocks.isDestroyed.mockReturnValue(false);
    electronMocks.showSaveDialog.mockResolvedValue({
      canceled: false,
      filePath: '/mock/documents/会员积分V3评审-纪要.pdf',
    });
    writeFileSpy = vi.spyOn(fs.promises, 'writeFile').mockResolvedValue(undefined);
    rmSpy = vi.spyOn(fs.promises, 'rm').mockResolvedValue(undefined);
  });

  it('prints the exported HTML to PDF in a hardened hidden window and deletes the temp file', async () => {
    const result = await exportPdfHandler(null, {
      html: HTML,
      suggestedFilename: '会员积分V3评审-纪要.pdf',
    });

    expect(result).toEqual({ canceled: false, filePath: '/mock/documents/会员积分V3评审-纪要.pdf' });
    expect(electronMocks.showSaveDialog).toHaveBeenCalledTimes(1);
    const dialogOptions = electronMocks.showSaveDialog.mock.calls[0][0] as {
      defaultPath: string;
      filters: Array<{ extensions: string[] }>;
    };
    expect(dialogOptions.defaultPath).toBe(
      path.join('/mock/documents', '会员积分V3评审-纪要.pdf'),
    );
    expect(dialogOptions.filters[0].extensions).toEqual(['pdf']);

    expect(writeFileSpy).toHaveBeenCalledTimes(2);
    const tempPath = String(writeFileSpy.mock.calls[0][0]);
    expect(tempPath.startsWith(path.join('/mock/temp', 'meeting-copilot-summary-'))).toBe(true);
    expect(tempPath.endsWith('.html')).toBe(true);
    expect(writeFileSpy.mock.calls[0][1]).toBe(HTML);
    expect(writeFileSpy.mock.calls[0][2]).toEqual({ encoding: 'utf-8', mode: 0o600 });

    expect(electronMocks.loadFile).toHaveBeenCalledWith(tempPath);
    expect(electronMocks.printToPDF).toHaveBeenCalledTimes(1);
    expect(electronMocks.printToPDF.mock.calls[0][0]).toMatchObject({
      printBackground: true,
      pageSize: 'A4',
    });
    expect(writeFileSpy.mock.calls[1][0]).toBe('/mock/documents/会员积分V3评审-纪要.pdf');
    expect(writeFileSpy.mock.calls[1][1]).toEqual(Buffer.from('%PDF-1.4 mock'));

    // Hardened hidden print window: no scripts, sandboxed, isolated, navigation denied
    const windowOption = electronMocks.windowOptions[0] as {
      show: boolean;
      webPreferences: Record<string, unknown>;
    };
    expect(windowOption.show).toBe(false);
    expect(windowOption.webPreferences).toMatchObject({
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      javascript: false,
      webviewTag: false,
    });
    expect(electronMocks.setWindowOpenHandler).toHaveBeenCalledTimes(1);
    expect(electronMocks.webContentsOn).toHaveBeenCalledWith(
      'will-navigate',
      expect.any(Function),
    );

    // Temp HTML (contains meeting content) is always removed, window always destroyed
    expect(electronMocks.destroy).toHaveBeenCalledTimes(1);
    expect(rmSpy).toHaveBeenCalledWith(tempPath, { force: true });
  });

  it('returns canceled without touching the filesystem when the Save dialog is dismissed', async () => {
    electronMocks.showSaveDialog.mockResolvedValue({ canceled: true, filePath: '' });

    const result = await exportPdfHandler(null, { html: HTML, suggestedFilename: '纪要.pdf' });

    expect(result).toEqual({ canceled: true });
    expect(writeFileSpy).not.toHaveBeenCalled();
    expect(rmSpy).not.toHaveBeenCalled();
    expect(electronMocks.printToPDF).not.toHaveBeenCalled();
  });

  it('still deletes the temp file and destroys the window when printing fails', async () => {
    electronMocks.printToPDF.mockRejectedValue(new Error('print failed'));

    await expect(
      exportPdfHandler(null, { html: HTML, suggestedFilename: '纪要.pdf' }),
    ).rejects.toThrow('print failed');

    const tempPath = String(writeFileSpy.mock.calls[0][0]);
    expect(rmSpy).toHaveBeenCalledWith(tempPath, { force: true });
    expect(electronMocks.destroy).toHaveBeenCalledTimes(1);
    expect(writeFileSpy).toHaveBeenCalledTimes(1);
  });

  it('still deletes the temp file when writing the temp HTML fails', async () => {
    writeFileSpy.mockRejectedValueOnce(new Error('disk full'));

    await expect(
      exportPdfHandler(null, { html: HTML, suggestedFilename: '纪要.pdf' }),
    ).rejects.toThrow('disk full');

    expect(rmSpy).toHaveBeenCalledTimes(1);
    expect(electronMocks.printToPDF).not.toHaveBeenCalled();
  });

  it('rejects empty or oversized HTML before opening the Save dialog', async () => {
    await expect(
      exportPdfHandler(null, { html: '   ', suggestedFilename: '纪要.pdf' }),
    ).rejects.toThrow('导出内容为空，无法生成 PDF');

    await expect(
      exportPdfHandler(null, { html: 'x'.repeat(8 * 1024 * 1024 + 1), suggestedFilename: '纪要.pdf' }),
    ).rejects.toThrow('纪要内容过长');

    expect(electronMocks.showSaveDialog).not.toHaveBeenCalled();
    expect(writeFileSpy).not.toHaveBeenCalled();
  });

  it('sanitizes the suggested filename and enforces the .pdf extension on the chosen path', async () => {
    electronMocks.showSaveDialog.mockResolvedValue({
      canceled: false,
      filePath: '/mock/documents/纪要',
    });

    const result = await exportPdfHandler(null, {
      html: HTML,
      suggestedFilename: '../../evil/报告?:*.pdf',
    });

    const dialogOptions = electronMocks.showSaveDialog.mock.calls[0][0] as { defaultPath: string };
    expect(path.dirname(dialogOptions.defaultPath)).toBe(path.join('/mock', 'documents'));
    const base = path.basename(dialogOptions.defaultPath);
    expect(base).not.toMatch(/[\\/:*?"<>|]/);
    expect(base.endsWith('.pdf')).toBe(true);

    expect(result).toEqual({ canceled: false, filePath: '/mock/documents/纪要.pdf' });
  });
});
