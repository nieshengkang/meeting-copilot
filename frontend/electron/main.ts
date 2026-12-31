import {
  app,
  BrowserWindow,
  dialog,
  globalShortcut,
  ipcMain,
  Menu,
  nativeImage,
  nativeTheme,
  Notification,
  powerMonitor,
  safeStorage,
  screen,
  session,
  shell,
  Tray,
} from 'electron';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
import { BackendManager, ElectronFileLogger, isFileLoggingEnabled, resolveLogsDir, type BackendManagerOptions } from './backendManager';
import { J4_WAIT_MS, prepareRelease, requested, showReleaseHelp } from './decisionMemoryRelease';
import { createElectronCryptoProvider, SecretStore, type SecretBundle } from './secretStore';
import { mergeImportedSettingsPreservingMachineConfig } from './settingsImportMerge';
import { resolveSystemProxy } from './systemProxy';
import { resolveMcpConfigInfo, runMcpSelfCheck } from './mcpProbe';
import {
  buildDefaultExportFilename,
  countSecretsInBundle,
  createExportDocument,
  decryptSecretBundle,
  MAX_SETTINGS_IMPORT_BYTES,
  parseSettingsBundleText,
  SettingsTransferError,
  type PortableSettingsDocument,
} from './settingsTransfer';
import {
  IPC_CHANNELS,
  SPLASH_ACTION_CHANNEL,
  SPLASH_STATE_CHANNEL,
  type AppStatusSnapshot,
  type DesktopNotificationPayload,
  type ExportSummaryPdfRequest,
  type ExportSummaryPdfResult,
  type FloatingWindowOptionsPatch,
  type FloatingWindowState,
  type GlobalActionName,
  type GlobalShortcutId,
  type GlobalShortcutStatus,
  type MeetingTrayStatePayload,
  type OpenLogsDirectoryResult,
  type OpenMainCitationPayload,
  type ResolvedWindowTheme,
  type RuntimeProfile,
  type SecretClearTarget,
  type SecretSyncResult,
  type SecretUpdatePayload,
  type SettingsExportRequest,
  type SettingsExportResult,
  type SettingsImportApplyRequest,
  type SettingsImportApplyResult,
  type SettingsImportPickResult,
  type SplashActionName,
  type SplashStatePayload,
} from './types';
import {
  DEFAULT_GLOBAL_SHORTCUTS,
  GLOBAL_SHORTCUT_LABELS,
  GLOBAL_SHORTCUT_ORDER,
  loadDesktopPrefs,
  resolveShortcutsMap,
  sanitizeWindowBounds,
  saveDesktopPrefs,
  type DesktopPrefsDocument,
  type WindowBoundsRect,
} from './windowPrefs';
import {
  buildSplashStages,
  getTitleBarThemeConfig,
  normalizeWindowTheme,
  resolveInitialWindowTheme,
  SPLASH_SLOW_BOOT_THRESHOLD_MS,
  SplashHandoffCoordinator,
  SplashStateBuffer,
} from './windowChrome';
import {
  AppUpdater,
  DISABLED_MESSAGE,
  resolveUpdateFeedUrl,
  type InstallDecision,
  type UpdateStateSnapshot,
} from './updater';

declare const J4_BUILD_ENABLED: boolean;
let memoryDesktop: typeof import('./decisionMemoryDesktop') | undefined =
  typeof J4_BUILD_ENABLED !== 'undefined' && J4_BUILD_ENABLED ? require('./decisionMemoryDesktop') : undefined;
let resetMemory: (() => void) | undefined;
declare const W28_WATCH_RELAY_BUILD: boolean;
const watchRelayDesktop: typeof import('./watchRelay') | undefined =
  typeof W28_WATCH_RELAY_BUILD !== 'undefined' && W28_WATCH_RELAY_BUILD
    ? require('./watchRelay')
    : undefined;
let watchRelayHost: import('./watchRelay').WatchRelayHost | null = null;
declare const W31_LOCAL_FILES_BUILD: boolean;
const agentMaterialDesktop: typeof import('./agentMaterial') | undefined =
  typeof W31_LOCAL_FILES_BUILD !== 'undefined' && W31_LOCAL_FILES_BUILD
    ? require('./agentMaterial')
    : undefined;
let agentMaterialHost: import('./agentMaterial').AgentMaterialHost | null = null;
function revokeMainWindowMaterials(): void {
  if (!agentMaterialHost || !agentMaterialDesktop) return;
  agentMaterialHost.revokeAll();
  // Invalidate the renderer's in-memory copies too, including when Windows
  // suspends a focused window without an intervening visibility change.
  if (mainWindow && !mainWindow.isDestroyed()) {
    try {
      mainWindow.webContents.send(agentMaterialDesktop.MATERIAL_IPC_CHANNELS.REVOKE);
    } catch {
      // Host revocation is final even when the document is already gone.
    }
  }
}
let mainWindow: BrowserWindow | null = null;
let splashWindow: BrowserWindow | null = null;
let startupCoordinator: SplashHandoffCoordinator | null = null;
let splashStateBuffer: SplashStateBuffer | null = null;
let splashRevealTimer: ReturnType<typeof setTimeout> | null = null;
let splashDestroyTimer: ReturnType<typeof setTimeout> | null = null;
let splashSlowTimer: ReturnType<typeof setInterval> | null = null;
let backendStartInFlight = false;
let isHandingOffSplash = false;
let splashLoadFailed = false;
let floatingWindow: BrowserWindow | null = null;
let floatingOpacity = 0.92;
let floatingAlwaysOnTop = true;
let floatingContentProtection = true;
let floatingCollapsed = false;
let floatingExpandedSize: { width: number; height: number } = { width: 400, height: 540 };
let tray: Tray | null = null;
let hasShownTrayHideHint = false;
let desktopPrefsPath = '';
let desktopPrefs: DesktopPrefsDocument = {};
let meetingTrayState: MeetingTrayStatePayload = {
  state: 'idle',
  elapsedLabel: '00:00',
  hasError: false,
};
let globalShortcutStatuses: GlobalShortcutStatus[] = GLOBAL_SHORTCUT_ORDER.map((id) => ({
  id,
  label: GLOBAL_SHORTCUT_LABELS[id],
  accelerator: DEFAULT_GLOBAL_SHORTCUTS[id],
  registered: false,
  conflict: false,
}));
let backendManager: BackendManager | null = null;
let secretStore: SecretStore | null = null;
let dataDir = '';
let lastSecretSyncAt: number | null = null;
let lastSecretSyncError: string | null = null;

/**
 * M21-FE-002 — app quit three-stage state:
 *   idle → quit-intent（退出意图已确认）→ cleaning（正在清理：等目标会议结束 → 后端回收）→ cleaned（已清理）
 * Only 'cleaned' lets before-quit pass; every earlier stage is intercepted exactly once.
 * Replaces the old single isQuitting latch whose early-set made before-quit skip backendManager.stop().
 */
export type AppQuitPhase = 'idle' | 'quit-intent' | 'cleaning' | 'cleaned';
let appQuitPhase: AppQuitPhase = 'idle';
let appQuitFlowPromise: Promise<void> | null = null;
let quitPromptInFlight = false;

function isAppQuitActive(): boolean {
  return appQuitPhase !== 'idle';
}

let currentWindowTheme: ResolvedWindowTheme = 'light';
let currentRuntimeProfile: RuntimeProfile = 'development';
/** Wave 18 / M18-FE-001：主进程按天滚动文件日志（`<MC_DATA_DIR>/logs/electron-YYYY-MM-DD.log`） */
let mainFileLogger: ElectronFileLogger | null = null;
/** Wave 18 / M18-FE-003：自动更新（未配置更新源时保持禁用，不发起任何请求） */
let appUpdater: AppUpdater | null = null;

/**
 * Writes one main-process log line to the console and to the sanitized daily file log.
 * The file logger redacts Tokens / API keys / proxy passwords before anything hits the disk.
 */
function logMain(level: 'info' | 'warn' | 'error', message: string): void {
  const line = `[MeetingCopilot] ${message}`;
  if (level === 'error') {
    console.error(line);
  } else if (level === 'warn') {
    console.warn(line);
  } else {
    console.log(line);
  }
  try {
    mainFileLogger?.write(level, message, [
      backendManager?.getConnectionInfo().token ?? '',
      process.env.MC_AUTH_TOKEN ?? '',
    ]);
  } catch {
    // Logging must never break the main process
  }
}

/** Real log directory (`MC_DATA_DIR/logs`), shared with the backend daily logs. */
function getLogsDirectory(): string {
  return dataDir ? resolveLogsDir(dataDir) : '';
}

/**
 * Opens the real log directory (`MC_DATA_DIR/logs`) in the OS file manager.
 * Exported with an explicit `logsDir` parameter so the IPC path can be unit-tested
 * without booting windows / the backend sidecar.
 */
export async function openLogsDirectory(
  logsDir: string = getLogsDirectory(),
): Promise<OpenLogsDirectoryResult> {
  if (!logsDir) {
    return { opened: false, path: '', error: '日志目录尚未初始化' };
  }
  try {
    fs.mkdirSync(logsDir, { recursive: true });
    const errorMessage = await shell.openPath(logsDir);
    if (errorMessage) {
      logMain('warn', `Failed to open logs directory: ${errorMessage}`);
      return { opened: false, path: logsDir, error: errorMessage };
    }
    logMain('info', `Opened logs directory ${logsDir}`);
    return { opened: true, path: logsDir };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    logMain('warn', `Failed to open logs directory: ${message}`);
    return { opened: false, path: logsDir, error: message };
  }
}

function buildUnconfiguredUpdateState(): UpdateStateSnapshot {
  return {
    phase: 'disabled',
    configured: false,
    feedUrl: null,
    currentVersion: app.getVersion(),
    availableVersion: null,
    progressPercent: null,
    message: DISABLED_MESSAGE,
    error: null,
    checkedAt: null,
    installDeferred: false,
    installOnQuit: false,
  };
}

function broadcastUpdateState(snapshot: UpdateStateSnapshot): void {
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed() && win !== splashWindow) {
      try {
        win.webContents.send(IPC_CHANNELS.UPDATE_STATE_CHANGED, snapshot);
      } catch {
        // ignore tearing down windows
      }
    }
  }
}

/** 下载完成后的安装确认（仅在会议未进行时弹出）。 */
async function showUpdateInstallPrompt(info: {
  version: string;
  currentVersion: string;
}): Promise<InstallDecision> {
  const parent =
    mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible() ? mainWindow : undefined;
  const options: Electron.MessageBoxOptions = {
    type: 'info',
    title: 'Meeting Copilot 更新已下载完成',
    message: info.version ? `新版本 v${info.version} 已下载完成` : '新版本已下载完成',
    detail:
      '「立即重启安装」将关闭应用并安装更新；「重启后安装」将在下次退出并重启时自动安装。当前会议数据不受影响。',
    buttons: ['立即重启安装', '重启后安装'],
    defaultId: 0,
    cancelId: 1,
  };
  const result = parent
    ? await dialog.showMessageBox(parent, options)
    : await dialog.showMessageBox(options);
  return result.response === 0 ? 'install-now' : 'later';
}

/**
 * Wave 18 / M18-FE-003：初始化自动更新。
 * `electron-updater` 在此惰性加载（避免未启动时进入模块图）；未配置 `MC_UPDATE_URL` /
 * `app-update.yml` 时 `AppUpdater.start()` 直接返回，不发起任何请求。
 */
function initAppUpdater(): void {
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { autoUpdater } = require('electron-updater') as typeof import('electron-updater');
    appUpdater = new AppUpdater({
      autoUpdater,
      resolveFeedUrl: () =>
        resolveUpdateFeedUrl({
          env: process.env,
          isPackaged: app.isPackaged,
          resourcesPath: process.resourcesPath,
        }),
      currentVersion: () => app.getVersion(),
      isMeetingActive: () =>
        meetingTrayState.state === 'listening' || meetingTrayState.state === 'paused',
      promptInstall: (info) => showUpdateInstallPrompt(info),
      log: logMain,
    });
    appUpdater.onStateChange((snapshot) => broadcastUpdateState(snapshot));
    appUpdater.start();
  } catch (err) {
    appUpdater = null;
    logMain(
      'error',
      `Auto-update initialization failed: ${err instanceof Error ? err.message : String(err)}`,
    );
  }
}

export function resolveDesktopRuntimeProfile(
  rawEnvProfile: string | undefined,
  isPackaged: boolean,
): RuntimeProfile {
  const cleaned = (rawEnvProfile ?? '').trim().toLowerCase();
  if (cleaned === 'production') {
    return 'production';
  }
  if (cleaned === 'development') {
    return 'development';
  }
  return isPackaged ? 'production' : 'development';
}

const PENDING_IMPORT_TTL_MS = 15 * 60 * 1000;
const MAX_PENDING_IMPORTS = 5;
const pendingSettingsImports = new Map<
  string,
  { document: PortableSettingsDocument; createdAt: number }
>();
const inFlightImportTokens = new Set<string>();

function prunePendingImports(): void {
  const cutoff = Date.now() - PENDING_IMPORT_TTL_MS;
  for (const [token, entry] of pendingSettingsImports.entries()) {
    if (entry.createdAt < cutoff && !inFlightImportTokens.has(token)) {
      pendingSettingsImports.delete(token);
    }
  }
  while (pendingSettingsImports.size > MAX_PENDING_IMPORTS) {
    let evicted = false;
    for (const key of pendingSettingsImports.keys()) {
      if (!inFlightImportTokens.has(key)) {
        pendingSettingsImports.delete(key);
        evicted = true;
        break;
      }
    }
    if (!evicted) {
      break;
    }
  }
}

function readBoundedSettingsFile(filePath: string): string {
  let lstat: fs.Stats;
  try {
    lstat = fs.lstatSync(filePath);
  } catch {
    throw new SettingsTransferError('INVALID_FORMAT', '无法读取所选配置文件（文件可能已移动或删除）');
  }
  if (lstat.isSymbolicLink()) {
    throw new SettingsTransferError('INVALID_FORMAT', '出于安全限制，不支持导入符号链接配置文件');
  }
  if (!lstat.isFile()) {
    throw new SettingsTransferError('INVALID_FORMAT', '所选路径不是有效文件');
  }

  const fd = fs.openSync(filePath, 'r');
  try {
    const fstat = fs.fstatSync(fd);
    if (!fstat.isFile()) {
      throw new SettingsTransferError('INVALID_FORMAT', '所选路径不是有效文件');
    }
    if (fstat.size > MAX_SETTINGS_IMPORT_BYTES) {
      throw new SettingsTransferError('FILE_TOO_LARGE', '配置文件体积超过 2 MB 上限');
    }
    const maxRead = MAX_SETTINGS_IMPORT_BYTES + 1;
    const chunks: Buffer[] = [];
    let total = 0;
    const chunkBuf = Buffer.allocUnsafe(64 * 1024);
    while (total < maxRead) {
      const toRead = Math.min(chunkBuf.length, maxRead - total);
      const bytesRead = fs.readSync(fd, chunkBuf, 0, toRead, null);
      if (bytesRead <= 0) {
        break;
      }
      chunks.push(Buffer.from(chunkBuf.subarray(0, bytesRead)));
      total += bytesRead;
    }
    if (total > MAX_SETTINGS_IMPORT_BYTES) {
      throw new SettingsTransferError('FILE_TOO_LARGE', '配置文件体积超过 2 MB 上限');
    }
    return Buffer.concat(chunks, total).toString('utf8');
  } finally {
    fs.closeSync(fd);
  }
}

export function clampFloatingOpacity(value: number | undefined, fallback = 0.92): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return fallback;
  }
  return Math.min(1.0, Math.max(0.5, Number(value.toFixed(2))));
}

function getFloatingWindowState(): FloatingWindowState {
  const isOpen = Boolean(
    floatingWindow && !floatingWindow.isDestroyed() && floatingWindow.isVisible(),
  );
  return {
    open: isOpen,
    opacity: floatingOpacity,
    alwaysOnTop: floatingAlwaysOnTop,
    contentProtection: floatingContentProtection,
    collapsed: floatingCollapsed,
  };
}

function persistDesktopPrefs(): void {
  if (!desktopPrefsPath) {
    return;
  }
  saveDesktopPrefs(desktopPrefsPath, desktopPrefs);
}

function sendGlobalActionToRenderers(action: GlobalActionName): void {
  const targets = [mainWindow, floatingWindow].filter(
    (w): w is BrowserWindow => Boolean(w && !w.isDestroyed()),
  );
  for (const win of targets) {
    try {
      win.webContents.send(IPC_CHANNELS.GLOBAL_ACTION, action);
    } catch {
      // ignore tearing down windows
    }
  }
}

function showDesktopNotification(payload: DesktopNotificationPayload): void {
  try {
    if (!Notification.isSupported()) {
      return;
    }
    const notif = new Notification({
      title: payload.title,
      body: payload.body,
      silent: false,
    });
    notif.on('click', () => {
      focusMainWindow();
    });
    notif.show();
  } catch {
    // Ignore in headless/CI environments
  }
}

function updateTrayUi(): void {
  if (!tray || tray.isDestroyed()) {
    return;
  }
  const stateLabel =
    meetingTrayState.state === 'listening'
      ? `录音中 ${meetingTrayState.elapsedLabel}`
      : meetingTrayState.state === 'paused'
        ? `已暂停 ${meetingTrayState.elapsedLabel}`
        : '空闲待命';
  const suffix = meetingTrayState.hasError ? ' · 连接异常' : '';
  tray.setToolTip(`Meeting Copilot — ${stateLabel}${suffix}`);

  const isRecording = meetingTrayState.state === 'listening';
  const isPaused = meetingTrayState.state === 'paused';
  const recordMenuLabel = isRecording
    ? '暂停记录 (Alt+Shift+R)'
    : isPaused
      ? '继续记录 (Alt+Shift+R)'
      : '开始实时记录 (Alt+Shift+R)';

  const menu = Menu.buildFromTemplate([
    {
      label: `状态：${stateLabel}${suffix}`,
      enabled: false,
    },
    { type: 'separator' },
    {
      label: '显示主窗口',
      click: () => focusMainWindow(),
    },
    {
      label: '显示 / 隐藏悬浮窗 (Alt+Shift+M)',
      click: () => toggleFloatingWindow(),
    },
    { type: 'separator' },
    {
      label: recordMenuLabel,
      click: () => sendGlobalActionToRenderers('toggle-recording'),
    },
    {
      label: '结束当前会议',
      enabled: isRecording || isPaused,
      click: () => {
        focusMainWindow();
        sendGlobalActionToRenderers('stop-meeting');
      },
    },
    { type: 'separator' },
    ...(app.isPackaged && !isolated ? [{
      label: 'J4 本机决定 · 启用与回退说明',
      click: () => showReleaseHelp(candidate?.official === true),
    }] : []),
    {
      label: '退出 Meeting Copilot',
      click: () => void requestAppQuit(),
    },
  ]);
  tray.setContextMenu(menu);
}

function createSystemTray(): void {
  if (tray && !tray.isDestroyed()) {
    return;
  }
  try {
    const iconPath = resolveWindowIconPath();
    const trayIcon = iconPath
      ? nativeImage.createFromPath(iconPath)
      : nativeImage.createEmpty();
    tray = new Tray(trayIcon);
    tray.on('click', () => {
      if (
        (meetingTrayState.state === 'listening' || meetingTrayState.state === 'paused') &&
        floatingWindow &&
        !floatingWindow.isDestroyed()
      ) {
        floatingWindow.show();
        floatingWindow.focus();
      } else {
        focusMainWindow();
      }
    });
    updateTrayUi();
  } catch {
    // Ignore tray creation failure in headless CI environments
  }
}

const QUIT_MEETING_STOP_TIMEOUT_MS = 25_000;

function appQuitDiagnostics(): string {
  return (
    `electronPid=${process.pid} backendPid=${backendManager?.getChildPid() ?? 'null'} ` +
    `port=${backendManager?.getListeningPort() ?? 'null'} meetingState=${meetingTrayState.state}`
  );
}

/**
 * M21-FE-002: after the quit confirmation, ask the renderer to run the same
 * confirmStopMeeting flow (stop once → idle → verify ended by meeting id).
 * No new IPC/preload channel: the renderer installs `window.__mcQuitStopMeeting`
 * (App.tsx) and this reads its result via Electron's built-in executeJavaScript.
 */
async function requestRendererQuitStop(
  timeoutMs: number = QUIT_MEETING_STOP_TIMEOUT_MS,
): Promise<'done' | 'error' | 'timeout' | 'unavailable'> {
  const win = mainWindow;
  if (!win || win.isDestroyed()) {
    return 'unavailable';
  }
  let timer: ReturnType<typeof setTimeout> | null = null;
  try {
    const outcome = await Promise.race<unknown>([
      win.webContents.executeJavaScript(
        'window.__mcQuitStopMeeting ? window.__mcQuitStopMeeting() : "unavailable"',
      ) as Promise<unknown>,
      new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), timeoutMs);
      }),
    ]);
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    if (outcome === 'done' || outcome === 'idle') return 'done';
    if (outcome === 'error') return 'error';
    if (outcome === null) return 'timeout';
    return 'unavailable';
  } catch (err) {
    if (timer !== null) clearTimeout(timer);
    logMain(
      'error',
      `Quit meeting stop request failed: ${err instanceof Error ? err.message : String(err)}`,
    );
    return 'error';
  }
}

async function failAppQuitFlow(detail: string): Promise<void> {
  appQuitPhase = 'idle';
  appQuitFlowPromise = null;
  logMain('warn', `App quit cancelled: ${detail}`);
  try {
    await dialog.showMessageBox({
      type: 'warning',
      title: '退出未完成',
      message: '未能确认当前会议已结束，已取消退出。',
      detail,
      buttons: ['知道了'],
      defaultId: 0,
    });
  } catch {
    // Ignore dialog failures in headless environments
  }
}

async function runAppQuitFlow(): Promise<void> {
  try {
    appQuitPhase = 'cleaning';
    revokeMainWindowMaterials();
    logMain('info', `App quit cleanup started (${appQuitDiagnostics()})`);
    if (meetingTrayState.state === 'listening' || meetingTrayState.state === 'paused') {
      const outcome = await requestRendererQuitStop();
      if (outcome !== 'done') {
        const detail =
          outcome === 'timeout'
            ? '等待会议结束确认超时，已取消退出。请返回主窗口确认会议状态后重试。'
            : outcome === 'unavailable'
              ? '主窗口不可用，未能确认会议结束，已取消退出。'
              : '会议结束请求失败，已取消退出。';
        await failAppQuitFlow(detail);
        return;
      }
    }
    if (backendManager) {
      await backendManager.stop();
    }
    appQuitPhase = 'cleaned';
    logMain('info', `App quit cleanup complete (${appQuitDiagnostics()})`);
    app.quit();
  } catch (err) {
    await failAppQuitFlow(
      `退出清理异常：${err instanceof Error ? err.message : String(err)}，已取消退出。`,
    );
  }
}

async function beginAppQuitFlow(): Promise<void> {
  if (appQuitFlowPromise) {
    return appQuitFlowPromise;
  }
  if (appQuitPhase !== 'idle') {
    return;
  }
  appQuitPhase = 'quit-intent';
  logMain('info', `App quit intent confirmed (${appQuitDiagnostics()})`);
  appQuitFlowPromise = runAppQuitFlow();
  await appQuitFlowPromise;
}

function upgradingOnStartup(): boolean {
  return candidate?.official === true && (backendStartInFlight || backendManager?.getConnectionInfo().state === 'starting');
}

export async function requestAppQuit(): Promise<void> {
  if (upgradingOnStartup()) {
    dialog.showMessageBoxSync({
      type: 'info', title: 'Meeting Copilot', message: '正在检查或升级会议库，请等待启动完成后再退出。',
      buttons: ['知道了'],
    });
    return;
  }
  if (appQuitPhase !== 'idle' || quitPromptInFlight) {
    return;
  }
  quitPromptInFlight = true;
  try {
    if (meetingTrayState.state === 'listening' || meetingTrayState.state === 'paused') {
      const parent =
        mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible()
          ? mainWindow
          : undefined;
      const result = parent
        ? await dialog.showMessageBox(parent, {
            type: 'warning',
            title: '正在记录会议',
            message: '当前会议仍在录音/暂停中，确定要退出 Meeting Copilot 吗？',
            detail: '退出将中断当前会议转写。建议先结束会议或保持最小化到托盘运行。',
            buttons: ['继续录音', '结束并退出'],
            defaultId: 0,
            cancelId: 0,
          })
        : await dialog.showMessageBox({
            type: 'warning',
            title: '正在记录会议',
            message: '当前会议仍在录音/暂停中，确定要退出 Meeting Copilot 吗？',
            detail: '退出将中断当前会议转写。建议先结束会议或保持最小化到托盘运行。',
            buttons: ['继续录音', '结束并退出'],
            defaultId: 0,
            cancelId: 0,
          });
      if (result.response !== 1) {
        return;
      }
    }
    await beginAppQuitFlow();
  } finally {
    quitPromptInFlight = false;
  }
}

function handleBossHideAll(): void {
  if (floatingWindow && !floatingWindow.isDestroyed() && floatingWindow.isVisible()) {
    floatingWindow.hide();
  }
  if (mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible()) {
    mainWindow.hide();
  }
}

function registerConfiguredGlobalShortcuts(): GlobalShortcutStatus[] {
  try {
    globalShortcut.unregisterAll();
  } catch {
    // ignore
  }
  const resolved = resolveShortcutsMap(desktopPrefs.shortcuts);
  const statuses: GlobalShortcutStatus[] = [];

  const handlers: Record<GlobalShortcutId, () => void> = {
    toggle_floating: () => {
      toggleFloatingWindow();
    },
    toggle_recording: () => {
      sendGlobalActionToRenderers('toggle-recording');
    },
    explain_now: () => {
      sendGlobalActionToRenderers('explain-now');
    },
    focus_ask: () => {
      setFloatingWindowOptions({ open: true, collapsed: false });
      sendGlobalActionToRenderers('focus-ask');
    },
    bookmark_latest: () => {
      // Blind bookmark: never steal system window focus
      sendGlobalActionToRenderers('bookmark-latest');
    },
    boss_hide: () => {
      handleBossHideAll();
    },
  };

  for (const id of GLOBAL_SHORTCUT_ORDER) {
    const accelerator = resolved[id];
    let registered = false;
    try {
      registered = globalShortcut.register(accelerator, handlers[id]);
    } catch {
      registered = false;
    }
    statuses.push({
      id,
      label: GLOBAL_SHORTCUT_LABELS[id],
      accelerator,
      registered,
      conflict: !registered,
    });
  }

  // Backward-compatible alias for legacy v1.1.x muscle memory
  if (resolved.toggle_floating.toLowerCase() !== 'commandorcontrol+shift+m') {
    try {
      globalShortcut.register('CommandOrControl+Shift+M', () => {
        toggleFloatingWindow();
      });
    } catch {
      // ignore if already occupied
    }
  }

  globalShortcutStatuses = statuses;
  return statuses;
}

function buildAppStatus(): AppStatusSnapshot {
  const conn = backendManager?.getConnectionInfo();
  return {
    backendReady: conn?.state === 'ready',
    backendState: conn?.state ?? 'stopped',
    mode: conn?.mode ?? 'managed',
    runtimeProfile: conn?.runtimeProfile ?? currentRuntimeProfile,
    version: conn?.version ?? null,
    dataDir,
    encryptionAvailable: secretStore?.isEncryptionAvailable() ?? false,
    lastSecretSyncAt,
    lastSecretSyncError,
    error: conn?.error ?? null,
  };
}

function broadcastStatus(): void {
  const snapshot = buildAppStatus();
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed() && win !== splashWindow) {
      win.webContents.send(IPC_CHANNELS.BACKEND_STATUS_CHANGED, snapshot);
    }
  }
}

async function syncStoredSecretsToBackend(): Promise<SecretSyncResult> {
  if (!secretStore) {
    return {
      saved: false,
      synced: false,
      asr_configured: false,
      llm_key_count: 0,
      embedding_configured: false,
      proxy_configured: false,
      syncError: 'SecretStore not initialized',
    };
  }

  const status = secretStore.getStatus();

  if (!backendManager || backendManager.getConnectionInfo().state !== 'ready') {
    const syncError = 'Backend is not ready yet; secrets saved locally and will sync once ready.';
    lastSecretSyncError = syncError;
    broadcastStatus();
    return {
      saved: true,
      synced: false,
      asr_configured: status.asrConfigured,
      llm_key_count: status.llmKeyProfileIds.length,
      embedding_configured: status.embeddingConfigured,
      proxy_configured: status.proxyPasswordConfigured,
      syncError,
    };
  }

  try {
    const payload = secretStore.toRuntimeSecretsPayload();
    const res = await backendManager.syncSecrets(payload);
    lastSecretSyncAt = Date.now();
    lastSecretSyncError = null;
    broadcastStatus();
    return {
      saved: true,
      synced: res.synced,
      asr_configured: res.asr_configured,
      llm_key_count: res.llm_key_count,
      embedding_configured: res.embedding_configured,
      proxy_configured: res.proxy_configured,
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    lastSecretSyncError = message;
    broadcastStatus();
    return {
      saved: true,
      synced: false,
      asr_configured: status.asrConfigured,
      llm_key_count: status.llmKeyProfileIds.length,
      embedding_configured: status.embeddingConfigured,
      proxy_configured: status.proxyPasswordConfigured,
      syncError: message,
    };
  }
}

/** Wave 16 / 20 号增量裁决：本地打印纪要 PDF 的 HTML 体积上限（8 MB） */
const MAX_SUMMARY_PDF_HTML_BYTES = 8 * 1024 * 1024;

/**
 * Sanitize the renderer-supplied suggested filename into a single safe PDF basename.
 * Path separators, Windows-reserved characters and control chars are replaced so the
 * Save dialog default path can never escape the user's Documents directory.
 */
function sanitizePdfFilename(raw: unknown): string {
  const cleaned = (typeof raw === 'string' ? raw : '')
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\.+/, '');
  const base = cleaned.slice(0, 120).trim();
  return base.toLowerCase().endsWith('.pdf') ? base : `${base || '会议纪要'}.pdf`;
}

export function registerIpcHandlers(): void {
  if (watchRelayDesktop) {
    const distUrl = pathToFileURL(path.resolve(__dirname, '..', 'dist', 'index.html')).href;
    watchRelayHost = watchRelayDesktop.registerWatchRelay({
      ipcMain,
      getMainWindow: () => mainWindow,
      getFloatingWindow: () => floatingWindow,
      distIndexUrl: distUrl,
    });
  }
  if (agentMaterialDesktop) {
    const distUrl = pathToFileURL(path.resolve(__dirname, '..', 'dist', 'index.html')).href;
    agentMaterialHost = agentMaterialDesktop.registerAgentMaterial({
      ipcMain,
      dialog,
      getMainWindow: () => mainWindow,
      distIndexUrl: distUrl,
    });
  }
  ipcMain.handle(
    IPC_CHANNELS.EXPORT_SUMMARY_PDF,
    async (_event, req: ExportSummaryPdfRequest): Promise<ExportSummaryPdfResult> => {
      const html = typeof req?.html === 'string' ? req.html : '';
      if (!html.trim()) {
        throw new Error('导出内容为空，无法生成 PDF');
      }
      if (Buffer.byteLength(html, 'utf-8') > MAX_SUMMARY_PDF_HTML_BYTES) {
        throw new Error('纪要内容过长，超出本地 PDF 导出上限（8 MB）');
      }

      const parentWin = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
      const dialogOptions: Electron.SaveDialogOptions = {
        title: '导出会议纪要 PDF',
        defaultPath: path.join(
          app.getPath('documents'),
          sanitizePdfFilename(req?.suggestedFilename),
        ),
        filters: [{ name: 'PDF 文档 (*.pdf)', extensions: ['pdf'] }],
      };
      const saveResult = parentWin
        ? await dialog.showSaveDialog(parentWin, dialogOptions)
        : await dialog.showSaveDialog(dialogOptions);

      if (saveResult.canceled || !saveResult.filePath) {
        return { canceled: true };
      }

      const targetPath = saveResult.filePath.toLowerCase().endsWith('.pdf')
        ? saveResult.filePath
        : `${saveResult.filePath}.pdf`;
      const tempHtmlPath = path.join(
        app.getPath('temp'),
        `meeting-copilot-summary-${crypto.randomUUID()}.html`,
      );
      let printWindow: BrowserWindow | null = null;
      try {
        await fs.promises.writeFile(tempHtmlPath, html, { encoding: 'utf-8', mode: 0o600 });
        printWindow = new BrowserWindow({
          show: false,
          width: 794,
          height: 1123,
          webPreferences: {
            sandbox: true,
            contextIsolation: true,
            nodeIntegration: false,
            javascript: false,
            webviewTag: false,
            devTools: false,
          },
        });
        printWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
        printWindow.webContents.on('will-navigate', (event) => {
          event.preventDefault();
        });
        await printWindow.loadFile(tempHtmlPath);
        const pdfBuffer = await printWindow.webContents.printToPDF({
          printBackground: true,
          pageSize: 'A4',
          margins: { top: 0.4, bottom: 0.4, left: 0.4, right: 0.4 },
        });
        await fs.promises.writeFile(targetPath, pdfBuffer);
        return { canceled: false, filePath: targetPath };
      } finally {
        if (printWindow && !printWindow.isDestroyed()) {
          printWindow.destroy();
        }
        // Temp HTML holds meeting content: always delete it, even on failure
        await fs.promises.rm(tempHtmlPath, { force: true }).catch(() => undefined);
      }
    },
  );

  ipcMain.handle(IPC_CHANNELS.GET_BACKEND_CONNECTION, () => {
    if (!backendManager) {
      throw new Error('BackendManager not initialized');
    }
    return backendManager.getConnectionInfo();
  });

  ipcMain.handle(IPC_CHANNELS.GET_APP_STATUS, () => buildAppStatus());

  ipcMain.handle(IPC_CHANNELS.GET_APP_VERSION, () => app.getVersion());

  ipcMain.handle(IPC_CHANNELS.OPEN_LOGS_DIRECTORY, () => openLogsDirectory());

  ipcMain.handle(IPC_CHANNELS.GET_UPDATE_STATE, () =>
    appUpdater ? appUpdater.getState() : buildUnconfiguredUpdateState(),
  );

  ipcMain.handle(IPC_CHANNELS.CHECK_FOR_UPDATES, async () =>
    appUpdater ? appUpdater.checkNow() : buildUnconfiguredUpdateState(),
  );

  ipcMain.handle(IPC_CHANNELS.INSTALL_UPDATE_NOW, () => appUpdater?.installNow() ?? false);

  ipcMain.handle(IPC_CHANNELS.DEFER_UPDATE_INSTALL, () => appUpdater?.deferInstall() ?? false);

  ipcMain.handle(IPC_CHANNELS.GET_MCP_CONFIG_INFO, () =>
    resolveMcpConfigInfo({
      isPackaged: app.isPackaged,
      resourcesPath: process.resourcesPath,
      dataDir,
    }),
  );

  ipcMain.handle(
    IPC_CHANNELS.TEST_MCP_CONNECTION,
    async (
      _event,
      opts?: { overrideLauncherPath?: string; overrideDbPath?: string },
    ) =>
      runMcpSelfCheck({
        isPackaged: app.isPackaged,
        resourcesPath: process.resourcesPath,
        dataDir,
        overrideLauncherPath: opts?.overrideLauncherPath,
        overrideDbPath: opts?.overrideDbPath,
      }),
  );

  ipcMain.handle(IPC_CHANNELS.GET_SECRET_STATUS, () => {
    if (!secretStore) {
      throw new Error('SecretStore not initialized');
    }
    return secretStore.getStatus();
  });

  ipcMain.handle(IPC_CHANNELS.GET_SYSTEM_PROXY_INFO, async () =>
    resolveSystemProxy(session.defaultSession),
  );

  ipcMain.handle(
    IPC_CHANNELS.SAVE_SECRETS,
    async (_event, patch: SecretUpdatePayload): Promise<SecretSyncResult> => {
      if (!secretStore) {
        throw new Error('SecretStore not initialized');
      }
      secretStore.updateSecrets(patch);
      return syncStoredSecretsToBackend();
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.CLEAR_SECRET,
    async (_event, target: SecretClearTarget): Promise<SecretSyncResult> => {
      if (!secretStore) {
        throw new Error('SecretStore not initialized');
      }
      secretStore.clearSecret(target);
      return syncStoredSecretsToBackend();
    },
  );

  ipcMain.handle(IPC_CHANNELS.RESTART_BACKEND, async () => {
    if (!backendManager) {
      throw new Error('BackendManager not initialized');
    }
    // Acquire before restart() awaits stop(): the old child is still reported as
    // ready during teardown. Splash retry and settings share this same gate.
    if (backendStartInFlight || isAppQuitActive()) {
      throw Error('本地服务正在启动或退出，请稍候');
    }
    backendStartInFlight = true;
    try {
      const conn = await backendManager.restart();
      if (conn.state === 'ready') {
        await syncStoredSecretsToBackend();
      }
      return conn;
    } finally {
      backendStartInFlight = false;
    }
  });

  ipcMain.handle(IPC_CHANNELS.TOGGLE_FLOATING_WINDOW, () => toggleFloatingWindow());

  ipcMain.handle(
    IPC_CHANNELS.SET_FLOATING_WINDOW_OPTIONS,
    (_event, opts: FloatingWindowOptionsPatch): FloatingWindowState =>
      setFloatingWindowOptions(opts ?? {}),
  );

  ipcMain.handle(IPC_CHANNELS.GET_FLOATING_WINDOW_STATE, () => getFloatingWindowState());

  ipcMain.handle(
    IPC_CHANNELS.SET_TITLE_BAR_THEME,
    (_event, theme: ResolvedWindowTheme): void => {
      applyMainWindowTheme(normalizeWindowTheme(theme));
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.EXPORT_SETTINGS_BUNDLE,
    async (_event, req: SettingsExportRequest): Promise<SettingsExportResult> => {
      let secretBundle: SecretBundle | undefined;
      if (req?.includeSecrets) {
        if (!secretStore || !secretStore.isEncryptionAvailable()) {
          throw new Error('系统安全加密（DPAPI）不可用，无法读取已保存的 API 密钥');
        }
        secretBundle = secretStore.load();
      }

      // Validate settings & passphrase BEFORE prompting OS Save dialog
      const { document, includedSecrets, secretCount } = createExportDocument({
        settings: req?.settings,
        uiPreferences: req?.uiPreferences,
        appVersion: app.getVersion(),
        includeSecrets: Boolean(req?.includeSecrets),
        secretBundle,
        passphrase: req?.passphrase,
      });

      const parentWin = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
      const dialogOptions: Electron.SaveDialogOptions = {
        title: '导出 Meeting Copilot 系统设置',
        defaultPath: path.join(app.getPath('documents'), buildDefaultExportFilename()),
        filters: [
          { name: 'Meeting Copilot 配置文件 (*.mc-settings.json)', extensions: ['json'] },
        ],
      };
      const saveResult = parentWin
        ? await dialog.showSaveDialog(parentWin, dialogOptions)
        : await dialog.showSaveDialog(dialogOptions);

      if (saveResult.canceled || !saveResult.filePath) {
        return { canceled: true, includedSecrets: false, secretCount: 0 };
      }

      const targetPath = saveResult.filePath;
      const tmpPath = `${targetPath}.${process.pid}.${Date.now()}.tmp`;
      try {
        fs.writeFileSync(tmpPath, JSON.stringify(document, null, 2), {
          encoding: 'utf8',
          mode: 0o600,
        });
        fs.renameSync(tmpPath, targetPath);
      } catch (err) {
        try {
          if (fs.existsSync(tmpPath)) {
            fs.unlinkSync(tmpPath);
          }
        } catch {
          // Ignore temp cleanup error
        }
        throw err;
      }

      return {
        canceled: false,
        filePath: targetPath,
        includedSecrets,
        secretCount,
      };
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.PICK_SETTINGS_IMPORT_BUNDLE,
    async (): Promise<SettingsImportPickResult> => {
      prunePendingImports();
      const parentWin = mainWindow && !mainWindow.isDestroyed() ? mainWindow : undefined;
      const dialogOptions: Electron.OpenDialogOptions = {
        title: '选择要导入的 Meeting Copilot 系统设置文件',
        properties: ['openFile'],
        filters: [
          { name: 'Meeting Copilot 配置文件 (*.json)', extensions: ['json'] },
          { name: '所有文件', extensions: ['*'] },
        ],
      };
      const openResult = parentWin
        ? await dialog.showOpenDialog(parentWin, dialogOptions)
        : await dialog.showOpenDialog(dialogOptions);

      if (openResult.canceled || openResult.filePaths.length === 0) {
        return { canceled: true };
      }

      const filePath = openResult.filePaths[0];
      const rawText = readBoundedSettingsFile(filePath);
      const { document, preview } = parseSettingsBundleText(rawText);

      const importToken = crypto.randomBytes(24).toString('hex');
      pendingSettingsImports.set(importToken, { document, createdAt: Date.now() });
      prunePendingImports();

      return {
        canceled: false,
        importToken,
        fileName: path.basename(filePath),
        preview,
      };
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.APPLY_SETTINGS_IMPORT_BUNDLE,
    async (_event, req: SettingsImportApplyRequest): Promise<SettingsImportApplyResult> => {
      prunePendingImports();
      const token = typeof req?.importToken === 'string' ? req.importToken : '';
      const pending = pendingSettingsImports.get(token);
      if (!pending) {
        throw new Error('导入会话已失效或过期，请重新选择配置文件');
      }
      if (inFlightImportTokens.has(token)) {
        throw new Error('正在导入当前配置，请勿重复提交');
      }
      if (!backendManager || backendManager.getConnectionInfo().state !== 'ready') {
        throw new Error('本地引擎尚未就绪，请等待引擎就绪后重试导入');
      }

      inFlightImportTokens.add(token);
      try {
        const { document } = pending;
        let decryptedBundle: SecretBundle | null = null;
        let secretCount = 0;

        if (document.includes_secrets && document.encrypted_secrets) {
          if (!secretStore || !secretStore.isEncryptionAvailable()) {
            throw new Error('当前系统安全加密（DPAPI）不可用，无法安全写入导入的 API 密钥');
          }
          // Verify passphrase + AEAD AAD binding settings BEFORE touching SecretStore or SQLite
          decryptedBundle = decryptSecretBundle(
            document.encrypted_secrets,
            req?.passphrase ?? '',
            document.settings,
          );
          secretCount = countSecretsInBundle(decryptedBundle);
        }

        // Read authoritative local hardware audio IDs and network policy from the backend
        const currentBackendSettings = await backendManager.getSettings();
        const mergedPayload = mergeImportedSettingsPreservingMachineConfig(
          document.settings,
          currentBackendSettings,
        );

        let previousSecrets: SecretBundle | null = null;
        let secretsOverwritten = false;
        let secretSyncResult: SecretSyncResult | undefined;
        let appliedSettings: Record<string, unknown>;

        try {
          if (decryptedBundle && secretStore) {
            previousSecrets = secretStore.load();
            secretStore.save({
              ...decryptedBundle,
              ...(previousSecrets.proxy_password
                ? { proxy_password: previousSecrets.proxy_password }
                : {}),
            });
            secretsOverwritten = true;
            secretSyncResult = await syncStoredSecretsToBackend();
            if (!secretSyncResult.synced) {
              throw new Error(
                secretSyncResult.syncError || '同步导入的 API 密钥至本地后端失败',
              );
            }
          }

          appliedSettings = await backendManager.updateSettings(mergedPayload);
        } catch (commitErr) {
          // Roll back target PC's prior secrets so a mid-import failure never causes split-brain or key loss
          if (secretsOverwritten && previousSecrets && secretStore) {
            try {
              secretStore.save(previousSecrets);
              await syncStoredSecretsToBackend();
            } catch (rollbackErr) {
              logMain(
                'error',
                `Failed to roll back secrets after import error: ${
                  rollbackErr instanceof Error ? rollbackErr.message : String(rollbackErr)
                }`,
              );
            }
          }
          throw commitErr;
        }

        pendingSettingsImports.delete(token);

        return {
          settings: document.settings,
          appliedSettings,
          uiPreferences: document.ui_preferences,
          secretsImported: Boolean(decryptedBundle),
          secretCount,
          secretStatus: secretStore?.getStatus(),
          secretSyncResult,
        };
      } finally {
        inFlightImportTokens.delete(token);
      }
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.UPDATE_MEETING_TRAY_STATE,
    (_event, payload: MeetingTrayStatePayload) => {
      if (payload && typeof payload === 'object') {
        const nextError = Boolean(payload.hasError);
        const becameError = nextError && !meetingTrayState.hasError && payload.state !== 'idle';
        meetingTrayState = {
          state: payload.state,
          elapsedLabel: payload.elapsedLabel || '00:00',
          hasError: nextError,
        };
        updateTrayUi();
        // Wave 18 / M18-FE-003：会议结束后补弹被推迟的更新安装提示
        appUpdater?.notifyMeetingStateChanged();
        if (becameError) {
          showDesktopNotification({
            title: 'Meeting Copilot 连接异常',
            body: '实时转写或音频采集连接出现异常，点击返回检查。',
          });
        }
      }
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.SHOW_NOTIFICATION,
    (_event, payload: DesktopNotificationPayload) => {
      if (payload && payload.title) {
        showDesktopNotification(payload);
      }
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.OPEN_MAIN_CITATION,
    (_event, payload: OpenMainCitationPayload) => {
      focusMainWindow();
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send(IPC_CHANNELS.OPEN_CITATION_EVENT, payload);
      }
    },
  );

  ipcMain.handle(IPC_CHANNELS.GET_GLOBAL_SHORTCUTS, () => globalShortcutStatuses);

  ipcMain.handle(
    IPC_CHANNELS.SET_GLOBAL_SHORTCUTS,
    (_event, patch: Partial<Record<GlobalShortcutId, string>>) => {
      desktopPrefs.shortcuts = {
        ...(desktopPrefs.shortcuts ?? {}),
        ...(patch ?? {}),
      };
      persistDesktopPrefs();
      return registerConfiguredGlobalShortcuts();
    },
  );

  ipcMain.handle(IPC_CHANNELS.RESET_GLOBAL_SHORTCUTS, () => {
    delete desktopPrefs.shortcuts;
    persistDesktopPrefs();
    return registerConfiguredGlobalShortcuts();
  });

  ipcMain.on(SPLASH_ACTION_CHANNEL, (event, action: SplashActionName) => {
    if (!splashWindow || splashWindow.isDestroyed() || event.sender !== splashWindow.webContents) {
      return;
    }
    if (action === 'retry') {
      if (backendStartInFlight || isAppQuitActive() || isHandingOffSplash) {
        return;
      }
      if (splashStateBuffer) {
        const resetPayload = splashStateBuffer.resetForRetry({
          progress: 56,
          mode: 'normal',
          status: '第 2 / 4 步 · 正在重新启动本地语音与检索推理引擎…',
          stages: buildSplashStages(1),
        });
        if (resetPayload) {
          sendSplashPayload(resetPayload);
        }
      }
      startupCoordinator?.resumeAfterRetry();
      void startBackendWithSplashFeedback({ isRetry: true });
    } else if (action === 'open-logs') {
      // Wave 18 / M18-FE-001：打开真实日志目录（MC_DATA_DIR/logs），不再是数据目录
      void openLogsDirectory();
    } else if (action === 'enter-anyway') {
      clearSplashSlowTimer();
      if (startupCoordinator) {
        startupCoordinator.forceEnterNow();
      } else {
        revealMainWindowFromSplash();
      }
    }
  });
}

function applyMainWindowTheme(theme: ResolvedWindowTheme): void {
  currentWindowTheme = theme;
  if (desktopPrefsPath && desktopPrefs.windowTheme !== theme) {
    desktopPrefs.windowTheme = theme;
    persistDesktopPrefs();
  }
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  const chrome = getTitleBarThemeConfig(theme);
  try {
    mainWindow.setBackgroundColor(chrome.backgroundColor);
  } catch {
    // Ignore on platforms/states that reject dynamic background updates
  }
  if (process.platform === 'win32' && typeof mainWindow.setTitleBarOverlay === 'function') {
    try {
      mainWindow.setTitleBarOverlay(chrome.overlay);
    } catch {
      // Ignore if titleBarOverlay is unavailable in headless/non-overlay mode
    }
  }
}

function resolveSplashHtmlPath(): string {
  const builtPath = path.resolve(__dirname, '..', 'dist', 'splash.html');
  const publicPath = path.resolve(__dirname, '..', 'public', 'splash.html');
  if (app.isPackaged) {
    return builtPath;
  }
  return fs.existsSync(publicPath) ? publicPath : builtPath;
}

function sendSplashPayload(payload: SplashStatePayload): void {
  if (!splashWindow || splashWindow.isDestroyed()) {
    return;
  }
  try {
    splashWindow.webContents.send(SPLASH_STATE_CHANNEL, payload);
  } catch {
    // Ignore if splash webContents is already tearing down
  }
}

function pushSplashState(payload: SplashStatePayload): void {
  if (!splashStateBuffer) {
    return;
  }
  const readyPayload = splashStateBuffer.merge(payload);
  if (readyPayload) {
    sendSplashPayload(readyPayload);
  }
}

function clearSplashSlowTimer(): void {
  if (splashSlowTimer !== null) {
    clearInterval(splashSlowTimer);
    splashSlowTimer = null;
  }
}

function clearSplashTimers(): void {
  clearSplashSlowTimer();
  if (splashRevealTimer !== null) {
    clearTimeout(splashRevealTimer);
    splashRevealTimer = null;
  }
  if (splashDestroyTimer !== null) {
    clearTimeout(splashDestroyTimer);
    splashDestroyTimer = null;
  }
}

function createSplashWindow(theme: ResolvedWindowTheme): BrowserWindow {
  splashLoadFailed = false;
  splashStateBuffer = new SplashStateBuffer({
    theme,
    version: app.getVersion(),
    status: '第 1 / 4 步 · 正在初始化桌面工作区…',
    progress: 24,
    mode: 'normal',
    stages: buildSplashStages(0),
  });

  const icon = resolveWindowIconPath();
  const win = new BrowserWindow({
    width: 560,
    height: 380,
    frame: false,
    transparent: true,
    resizable: false,
    maximizable: false,
    minimizable: false,
    movable: true,
    center: true,
    show: false,
    skipTaskbar: false,
    title: 'Meeting Copilot',
    backgroundColor: '#00000000',
    ...(icon ? { icon } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'splashPreload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  const handleSplashLoadFailure = (reason: string): void => {
    if (splashLoadFailed) {
      return;
    }
    splashLoadFailed = true;
    logMain('error', `Splash screen failed to load: ${reason}`);
    if (!win.isDestroyed()) {
      win.destroy();
    }
    if (splashWindow === win) {
      splashWindow = null;
    }
  };

  win.webContents.once('dom-ready', () => {
    if (splashWindow !== win || win.isDestroyed() || !splashStateBuffer) {
      return;
    }
    const flushed = splashStateBuffer.markDomReady();
    sendSplashPayload(flushed);
  });

  win.webContents.once('did-fail-load', (_event, errorCode, errorDescription) => {
    handleSplashLoadFailure(`${errorCode} ${errorDescription}`);
  });

  win.once('ready-to-show', () => {
    if (!isAppQuitActive() && !isHandingOffSplash && !splashLoadFailed && !win.isDestroyed()) {
      win.show();
      startupCoordinator?.markSplashShown();
    }
  });

  // Alt+F4 is cancellable only at 'close'. Disposing the coordinator in 'closed'
  // before a vetoed quit would leave the main window hidden, with no retry surface.
  win.on('close', (event) => {
    if (!isHandingOffSplash && !splashLoadFailed && !isAppQuitActive() && upgradingOnStartup()) {
      event.preventDefault();
      void requestAppQuit();
    }
  });

  win.on('closed', () => {
    if (splashWindow === win) {
      splashWindow = null;
    }
    // If the user explicitly closes the splash window before mainWindow appears,
    // quit cleanly instead of stranding a hidden mainWindow + backend sidecar.
    // Ignore close events caused by handoff, shutdown, or splash load failure.
    if (
      !isHandingOffSplash &&
      !isAppQuitActive() &&
      !splashLoadFailed &&
      !upgradingOnStartup() &&
      (!mainWindow || !mainWindow.isVisible())
    ) {
      startupCoordinator?.dispose();
      clearSplashTimers();
      app.quit();
    }
  });

  void win.loadFile(resolveSplashHtmlPath()).catch((err: unknown) => {
    handleSplashLoadFailure(err instanceof Error ? err.message : String(err));
  });
  return win;
}

function revealMainWindowFromSplash(): void {
  if (isAppQuitActive()) {
    return;
  }
  isHandingOffSplash = true;
  clearSplashTimers();

  if (!splashWindow || splashWindow.isDestroyed() || !splashWindow.isVisible()) {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.destroy();
      splashWindow = null;
    }
    focusMainWindow();
    return;
  }

  const state = backendManager?.getConnectionInfo().state;
  pushSplashState(state === 'ready' ? {
    status: '本地核心服务 127.0.0.1 握手成功 · 正在平滑进入工作区',
    progress: 100,
    mode: 'ready',
    stages: buildSplashStages(4),
  } : {
    status: '本地服务未就绪，进入工作区后可在设置中重试',
    mode: 'normal',
    stages: buildSplashStages(1, state === 'error' ? { failedAtIndex: 1 } : {}),
  });

  splashRevealTimer = setTimeout(() => {
    splashRevealTimer = null;
    if (isAppQuitActive()) {
      return;
    }
    pushSplashState({ exiting: true });
    splashDestroyTimer = setTimeout(() => {
      splashDestroyTimer = null;
      if (isAppQuitActive()) {
        return;
      }
      focusMainWindow();
      if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.destroy();
        splashWindow = null;
      }
    }, 220);
  }, 160);
}

function resolveWindowIconPath(): string | undefined {
  const candidate = app.isPackaged
    ? path.join(process.resourcesPath, 'icon.ico')
    : path.resolve(__dirname, '..', 'resources', 'icon.ico');
  return fs.existsSync(candidate) ? candidate : undefined;
}

function resolvePackagedBackendExecutable(): string | undefined {
  if (!app.isPackaged) {
    return undefined;
  }
  const exeName = process.platform === 'win32'
    ? 'meeting-copilot-backend.exe'
    : 'meeting-copilot-backend';
  return path.join(process.resourcesPath, 'backend', exeName);
}

function createFloatingWindow(): BrowserWindow {
  const icon = resolveWindowIconPath();
  const workAreas = screen.getAllDisplays().map((d) => d.workArea);
  const bounds = sanitizeWindowBounds(desktopPrefs.floatingBounds, workAreas, {
    width: 400,
    height: 540,
    minWidth: 340,
    minHeight: 320,
  });
  floatingExpandedSize = { width: bounds.width, height: bounds.height };
  floatingCollapsed = false;

  const win = new BrowserWindow({
    ...(bounds.x !== undefined && bounds.y !== undefined ? { x: bounds.x, y: bounds.y } : {}),
    width: bounds.width,
    height: bounds.height,
    minWidth: 340,
    minHeight: 320,
    maxWidth: 640,
    frame: false,
    alwaysOnTop: floatingAlwaysOnTop,
    opacity: floatingOpacity,
    resizable: true,
    title: 'Meeting Copilot — 悬浮窗',
    backgroundColor: '#0f172a',
    ...(icon ? { icon } : {}),
    webPreferences: {
      preload: path.join(__dirname, watchRelayDesktop ? 'w28WatchPreload.js' : 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  win.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
  win.setOpacity(floatingOpacity);
  // Wave 8 P0 (M8-FE-004): Default screen-share capture protection (Windows WDA_EXCLUDEFROMCAPTURE)
  try {
    win.setContentProtection(floatingContentProtection);
  } catch {
    // ignore on platforms without capture exclusion support
  }

  let saveBoundsTimer: ReturnType<typeof setTimeout> | null = null;
  const scheduleSaveFloatingBounds = () => {
    if (floatingCollapsed || win.isDestroyed()) {
      return;
    }
    if (saveBoundsTimer) {
      clearTimeout(saveBoundsTimer);
    }
    saveBoundsTimer = setTimeout(() => {
      if (!win.isDestroyed() && !floatingCollapsed) {
        const b = win.getBounds();
        floatingExpandedSize = { width: b.width, height: b.height };
        desktopPrefs.floatingBounds = b;
        persistDesktopPrefs();
      }
    }, 300);
  };
  win.on('move', scheduleSaveFloatingBounds);
  win.on('resize', scheduleSaveFloatingBounds);

  const devRendererUrl = process.env.MC_RENDERER_URL;
  if (devRendererUrl) {
    const separator = devRendererUrl.includes('?') ? '&' : '?';
    void win.loadURL(`${devRendererUrl}${separator}window=floating`);
  } else {
    void win.loadFile(path.resolve(__dirname, '..', 'dist', 'index.html'), {
      query: { window: 'floating' },
    });
  }

  win.on('hide', () => {
    watchRelayHost?.invalidateFloating();
  });
  win.webContents.on('did-start-navigation', (_ev, _url, _inPlace, isMainFrame) => {
    if (isMainFrame) {
      watchRelayHost?.invalidateFloating();
    }
  });
  win.webContents.on('render-process-gone', () => {
    watchRelayHost?.invalidateFloating();
  });

  win.on('closed', () => {
    watchRelayHost?.invalidateFloating();
    if (saveBoundsTimer) {
      clearTimeout(saveBoundsTimer);
    }
    if (floatingWindow === win) {
      floatingWindow = null;
    }
  });

  return win;
}

function focusMainWindow(): void {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) {
      mainWindow.restore();
    }
    mainWindow.show();
    mainWindow.focus();
  }
}

function toggleFloatingWindow(): FloatingWindowState {
  if (floatingWindow && !floatingWindow.isDestroyed()) {
    if (floatingWindow.isVisible()) {
      floatingWindow.hide();
    } else {
      floatingWindow.setOpacity(floatingOpacity);
      floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
      try {
        floatingWindow.setContentProtection(floatingContentProtection);
      } catch {
        // ignore
      }
      floatingWindow.show();
      floatingWindow.focus();
    }
    return getFloatingWindowState();
  }

  floatingWindow = createFloatingWindow();
  return getFloatingWindowState();
}

function setFloatingWindowOptions(opts: FloatingWindowOptionsPatch): FloatingWindowState {
  if (opts.opacity !== undefined) {
    floatingOpacity = clampFloatingOpacity(opts.opacity, floatingOpacity);
    desktopPrefs.floatingOpacity = floatingOpacity;
    persistDesktopPrefs();
  }
  if (typeof opts.alwaysOnTop === 'boolean') {
    floatingAlwaysOnTop = opts.alwaysOnTop;
  }
  if (typeof opts.contentProtection === 'boolean') {
    floatingContentProtection = opts.contentProtection;
    desktopPrefs.floatingContentProtection = floatingContentProtection;
    persistDesktopPrefs();
  }

  if (opts.open === true) {
    if (!floatingWindow || floatingWindow.isDestroyed()) {
      floatingWindow = createFloatingWindow();
    } else {
      floatingWindow.setOpacity(floatingOpacity);
      floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
      try {
        floatingWindow.setContentProtection(floatingContentProtection);
      } catch {
        // ignore
      }
      floatingWindow.show();
      floatingWindow.focus();
    }
  } else if (opts.open === false) {
    if (floatingWindow && !floatingWindow.isDestroyed()) {
      floatingWindow.hide();
    }
    if (opts.focusMain !== false) {
      focusMainWindow();
    }
  } else if (floatingWindow && !floatingWindow.isDestroyed()) {
    floatingWindow.setOpacity(floatingOpacity);
    floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
    try {
      floatingWindow.setContentProtection(floatingContentProtection);
    } catch {
      // ignore
    }
  }

  if (typeof opts.collapsed === 'boolean' && floatingWindow && !floatingWindow.isDestroyed()) {
    if (opts.collapsed && !floatingCollapsed) {
      const currentBounds = floatingWindow.getBounds();
      floatingExpandedSize = { width: currentBounds.width, height: currentBounds.height };
      floatingCollapsed = true;
      floatingWindow.setMinimumSize(260, 44);
      floatingWindow.setResizable(false);
      floatingWindow.setBounds({
        x: currentBounds.x,
        y: currentBounds.y,
        width: 260,
        height: 44,
      });
    } else if (!opts.collapsed && floatingCollapsed) {
      const currentBounds = floatingWindow.getBounds();
      floatingCollapsed = false;
      floatingWindow.setResizable(true);
      floatingWindow.setMinimumSize(340, 320);
      floatingWindow.setBounds({
        x: currentBounds.x,
        y: currentBounds.y,
        width: Math.max(340, floatingExpandedSize.width),
        height: Math.max(320, floatingExpandedSize.height),
      });
    }
  }

  return getFloatingWindowState();
}

function createMainWindow(options: { showImmediately?: boolean } = {}): BrowserWindow {
  const icon = resolveWindowIconPath();
  const chrome = getTitleBarThemeConfig(currentWindowTheme);
  const workAreas = screen.getAllDisplays().map((d) => d.workArea);
  const bounds = sanitizeWindowBounds(desktopPrefs.mainBounds, workAreas, {
    width: 1240,
    height: 820,
    minWidth: 960,
    minHeight: 640,
  });
  const win = new BrowserWindow({
    ...(bounds.x !== undefined && bounds.y !== undefined ? { x: bounds.x, y: bounds.y } : {}),
    width: bounds.width,
    height: bounds.height,
    minWidth: 960,
    minHeight: 640,
    show: false,
    title: 'Meeting Copilot — 会议需求评审助手',
    backgroundColor: chrome.backgroundColor,
    autoHideMenuBar: true,
    titleBarStyle: 'hidden',
    ...(process.platform === 'win32'
      ? {
          titleBarOverlay: chrome.overlay,
        }
      : {}),
    ...(icon ? { icon } : {}),
    webPreferences: {
      preload: path.join(
        __dirname,
        candidate?.official
          ? 'decisionMemoryPreload.js'
          : agentMaterialDesktop
            ? 'w31MaterialPreload.js'
            : watchRelayDesktop
              ? 'w28WatchPreload.js'
              : 'preload.js',
      ),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      ...(candidate && { devTools: false, additionalArguments: candidate.enabled ? ['--j4-main'] : [] }),
    },
  });

  win.setMenuBarVisibility(false);

  if (candidate?.enabled) resetMemory = memoryDesktop!.bindDecisionWindow(win, () => backendManager?.memoryWire);
  if (!app.isPackaged && !candidate) {
    win.webContents.on('before-input-event', (event, input) => {
      if (
        input.type === 'keyDown' &&
        (input.key === 'F12' ||
          ((input.control || input.meta) && input.shift && input.key.toLowerCase() === 'i'))
      ) {
        win.webContents.toggleDevTools();
        event.preventDefault();
      }
    });
  }

  // Hidden windows can finish loading without emitting a native first paint.
  let signalled = false;
  const signalReady = (source: string) => {
    if (signalled || win.isDestroyed() || isAppQuitActive()) return;
    signalled = true;
    logMain('info', 'Main window ready via ' + source);
    if (options.showImmediately) {
      win.show();
      win.focus();
    } else {
      startupCoordinator?.markMainReady();
    }
  };
  win.once('ready-to-show', () => signalReady('ready-to-show'));
  win.webContents.once('did-finish-load', () => signalReady('did-finish-load'));

  const devRendererUrl = process.env.MC_RENDERER_URL;
  if (devRendererUrl) {
    void win.loadURL(devRendererUrl);
  } else {
    void win.loadFile(path.resolve(__dirname, '..', 'dist', 'index.html'));
  }

  let saveMainBoundsTimer: ReturnType<typeof setTimeout> | null = null;
  const scheduleSaveMainBounds = () => {
    if (win.isDestroyed() || win.isMinimized() || win.isMaximized()) {
      return;
    }
    if (saveMainBoundsTimer) {
      clearTimeout(saveMainBoundsTimer);
    }
    saveMainBoundsTimer = setTimeout(() => {
      if (!win.isDestroyed() && !win.isMinimized() && !win.isMaximized()) {
        desktopPrefs.mainBounds = win.getBounds() as WindowBoundsRect;
        persistDesktopPrefs();
      }
    }, 350);
  };
  win.on('move', scheduleSaveMainBounds);
  win.on('resize', scheduleSaveMainBounds);

  // Wave 8 P0 (M8-FE-003): Closing main window hides to System Tray instead of killing recording
  win.on('close', (event) => {
    if (isAppQuitActive() || !tray || tray.isDestroyed()) {
      return;
    }
    event.preventDefault();
    win.hide();
    if (!hasShownTrayHideHint) {
      hasShownTrayHideHint = true;
      showDesktopNotification({
        title: 'Meeting Copilot 已在后台运行',
        body:
          meetingTrayState.state !== 'idle'
            ? '会议录音仍在后台继续，单击托盘图标可返回或右键退出。'
            : '已最小化到系统托盘，单击图标恢复窗口或右键退出。',
      });
    }
  });

  win.on('hide', revokeMainWindowMaterials);

  win.webContents.on('did-start-navigation', (_ev, _url, _inPlace, isMainFrame) => {
    if (isMainFrame) {
      watchRelayHost?.invalidateMain();
      revokeMainWindowMaterials();
    }
  });
  win.webContents.on('will-navigate', revokeMainWindowMaterials);
  win.webContents.on('render-process-gone', () => {
    watchRelayHost?.invalidateMain();
    agentMaterialHost?.revokeAll();
  });

  win.on('closed', () => {
    watchRelayHost?.invalidateMain();
    agentMaterialHost?.revokeAll();
    if (saveMainBoundsTimer) {
      clearTimeout(saveMainBoundsTimer);
    }
    if (mainWindow === win) {
      mainWindow = null;
    }
    if (floatingWindow && !floatingWindow.isDestroyed()) {
      floatingWindow.close();
    }
  });

  return win;
}

async function startBackendWithSplashFeedback(
  options: { isRetry?: boolean } = {},
): Promise<void> {
  if (!backendManager || backendStartInFlight) {
    return;
  }
  backendStartInFlight = true;
  const startedAt = Date.now();
  clearSplashSlowTimer();

  pushSplashState({
    status: options.isRetry
      ? '第 2 / 4 步 · 正在重新启动本地语音与检索推理引擎…'
      : '第 2 / 4 步 · 正在启动本地语音与检索推理引擎…',
    progress: 56,
    mode: 'normal',
    stages: buildSplashStages(1),
  });

  if (splashWindow && !splashWindow.isDestroyed()) {
    splashSlowTimer = setInterval(() => {
      if (!splashWindow || splashWindow.isDestroyed() || isHandingOffSplash) {
        clearSplashSlowTimer();
        return;
      }
      const elapsedMs = Date.now() - startedAt;
      if (elapsedMs >= SPLASH_SLOW_BOOT_THRESHOLD_MS) {
        const elapsedSeconds = Math.floor(elapsedMs / 1000);
        pushSplashState({
          mode: 'slow',
          elapsedSeconds,
          status: candidate?.official
            ? '正在检查或升级本机会议库并启动服务，请勿关闭应用…'
            : '正在加载本机数据并启动本地引擎，耗时稍长，请稍候…',
          stages: buildSplashStages(1, { slowElapsedSec: elapsedSeconds }),
        });
      }
    }, 1000);
  }

  let enteredErrorRecovery = false;
  try {
    const conn = options.isRetry ? await backendManager.restart() : await backendManager.start();
    clearSplashSlowTimer();

    if (conn.state === 'ready') {
      if (secretStore && secretStore.isEncryptionAvailable()) {
        pushSplashState({
          status: '第 3 / 4 步 · 正在同步 Windows DPAPI 加密配置与知识库索引…',
          progress: 86,
          mode: 'normal',
          stages: buildSplashStages(2),
        });
        await syncStoredSecretsToBackend();
      }
      return;
    }

    throw new Error(conn.error || '本地服务进程未能完成 127.0.0.1 本地握手');
  } catch (err) {
    clearSplashSlowTimer();
    const rawMsg = err instanceof Error ? err.message : String(err);
    logMain('error', `Backend startup failed: ${rawMsg}`);

    const elapsedSec = Math.max(1, Math.round((Date.now() - startedAt) / 1000));
    if (
      splashWindow &&
      !splashWindow.isDestroyed() &&
      startupCoordinator &&
      !startupCoordinator.hasHandedOff()
    ) {
      enteredErrorRecovery = true;
      startupCoordinator.pauseForErrorRecovery();
      pushSplashState({
        mode: 'error',
        status: '本地引擎未能就绪 · 可一键重试或查看运行日志',
        errorTitle: `本地语音与检索引擎启动失败（已耗时 ${elapsedSec}s）`,
        errorDetail: candidate?.official ? rawMsg.slice(0, 140) : `${rawMsg.slice(0, 140)}。您的知识库与加密密钥均完好无损，可尝试重新启动或查看日志。`,
        stages: buildSplashStages(1, { failedAtIndex: 1 }),
      });
    }
  } finally {
    clearSplashSlowTimer();
    backendStartInFlight = false;
    if (!enteredErrorRecovery) {
      startupCoordinator?.markBackendSettled();
    }
  }
}

async function bootstrap(): Promise<void> {
  if (process.platform !== 'darwin') {
    Menu.setApplicationMenu(null);
  }

  const splashDisabled = process.env.MC_DISABLE_SPLASH === '1';

  const userDataDir = app.getPath('userData');
  dataDir = candidate?.dataDir ?? process.env.MC_DATA_DIR ?? path.join(userDataDir, 'data');
  desktopPrefsPath = path.join(userDataDir, 'desktop-prefs.json');
  desktopPrefs = loadDesktopPrefs(desktopPrefsPath);
  currentWindowTheme = resolveInitialWindowTheme(
    desktopPrefs.windowTheme,
    nativeTheme.shouldUseDarkColors,
  );
  if (typeof desktopPrefs.floatingOpacity === 'number') {
    floatingOpacity = clampFloatingOpacity(desktopPrefs.floatingOpacity, 0.92);
  }
  if (typeof desktopPrefs.floatingContentProtection === 'boolean') {
    floatingContentProtection = desktopPrefs.floatingContentProtection;
  }

  secretStore = new SecretStore(
    path.join(userDataDir, 'secrets.enc'),
    createElectronCryptoProvider(safeStorage),
  );

  currentRuntimeProfile = candidate ? 'production' : resolveDesktopRuntimeProfile(
    process.env.MC_RUNTIME_PROFILE,
    app.isPackaged,
  );

  // Wave 18 / M18-FE-001：主进程按天滚动文件日志（保留 7 天 / 50 MB；写入前脱敏）。
  // `MC_LOG_FILE_ENABLED=false` 时与后端一致地关闭落盘（仅保留内存环形日志）。
  mainFileLogger = new ElectronFileLogger({
    logsDir: resolveLogsDir(dataDir),
    enabled: isFileLoggingEnabled(process.env.MC_LOG_FILE_ENABLED),
  });
  logMain(
    'info',
    `App bootstrap (version=${app.getVersion()}, packaged=${String(app.isPackaged)}, profile=${currentRuntimeProfile}, dataDir=${dataDir}, logsDir=${getLogsDirectory()})`,
  );

  // Ordinary restarts still validate an upgraded v9. The desktop never reads the
  // schema, so allow time for checks on an existing standard-profile database.
  // This is a timeout policy only. It confers no J4 grant and users may still quit.
  const allowValidationTime = candidate?.official || (
    !candidate && app.isPackaged && currentRuntimeProfile === 'production' &&
    !process.env.MC_BACKEND_URL && !process.env.MC_PYTHON_BIN && !process.env.MC_BACKEND_CWD &&
    dataDir === path.join(app.getPath('appData'), 'Meeting Copilot', 'data') &&
    fs.existsSync(path.join(dataDir, 'meeting_copilot.db'))
  );
  backendManager = new BackendManager({
    dataDir,
    externalBackendUrl: process.env.MC_BACKEND_URL,
    authToken: process.env.MC_AUTH_TOKEN,
    pythonBin: process.env.MC_PYTHON_BIN,
    packagedExecutable: candidate?.executable ?? resolvePackagedBackendExecutable(),
    ...(candidate && { candidate, backendArgs: [candidate.official ? '--j4-official' : '--j4-candidate'] }),
    ...(allowValidationTime && { readyTimeoutMs: J4_WAIT_MS }),
    backendCwd: process.env.MC_BACKEND_CWD,
    logLevel: process.env.MC_LOG_LEVEL ?? 'INFO',
    runtimeProfile: currentRuntimeProfile,
    resolveSystemProxy: () => resolveSystemProxy(session.defaultSession),
    fileLogger: mainFileLogger,
  });

  backendManager.onChange((state) => {
    if (state.state !== 'ready') resetMemory?.();
    broadcastStatus();
  });

  registerIpcHandlers();

  if (!splashDisabled) {
    isHandingOffSplash = false;
    startupCoordinator = new SplashHandoffCoordinator({
      minDisplayMs: 1050,
      maxWaitMs: allowValidationTime ? J4_WAIT_MS + 10000 : 15000,
      onHandoff: (reason) => {
        logMain('info', 'Splash handoff: ' + reason);
        revealMainWindowFromSplash();
      },
    });
    splashWindow = createSplashWindow(currentWindowTheme);
  }

  mainWindow = createMainWindow({ showImmediately: splashDisabled });

  createSystemTray();
  registerConfiguredGlobalShortcuts();

  await startBackendWithSplashFeedback({ isRetry: false });

  // Wave 18 / M18-FE-003：启动后 30 秒静默检查一次，之后每 4 小时检查
  if (!isolated) initAppUpdater();
}

// Ensure Windows system/corporate proxies never intercept local loopback REST/WS traffic
app.commandLine.appendSwitch('proxy-bypass-list', '127.0.0.1;localhost');

if (process.platform === 'win32') {
  app.setAppUserModelId('com.meetingcopilot.desktop');
}

// Isolate packaged production userData cleanly under %APPDATA%\Meeting Copilot\
// while respecting explicit --user-data-dir overrides used by isolated test launches.
if (app.isPackaged && !memoryDesktop) {
  app.setName('Meeting Copilot');
  const hasExplicitUserDataDir = process.argv.some(
    (arg) => arg === '--user-data-dir' || arg.startsWith('--user-data-dir='),
  );
  if (!hasExplicitUserDataDir) {
    app.setPath('userData', path.join(app.getPath('appData'), 'Meeting Copilot'));
  }
}

const isolated = memoryDesktop?.isolate();
let candidate: BackendManagerOptions['candidate'] = isolated;
// An offline rollback must never race bootstrap, accept a second-instance command or
// initialize secret storage. The flag is consumed only by the instance owning the lock.
let preparing = app.isPackaged && !isolated && requested(process.argv.slice(1));
const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  if (preparing) dialog.showErrorBox('Meeting Copilot', '应用正在运行。请先从系统托盘退出应用，再执行本机决定操作。');
  app.quit();
} else {
  app.on('second-instance', () => {
    if (preparing || isAppQuitActive()) {
      return;
    }
    if (app.isReady()) {
      if (mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible()) {
        focusMainWindow();
      } else if (splashWindow && !splashWindow.isDestroyed() && splashWindow.isVisible()) {
        splashWindow.focus();
      } else if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.show();
        splashWindow.focus();
      } else {
        if (!mainWindow || mainWindow.isDestroyed()) {
          mainWindow = createMainWindow({ showImmediately: true });
        }
        focusMainWindow();
      }
    }
  });

  app.whenReady().then(async () => {
    if (preparing) {
      try {
        const result = await prepareRelease();
        if (result === 'quit') {
          preparing = false;
          app.quit();
          return;
        }
        if (result) {
          memoryDesktop = await import('./decisionMemoryDesktop');
          candidate = result;
        }
      } catch {
        dialog.showErrorBox('Meeting Copilot', '无法执行本机决定操作。请使用完整的 Windows x64 安装包、默认数据目录及单个受支持的启动参数。');
        preparing = false;
        app.quit();
        return;
      }
      preparing = false;
    }
    if (agentMaterialDesktop && powerMonitor) {
      powerMonitor.on('lock-screen', revokeMainWindowMaterials);
      powerMonitor.on('suspend', revokeMainWindowMaterials);
    }
    void bootstrap();

    app.on('activate', () => {
      if (isAppQuitActive()) {
        return;
      }
      if (BrowserWindow.getAllWindows().length === 0) {
        mainWindow = createMainWindow({ showImmediately: true });
      }
    });
  });
}

app.on('before-quit', (event) => {
  if (preparing && gotSingleInstanceLock) {
    event.preventDefault();
    return;
  }
  if (upgradingOnStartup()) {
    event.preventDefault();
    void requestAppQuit();
    return;
  }
  startupCoordinator?.dispose();
  appUpdater?.stop();
  clearSplashTimers();
  if (splashWindow && !splashWindow.isDestroyed()) {
    isHandingOffSplash = true;
    splashWindow.destroy();
    splashWindow = null;
  }
  // M21-FE-002: only 'cleaned' lets the quit complete. Every earlier phase is
  // intercepted exactly once and routed through the same single-flight quit flow
  // (退出意图 → 正在清理 → 已清理), so repeated re-entry never loops or double-stops.
  if (appQuitPhase === 'cleaned') {
    return;
  }
  if (!backendManager) {
    return;
  }
  event.preventDefault();
  if (appQuitPhase === 'idle') {
    void requestAppQuit();
  }
});

app.on('will-quit', () => {
  if (agentMaterialDesktop && powerMonitor) {
    try {
      powerMonitor.removeListener('lock-screen', revokeMainWindowMaterials);
      powerMonitor.removeListener('suspend', revokeMainWindowMaterials);
    } catch {
      // ignore
    }
  }
  agentMaterialHost?.revokeAll();
  try {
    globalShortcut.unregisterAll();
  } catch {
    // ignore
  }
  if (tray && !tray.isDestroyed()) {
    tray.destroy();
    tray = null;
  }
});

app.on('window-all-closed', () => {
  // Stay alive in System Tray unless explicit quit was requested
  if (isAppQuitActive() && process.platform !== 'darwin') {
    app.quit();
  }
});

/** M21-FE-002 test seams — small accessors for the quit state machine tests only. */
export function __resetAppQuitStateForTest(): void {
  appQuitPhase = 'idle';
  appQuitFlowPromise = null;
  quitPromptInFlight = false;
}

export function __getAppQuitPhaseForTest(): AppQuitPhase {
  return appQuitPhase;
}

export function __setBackendManagerForTest(manager: unknown): void {
  backendManager = manager as BackendManager | null;
}

export function __setMainWindowForTest(win: unknown): void {
  mainWindow = win as BrowserWindow | null;
}

export function __setMeetingTrayStateForTest(state: MeetingTrayStatePayload): void {
  meetingTrayState = state;
}
