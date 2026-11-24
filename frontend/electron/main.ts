import {
  app,
  BrowserWindow,
  dialog,
  globalShortcut,
  ipcMain,
  Menu,
  nativeTheme,
  safeStorage,
} from 'electron';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { BackendManager } from './backendManager';
import { createElectronCryptoProvider, SecretStore, type SecretBundle } from './secretStore';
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
  SPLASH_STATE_CHANNEL,
  type AppStatusSnapshot,
  type FloatingWindowOptionsPatch,
  type FloatingWindowState,
  type ResolvedWindowTheme,
  type SecretClearTarget,
  type SecretSyncResult,
  type SecretUpdatePayload,
  type SettingsExportRequest,
  type SettingsExportResult,
  type SettingsImportApplyRequest,
  type SettingsImportApplyResult,
  type SettingsImportPickResult,
  type SplashStatePayload,
} from './types';
import {
  getTitleBarThemeConfig,
  normalizeWindowTheme,
  SplashHandoffCoordinator,
  SplashStateBuffer,
} from './windowChrome';

let mainWindow: BrowserWindow | null = null;
let splashWindow: BrowserWindow | null = null;
let startupCoordinator: SplashHandoffCoordinator | null = null;
let splashStateBuffer: SplashStateBuffer | null = null;
let splashRevealTimer: ReturnType<typeof setTimeout> | null = null;
let splashDestroyTimer: ReturnType<typeof setTimeout> | null = null;
let isHandingOffSplash = false;
let splashLoadFailed = false;
let floatingWindow: BrowserWindow | null = null;
let floatingOpacity = 0.92;
let floatingAlwaysOnTop = true;
let backendManager: BackendManager | null = null;
let secretStore: SecretStore | null = null;
let dataDir = '';
let lastSecretSyncAt: number | null = null;
let lastSecretSyncError: string | null = null;
let isQuitting = false;
let currentWindowTheme: ResolvedWindowTheme = 'light';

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
  };
}

function buildAppStatus(): AppStatusSnapshot {
  const conn = backendManager?.getConnectionInfo();
  return {
    backendReady: conn?.state === 'ready',
    backendState: conn?.state ?? 'stopped',
    mode: conn?.mode ?? 'managed',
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
      syncError: message,
    };
  }
}

function registerIpcHandlers(): void {
  ipcMain.handle(IPC_CHANNELS.GET_BACKEND_CONNECTION, () => {
    if (!backendManager) {
      throw new Error('BackendManager not initialized');
    }
    return backendManager.getConnectionInfo();
  });

  ipcMain.handle(IPC_CHANNELS.GET_APP_STATUS, () => buildAppStatus());

  ipcMain.handle(IPC_CHANNELS.GET_APP_VERSION, () => app.getVersion());

  ipcMain.handle(IPC_CHANNELS.GET_SECRET_STATUS, () => {
    if (!secretStore) {
      throw new Error('SecretStore not initialized');
    }
    return secretStore.getStatus();
  });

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
    const conn = await backendManager.restart();
    if (conn.state === 'ready') {
      await syncStoredSecretsToBackend();
    }
    return conn;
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

        // Read authoritative local hardware audio device IDs directly from SQLite backend
        const currentBackendSettings = await backendManager.getSettings();
        const currentAudioRaw =
          currentBackendSettings &&
          typeof currentBackendSettings.audio === 'object' &&
          currentBackendSettings.audio !== null
            ? (currentBackendSettings.audio as Record<string, unknown>)
            : {};
        const preservedOutputId =
          typeof currentAudioRaw.output_device_id === 'string' &&
          currentAudioRaw.output_device_id.trim().length > 0
            ? currentAudioRaw.output_device_id.trim()
            : 'default';
        const preservedInputId =
          typeof currentAudioRaw.input_device_id === 'string' &&
          currentAudioRaw.input_device_id.trim().length > 0
            ? currentAudioRaw.input_device_id.trim()
            : 'default';

        const mergedPayload: Record<string, unknown> = {
          audio: {
            output_device_id: preservedOutputId,
            input_device_id: preservedInputId,
            mic_enabled: document.settings.audio.mic_enabled,
          },
          asr: { ...document.settings.asr },
          llm: {
            primary_profile_id: document.settings.llm.primary_profile_id,
            fallback_profile_id: document.settings.llm.fallback_profile_id,
            profiles: document.settings.llm.profiles.map((p) => ({ ...p })),
          },
          embedding: { ...document.settings.embedding },
          explain: { ...document.settings.explain },
        };

        let previousSecrets: SecretBundle | null = null;
        let secretsOverwritten = false;
        let secretSyncResult: SecretSyncResult | undefined;
        let appliedSettings: Record<string, unknown>;

        try {
          if (decryptedBundle && secretStore) {
            previousSecrets = secretStore.load();
            secretStore.save(decryptedBundle);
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
              console.error(
                '[MeetingCopilot] Failed to roll back secrets after import error:',
                rollbackErr,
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
}

function applyMainWindowTheme(theme: ResolvedWindowTheme): void {
  currentWindowTheme = theme;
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

function clearSplashTimers(): void {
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
    status: '正在初始化桌面工作区…',
    progress: 24,
  });

  const icon = resolveWindowIconPath();
  const win = new BrowserWindow({
    width: 460,
    height: 310,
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
    console.error('[MeetingCopilot] Splash screen failed to load:', reason);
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
    if (!isQuitting && !isHandingOffSplash && !splashLoadFailed && !win.isDestroyed()) {
      win.show();
      startupCoordinator?.markSplashShown();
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
      !isQuitting &&
      !splashLoadFailed &&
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
  if (isQuitting) {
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

  pushSplashState({
    status: '准备就绪，正在进入工作区',
    progress: 100,
  });

  splashRevealTimer = setTimeout(() => {
    splashRevealTimer = null;
    if (isQuitting) {
      return;
    }
    pushSplashState({ exiting: true });
    splashDestroyTimer = setTimeout(() => {
      splashDestroyTimer = null;
      if (isQuitting) {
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
  const win = new BrowserWindow({
    width: 420,
    height: 560,
    minWidth: 320,
    minHeight: 340,
    frame: false,
    alwaysOnTop: floatingAlwaysOnTop,
    opacity: floatingOpacity,
    resizable: true,
    title: 'Meeting Copilot — 悬浮窗',
    backgroundColor: '#0f172a',
    ...(icon ? { icon } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  win.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
  win.setOpacity(floatingOpacity);

  const devRendererUrl = process.env.MC_RENDERER_URL;
  if (devRendererUrl) {
    const separator = devRendererUrl.includes('?') ? '&' : '?';
    void win.loadURL(`${devRendererUrl}${separator}window=floating`);
  } else {
    void win.loadFile(path.resolve(__dirname, '..', 'dist', 'index.html'), {
      query: { window: 'floating' },
    });
  }

  win.on('closed', () => {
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
      focusMainWindow();
    } else {
      floatingWindow.setOpacity(floatingOpacity);
      floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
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
  }
  if (typeof opts.alwaysOnTop === 'boolean') {
    floatingAlwaysOnTop = opts.alwaysOnTop;
  }

  if (opts.open === true) {
    if (!floatingWindow || floatingWindow.isDestroyed()) {
      floatingWindow = createFloatingWindow();
    } else {
      floatingWindow.setOpacity(floatingOpacity);
      floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
      floatingWindow.show();
      floatingWindow.focus();
    }
  } else if (opts.open === false) {
    if (floatingWindow && !floatingWindow.isDestroyed()) {
      floatingWindow.hide();
    }
    focusMainWindow();
  } else if (floatingWindow && !floatingWindow.isDestroyed()) {
    floatingWindow.setOpacity(floatingOpacity);
    floatingWindow.setAlwaysOnTop(floatingAlwaysOnTop, 'floating');
  }

  return getFloatingWindowState();
}

function createMainWindow(options: { showImmediately?: boolean } = {}): BrowserWindow {
  const icon = resolveWindowIconPath();
  const chrome = getTitleBarThemeConfig(currentWindowTheme);
  const win = new BrowserWindow({
    width: 1240,
    height: 820,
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
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  win.setMenuBarVisibility(false);

  if (!app.isPackaged) {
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

  if (options.showImmediately) {
    win.once('ready-to-show', () => {
      if (!win.isDestroyed()) {
        win.show();
        win.focus();
      }
    });
  }

  const devRendererUrl = process.env.MC_RENDERER_URL;
  if (devRendererUrl) {
    void win.loadURL(devRendererUrl);
  } else {
    void win.loadFile(path.resolve(__dirname, '..', 'dist', 'index.html'));
  }

  win.on('closed', () => {
    if (mainWindow === win) {
      mainWindow = null;
    }
    if (floatingWindow && !floatingWindow.isDestroyed()) {
      floatingWindow.close();
    }
  });

  return win;
}

async function bootstrap(): Promise<void> {
  if (process.platform !== 'darwin') {
    Menu.setApplicationMenu(null);
  }

  currentWindowTheme = nativeTheme.shouldUseDarkColors ? 'dark' : 'light';
  const splashDisabled = process.env.MC_DISABLE_SPLASH === '1';

  const userDataDir = app.getPath('userData');
  dataDir = process.env.MC_DATA_DIR ?? path.join(userDataDir, 'data');

  secretStore = new SecretStore(
    path.join(userDataDir, 'secrets.enc'),
    createElectronCryptoProvider(safeStorage),
  );

  backendManager = new BackendManager({
    dataDir,
    externalBackendUrl: process.env.MC_BACKEND_URL,
    authToken: process.env.MC_AUTH_TOKEN,
    pythonBin: process.env.MC_PYTHON_BIN,
    packagedExecutable: resolvePackagedBackendExecutable(),
    backendCwd: process.env.MC_BACKEND_CWD,
    logLevel: process.env.MC_LOG_LEVEL ?? 'INFO',
  });

  backendManager.onChange(() => {
    broadcastStatus();
  });

  registerIpcHandlers();

  if (!splashDisabled) {
    isHandingOffSplash = false;
    startupCoordinator = new SplashHandoffCoordinator({
      minDisplayMs: 1050,
      maxWaitMs: 5500,
      onHandoff: () => {
        revealMainWindowFromSplash();
      },
    });
    splashWindow = createSplashWindow(currentWindowTheme);
  }

  mainWindow = createMainWindow({ showImmediately: splashDisabled });

  if (!splashDisabled) {
    mainWindow.once('ready-to-show', () => {
      pushSplashState({
        status: '正在启动本地语音与检索推理引擎…',
        progress: 58,
      });
      startupCoordinator?.markMainReady();
    });
  }

  try {
    globalShortcut.register('CommandOrControl+Shift+M', () => {
      toggleFloatingWindow();
    });
  } catch {
    // Ignore shortcut registration failures in headless environments
  }

  try {
    pushSplashState({
      status: '正在启动本地语音与检索推理引擎…',
      progress: 56,
    });
    const conn = await backendManager.start();
    if (conn.state === 'ready' && secretStore.isEncryptionAvailable()) {
      pushSplashState({
        status: '正在同步加密配置与知识库索引…',
        progress: 86,
      });
      await syncStoredSecretsToBackend();
    }
  } catch (err) {
    // Error state is already recorded in BackendManager and pushed to renderer
    console.error(
      '[MeetingCopilot] Backend startup failed:',
      err instanceof Error ? err.message : String(err),
    );
  } finally {
    startupCoordinator?.markBackendSettled();
  }
}

// Ensure Windows system/corporate proxies never intercept local loopback REST/WS traffic
app.commandLine.appendSwitch('proxy-bypass-list', '127.0.0.1;localhost');

if (process.platform === 'win32') {
  app.setAppUserModelId('com.meetingcopilot.desktop');
}

// Isolate packaged production userData cleanly under %APPDATA%\Meeting Copilot\
// while respecting explicit --user-data-dir overrides used by isolated test launches.
if (app.isPackaged) {
  app.setName('Meeting Copilot');
  const hasExplicitUserDataDir = process.argv.some(
    (arg) => arg === '--user-data-dir' || arg.startsWith('--user-data-dir='),
  );
  if (!hasExplicitUserDataDir) {
    app.setPath('userData', path.join(app.getPath('appData'), 'Meeting Copilot'));
  }
}

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (isQuitting) {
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

  app.whenReady().then(() => {
    void bootstrap();

    app.on('activate', () => {
      if (isQuitting) {
        return;
      }
      if (BrowserWindow.getAllWindows().length === 0) {
        mainWindow = createMainWindow({ showImmediately: true });
      }
    });
  });
}

app.on('before-quit', (event) => {
  startupCoordinator?.dispose();
  clearSplashTimers();
  if (splashWindow && !splashWindow.isDestroyed()) {
    isHandingOffSplash = true;
    splashWindow.destroy();
    splashWindow = null;
  }
  if (isQuitting || !backendManager) {
    return;
  }
  event.preventDefault();
  isQuitting = true;
  void backendManager.stop().finally(() => {
    app.quit();
  });
});

app.on('will-quit', () => {
  try {
    globalShortcut.unregisterAll();
  } catch {
    // ignore
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
