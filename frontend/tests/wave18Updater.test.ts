// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { autoUpdater as mockedAutoUpdater } from 'electron-updater';
import {
  AppUpdater,
  DEFAULT_CHECK_INTERVAL_MS,
  DEFAULT_INITIAL_CHECK_DELAY_MS,
  DISABLED_MESSAGE,
  formatUpdateError,
  normalizeUpdateFeedUrl,
  parseAppUpdateYmlUrl,
  resolveUpdateFeedUrl,
  type AutoUpdaterLike,
  type InstallDecision,
  type UpdateStateSnapshot,
} from '../electron/updater';

/** Minimal stand-in for electron-updater's AppUpdater (generic provider). */
const fake = vi.hoisted(() => {
  class FakeAutoUpdater {
    autoDownload = true;
    autoInstallOnAppQuit = true;
    autoRunAppAfterInstall = false;
    logger: unknown = null;
    feed: { provider: string; url: string; channel?: string | null } | null = null;
    checkCalls = 0;
    quitAndInstallCalls: Array<[boolean | undefined, boolean | undefined]> = [];
    checkImpl: () => Promise<unknown> = async () => null;
    readonly handlers = new Map<string, (...args: unknown[]) => void>();

    reset(): void {
      this.autoDownload = true;
      this.autoInstallOnAppQuit = true;
      this.autoRunAppAfterInstall = false;
      this.logger = null;
      this.feed = null;
      this.checkCalls = 0;
      this.quitAndInstallCalls = [];
      this.checkImpl = async () => null;
      this.handlers.clear();
    }

    on(event: string, listener: (...args: unknown[]) => void): this {
      this.handlers.set(event, listener);
      return this;
    }

    setFeedURL(options: { provider: string; url: string; channel?: string | null }): void {
      this.feed = options;
    }

    async checkForUpdates(): Promise<unknown> {
      this.checkCalls += 1;
      return this.checkImpl();
    }

    quitAndInstall(isSilent?: boolean, isForceRunAfter?: boolean): void {
      this.quitAndInstallCalls.push([isSilent, isForceRunAfter]);
    }

    emit(event: string, ...args: unknown[]): void {
      const handler = this.handlers.get(event);
      if (!handler) {
        throw new Error(`No listener registered for ${event}`);
      }
      handler(...args);
    }
  }

  return { instance: new FakeAutoUpdater() };
});

vi.mock('electron-updater', () => ({
  autoUpdater: fake.instance,
}));

type FakeAutoUpdater = typeof fake.instance;
const autoUpdater = mockedAutoUpdater as unknown as FakeAutoUpdater;

interface Harness {
  updater: AppUpdater;
  promptInstall: ReturnType<typeof vi.fn>;
  log: ReturnType<typeof vi.fn>;
  states: UpdateStateSnapshot[];
  setMeetingActive: (active: boolean) => void;
  setDecision: (decision: InstallDecision) => void;
}

function createHarness(feedUrl: string | null = 'https://updates.example.com/win'): Harness {
  let meetingActive = false;
  let decision: InstallDecision = 'install-now';
  const promptInstall = vi.fn(async () => decision);
  const log = vi.fn();
  const states: UpdateStateSnapshot[] = [];
  const updater = new AppUpdater({
    autoUpdater: autoUpdater as unknown as AutoUpdaterLike,
    resolveFeedUrl: () => feedUrl,
    currentVersion: () => '1.11.0',
    isMeetingActive: () => meetingActive,
    promptInstall,
    log,
    now: () => 1_700_000_000_000,
  });
  updater.onStateChange((state) => states.push(state));
  return {
    updater,
    promptInstall,
    log,
    states,
    setMeetingActive: (active) => {
      meetingActive = active;
    },
    setDecision: (next) => {
      decision = next;
    },
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  fake.instance.reset();
  expect(mockedAutoUpdater).toBe(fake.instance);
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('update feed URL resolution (M18-FE-003)', () => {
  it('accepts https and loopback http only, and strips trailing slashes', () => {
    expect(normalizeUpdateFeedUrl('https://updates.example.com/win/')).toBe(
      'https://updates.example.com/win',
    );
    expect(normalizeUpdateFeedUrl('http://127.0.0.1:8080/updates')).toBe(
      'http://127.0.0.1:8080/updates',
    );
    expect(normalizeUpdateFeedUrl('http://updates.example.com/win')).toBeNull();
    expect(normalizeUpdateFeedUrl('ftp://updates.example.com')).toBeNull();
    expect(normalizeUpdateFeedUrl('https://user:secret@updates.example.com/win')).toBeNull();
    expect(normalizeUpdateFeedUrl('https://user@updates.example.com/win')).toBeNull();
    expect(normalizeUpdateFeedUrl('not a url')).toBeNull();
    expect(normalizeUpdateFeedUrl('')).toBeNull();
    expect(normalizeUpdateFeedUrl(undefined)).toBeNull();
  });

  it('parses the url field of an electron-builder app-update.yml', () => {
    expect(
      parseAppUpdateYmlUrl(
        'provider: generic\nurl: https://updates.example.com/win\nupdaterCacheDirName: mc-updater\n',
      ),
    ).toBe('https://updates.example.com/win');
    expect(parseAppUpdateYmlUrl("provider: generic\nurl: 'https://a.example.com/x'\n")).toBe(
      'https://a.example.com/x',
    );
    expect(parseAppUpdateYmlUrl('provider: generic\nurl: ""\n')).toBeNull();
    expect(parseAppUpdateYmlUrl('provider: generic\n')).toBeNull();
  });

  it('prefers MC_UPDATE_URL, then packaged app-update.yml, else stays unconfigured', () => {
    expect(
      resolveUpdateFeedUrl({
        env: { MC_UPDATE_URL: 'https://env.example.com/win' },
        isPackaged: true,
        resourcesPath: 'C:\\app\\resources',
        readFileSync: () => 'url: https://yml.example.com/win\n',
      }),
    ).toBe('https://env.example.com/win');

    expect(
      resolveUpdateFeedUrl({
        env: {},
        isPackaged: true,
        resourcesPath: 'C:\\app\\resources',
        readFileSync: () => 'provider: generic\nurl: https://yml.example.com/win\n',
      }),
    ).toBe('https://yml.example.com/win');

    // Empty url written by electron-builder when the feed is not configured
    expect(
      resolveUpdateFeedUrl({
        env: {},
        isPackaged: true,
        resourcesPath: 'C:\\app\\resources',
        readFileSync: () => "provider: generic\nurl: ''\n",
      }),
    ).toBeNull();

    // Missing file / unpackaged dev run
    expect(
      resolveUpdateFeedUrl({
        env: {},
        isPackaged: true,
        resourcesPath: 'C:\\app\\resources',
        readFileSync: () => null,
      }),
    ).toBeNull();
    expect(
      resolveUpdateFeedUrl({
        env: {},
        isPackaged: false,
        resourcesPath: 'C:\\app\\resources',
        readFileSync: () => 'url: https://yml.example.com/win\n',
      }),
    ).toBeNull();
  });

  it('maps common updater failures to readable text', () => {
    expect(formatUpdateError(new Error('net::ERR_NAME_NOT_RESOLVED'))).toBe(
      '连接更新源失败，请检查网络或代理设置',
    );
    expect(formatUpdateError(new Error('HttpError: 404 Not Found'))).toBe(
      '更新源上未找到 latest.yml，请确认更新源地址与发布资产',
    );
    expect(formatUpdateError(new Error('sha512 checksum mismatch'))).toBe(
      '安装包 SHA512 校验未通过，已丢弃本次更新',
    );
    expect(formatUpdateError(new Error('boom'))).toBe('boom');
  });
});

describe('AppUpdater — unconfigured feed (M18-FE-003 AC-1)', () => {
  it('never touches electron-updater and never issues a request', async () => {
    const { updater, log } = createHarness(null);

    updater.start();

    expect(updater.getState()).toMatchObject({
      phase: 'disabled',
      configured: false,
      feedUrl: null,
      message: DISABLED_MESSAGE,
    });
    expect(autoUpdater.feed).toBeNull();
    expect(autoUpdater.handlers.size).toBe(0);
    expect(autoUpdater.logger).toBeNull();
    expect(autoUpdater.autoInstallOnAppQuit).toBe(true); // untouched default
    expect(log).toHaveBeenCalledWith('info', expect.stringContaining('Auto-update disabled'));

    // No scheduled checks either
    vi.advanceTimersByTime(DEFAULT_INITIAL_CHECK_DELAY_MS + DEFAULT_CHECK_INTERVAL_MS * 2);
    await Promise.resolve();
    expect(autoUpdater.checkCalls).toBe(0);

    // Manual check from the settings page still issues no request
    const state = await updater.checkNow();
    expect(state.phase).toBe('disabled');
    expect(autoUpdater.checkCalls).toBe(0);
    expect(updater.installNow()).toBe(false);
    expect(updater.deferInstall()).toBe(false);
    expect(autoUpdater.quitAndInstallCalls).toEqual([]);
  });
});

describe('AppUpdater — check path (M18-FE-003 AC-2)', () => {
  it('configures the generic feed without a token and schedules 30s + 4h silent checks', async () => {
    const { updater } = createHarness();

    updater.start();

    expect(autoUpdater.feed).toEqual({
      provider: 'generic',
      url: 'https://updates.example.com/win',
    });
    expect(autoUpdater.autoDownload).toBe(true);
    // Never install silently: the user must confirm first
    expect(autoUpdater.autoInstallOnAppQuit).toBe(false);
    expect([...autoUpdater.handlers.keys()].sort()).toEqual([
      'checking-for-update',
      'download-progress',
      'error',
      'update-available',
      'update-downloaded',
      'update-not-available',
    ]);
    expect(updater.getState()).toMatchObject({ phase: 'idle', configured: true });

    await vi.advanceTimersByTimeAsync(DEFAULT_INITIAL_CHECK_DELAY_MS - 1);
    expect(autoUpdater.checkCalls).toBe(0);
    await vi.advanceTimersByTimeAsync(1);
    expect(autoUpdater.checkCalls).toBe(1);

    await vi.advanceTimersByTimeAsync(DEFAULT_CHECK_INTERVAL_MS);
    expect(autoUpdater.checkCalls).toBe(2);

    // Manual check from the settings page
    await updater.checkNow();
    expect(autoUpdater.checkCalls).toBe(3);

    updater.stop();
    await vi.advanceTimersByTimeAsync(DEFAULT_CHECK_INTERVAL_MS * 3);
    expect(autoUpdater.checkCalls).toBe(3);
  });

  it('surfaces 已是最新 / 发现新版本 states', async () => {
    const { updater, states } = createHarness();
    updater.start();

    autoUpdater.emit('checking-for-update');
    expect(updater.getState().phase).toBe('checking');

    autoUpdater.emit('update-not-available', { version: '1.11.0' });
    expect(updater.getState()).toMatchObject({
      phase: 'not-available',
      availableVersion: null,
      message: '已是最新（v1.11.0）',
    });

    autoUpdater.emit('update-available', { version: '1.12.0' });
    expect(updater.getState()).toMatchObject({
      phase: 'available',
      availableVersion: '1.12.0',
      message: '发现新版本 v1.12.0，正在后台下载',
    });
    expect(states.some((s) => s.phase === 'not-available')).toBe(true);
  });

  it('does not start a second check while one is in flight or an update is pending', async () => {
    const gate: { release?: () => void } = {};
    autoUpdater.checkImpl = () =>
      new Promise((resolve) => {
        gate.release = () => resolve(null);
      });
    const { updater } = createHarness();
    updater.start();

    const first = updater.checkNow();
    const second = updater.checkNow();
    expect(autoUpdater.checkCalls).toBe(1);
    gate.release?.();
    await first;
    await second;
    expect(autoUpdater.checkCalls).toBe(1);

    autoUpdater.emit('update-downloaded', { version: '1.12.0' });
    await updater.checkNow();
    expect(autoUpdater.checkCalls).toBe(1);
  });
});

describe('AppUpdater — download & install path (M18-FE-003 AC-2 / AC-3)', () => {
  it('reports download progress and installs immediately only after the user confirms', async () => {
    const { updater, promptInstall } = createHarness();
    updater.start();

    autoUpdater.emit('update-available', { version: '1.12.0' });
    autoUpdater.emit('download-progress', { percent: 42.4 });
    expect(updater.getState()).toMatchObject({
      phase: 'downloading',
      progressPercent: 42,
      message: '下载中 42%',
    });

    autoUpdater.emit('update-downloaded', { version: '1.12.0', downloadedFile: 'C:\\x.exe' });
    await vi.waitFor(() => expect(promptInstall).toHaveBeenCalledTimes(1));
    expect(promptInstall).toHaveBeenCalledWith({ version: '1.12.0', currentVersion: '1.11.0' });
    expect(updater.getState()).toMatchObject({
      phase: 'downloaded',
      availableVersion: '1.12.0',
      progressPercent: 100,
      installDeferred: false,
    });
    expect(autoUpdater.quitAndInstallCalls).toEqual([[false, true]]);
  });

  it('installs on the next restart when the user chooses 「重启后安装」', async () => {
    const harness = createHarness();
    harness.setDecision('later');
    const { updater, promptInstall } = harness;
    updater.start();

    autoUpdater.emit('update-downloaded', { version: '1.12.0' });
    await vi.waitFor(() => expect(promptInstall).toHaveBeenCalledTimes(1));

    expect(autoUpdater.quitAndInstallCalls).toEqual([]);
    expect(autoUpdater.autoInstallOnAppQuit).toBe(true);
    expect(updater.getState()).toMatchObject({ phase: 'downloaded', installOnQuit: true });

    // No repeated prompts afterwards
    updater.notifyMeetingStateChanged();
    updater.notifyMeetingStateChanged();
    await Promise.resolve();
    expect(promptInstall).toHaveBeenCalledTimes(1);
  });

  it('defers the install prompt while a meeting is in progress and prompts after it ends', async () => {
    const harness = createHarness();
    harness.setMeetingActive(true);
    const { updater, promptInstall } = harness;
    updater.start();

    autoUpdater.emit('update-downloaded', { version: '1.12.0' });
    await Promise.resolve();
    await Promise.resolve();

    expect(promptInstall).not.toHaveBeenCalled();
    expect(updater.getState()).toMatchObject({ phase: 'downloaded', installDeferred: true });
    // Explicit install request is refused during a meeting
    expect(updater.installNow()).toBe(false);
    expect(autoUpdater.quitAndInstallCalls).toEqual([]);

    // Meeting ends → prompt is shown once
    harness.setMeetingActive(false);
    updater.notifyMeetingStateChanged();
    await vi.waitFor(() => expect(promptInstall).toHaveBeenCalledTimes(1));
    expect(autoUpdater.quitAndInstallCalls).toEqual([[false, true]]);
  });

  it('refuses to install before the download completed', () => {
    const { updater } = createHarness();
    updater.start();

    expect(updater.installNow()).toBe(false);
    expect(updater.deferInstall()).toBe(false);
    expect(autoUpdater.quitAndInstallCalls).toEqual([]);
    expect(autoUpdater.autoInstallOnAppQuit).toBe(false);
  });
});

describe('AppUpdater — error path (M18-FE-003 AC-3)', () => {
  it('turns updater errors into a readable 检查失败 state and stays recoverable', async () => {
    const { updater, log } = createHarness();
    updater.start();

    autoUpdater.emit('error', new Error('net::ERR_CONNECTION_REFUSED'));
    expect(updater.getState()).toMatchObject({
      phase: 'error',
      error: '连接更新源失败，请检查网络或代理设置',
      message: '检查失败：连接更新源失败，请检查网络或代理设置',
    });
    expect(log).toHaveBeenCalledWith('error', expect.stringContaining('Update check failed'));

    // A SHA512 mismatch must never leave a "downloaded" state behind
    autoUpdater.emit('error', new Error('sha512 checksum mismatch'));
    expect(updater.getState().phase).toBe('error');
    expect(updater.getState().message).toContain('SHA512');
    expect(updater.installNow()).toBe(false);

    // Recoverable: a later check works again
    await updater.checkNow();
    expect(autoUpdater.checkCalls).toBe(1);
    autoUpdater.emit('update-not-available', { version: '1.11.0' });
    expect(updater.getState().phase).toBe('not-available');
  });

  it('handles a rejected checkForUpdates promise', async () => {
    autoUpdater.checkImpl = async () => {
      throw new Error('HttpError: 404 Not Found');
    };
    const { updater } = createHarness();
    updater.start();

    const state = await updater.checkNow();
    expect(state).toMatchObject({
      phase: 'error',
      message: '检查失败：更新源上未找到 latest.yml，请确认更新源地址与发布资产',
    });
  });
});
