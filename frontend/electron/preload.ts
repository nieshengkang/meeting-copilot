import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import type {
  AppStatusSnapshot,
  BackendConnectionInfo,
  CopilotBridgeApi,
  DesktopNotificationPayload,
  ExportSummaryPdfRequest,
  ExportSummaryPdfResult,
  FloatingWindowOptionsPatch,
  FloatingWindowState,
  GlobalActionName,
  GlobalShortcutId,
  GlobalShortcutStatus,
  IPC_CHANNELS as IpcChannelsType,
  MeetingTrayStatePayload,
  OpenMainCitationPayload,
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
  GET_SYSTEM_PROXY_INFO: 'copilot:get-system-proxy-info',
  EXPORT_SETTINGS_BUNDLE: 'copilot:export-settings-bundle',
  PICK_SETTINGS_IMPORT_BUNDLE: 'copilot:pick-settings-import-bundle',
  APPLY_SETTINGS_IMPORT_BUNDLE: 'copilot:apply-settings-import-bundle',
  UPDATE_MEETING_TRAY_STATE: 'copilot:update-meeting-tray-state',
  SHOW_NOTIFICATION: 'copilot:show-notification',
  OPEN_MAIN_CITATION: 'copilot:open-main-citation',
  GET_GLOBAL_SHORTCUTS: 'copilot:get-global-shortcuts',
  SET_GLOBAL_SHORTCUTS: 'copilot:set-global-shortcuts',
  RESET_GLOBAL_SHORTCUTS: 'copilot:reset-global-shortcuts',
  GLOBAL_ACTION: 'copilot:global-action',
  OPEN_CITATION_EVENT: 'copilot:open-citation-event',
  EXPORT_SUMMARY_PDF: 'copilot:export-summary-pdf',
  OPEN_LOGS_DIRECTORY: 'copilot:open-logs-directory',
  GET_UPDATE_STATE: 'copilot:get-update-state',
  CHECK_FOR_UPDATES: 'copilot:check-for-updates',
  INSTALL_UPDATE_NOW: 'copilot:install-update-now',
  DEFER_UPDATE_INSTALL: 'copilot:defer-update-install',
  UPDATE_STATE_CHANGED: 'copilot:update-state-changed',
  GET_MCP_CONFIG_INFO: 'copilot:get-mcp-config-info',
  TEST_MCP_CONNECTION: 'copilot:test-mcp-connection',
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

  getSystemProxyInfo: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_SYSTEM_PROXY_INFO) as Promise<
      import('./types').SystemProxyInfo
    >,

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

  updateMeetingTrayState: (payload: MeetingTrayStatePayload) =>
    ipcRenderer.invoke(IPC_CHANNELS.UPDATE_MEETING_TRAY_STATE, payload) as Promise<void>,

  showNotification: (payload: DesktopNotificationPayload) =>
    ipcRenderer.invoke(IPC_CHANNELS.SHOW_NOTIFICATION, payload) as Promise<void>,

  openMainCitation: (payload: OpenMainCitationPayload) =>
    ipcRenderer.invoke(IPC_CHANNELS.OPEN_MAIN_CITATION, payload) as Promise<void>,

  getGlobalShortcuts: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_GLOBAL_SHORTCUTS) as Promise<GlobalShortcutStatus[]>,

  setGlobalShortcuts: (patch: Partial<Record<GlobalShortcutId, string>>) =>
    ipcRenderer.invoke(IPC_CHANNELS.SET_GLOBAL_SHORTCUTS, patch) as Promise<GlobalShortcutStatus[]>,

  resetGlobalShortcuts: () =>
    ipcRenderer.invoke(IPC_CHANNELS.RESET_GLOBAL_SHORTCUTS) as Promise<GlobalShortcutStatus[]>,

  onGlobalAction: (callback: (action: GlobalActionName) => void) => {
    const handler = (_event: IpcRendererEvent, action: GlobalActionName) => {
      callback(action);
    };
    ipcRenderer.on(IPC_CHANNELS.GLOBAL_ACTION, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.GLOBAL_ACTION, handler);
    };
  },

  onOpenCitationEvent: (callback: (payload: OpenMainCitationPayload) => void) => {
    const handler = (_event: IpcRendererEvent, payload: OpenMainCitationPayload) => {
      callback(payload);
    };
    ipcRenderer.on(IPC_CHANNELS.OPEN_CITATION_EVENT, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.OPEN_CITATION_EVENT, handler);
    };
  },

  exportSummaryPdf: (req: ExportSummaryPdfRequest) =>
    ipcRenderer.invoke(IPC_CHANNELS.EXPORT_SUMMARY_PDF, req) as Promise<ExportSummaryPdfResult>,

  openLogsDirectory: () =>
    ipcRenderer.invoke(IPC_CHANNELS.OPEN_LOGS_DIRECTORY) as Promise<
      import('./types').OpenLogsDirectoryResult
    >,

  getUpdateState: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_UPDATE_STATE) as Promise<
      import('./types').UpdateStateSnapshot
    >,

  checkForUpdates: () =>
    ipcRenderer.invoke(IPC_CHANNELS.CHECK_FOR_UPDATES) as Promise<
      import('./types').UpdateStateSnapshot
    >,

  installUpdateNow: () =>
    ipcRenderer.invoke(IPC_CHANNELS.INSTALL_UPDATE_NOW) as Promise<boolean>,

  deferUpdateInstall: () =>
    ipcRenderer.invoke(IPC_CHANNELS.DEFER_UPDATE_INSTALL) as Promise<boolean>,

  onUpdateStateChange: (
    callback: (state: import('./types').UpdateStateSnapshot) => void,
  ) => {
    const handler = (
      _event: IpcRendererEvent,
      state: import('./types').UpdateStateSnapshot,
    ) => {
      callback(state);
    };
    ipcRenderer.on(IPC_CHANNELS.UPDATE_STATE_CHANGED, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.UPDATE_STATE_CHANGED, handler);
    };
  },

  getMcpConfigInfo: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_MCP_CONFIG_INFO) as Promise<
      import('./types').McpConfigInfo
    >,

  testMcpConnection: (opts?: { overrideLauncherPath?: string; overrideDbPath?: string }) =>
    ipcRenderer.invoke(IPC_CHANNELS.TEST_MCP_CONNECTION, opts) as Promise<
      import('./types').McpProbeResult
    >,
};

// Supplied only by the dedicated J4 esbuild inject step. The ordinary sandbox
// preload remains self-contained and never imports a relative runtime module.
declare const decisionMemory: import('./decisionMemoryTypes').DecisionMemory;
declare const J4_BUILD_ENABLED: boolean;
if (typeof J4_BUILD_ENABLED !== 'undefined' && J4_BUILD_ENABLED && process.isMainFrame &&
    process.argv.includes('--j4-main') && location.protocol === 'file:') {
  copilotBridge.decisionMemory = decisionMemory;
}

declare const watchBridge: import('./types').WatchRelayBridge;
declare const W28_WATCH_RELAY_BUILD: boolean;
if (typeof W28_WATCH_RELAY_BUILD !== 'undefined' && W28_WATCH_RELAY_BUILD &&
    typeof watchBridge !== 'undefined' && process.isMainFrame && location.protocol === 'file:') {
  copilotBridge.watch = watchBridge;
}

declare const materialBridge: import('./types').AgentMaterialBridge;
declare const W31_LOCAL_FILES_BUILD: boolean;
if (
  typeof W31_LOCAL_FILES_BUILD !== 'undefined' &&
  W31_LOCAL_FILES_BUILD &&
  typeof materialBridge !== 'undefined' &&
  process.isMainFrame &&
  location.protocol === 'file:' &&
  !new URLSearchParams(location.search).has('window')
) {
  copilotBridge.agentMaterial = materialBridge;
}

contextBridge.exposeInMainWorld('copilotBridge', copilotBridge);
