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
}

export const SPLASH_STATE_CHANNEL = 'copilot:splash-state' as const;

export const IPC_CHANNELS = {
  GET_BACKEND_CONNECTION: 'copilot:get-backend-connection',
  GET_APP_STATUS: 'copilot:get-app-status',
  GET_SECRET_STATUS: 'copilot:get-secret-status',
  SAVE_SECRETS: 'copilot:save-secrets',
  CLEAR_SECRET: 'copilot:clear-secret',
  RESTART_BACKEND: 'copilot:restart-backend',
  BACKEND_STATUS_CHANGED: 'copilot:backend-status-changed',
  TOGGLE_FLOATING_WINDOW: 'copilot:toggle-floating-window',
  SET_FLOATING_WINDOW_OPTIONS: 'copilot:set-floating-window-options',
  GET_FLOATING_WINDOW_STATE: 'copilot:get-floating-window-state',
  SET_TITLE_BAR_THEME: 'copilot:set-title-bar-theme',
} as const;
