export type BackendMode = 'managed' | 'external';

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
}

export interface RuntimeSecretsSyncResponse {
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
}

export interface SecretUpdatePayload {
  asr?: {
    secret_id: string;
    secret_key: string;
  };
  llm_keys?: Record<string, string>;
  embedding_api_key?: string;
}

export type SecretClearTarget =
  | { scope: 'asr' }
  | { scope: 'llm'; profileId: string }
  | { scope: 'embedding' };

export interface SecretStatus {
  encryptionAvailable: boolean;
  asrConfigured: boolean;
  llmKeyProfileIds: string[];
  embeddingConfigured: boolean;
}

export interface SecretSyncResult {
  saved: boolean;
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
  syncError?: string;
}

export interface BackendConnectionInfo {
  baseUrl: string;
  wsUrl: string;
  token: string;
  mode: BackendMode;
  state: BackendLifecycleState;
  version: string | null;
  error: string | null;
}

export interface AppStatusSnapshot {
  backendReady: boolean;
  backendState: BackendLifecycleState;
  mode: BackendMode;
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
}

export interface FloatingWindowOptionsPatch {
  open?: boolean;
  opacity?: number;
  alwaysOnTop?: boolean;
}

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

export interface SplashStatePayload {
  status?: string;
  progress?: number;
  version?: string;
  theme?: ResolvedWindowTheme;
  exiting?: boolean;
}

export interface CopilotBridgeApi {
  getBackendConnection(): Promise<BackendConnectionInfo>;
  getAppStatus(): Promise<AppStatusSnapshot>;
  getAppVersion?: () => Promise<string>;
  getSecretStatus(): Promise<SecretStatus>;
  saveSecrets(patch: SecretUpdatePayload): Promise<SecretSyncResult>;
  clearSecret(target: SecretClearTarget): Promise<SecretSyncResult>;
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
}

export const SPLASH_STATE_CHANNEL = 'copilot:splash-state' as const;

export const IPC_CHANNELS = {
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
} as const;
