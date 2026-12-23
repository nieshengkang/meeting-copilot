// @vitest-environment node
// M21-FE-002 — 托盘结束会议与退出清理（主进程退出状态机）
// 覆盖：退出意图 / 正在清理 / 已清理 三态；取消不停止；确认后 stop 只一次 → 等 ended → 才 backend.stop → app.quit；
// 空闲退出也 stop 一次；重复退出与 before-quit 重入不死循环；异常/超时/后端已退出有明确处理。
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { BackendManager } from '../electron/backendManager';

const electronMocks = vi.hoisted(() => {
  const listeners = new Map<string, Array<(...args: unknown[]) => unknown>>();
  const appOn = vi.fn((event: string, callback: (...args: unknown[]) => unknown) => {
    const current = listeners.get(event) ?? [];
    current.push(callback);
    listeners.set(event, current);
  });
  const showMessageBox = vi.fn();
  const appQuit = vi.fn();

  class FakeBrowserWindow {
    static getAllWindows = vi.fn(() => []);
  }

  return { listeners, appOn, showMessageBox, appQuit, FakeBrowserWindow };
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
    on: electronMocks.appOn,
    whenReady: () => ({ then: () => undefined }),
    getPath: vi.fn((name: string) => `/mock/${name}`),
    getVersion: () => '1.12.2',
    quit: electronMocks.appQuit,
  },
  BrowserWindow: electronMocks.FakeBrowserWindow,
  dialog: { showMessageBox: electronMocks.showMessageBox },
  globalShortcut: {
    register: vi.fn(),
    unregisterAll: vi.fn(),
    isRegistered: vi.fn(() => false),
  },
  ipcMain: { handle: vi.fn(), on: vi.fn() },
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
  shell: { openPath: vi.fn(), openExternal: vi.fn() },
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

type MainModule = typeof import('../electron/main');

let mainModule: MainModule;

function beforeQuitHandler(): (event: { preventDefault: () => void }) => void {
  const handlers = electronMocks.listeners.get('before-quit') ?? [];
  expect(handlers.length).toBeGreaterThan(0);
  return handlers[handlers.length - 1] as (event: { preventDefault: () => void }) => void;
}

function makeBackend(stopImpl: () => Promise<void> = async () => {}) {
  return {
    stop: vi.fn(stopImpl),
    getChildPid: vi.fn(() => 43210),
    getListeningPort: vi.fn(() => 55123),
  };
}

function installWindow(executeJavaScript: ReturnType<typeof vi.fn>) {
  mainModule.__setMainWindowForTest({
    isDestroyed: () => false,
    isVisible: () => true,
    webContents: { executeJavaScript },
  });
}

async function flushMicrotasks(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe('M21-FE-002 主进程退出状态机', () => {
  beforeAll(async () => {
    mainModule = await import('../electron/main');
  });

  beforeEach(() => {
    vi.clearAllMocks();
    mainModule.__resetAppQuitStateForTest();
    mainModule.__setBackendManagerForTest(null);
    mainModule.__setMainWindowForTest(null);
    mainModule.__setMeetingTrayStateForTest({ state: 'idle', elapsedLabel: '00:00', hasError: false });
  });

  it.each(['listening', 'paused'] as const)(
    'AC-1 %s 取消退出：不 stop、不 backend.stop、不改状态',
    async (state) => {
      electronMocks.showMessageBox.mockResolvedValue({ response: 0 });
      const backend = makeBackend();
      const executeJavaScript = vi.fn(async () => 'done');
      installWindow(executeJavaScript);
      mainModule.__setBackendManagerForTest(backend);
      mainModule.__setMeetingTrayStateForTest({ state, elapsedLabel: '00:10', hasError: false });

      await mainModule.requestAppQuit();

      expect(electronMocks.showMessageBox).toHaveBeenCalledTimes(1);
      expect(executeJavaScript).not.toHaveBeenCalled();
      expect(backend.stop).not.toHaveBeenCalled();
      expect(electronMocks.appQuit).not.toHaveBeenCalled();
      expect(mainModule.__getAppQuitPhaseForTest()).toBe('idle');
    },
  );

  it('AC-1 监听中确认退出：stop 一次 → 等会议 ended（executeJavaScript 返回 done）→ 才 backend.stop → 才 app.quit', async () => {
    electronMocks.showMessageBox.mockResolvedValue({ response: 1 });
    const backend = makeBackend();
    let resolveStop: ((value: string) => void) | null = null;
    const executeJavaScript = vi.fn(
      (_code: string) =>
        new Promise<string>((resolve) => {
          resolveStop = resolve;
        }),
    );
    installWindow(executeJavaScript);
    mainModule.__setBackendManagerForTest(backend);
    mainModule.__setMeetingTrayStateForTest({ state: 'paused', elapsedLabel: '00:10', hasError: false });

    const flow = mainModule.requestAppQuit();
    await flushMicrotasks();

    expect(executeJavaScript).toHaveBeenCalledTimes(1);
    expect(String(executeJavaScript.mock.calls[0][0])).toContain('__mcQuitStopMeeting');
    expect(backend.stop).not.toHaveBeenCalled();
    expect(electronMocks.appQuit).not.toHaveBeenCalled();

    resolveStop!('done');
    await flow;

    expect(backend.stop).toHaveBeenCalledTimes(1);
    expect(electronMocks.appQuit).toHaveBeenCalledTimes(1);
    expect(mainModule.__getAppQuitPhaseForTest()).toBe('cleaned');
  });

  it('AC-1 空闲退出：不弹确认，直接 backend.stop 一次 → app.quit', async () => {
    const backend = makeBackend();
    const executeJavaScript = vi.fn(async () => 'done');
    installWindow(executeJavaScript);
    mainModule.__setBackendManagerForTest(backend);

    await mainModule.requestAppQuit();

    expect(electronMocks.showMessageBox).not.toHaveBeenCalled();
    expect(executeJavaScript).not.toHaveBeenCalled();
    expect(backend.stop).toHaveBeenCalledTimes(1);
    expect(electronMocks.appQuit).toHaveBeenCalledTimes(1);
  });

  it('AC-1 重复退出与 before-quit 重入：stop 仍只一次，不死循环', async () => {
    const backend = makeBackend();
    installWindow(vi.fn(async () => 'done'));
    mainModule.__setBackendManagerForTest(backend);

    await Promise.all([mainModule.requestAppQuit(), mainModule.requestAppQuit()]);
    expect(backend.stop).toHaveBeenCalledTimes(1);
    expect(electronMocks.appQuit).toHaveBeenCalledTimes(1);

    // cleaned 之后 before-quit 必须放行（不 preventDefault），且不再触发清理
    const allowedEvent = { preventDefault: vi.fn() };
    beforeQuitHandler()(allowedEvent);
    expect(allowedEvent.preventDefault).not.toHaveBeenCalled();
    expect(backend.stop).toHaveBeenCalledTimes(1);

    // 重新回到 idle：before-quit 触发同一流程，只进入一次
    mainModule.__resetAppQuitStateForTest();
    const blockedEvent = { preventDefault: vi.fn() };
    beforeQuitHandler()(blockedEvent);
    expect(blockedEvent.preventDefault).toHaveBeenCalledTimes(1);
    beforeQuitHandler()({ preventDefault: vi.fn() });
    await flushMicrotasks();
    expect(backend.stop).toHaveBeenCalledTimes(2);
    expect(electronMocks.appQuit).toHaveBeenCalledTimes(2);
  });

  it('AC-2 确认超时：明确提示并取消退出（phase 回 idle、不 backend.stop、不 app.quit）', async () => {
    vi.useFakeTimers();
    try {
      electronMocks.showMessageBox
        .mockResolvedValueOnce({ response: 1 })
        .mockResolvedValueOnce({ response: 0 });
      const backend = makeBackend();
      installWindow(vi.fn(() => new Promise(() => undefined)));
      mainModule.__setBackendManagerForTest(backend);
      mainModule.__setMeetingTrayStateForTest({ state: 'listening', elapsedLabel: '00:10', hasError: false });

      const flow = mainModule.requestAppQuit();
      await vi.advanceTimersByTimeAsync(25_000);
      await flow;

      expect(electronMocks.showMessageBox).toHaveBeenCalledTimes(2);
      expect(electronMocks.showMessageBox.mock.calls[1][0]).toMatchObject({
        title: '退出未完成',
      });
      expect(backend.stop).not.toHaveBeenCalled();
      expect(electronMocks.appQuit).not.toHaveBeenCalled();
      expect(mainModule.__getAppQuitPhaseForTest()).toBe('idle');
    } finally {
      vi.useRealTimers();
    }
  });

  it('AC-2 异常：executeJavaScript 抛错 → 明确提示并取消退出，不 backend.stop', async () => {
    electronMocks.showMessageBox
      .mockResolvedValueOnce({ response: 1 })
      .mockResolvedValueOnce({ response: 0 });
    const backend = makeBackend();
    installWindow(vi.fn(async () => Promise.reject(new Error('renderer gone'))));
    mainModule.__setBackendManagerForTest(backend);
    mainModule.__setMeetingTrayStateForTest({ state: 'listening', elapsedLabel: '00:10', hasError: false });

    await mainModule.requestAppQuit();

    expect(electronMocks.showMessageBox).toHaveBeenCalledTimes(2);
    expect(backend.stop).not.toHaveBeenCalled();
    expect(electronMocks.appQuit).not.toHaveBeenCalled();
    expect(mainModule.__getAppQuitPhaseForTest()).toBe('idle');
  });

  it('AC-2 后端已退出：stop 空转仍调用一次并完成退出；已清理后重复调用不重复清理', async () => {
    const backend = makeBackend(async () => undefined);
    installWindow(vi.fn(async () => 'done'));
    mainModule.__setBackendManagerForTest(backend);
    mainModule.__setMeetingTrayStateForTest({ state: 'idle', elapsedLabel: '00:00', hasError: false });

    await mainModule.requestAppQuit();
    expect(backend.stop).toHaveBeenCalledTimes(1);
    expect(electronMocks.appQuit).toHaveBeenCalledTimes(1);

    // 已清理后再调用 stop 是幂等的：再走一次 requestAppQuit 不应重复清理
    await mainModule.requestAppQuit();
    expect(backend.stop).toHaveBeenCalledTimes(1);
  });
});

describe('M21-FE-002 BackendManager 本实例诊断', () => {
  it('getChildPid / getListeningPort 只反映本实例（无子进程时 null，不枚举其他 Python 进程）', async () => {
    const manager = new BackendManager({ dataDir: 'C:\\tmp\\mc-fe002' });
    expect(manager.getChildPid()).toBeNull();
    expect(manager.getListeningPort()).toBeNull();

    (manager as unknown as { baseUrl: string }).baseUrl = 'http://127.0.0.1:55123';
    expect(manager.getListeningPort()).toBe(55123);

    (manager as unknown as { child: { pid: number } }).child = { pid: 43210 };
    expect(manager.getChildPid()).toBe(43210);

    await expect(manager.stop()).resolves.toBeUndefined();
    expect(manager.getConnectionInfo().state).toBe('stopped');
  });
});
