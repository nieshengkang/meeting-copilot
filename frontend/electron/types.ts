export type BackendMode = 'managed' | 'external';

export type RuntimeProfile = 'production' | 'development';

export type BackendLifecycleState =
  | 'stopped'
  | 'starting'
  | 'ready'
  | 'error';

export interface ServerReadyHandshake {
  event: 'server.ready';
  host: string;
  port: number;
  version: string;
}

export interface HealthCheckResponse {
  status: string;
  version: string;
  uptime_ms: number;
}

export interface RuntimeSecretsPayload {
  asr: {
    secret_id: string;
    secret_key: string;
  } | null;
  llm_keys: Record<string, string>;
  embedding_api_key: string | null;
  proxy_password?: string | null;
}

export interface RuntimeSecretsSyncResponse {
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
  proxy_configured: boolean;
}

export interface SecretUpdatePayload {
  asr?: {
    secret_id: string;
    secret_key: string;
  };
  llm_keys?: Record<string, string>;
  embedding_api_key?: string;
  proxy_password?: string;
}

export type SecretClearTarget =
  | { scope: 'asr' }
  | { scope: 'llm'; profileId: string }
  | { scope: 'embedding' }
  | { scope: 'proxy' };

export interface SecretStatus {
  encryptionAvailable: boolean;
  asrConfigured: boolean;
  llmKeyProfileIds: string[];
  embeddingConfigured: boolean;
  proxyPasswordConfigured: boolean;
}

export interface SecretSyncResult {
  saved: boolean;
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
  proxy_configured: boolean;
  syncError?: string;
}

export type { SystemProxyInfo, SystemProxyState } from './systemProxy';

export interface BackendConnectionInfo {
  baseUrl: string;
  wsUrl: string;
  token: string;
  mode: BackendMode;
  runtimeProfile?: RuntimeProfile;
  state: BackendLifecycleState;
  version: string | null;
  error: string | null;
}

export interface AppStatusSnapshot {
  backendReady: boolean;
  backendState: BackendLifecycleState;
  mode: BackendMode;
  runtimeProfile?: RuntimeProfile;
  version: string | null;
  dataDir: string;
  encryptionAvailable: boolean;
  lastSecretSyncAt: number | null;
  lastSecretSyncError: string | null;
  error: string | null;
}

export interface FloatingWindowState {
  open: boolean;
  opacity: number;
  alwaysOnTop: boolean;
  contentProtection?: boolean;
  collapsed?: boolean;
}

export interface FloatingWindowOptionsPatch {
  open?: boolean;
  opacity?: number;
  alwaysOnTop?: boolean;
  contentProtection?: boolean;
  collapsed?: boolean;
  focusMain?: boolean;
}

export type GlobalShortcutId =
  | 'toggle_floating'
  | 'toggle_recording'
  | 'explain_now'
  | 'focus_ask'
  | 'bookmark_latest'
  | 'boss_hide';

export interface GlobalShortcutStatus {
  id: GlobalShortcutId;
  label: string;
  accelerator: string;
  registered: boolean;
  conflict: boolean;
}

export type GlobalActionName =
  | 'toggle-recording'
  | 'explain-now'
  | 'focus-ask'
  | 'bookmark-latest'
  | 'stop-meeting';

export interface MeetingTrayStatePayload {
  state: 'idle' | 'listening' | 'paused';
  elapsedLabel: string;
  hasError?: boolean;
}

export interface DesktopNotificationPayload {
  title: string;
  body: string;
}

/** Identity only. The main window re-checks the exact source record. */
export type OpenMainCitationPayload = {
  meeting_id: string;
  doc_id: string;
  chunk_id: string;
  kb_id: string;
  version: string;
} & (
  | { segment_id: string; ask_id?: never }
  | { ask_id: string; segment_id?: never }
);

/** Wave 16 / 20 号增量裁决：客户端本地打印纪要 PDF（不经后端） */
export interface ExportSummaryPdfRequest {
  html: string;
  suggestedFilename: string;
}

export interface ExportSummaryPdfResult {
  canceled: boolean;
  filePath?: string;
}

/** Wave 18 / M18-FE-001：打开真实日志目录（`MC_DATA_DIR/logs`） */
export interface OpenLogsDirectoryResult {
  opened: boolean;
  path: string;
  error?: string;
}

export type {
  McpConfigInfo,
  McpConfigSnippets,
  McpLaunchMode,
  McpProbeErrorKind,
  McpProbeResult,
  McpProbeStepId,
  McpProbeStepResult,
  McpProbeStepState,
  McpServerMeta,
  McpToolInfo,
} from './mcpProbe';

export type {
  UpdatePhase,
  UpdateStateSnapshot,
  InstallDecision,
} from './updater';

export type ResolvedWindowTheme = 'light' | 'dark';

export type PortableThemeMode = 'light' | 'dark' | 'system';

export interface PortableLlmProfile {
  id: string;
  name: string;
  provider: string;
  base_url: string;
  model: string;
}

export interface PortableAppSettings {
  audio: {
    mic_enabled: boolean;
  };
  asr: {
    provider: string;
    app_id: string;
    engine: string;
    hotwords_enabled: boolean;
  };
  llm: {
    primary_profile_id: string;
    fallback_profile_id: string | null;
    profiles: PortableLlmProfile[];
  };
  embedding: {
    provider: string;
    base_url: string;
    model: string;
  };
  explain: {
    verbosity: 'concise' | 'standard' | 'detailed';
    explain_self: boolean;
    pause_seconds: number;
    max_chars: number;
    max_seconds: number;
  };
}

export interface PortableUiPreferences {
  theme: PortableThemeMode;
  sidebar_collapsed: boolean;
}

export interface SettingsExportRequest {
  settings: PortableAppSettings;
  uiPreferences: PortableUiPreferences;
  includeSecrets: boolean;
  passphrase?: string;
}

export interface SettingsExportResult {
  canceled: boolean;
  filePath?: string;
  includedSecrets: boolean;
  secretCount: number;
}

export interface SettingsImportPreview {
  appVersion: string;
  exportedAt: string;
  includesSecrets: boolean;
  asrProvider: string;
  asrEngine: string;
  primaryLlmName: string;
  primaryLlmModel: string;
  llmProfileCount: number;
  embeddingProvider: string;
  embeddingModel: string;
  verbosity: 'concise' | 'standard' | 'detailed';
  theme: PortableThemeMode;
}

export interface SettingsImportPickResult {
  canceled: boolean;
  importToken?: string;
  fileName?: string;
  preview?: SettingsImportPreview;
}

export interface SettingsImportApplyRequest {
  importToken: string;
  passphrase?: string;
}

export interface SettingsImportApplyResult {
  settings: PortableAppSettings;
  appliedSettings?: Record<string, unknown>;
  uiPreferences: PortableUiPreferences;
  secretsImported: boolean;
  secretCount: number;
  secretStatus?: SecretStatus;
  secretSyncResult?: SecretSyncResult;
}

export type SplashStageState = 'done' | 'active' | 'pending' | 'error';

export interface SplashStageItem {
  id: string;
  label: string;
  meta: string;
  state: SplashStageState;
}

export type SplashMode = 'normal' | 'slow' | 'ready' | 'error';

export type SplashActionName = 'retry' | 'open-logs' | 'enter-anyway';

export interface SplashStatePayload {
  status?: string;
  progress?: number;
  version?: string;
  theme?: ResolvedWindowTheme;
  exiting?: boolean;
  mode?: SplashMode;
  elapsedSeconds?: number;
  errorTitle?: string;
  errorDetail?: string;
  stages?: SplashStageItem[];
}

export interface WatchRelaySnapshotItem {
  topicId: string;
  question: string;
  state: 'clear' | 'review' | 'unseen' | 'incomplete';
}

export interface WatchRelayBridge {
  bind(input: { meetingId: string; watchId: string }): Promise<
    { ok: true; value: { binding: string } } | { ok: false; code: 'unavailable' | 'stale' | 'invalid' | 'limit' }
  >;
  join(input: { meetingId: string }): Promise<
    { ok: true; value: { link: string } } | { ok: false; code: 'unavailable' | 'stale' | 'invalid' | 'limit' }
  >;
  publish(input: {
    binding: string;
    link: string;
    revision: number;
    items: WatchRelaySnapshotItem[];
  }): Promise<{ ok: true; value: Record<string, never> } | { ok: false; code: 'unavailable' | 'stale' | 'invalid' | 'limit' }>;
  sendIntent(input: {
    link: string;
    revision: number;
    requestId: string;
    action: 'open_topic' | 'propose_mark';
    target: string;
  }): Promise<{ ok: true; value: Record<string, never> } | { ok: false; code: 'unavailable' | 'stale' | 'invalid' | 'limit' }>;
  clear(input: { binding?: string; link?: string }): Promise<
    { ok: true; value: Record<string, never> } | { ok: false; code: 'unavailable' | 'stale' | 'invalid' | 'limit' }
  >;
  onEvent(callback: (event: Record<string, unknown>) => void): () => void;
}

export type AgentMaterialCategory =
  | 'timeout_constant'
  | 'payment_status_query'
  | 'inventory_release';

export type AgentMaterialAllowedExt = '.ts' | '.tsx' | '.js' | '.py' | '.java';

export type AgentMaterialRejectReasonCode =
  | 'too_many_files'
  | 'file_too_large'
  | 'total_size_exceeded'
  | 'disallowed_extension'
  | 'directory'
  | 'not_regular_file'
  | 'symlink_or_reparse'
  | 'unc_or_network_path'
  | 'device_path'
  | 'reserved_device_name'
  | 'ntfs_ads'
  | 'path_alias_or_short_name'
  | 'non_local_path'
  | 'hidden_path'
  | 'sensitive_file'
  | 'sensitive_content'
  | 'binary_or_invalid_utf8'
  | 'unreadable_or_missing'
  | 'stale';

export type AgentMaterialErrorCode =
  | 'cancelled'
  | 'invalid'
  | 'unavailable'
  | 'expired'
  | 'stale'
  | 'revoked'
  | 'rejected';

export interface AgentMaterialPickPreviewFile {
  previewId: string;
  displayName: string;
  ext: AgentMaterialAllowedExt;
  sizeBytes: number;
}

export interface AgentMaterialRejectedEntry {
  reasonCode: AgentMaterialRejectReasonCode;
}

export type AgentMaterialPickResult =
  | {
      ok: true;
      pickToken: string;
      expiresInMs: number;
      files: AgentMaterialPickPreviewFile[];
      rejected: AgentMaterialRejectedEntry[];
    }
  | {
      ok: false;
      code: AgentMaterialErrorCode;
    };

export interface AgentMaterialAuthorizedFile {
  materialRef: string;
  displayName: string;
  lineCount: number;
  contentSha256: string;
}

export type AgentMaterialAuthorizeResult =
  | {
      ok: true;
      grantId: string;
      scopeSnapshot: string;
      files: AgentMaterialAuthorizedFile[];
      rejected: AgentMaterialRejectedEntry[];
    }
  | {
      ok: false;
      code: AgentMaterialErrorCode;
      rejected?: AgentMaterialRejectedEntry[];
    };

export interface AgentMaterialMatchEntry {
  category: AgentMaterialCategory;
  lineNumber: number;
  startLine: number;
  endLine: number;
  snippet: string;
  inCommentOrString: boolean;
}

export interface AgentMaterialMatchedFile {
  materialRef: string;
  displayName: string;
  matches: AgentMaterialMatchEntry[];
}

export type AgentMaterialMatchResult =
  | {
      ok: true;
      files: AgentMaterialMatchedFile[];
    }
  | {
      ok: false;
      code: AgentMaterialErrorCode;
    };

export type AgentMaterialRevokeResult =
  | { ok: true }
  | { ok: false; code: AgentMaterialErrorCode };

export interface AgentMaterialBridge {
  pick(input: {
    scopeSnapshot: string;
    purpose: 'impact_check';
  }): Promise<AgentMaterialPickResult>;
  authorize(input: {
    pickToken: string;
    scopeSnapshot: string;
    approvedPreviewIds: string[];
  }): Promise<AgentMaterialAuthorizeResult>;
  match(input: {
    grantId: string;
    scopeSnapshot: string;
    categories: AgentMaterialCategory[];
  }): Promise<AgentMaterialMatchResult>;
  revoke(input?: { grantId?: string }): Promise<AgentMaterialRevokeResult>;
}

export interface CopilotBridgeApi {
  decisionMemory?: import('./decisionMemoryTypes').DecisionMemory;
  watch?: WatchRelayBridge;
  agentMaterial?: AgentMaterialBridge;
  getBackendConnection(): Promise<BackendConnectionInfo>;
  getAppStatus(): Promise<AppStatusSnapshot>;
  getAppVersion?: () => Promise<string>;
  getSecretStatus(): Promise<SecretStatus>;
  saveSecrets(patch: SecretUpdatePayload): Promise<SecretSyncResult>;
  clearSecret(target: SecretClearTarget): Promise<SecretSyncResult>;
  getSystemProxyInfo?: () => Promise<import('./systemProxy').SystemProxyInfo>;
  restartBackend(): Promise<BackendConnectionInfo>;
  onBackendStatusChange(callback: (status: AppStatusSnapshot) => void): () => void;
  toggleFloatingWindow?: () => Promise<FloatingWindowState>;
  setFloatingWindowOptions?: (
    opts: FloatingWindowOptionsPatch,
  ) => Promise<FloatingWindowState>;
  getFloatingWindowState?: () => Promise<FloatingWindowState>;
  setTitleBarTheme?: (theme: ResolvedWindowTheme) => Promise<void>;
  exportSettingsBundle?: (req: SettingsExportRequest) => Promise<SettingsExportResult>;
  pickSettingsImportBundle?: () => Promise<SettingsImportPickResult>;
  applySettingsImportBundle?: (
    req: SettingsImportApplyRequest,
  ) => Promise<SettingsImportApplyResult>;
  updateMeetingTrayState?: (payload: MeetingTrayStatePayload) => Promise<void>;
  showNotification?: (payload: DesktopNotificationPayload) => Promise<void>;
  openMainCitation?: (payload: OpenMainCitationPayload) => Promise<void>;
  getGlobalShortcuts?: () => Promise<GlobalShortcutStatus[]>;
  setGlobalShortcuts?: (
    patch: Partial<Record<GlobalShortcutId, string>>,
  ) => Promise<GlobalShortcutStatus[]>;
  resetGlobalShortcuts?: () => Promise<GlobalShortcutStatus[]>;
  onGlobalAction?: (callback: (action: GlobalActionName) => void) => () => void;
  onOpenCitationEvent?: (
    callback: (payload: OpenMainCitationPayload) => void,
  ) => () => void;
  exportSummaryPdf?: (req: ExportSummaryPdfRequest) => Promise<ExportSummaryPdfResult>;
  /** Wave 18 / M18-FE-001：打开 `MC_DATA_DIR/logs` */
  openLogsDirectory?: () => Promise<OpenLogsDirectoryResult>;
  /** Wave 18 / M18-FE-003：自动更新状态（未配置更新源时 `phase === 'disabled'`） */
  getUpdateState?: () => Promise<import('./updater').UpdateStateSnapshot>;
  checkForUpdates?: () => Promise<import('./updater').UpdateStateSnapshot>;
  installUpdateNow?: () => Promise<boolean>;
  deferUpdateInstall?: () => Promise<boolean>;
  onUpdateStateChange?: (
    callback: (state: import('./updater').UpdateStateSnapshot) => void,
  ) => () => void;
  /** 本地只读 MCP Server 配置信息与 stdio 握手自检（22 号裁决 / CCR-023） */
  getMcpConfigInfo?: () => Promise<import('./mcpProbe').McpConfigInfo>;
  testMcpConnection?: (opts?: {
    overrideLauncherPath?: string;
    overrideDbPath?: string;
  }) => Promise<import('./mcpProbe').McpProbeResult>;
}

export const SPLASH_STATE_CHANNEL = 'copilot:splash-state' as const;
export const SPLASH_ACTION_CHANNEL = 'copilot:splash-action' as const;

export const IPC_CHANNELS = {
  GET_BACKEND_CONNECTION: 'copilot:get-backend-connection',
  GET_APP_STATUS: 'copilot:get-app-status',
  GET_APP_VERSION: 'copilot:get-app-version',
  GET_SECRET_STATUS: 'copilot:get-secret-status',
  SAVE_SECRETS: 'copilot:save-secrets',
  CLEAR_SECRET: 'copilot:clear-secret',
  GET_SYSTEM_PROXY_INFO: 'copilot:get-system-proxy-info',
  RESTART_BACKEND: 'copilot:restart-backend',
  BACKEND_STATUS_CHANGED: 'copilot:backend-status-changed',
  TOGGLE_FLOATING_WINDOW: 'copilot:toggle-floating-window',
  SET_FLOATING_WINDOW_OPTIONS: 'copilot:set-floating-window-options',
  GET_FLOATING_WINDOW_STATE: 'copilot:get-floating-window-state',
  SET_TITLE_BAR_THEME: 'copilot:set-title-bar-theme',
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
} as const;
