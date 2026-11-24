import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import type {
  AppStatusSnapshot,
  BackendConnectionInfo,
  CopilotBridgeApi,
  FloatingWindowOptionsPatch,
  FloatingWindowState,
  IPC_CHANNELS as IpcChannelsType,
  ResolvedWindowTheme,
  SecretClearTarget,
  SecretStatus,
  SecretSyncResult,
  SecretUpdatePayload,
  SettingsExportRequest,
  SettingsExportResult,
  SettingsImportApplyRequest,
  SettingsImportApplyResult,
  SettingsImportPickResult,
} from './types';

/**
 * Sandboxed Electron preload scripts (`sandbox: true`) can ONLY `require('electron')`
 * at runtime — relative `require('./types')` fails with `Error: module not found: ./types`.
 * Keep `IPC_CHANNELS` inlined here and type-checked against `./types` so TypeScript
 * guarantees exact parity while emitting zero non-electron `require(...)` calls.
 */
const IPC_CHANNELS: typeof IpcChannelsType = {
  GET_BACKEND_CONNECTION: 'copilot:get-backend-connection',
  GET_APP_STATUS: 'copilot:get-app-status',
  GET_APP_VERSION: 'copilot:get-app-version',
  GET_SECRET_STATUS: 'copilot:get-secret-status',
  SAVE_SECRETS: 'copilot:save-secrets',
  CLEAR_SECRET: 'copilot:clear-secret',
  RESTART_BACKEND: 'copilot:restart-backend',
  BACKEND_STATUS_CHANGED: 'copilot:backend-status-changed',
  TOGGLE_FLOATING_WINDOW: 'copilot:toggle-floating-window',
  SET_FLOATING_WINDOW_OPTIONS: 'copilot:set-floating-window-options',
  GET_FLOATING_WINDOW_STATE: 'copilot:get-floating-window-state',
  SET_TITLE_BAR_THEME: 'copilot:set-title-bar-theme',
  EXPORT_SETTINGS_BUNDLE: 'copilot:export-settings-bundle',
  PICK_SETTINGS_IMPORT_BUNDLE: 'copilot:pick-settings-import-bundle',
  APPLY_SETTINGS_IMPORT_BUNDLE: 'copilot:apply-settings-import-bundle',
};

const copilotBridge: CopilotBridgeApi = {
  getBackendConnection: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_BACKEND_CONNECTION) as Promise<BackendConnectionInfo>,

  getAppStatus: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_APP_STATUS) as Promise<AppStatusSnapshot>,

  getAppVersion: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_APP_VERSION) as Promise<string>,

  getSecretStatus: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_SECRET_STATUS) as Promise<SecretStatus>,

  saveSecrets: (patch: SecretUpdatePayload) =>
    ipcRenderer.invoke(IPC_CHANNELS.SAVE_SECRETS, patch) as Promise<SecretSyncResult>,

  clearSecret: (target: SecretClearTarget) =>
    ipcRenderer.invoke(IPC_CHANNELS.CLEAR_SECRET, target) as Promise<SecretSyncResult>,

  restartBackend: () =>
    ipcRenderer.invoke(IPC_CHANNELS.RESTART_BACKEND) as Promise<BackendConnectionInfo>,

  onBackendStatusChange: (callback: (status: AppStatusSnapshot) => void) => {
    const handler = (_event: IpcRendererEvent, status: AppStatusSnapshot) => {
      callback(status);
    };
    ipcRenderer.on(IPC_CHANNELS.BACKEND_STATUS_CHANGED, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.BACKEND_STATUS_CHANGED, handler);
    };
  },

  toggleFloatingWindow: () =>
    ipcRenderer.invoke(IPC_CHANNELS.TOGGLE_FLOATING_WINDOW) as Promise<FloatingWindowState>,

  setFloatingWindowOptions: (opts: FloatingWindowOptionsPatch) =>
    ipcRenderer.invoke(
      IPC_CHANNELS.SET_FLOATING_WINDOW_OPTIONS,
      opts,
    ) as Promise<FloatingWindowState>,

  getFloatingWindowState: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_FLOATING_WINDOW_STATE) as Promise<FloatingWindowState>,

  setTitleBarTheme: (theme: ResolvedWindowTheme) =>
    ipcRenderer.invoke(IPC_CHANNELS.SET_TITLE_BAR_THEME, theme) as Promise<void>,

  exportSettingsBundle: (req: SettingsExportRequest) =>
    ipcRenderer.invoke(
      IPC_CHANNELS.EXPORT_SETTINGS_BUNDLE,
      req,
    ) as Promise<SettingsExportResult>,

  pickSettingsImportBundle: () =>
    ipcRenderer.invoke(
      IPC_CHANNELS.PICK_SETTINGS_IMPORT_BUNDLE,
    ) as Promise<SettingsImportPickResult>,

  applySettingsImportBundle: (req: SettingsImportApplyRequest) =>
    ipcRenderer.invoke(
      IPC_CHANNELS.APPLY_SETTINGS_IMPORT_BUNDLE,
      req,
    ) as Promise<SettingsImportApplyResult>,
};

contextBridge.exposeInMainWorld('copilotBridge', copilotBridge);
