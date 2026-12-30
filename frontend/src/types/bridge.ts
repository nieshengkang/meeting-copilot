import type { AppSettings } from './contract';

export type BackendMode = 'managed' | 'external';

export type RuntimeProfile = 'production' | 'development';

export type BackendLifecycleState = 'stopped' | 'starting' | 'ready' | 'error';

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

export interface SecretStatus {
  encryptionAvailable: boolean;
  asrConfigured: boolean;
  llmKeyProfileIds: string[];
  embeddingConfigured: boolean;
  proxyPasswordConfigured?: boolean;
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

export interface SecretSyncResult {
  saved: boolean;
  synced: boolean;
  asr_configured: boolean;
  llm_key_count: number;
  embedding_configured: boolean;
  proxy_configured?: boolean;
  syncError?: string;
}

export interface SystemProxyInfo {
  state: 'unavailable' | 'direct' | 'proxy';
  proxyUrl: string | null;
  raw: string;
  source: 'windows' | 'none';
  message: string;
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
  appliedSettings?: AppSettings;
  uiPreferences: PortableUiPreferences;
  secretsImported: boolean;
  secretCount: number;
  secretStatus?: SecretStatus;
  secretSyncResult?: SecretSyncResult;
}

export type McpLaunchMode = 'packaged' | 'development';

export type McpProbeErrorKind =
  | 'launcher_not_found'
  | 'db_not_found'
  | 'db_unreadable'
  | 'unsafe_path'
  | 'spawn_failed'
  | 'handshake_timeout'
  | 'protocol_error'
  | 'process_exited';

export type McpProbeStepId = 'spawn' | 'initialize' | 'tools_list' | 'close';

export type McpProbeStepState = 'ok' | 'error' | 'skipped';

export interface McpProbeStepResult {
  id: McpProbeStepId;
  label: string;
  state: McpProbeStepState;
  durationMs: number;
  detail?: string;
}

export interface McpToolInfo {
  name: string;
  description: string;
  inputSchema?: Record<string, unknown>;
}

export interface McpServerMeta {
  name: string;
  version: string;
  protocolVersion: string;
}

export interface McpConfigSnippets {
  claudeDesktop: string;
  cursor: string;
  deepseekHarness: string;
}

export interface McpConfigInfo {
  mode: McpLaunchMode;
  command: string;
  args: string[];
  cwd: string;
  dataDir: string;
  dbPath: string;
  dbExists: boolean;
  dbReadable: boolean;
  launcherPath: string;
  launcherExists: boolean;
  docsPath: string;
  serverMeta: McpServerMeta;
  configSnippets: McpConfigSnippets;
}

export interface McpProbeResult {
  ok: boolean;
  checkedAt: number;
  durationMs: number;
  mode: McpLaunchMode;
  command: string;
  dbPath: string;
  serverInfo?: {
    name: string;
    version: string;
  };
  protocolVersion?: string;
  tools: McpToolInfo[];
  toolCount: number;
  errorKind?: McpProbeErrorKind;
  errorMessage?: string;
  stderrSnippet?: string;
  steps: McpProbeStepResult[];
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
  decisionMemory?: import('../review/memory/contract').DecisionMemory;
  watch?: WatchRelayBridge;
  agentMaterial?: AgentMaterialBridge;
  getBackendConnection(): Promise<BackendConnectionInfo>;
  getAppStatus(): Promise<AppStatusSnapshot>;
  getAppVersion?: () => Promise<string>;
  getSecretStatus(): Promise<SecretStatus>;
  saveSecrets(patch: SecretUpdatePayload): Promise<SecretSyncResult>;
  clearSecret(target: SecretClearTarget): Promise<SecretSyncResult>;
  getSystemProxyInfo?: () => Promise<SystemProxyInfo>;
  restartBackend(): Promise<BackendConnectionInfo>;
  onBackendStatusChange(callback: (status: AppStatusSnapshot) => void): () => void;
  toggleFloatingWindow?: () => Promise<FloatingWindowState>;
  setFloatingWindowOptions?: (
    opts: FloatingWindowOptionsPatch,
  ) => Promise<FloatingWindowState>;
  getFloatingWindowState?: () => Promise<FloatingWindowState>;
  setTitleBarTheme?: (theme: 'light' | 'dark') => Promise<void>;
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
  getMcpConfigInfo?: () => Promise<McpConfigInfo>;
  testMcpConnection?: (opts?: {
    overrideLauncherPath?: string;
    overrideDbPath?: string;
  }) => Promise<McpProbeResult>;
}

declare global {
  interface Window {
    copilotBridge?: CopilotBridgeApi;
  }
}
