export type BackendMode = 'managed' | 'external';

export type BackendLifecycleState = 'stopped' | 'starting' | 'ready' | 'error';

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

export interface SecretStatus {
  encryptionAvailable: boolean;
  asrConfigured: boolean;
  llmKeyProfileIds: string[];
  embeddingConfigured: boolean;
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

export interface SecretSyncResult {
  saved: boolean;
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
  syncError?: string;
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
  setTitleBarTheme?: (theme: 'light' | 'dark') => Promise<void>;
}

declare global {
  interface Window {
    copilotBridge?: CopilotBridgeApi;
  }
}
