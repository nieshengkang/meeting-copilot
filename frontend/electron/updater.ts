import * as fs from 'node:fs';
import * as path from 'node:path';

/**
 * Wave 18 / M18-FE-003 — 自动更新（`electron-updater` / `generic` provider）。
 *
 * 设计约束（CCR / Issue）：
 *  - 更新源由构建期 `MC_UPDATE_URL` 注入（`resources/app-update.yml`）或运行时环境变量覆盖；
 *    **未配置时不调用 `electron-updater` 的任何方法**（不发起任何请求）。
 *  - 不内置任何 Token；不自动静默安装——下载完成后必须由用户选择「立即重启安装」或「重启后安装」。
 *  - 会议进行中（录音 / 暂停）不弹安装提示，待会议结束后再提示。
 *  - SHA512 校验由 `electron-updater` 依据 `latest.yml` 自动执行；无签名时沿用其默认行为并记录日志。
 *
 * 本模块只依赖注入的 `autoUpdater`（结构化接口），不直接 `require('electron-updater')`，
 * 因此主进程单测可以用 mock 的 `electron-updater` 覆盖未配置 / 检查 / 下载 / 错误四条路径。
 */

export type UpdatePhase =
  | 'disabled'
  | 'idle'
  | 'checking'
  | 'available'
  | 'not-available'
  | 'downloading'
  | 'downloaded'
  | 'error';

export interface UpdateStateSnapshot {
  phase: UpdatePhase;
  configured: boolean;
  feedUrl: string | null;
  currentVersion: string;
  availableVersion: string | null;
  progressPercent: number | null;
  /** 可读状态文案（设置页直接展示） */
  message: string;
  error: string | null;
  checkedAt: number | null;
  /** 已下载完成，但会议进行中：安装提示被推迟 */
  installDeferred: boolean;
  /** 用户已选择「重启后安装」：下次正常退出时安装 */
  installOnQuit: boolean;
}

export interface UpdateInfoLike {
  version?: string;
  releaseDate?: string;
}

export interface ProgressInfoLike {
  percent?: number;
  transferred?: number;
  total?: number;
  bytesPerSecond?: number;
}

export interface UpdateDownloadedLike {
  version?: string;
  downloadedFile?: string;
}

export interface UpdaterLoggerLike {
  info(message?: unknown): void;
  warn(message?: unknown): void;
  error(message?: unknown): void;
}

/** `electron-updater` 的 `AppUpdater` 子集（真实实例结构兼容）。 */
export interface AutoUpdaterLike {
  autoDownload: boolean;
  autoInstallOnAppQuit: boolean;
  autoRunAppAfterInstall: boolean;
  logger: UpdaterLoggerLike | null;
  on(event: string, listener: (...args: never[]) => void): unknown;
  setFeedURL(options: { provider: 'generic'; url: string; channel?: string | null }): void;
  checkForUpdates(): Promise<unknown>;
  quitAndInstall(isSilent?: boolean, isForceRunAfter?: boolean): void;
}

export type InstallDecision = 'install-now' | 'later';

export interface AppUpdaterDeps {
  autoUpdater: AutoUpdaterLike;
  /** 返回 `null` 表示未配置更新源：此时不得触碰 `autoUpdater` */
  resolveFeedUrl: () => string | null;
  currentVersion: () => string;
  /** 会议是否仍在进行（录音中或已暂停） */
  isMeetingActive: () => boolean;
  /** 下载完成后的安装提示（主进程原生对话框）；会议进行中不会被调用 */
  promptInstall: (info: { version: string; currentVersion: string }) => Promise<InstallDecision>;
  log: (level: 'info' | 'warn' | 'error', message: string) => void;
  now?: () => number;
  initialDelayMs?: number;
  intervalMs?: number;
}

export const DEFAULT_INITIAL_CHECK_DELAY_MS = 30 * 1000;
export const DEFAULT_CHECK_INTERVAL_MS = 4 * 60 * 60 * 1000;
export const DISABLED_MESSAGE = '未配置更新源，自动更新已关闭';

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '::1']);

/** 只接受 https；明文 http 仅允许本机回环（便于本地联调），且拒绝内嵌凭据的 URL。 */
export function normalizeUpdateFeedUrl(raw: string | null | undefined): string | null {
  const trimmed = (raw ?? '').trim();
  if (!trimmed) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return null;
  }
  const isHttps = parsed.protocol === 'https:';
  const isLoopbackHttp = parsed.protocol === 'http:' && LOOPBACK_HOSTS.has(parsed.hostname);
  if (!isHttps && !isLoopbackHttp) {
    return null;
  }
  // Credentials in the feed URL would leak into logs / config files (Runbook §8).
  if (parsed.username || parsed.password) {
    return null;
  }
  return trimmed.replace(/\/+$/, '');
}

/** 读取 electron-builder 写出的 `app-update.yml` 中的 `url` 字段（generic provider）。 */
export function parseAppUpdateYmlUrl(yamlText: string): string | null {
  const match = /^\s*url:\s*(.*?)\s*$/m.exec(yamlText);
  if (!match) {
    return null;
  }
  let value = match[1].trim();
  if (
    (value.startsWith('"') && value.endsWith('"')) ||
    (value.startsWith("'") && value.endsWith("'"))
  ) {
    value = value.slice(1, -1).trim();
  }
  return value || null;
}

export interface ResolveFeedUrlOptions {
  env?: NodeJS.ProcessEnv;
  isPackaged?: boolean;
  resourcesPath?: string;
  readFileSync?: (filePath: string) => string | null;
}

/**
 * 更新源解析顺序：`process.env.MC_UPDATE_URL` → 打包内 `resources/app-update.yml` → 未配置。
 * 任何一步得到非法 / 空 URL 都视为未配置（fail-closed）。
 */
export function resolveUpdateFeedUrl(options: ResolveFeedUrlOptions = {}): string | null {
  const env = options.env ?? process.env;
  const fromEnv = normalizeUpdateFeedUrl(env.MC_UPDATE_URL);
  if (fromEnv) {
    return fromEnv;
  }
  if (options.isPackaged && options.resourcesPath) {
    const read =
      options.readFileSync ??
      ((filePath: string): string | null => {
        try {
          return fs.readFileSync(filePath, 'utf8');
        } catch {
          return null;
        }
      });
    const yamlText = read(path.join(options.resourcesPath, 'app-update.yml'));
    if (yamlText) {
      return normalizeUpdateFeedUrl(parseAppUpdateYmlUrl(yamlText));
    }
  }
  return null;
}

export function formatUpdateError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err ?? '');
  const message = raw.trim() || '未知错误';
  if (/ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|ERR_(?:NAME_NOT_RESOLVED|CONNECTION_REFUSED|TIMED_OUT|INTERNET_DISCONNECTED|PROXY)/i.test(message)) {
    return '连接更新源失败，请检查网络或代理设置';
  }
  if (/\b404\b|Cannot find channel|latest\.yml/i.test(message)) {
    return '更新源上未找到 latest.yml，请确认更新源地址与发布资产';
  }
  if (/sha512|checksum|integrity/i.test(message)) {
    return '安装包 SHA512 校验未通过，已丢弃本次更新';
  }
  return message;
}

function clampPercent(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return null;
  }
  return Math.min(100, Math.max(0, Math.round(value)));
}

function createInitialState(currentVersion: string): UpdateStateSnapshot {
  return {
    phase: 'idle',
    configured: false,
    feedUrl: null,
    currentVersion,
    availableVersion: null,
    progressPercent: null,
    message: '尚未检查更新',
    error: null,
    checkedAt: null,
    installDeferred: false,
    installOnQuit: false,
  };
}

export class AppUpdater {
  private readonly deps: AppUpdaterDeps;
  private readonly now: () => number;
  private readonly initialDelayMs: number;
  private readonly intervalMs: number;
  private readonly listeners = new Set<(state: UpdateStateSnapshot) => void>();
  private state: UpdateStateSnapshot;
  private autoUpdater: AutoUpdaterLike | null = null;
  private started = false;
  private promptInFlight = false;
  private initialTimer: ReturnType<typeof setTimeout> | null = null;
  private intervalTimer: ReturnType<typeof setInterval> | null = null;

  constructor(deps: AppUpdaterDeps) {
    this.deps = deps;
    this.now = deps.now ?? (() => Date.now());
    this.initialDelayMs = deps.initialDelayMs ?? DEFAULT_INITIAL_CHECK_DELAY_MS;
    this.intervalMs = deps.intervalMs ?? DEFAULT_CHECK_INTERVAL_MS;
    this.state = createInitialState(deps.currentVersion());
  }

  getState(): UpdateStateSnapshot {
    return { ...this.state };
  }

  onStateChange(listener: (state: UpdateStateSnapshot) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  /**
   * 启动调度：30 秒后静默检查一次，之后每 4 小时检查一次。
   * 未配置更新源时立即返回：不注册定时器，也不调用 `autoUpdater`。
   */
  start(): void {
    if (this.started) {
      return;
    }
    this.started = true;

    const feedUrl = this.deps.resolveFeedUrl();
    if (!feedUrl) {
      this.patch({
        phase: 'disabled',
        configured: false,
        feedUrl: null,
        message: DISABLED_MESSAGE,
      });
      this.log('info', 'Auto-update disabled: no update feed configured (MC_UPDATE_URL / app-update.yml)');
      return;
    }

    const autoUpdater = this.deps.autoUpdater;
    try {
      // Background download; never install without explicit user confirmation
      autoUpdater.autoDownload = true;
      autoUpdater.autoInstallOnAppQuit = false;
      autoUpdater.autoRunAppAfterInstall = true;
      autoUpdater.logger = {
        info: (message?: unknown) => this.log('info', `electron-updater: ${String(message ?? '')}`),
        warn: (message?: unknown) => this.log('warn', `electron-updater: ${String(message ?? '')}`),
        error: (message?: unknown) => this.log('error', `electron-updater: ${String(message ?? '')}`),
      };
      // generic provider, no token; latest.yml SHA512 is verified by electron-updater
      autoUpdater.setFeedURL({ provider: 'generic', url: feedUrl });
      autoUpdater.on('checking-for-update', () => this.handleChecking());
      autoUpdater.on('update-available', (info: never) => this.handleUpdateAvailable(info));
      autoUpdater.on('update-not-available', (info: never) => this.handleUpdateNotAvailable(info));
      autoUpdater.on('download-progress', (progress: never) => this.handleDownloadProgress(progress));
      autoUpdater.on('update-downloaded', (event: never) => this.handleUpdateDownloaded(event));
      autoUpdater.on('error', (err: never) => this.handleError(err));
    } catch (err) {
      this.autoUpdater = null;
      this.fail(err);
      return;
    }

    this.autoUpdater = autoUpdater;
    this.patch({
      phase: 'idle',
      configured: true,
      feedUrl,
      error: null,
      message: '尚未检查更新',
    });
    this.log(
      'info',
      `Auto-update configured (generic provider, url=${feedUrl}); first silent check in ${this.initialDelayMs}ms, then every ${this.intervalMs}ms. Signature verification follows electron-updater defaults.`,
    );

    this.initialTimer = setTimeout(() => {
      this.initialTimer = null;
      void this.check();
    }, this.initialDelayMs);
    this.intervalTimer = setInterval(() => {
      void this.check();
    }, this.intervalMs);
  }

  stop(): void {
    if (this.initialTimer !== null) {
      clearTimeout(this.initialTimer);
      this.initialTimer = null;
    }
    if (this.intervalTimer !== null) {
      clearInterval(this.intervalTimer);
      this.intervalTimer = null;
    }
  }

  /** 设置页「检查更新」：未配置时直接返回 disabled 状态，不发起任何请求。 */
  async checkNow(): Promise<UpdateStateSnapshot> {
    return this.check();
  }

  /** 用户选择「立即重启安装」。会议进行中或未下载完成时拒绝（fail-closed）。 */
  installNow(): boolean {
    const autoUpdater = this.autoUpdater;
    if (!autoUpdater || this.state.phase !== 'downloaded') {
      return false;
    }
    if (this.deps.isMeetingActive()) {
      this.patch({ installDeferred: true });
      this.log('warn', 'Install request ignored while a meeting is in progress');
      return false;
    }
    try {
      this.log('info', 'User confirmed install: quitAndInstall');
      autoUpdater.quitAndInstall(false, true);
      return true;
    } catch (err) {
      this.fail(err);
      return false;
    }
  }

  /** 用户选择「重启后安装」：下次正常退出时由 electron-updater 安装。 */
  deferInstall(): boolean {
    if (!this.autoUpdater || this.state.phase !== 'downloaded') {
      return false;
    }
    this.autoUpdater.autoInstallOnAppQuit = true;
    this.patch({ installOnQuit: true, installDeferred: false });
    this.log('info', 'User chose install on next restart (autoInstallOnAppQuit=true)');
    return true;
  }

  /** 会议状态变化后调用：会议结束且更新已下载时补弹安装提示。 */
  notifyMeetingStateChanged(): void {
    if (this.state.phase !== 'downloaded' || this.state.installOnQuit) {
      return;
    }
    void this.maybePromptInstall();
  }

  private async check(): Promise<UpdateStateSnapshot> {
    const autoUpdater = this.autoUpdater;
    if (!autoUpdater) {
      // Not configured: never touch electron-updater
      return this.getState();
    }
    if (
      this.state.phase === 'checking' ||
      this.state.phase === 'downloading' ||
      this.state.phase === 'downloaded'
    ) {
      return this.getState();
    }
    this.patch({ phase: 'checking', error: null, message: '正在检查更新…' });
    try {
      await autoUpdater.checkForUpdates();
      // electron-updater normally reports the outcome through events; if it resolved
      // without any (e.g. updater disabled on its side), leave the checking state so
      // the next scheduled check is not blocked forever.
      if (this.getState().phase === 'checking') {
        this.patch({
          phase: 'idle',
          checkedAt: this.now(),
          message: '检查完成，未获取到更新信息',
        });
      }
    } catch (err) {
      this.fail(err);
    }
    return this.getState();
  }

  private handleChecking(): void {
    this.patch({ phase: 'checking', error: null, message: '正在检查更新…' });
  }

  private handleUpdateAvailable(info: unknown): void {
    const version = (info as UpdateInfoLike | undefined)?.version ?? null;
    this.patch({
      phase: 'available',
      availableVersion: version,
      progressPercent: null,
      error: null,
      checkedAt: this.now(),
      message: version ? `发现新版本 v${version}，正在后台下载` : '发现新版本，正在后台下载',
    });
    this.log('info', `Update available: ${version ?? 'unknown version'} (current ${this.state.currentVersion})`);
  }

  private handleUpdateNotAvailable(info: unknown): void {
    const version = (info as UpdateInfoLike | undefined)?.version ?? this.state.currentVersion;
    this.patch({
      phase: 'not-available',
      availableVersion: null,
      progressPercent: null,
      error: null,
      checkedAt: this.now(),
      message: `已是最新（v${version}）`,
    });
    this.log('info', `No update available (latest ${version})`);
  }

  private handleDownloadProgress(progress: unknown): void {
    const percent = clampPercent((progress as ProgressInfoLike | undefined)?.percent);
    this.patch({
      phase: 'downloading',
      progressPercent: percent,
      error: null,
      message: percent === null ? '下载中…' : `下载中 ${percent}%`,
    });
  }

  private handleUpdateDownloaded(event: unknown): void {
    const version =
      (event as UpdateDownloadedLike | undefined)?.version ?? this.state.availableVersion;
    this.patch({
      phase: 'downloaded',
      availableVersion: version,
      progressPercent: 100,
      error: null,
      checkedAt: this.now(),
      installDeferred: false,
      installOnQuit: false,
      message: version ? `下载完成：v${version}` : '下载完成',
    });
    this.log(
      'info',
      `Update downloaded: ${version ?? 'unknown version'} (SHA512 verified by electron-updater against latest.yml)`,
    );
    void this.maybePromptInstall();
  }

  private handleError(err: unknown): void {
    this.fail(err);
  }

  private fail(err: unknown): void {
    const message = formatUpdateError(err);
    this.patch({
      phase: 'error',
      error: message,
      checkedAt: this.now(),
      message: `检查失败：${message}`,
    });
    this.log('error', `Update check failed: ${err instanceof Error ? err.message : String(err)}`);
  }

  private async maybePromptInstall(): Promise<void> {
    if (
      this.state.phase !== 'downloaded' ||
      this.state.installOnQuit ||
      this.promptInFlight
    ) {
      return;
    }
    if (this.deps.isMeetingActive()) {
      if (!this.state.installDeferred) {
        this.patch({ installDeferred: true });
        this.log('info', 'Update downloaded; install prompt deferred until the meeting ends');
      }
      return;
    }
    this.promptInFlight = true;
    try {
      const decision = await this.deps.promptInstall({
        version: this.state.availableVersion ?? '',
        currentVersion: this.state.currentVersion,
      });
      if (decision === 'install-now') {
        this.installNow();
      } else {
        this.deferInstall();
      }
    } catch (err) {
      this.log(
        'warn',
        `Install prompt failed: ${err instanceof Error ? err.message : String(err)}`,
      );
    } finally {
      this.promptInFlight = false;
    }
  }

  private patch(partial: Partial<UpdateStateSnapshot>): void {
    this.state = { ...this.state, ...partial };
    if (partial.currentVersion === undefined) {
      this.state.currentVersion = this.deps.currentVersion();
    }
    const snapshot = this.getState();
    for (const listener of this.listeners) {
      try {
        listener(snapshot);
      } catch {
        // A broken listener must never break the updater
      }
    }
  }

  private log(level: 'info' | 'warn' | 'error', message: string): void {
    try {
      this.deps.log(level, message);
    } catch {
      // Logging must never break the updater
    }
  }
}
