export type ApiErrorCode =
  | 'UNAUTHORIZED'
  | 'VALIDATION_ERROR'
  | 'PROVIDER_NOT_CONFIGURED'
  | 'PROVIDER_AUTH_FAILED'
  | 'PROVIDER_TIMEOUT'
  | 'PROVIDER_UNREACHABLE'
  | 'NETWORK_DNS_FAILED'
  | 'NETWORK_PROXY_FAILED'
  | 'NETWORK_TLS_FAILED'
  | 'INTERNAL_ERROR'
  | 'NETWORK_ERROR'
  | 'NOT_FOUND'
  | 'CONFLICT'
  // Contract 02 (M2 Knowledge Base)
  | 'KB_NOT_FOUND'
  | 'DOC_NOT_FOUND'
  | 'CHUNK_NOT_FOUND'
  | 'UNSUPPORTED_FILE_TYPE'
  | 'FILE_TOO_LARGE'
  | 'DOC_CONFLICT'
  | 'DOC_PARSE_FAILED'
  | 'KB_REINDEX_REQUIRED'
  // Contract 03 (M3 Realtime Audio & ASR)
  | 'MEETING_NOT_FOUND'
  | 'SPEAKER_NOT_FOUND'
  | 'MEETING_ALREADY_ACTIVE'
  | 'AUDIO_DEVICE_UNAVAILABLE'
  | 'UNSUPPORTED_AUDIO_FORMAT'
  // Contract 04 (M4 Semantic Segment, RAG Explain, Ask & Overlay)
  | 'SEGMENT_NOT_FOUND'
  | 'ASK_NOT_FOUND'
  | 'NO_UTTERANCE_TO_EXPLAIN'
  | 'EXPLAIN_TIMEOUT'
  // Contract 05 (M5 Summary, History Search, Glossary & Usage)
  | 'SUMMARY_NOT_FOUND'
  | 'TERM_NOT_FOUND'
  | 'TERM_CONFLICT'
  // Contract 05 §3.5 (Wave 16 多格式导出 / 20 号增量裁决)
  | 'TRANSCRIPT_NOT_FOUND'
  // Wave 22 (CCR-024: Action Items & Summary Templates CAS)
  | 'METHOD_NOT_ALLOWED'
  | 'ACTION_ITEM_NOT_FOUND'
  | 'ACTION_ITEM_CONFLICT'
  | 'SUMMARY_CONFLICT';

export interface ApiErrorDetail {
  code: ApiErrorCode | string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface HealthResponse {
  status: string;
  version: string;
  uptime_ms: number;
}

export interface AudioSettings {
  output_device_id: string;
  input_device_id: string;
  mic_enabled: boolean;
  remote_diarization_enabled: boolean;
  diarization_match_threshold: number;
  asr_max_sentence_silence_ms: number;
}

export interface AsrSettings {
  provider: string;
  app_id?: string;
  engine: string;
  hotwords_enabled: boolean;
  has_credentials: boolean;
}

export interface LlmProfile {
  id: string;
  name: string;
  provider: string;
  base_url: string;
  model: string;
  has_api_key: boolean;
}

export interface LlmSettings {
  primary_profile_id: string;
  fallback_profile_id: string | null;
  profiles: LlmProfile[];
}

export interface EmbeddingSettings {
  provider: string;
  base_url: string;
  model: string;
  has_api_key: boolean;
}

export type ExplainVerbosity = 'concise' | 'standard' | 'detailed';

export interface ExplainSettings {
  auto_explain?: boolean;
  verbosity: ExplainVerbosity;
  explain_self: boolean;
  pause_seconds: number;
  max_chars: number;
  max_seconds: number;
}

export type NetworkMode = 'auto' | 'direct' | 'system' | 'custom';

export interface NetworkSettings {
  mode: NetworkMode;
  proxy_url: string;
  proxy_username: string;
  no_proxy: string;
  has_proxy_password: boolean;
}

export interface AppSettings {
  audio: AudioSettings;
  asr: AsrSettings;
  llm: LlmSettings;
  embedding: EmbeddingSettings;
  explain: ExplainSettings;
  network: NetworkSettings;
}

export type ConnectivityTarget = 'asr' | 'llm' | 'embedding';

export interface ConnectivityTestRequest {
  target: ConnectivityTarget;
  profile_id?: string;
  timeout_ms?: number;
}

export interface ConnectivityTestResponse {
  target: ConnectivityTarget;
  provider: string;
  ok: boolean;
  latency_ms: number;
  message: string;
  is_mock: boolean;
}

export interface NetworkDiagnoseRequest {
  timeout_ms?: number;
}

export interface NetworkProxyInfo {
  configured: boolean;
  source: string;
  url: string;
  has_credentials: boolean;
}

export type NetworkDiagnosticService = 'llm' | 'embedding' | 'asr' | 'proxy';
export type NetworkDiagnosticStage = 'config' | 'dns' | 'tcp' | 'https' | 'websocket';

export interface NetworkCheck {
  id: string;
  service: NetworkDiagnosticService;
  stage: NetworkDiagnosticStage;
  status: 'ok' | 'failed' | 'skipped';
  latency_ms: number;
  code: string | null;
  message: string;
  advice: string;
  via: 'direct' | 'proxy' | 'none';
}

export interface NetworkDiagnoseResponse {
  mode: NetworkMode;
  proxy: NetworkProxyInfo;
  ok: boolean;
  checks: NetworkCheck[];
}

// WebSocket Contract 01 §4
export type WsM1EventType = 'status' | 'ping' | 'pong' | 'control' | 'error';

export type WsReservedEventType =
  | 'transcript.partial'
  | 'transcript.final'
  | 'segment.created'
  | 'explain.delta'
  | 'explain.done'
  | 'ask.delta'
  | 'ask.done'
  | 'utterance.speaker_updated'
  | 'speaker.updated';

export type WsEventType = WsM1EventType | WsReservedEventType;

export interface WsEnvelope<T extends WsEventType = WsEventType, P = unknown> {
  type: T;
  ts_ms: number;
  seq: number;
  payload: P;
}

export type MeetingState = 'idle' | 'listening' | 'paused';
export type MeetingSourceMode = 'live' | 'replay' | 'mock';
export type RuntimeProfileMode = 'production' | 'development';
export type AudioChannel = 'loopback' | 'mic';
export type AsrChannelStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'paused'
  | 'error'
  | string;

export interface WsStatusPayload {
  state: MeetingState;
  backend_ready: boolean;
  ws_connected: boolean;
  audio_levels: {
    loopback: number;
    mic: number;
  };
  error: string | null;
  // Contract 03 §5.1 incremental fields (optional for backward compatibility with M1)
  runtime_profile?: RuntimeProfileMode;
  real_audio_capture?: boolean;
  audio_backend?: 'wasapi' | 'mock' | string;
  asr_provider?: string;
  output_device_id?: string;
  output_device_name?: string;
  meeting_id?: string | null;
  meeting_title?: string | null;
  elapsed_ms?: number;
  source_mode?: MeetingSourceMode | null;
  is_mock?: boolean;
  mic_enabled?: boolean;
  silence_warning?: boolean;
  asr_status?: {
    loopback: AsrChannelStatus;
    mic: AsrChannelStatus;
  };
  diarization_backend?: 'sherpa_onnx' | 'disabled' | 'unavailable' | string;
}

export interface WsPingPongPayload {
  client_ts_ms: number;
}

export type ControlAction =
  | 'start'
  | 'pause'
  | 'resume'
  | 'stop'
  | 'toggle_mic'
  | 'explain_now';

export interface WsControlPayload {
  action: ControlAction;
  meeting_title?: string;
  kb_ids?: string[];
  mic_enabled?: boolean;
  source_mode?: MeetingSourceMode;
}

export interface WsTranscriptPartialPayload {
  meeting_id: string;
  channel: AudioChannel;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  text: string;
  start_ms: number;
  is_mock?: boolean;
}

export interface WsTranscriptFinalPayload {
  utterance_id: string;
  meeting_id: string;
  channel: AudioChannel;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  text: string;
  start_ms: number;
  end_ms: number;
  speaker_confidence?: number;
  is_mock?: boolean;
}

export interface WsUtteranceSpeakerUpdatedPayload {
  utterance_id: string;
  meeting_id: string;
  channel: AudioChannel;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  speaker_confidence: number;
  text: string;
  start_ms: number;
  end_ms: number;
}

export interface WsSpeakerUpdatedPayload {
  speaker_id: string;
  id: string;
  name: string;
  speaker_name: string;
  role?: string;
  color: string;
  meeting_id?: string | null;
  is_persistent?: boolean;
  has_voiceprint?: boolean;
  sample_duration_ms?: number;
  updated_at?: string;
}

export interface WsErrorPayload {
  meeting_id?: string | null;
  code: string;
  message: string;
  segment_id?: string | null;
  /** Attempt that failed (Contract 04 §4.2, CCR-015); absent means attempt 1. */
  attempt?: number;
  ask_id?: string | null;
  /** Optional additive fault classification for M21-INT-002 (ignored by legacy clients). */
  source?: 'kb_search' | string;
  kb_fault_kind?: 'reindex_required' | 'timeout' | 'unreachable' | 'storage_error' | string;
}

export interface LlmProfilePreset {
  templateKey: 'deepseek' | 'qwen' | 'gemini' | 'ollama' | 'mock';
  label: string;
  description: string;
  provider: string;
  name: string;
  base_url: string;
  model: string;
  requiresApiKey: boolean;
}

export const LLM_PROFILE_PRESETS: readonly LlmProfilePreset[] = [
  {
    templateKey: 'deepseek',
    label: 'DeepSeek',
    description: 'DeepSeek OpenAI 兼容端点',
    provider: 'deepseek',
    name: 'DeepSeek Chat',
    base_url: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
    requiresApiKey: true,
  },
  {
    templateKey: 'qwen',
    label: '通义千问',
    description: '阿里云百炼 DashScope 兼容端点',
    provider: 'qwen',
    name: '通义千问 Plus',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
    requiresApiKey: true,
  },
  {
    templateKey: 'gemini',
    label: 'Gemini',
    description: 'Google Gemini OpenAI 兼容端点',
    provider: 'gemini',
    name: 'Gemini 2.5 Flash',
    base_url: 'https://generativelanguage.googleapis.com/v1beta/openai/',
    model: 'gemini-2.5-flash',
    requiresApiKey: true,
  },
  {
    templateKey: 'ollama',
    label: 'Ollama',
    description: '本机 Ollama 本地模型（无需云端 Key）',
    provider: 'ollama',
    name: 'Ollama 本地模型',
    base_url: 'http://127.0.0.1:11434/v1',
    model: 'qwen2.5:7b',
    requiresApiKey: false,
  },
  {
    templateKey: 'mock',
    label: 'Mock（模拟）',
    description: '本地骨架演示与离线联调（非真实云端）',
    provider: 'mock',
    name: 'Mock LLM (本地演示)',
    base_url: '',
    model: 'mock-gpt',
    requiresApiKey: false,
  },
];

export const DEFAULT_APP_SETTINGS: AppSettings = {
  audio: {
    output_device_id: 'default',
    input_device_id: 'default',
    mic_enabled: true,
    remote_diarization_enabled: true,
    diarization_match_threshold: 0.54,
    asr_max_sentence_silence_ms: 500,
  },
  asr: {
    provider: 'mock',
    app_id: '',
    engine: '16k_zh',
    hotwords_enabled: false,
    has_credentials: false,
  },
  llm: {
    primary_profile_id: 'default-mock',
    fallback_profile_id: null,
    profiles: [
      {
        id: 'default-mock',
        name: 'Mock LLM (本地演示)',
        provider: 'mock',
        base_url: '',
        model: 'mock-gpt',
        has_api_key: false,
      },
    ],
  },
  embedding: {
    provider: 'mock',
    base_url: '',
    model: 'mock-embed',
    has_api_key: false,
  },
  explain: {
    auto_explain: false,
    verbosity: 'standard',
    explain_self: false,
    pause_seconds: 2.0,
    max_chars: 150,
    max_seconds: 45,
  },
  network: {
    mode: 'auto',
    proxy_url: '',
    proxy_username: '',
    no_proxy: 'localhost,127.0.0.1',
    has_proxy_password: false,
  },
};

// ============================================================================
// Contract 02 — Knowledge Base & Hybrid Search (M2)
// ============================================================================

export const KB_MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB
export const KB_ALLOWED_FILE_EXTENSIONS = [
  '.docx',
  '.md',
  '.pdf',
  '.xlsx',
  '.xls',
  '.csv',
  '.txt',
] as const;
export const KB_ALLOWED_FILE_ACCEPT = KB_ALLOWED_FILE_EXTENSIONS.join(',');
export const KB_ALLOWED_FILE_DISPLAY =
  '.docx / .md / .pdf / .xlsx / .xls / .csv / .txt';

export interface ActiveEmbeddingInfo {
  provider: string;
  model: string;
  is_mock: boolean;
}

export interface KnowledgeBaseSummary {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  doc_count: number;
  chunk_count: number;
  embedding_provider: string;
  embedding_model: string;
  embedding_dim: number;
  needs_reindex: boolean;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBaseListResponse {
  items: KnowledgeBaseSummary[];
  active_embedding: ActiveEmbeddingInfo;
}

export interface CreateKnowledgeBaseRequest {
  name: string;
  description?: string;
}

export interface UpdateKnowledgeBaseRequest {
  name?: string;
  description?: string;
  enabled?: boolean;
}

export interface DeleteKnowledgeBaseResponse {
  deleted: boolean;
  kb_id: string;
}

export interface ReindexKnowledgeBaseResponse {
  kb_id: string;
  reindexed_docs: number;
  reindexed_chunks: number;
  embedding_dim: number;
  is_mock: boolean;
}

export type KbDocumentStatus = 'processing' | 'ready' | 'failed';
export type UploadConflictPolicy = 'ask' | 'overwrite' | 'keep_new_version';

export interface KbDocumentSummary {
  id: string;
  kb_id: string;
  filename: string;
  version: string;
  file_ext: string;
  file_size: number;
  status: KbDocumentStatus;
  error_message: string;
  chunk_count: number;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  is_mock?: boolean;
}

export interface KbDocumentUploadResponse extends KbDocumentSummary {
  is_mock: boolean;
}

export interface KbDocumentListResponse {
  items: KbDocumentSummary[];
}

export interface KbChunkItem {
  id: string;
  chunk_index: number;
  heading_path: string;
  content: string;
  char_count: number;
}

export interface KbDocumentPreviewResponse {
  document: KbDocumentSummary;
  content_md: string;
  chunks: KbChunkItem[];
}

export interface UpdateKbDocumentRequest {
  enabled?: boolean;
  version?: string;
}

export interface DeleteKbDocumentResponse {
  deleted: boolean;
  doc_id: string;
}

export interface KbSearchRequest {
  query: string;
  kb_ids?: string[];
  top_k?: number;
  meeting_topic?: string;
  terms?: string[];
}

export interface KbSearchHit {
  chunk_id: string;
  doc_id: string;
  kb_id: string;
  doc_name: string;
  version: string;
  heading_path: string;
  content: string;
  score: number;
  vector_score: number;
  bm25_score: number;
}

export interface KbSearchResponse {
  query: string;
  effective_query: string;
  latency_ms: number;
  is_mock: boolean;
  embedding_provider: string;
  embedding_model: string;
  hits: KbSearchHit[];
}

// ============================================================================
// Contract 03 — Realtime Audio, ASR & Replay (M3)
// ============================================================================

export const REPLAY_MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB
export const REPLAY_ALLOWED_FILE_EXTENSIONS = ['.wav', '.json'] as const;

export interface AudioDeviceItem {
  id: string;
  name: string;
  is_default: boolean;
  is_loopback: boolean;
  sample_rate: number;
  channels: number;
}

export interface AudioDevicesResponse {
  outputs: AudioDeviceItem[];
  inputs: AudioDeviceItem[];
  backend: 'wasapi' | 'mock' | string;
  is_mock: boolean;
}

export type MeetingRecordStatus = 'active' | 'paused' | 'ended';

export interface MeetingSummary {
  id: string;
  title: string;
  kb_ids?: string[];
  status: MeetingRecordStatus | string;
  source_mode: MeetingSourceMode | string;
  started_at?: string | null;
  ended_at?: string | null;
  duration_s?: number;
  created_at?: string;
  is_mock?: boolean;
}

export interface CurrentMeetingResponse {
  meeting: MeetingSummary | null;
}

export interface MeetingKbScopeResponse {
  meeting_id: string;
  kb_ids: string[];
}

export interface MeetingUtterance {
  utterance_id: string;
  meeting_id: string;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  channel: AudioChannel;
  text: string;
  start_ms: number;
  end_ms: number;
  speaker_confidence?: number;
  is_mock?: boolean;
}

export interface MeetingUtterancesResponse {
  meeting_id?: string;
  items?: MeetingUtterance[];
  utterances?: MeetingUtterance[];
}

export interface RenameSpeakerRequest {
  name: string;
}

export interface SpeakerInfo {
  id: string;
  name: string;
  role?: 'self' | 'other' | string;
  color?: string;
  meeting_id?: string | null;
  is_persistent?: boolean;
  has_voiceprint?: boolean;
  sample_duration_ms?: number;
  created_at?: string;
  updated_at?: string;
}

export interface SpeakerListResponse {
  items: SpeakerInfo[];
}

export interface UpdateUtteranceSpeakerRequest {
  target_speaker_id?: string;
  new_speaker_name?: string;
  rebind_voiceprint?: boolean;
}

export interface VoiceprintClearResponse {
  cleared: boolean;
  speaker_id?: string | null;
  cleared_count: number;
}

// ---------------------------------------------------------------------------
// Wave 18 / CCR-018 — 会议结束全局声纹重聚类（建议只读、应用需用户确认）
// ---------------------------------------------------------------------------

export interface ReclusterSuggestion {
  utterance_id: string;
  current_speaker_id: string;
  current_speaker_name?: string;
  /** 既有说话人 = 真实 id；新说话人 = 占位 key `new_<n>`（后端按 key 创建说话人） */
  suggested_speaker_id: string;
  suggested_speaker_name?: string;
  is_new_speaker: boolean;
  /** 0~1：句向量与目标质心的余弦相似度 */
  confidence: number;
  text_snippet: string;
}

export interface ReclusterSuggestResponse {
  meeting_id: string;
  cluster_count: number;
  utterance_count: number;
  match_threshold?: number;
  /** 含全部有声纹向量的句子（含无需变更的），前端按 `isReclusterChange` 过滤 */
  suggestions: ReclusterSuggestion[];
}

export interface ReclusterAssignment {
  utterance_id: string;
  speaker_id: string;
}

export interface ReclusterApplyRequest {
  assignments: ReclusterAssignment[];
}

export interface ReclusterApplyResponse {
  meeting_id: string;
  applied: boolean;
  updated_count: number;
  created_speakers: SpeakerInfo[];
  removed_speaker_ids: string[];
  speakers: SpeakerInfo[];
}

/** CCR-018：只有归属发生变化的句子才进入「建议 diff」 */
export function isReclusterChange(suggestion: ReclusterSuggestion): boolean {
  return suggestion.current_speaker_id !== suggestion.suggested_speaker_id;
}

export interface ReplayMeetingOptions {
  meetingTitle?: string;
  channel?: AudioChannel;
  speed?: number;
}

export interface ReplayMeetingResponse {
  meeting_id: string;
  source_mode: MeetingSourceMode | string;
  is_mock: boolean;
  frame_count: number;
  duration_ms: number;
}

// ============================================================================
// Contract 04 — Semantic Segment, RAG Explain, Follow-up Ask & Overlay (M4)
// ============================================================================

export type ExplainSectionKey = 'talk' | 'logic' | 'relation' | 'questions';

export type SegmentStatus = 'pending' | 'streaming' | 'done' | 'failed';

export type ExplanationFeedback = -1 | 0 | 1;

export type AskStatus = 'streaming' | 'done' | 'failed';

export interface CitationItem {
  citation_index: number;
  chunk_id: string;
  doc_id: string;
  kb_id: string;
  doc_name: string;
  version: string;
  heading_path: string;
  snippet: string;
  score: number;
}

export interface ExplanationSections {
  talk: string;
  logic: string;
  relation: string;
  questions: string;
}

export interface SegmentExplanation {
  /** Renderer only. Set by a checked done event and dropped on reconnect / REST restore. */
  liveCitationPolicy?: 'checked_v1';
  segment_id: string;
  verbosity: ExplainVerbosity;
  sections: ExplanationSections;
  content_md: string;
  citations: CitationItem[];
  model: string;
  provider: string;
  is_mock: boolean;
  used_fallback: boolean;
  latency_ms: number;
  feedback: ExplanationFeedback;
  error_message?: string | null;
}

export interface MeetingSegment {
  segment_id: string;
  meeting_id: string;
  seq_num: number;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  start_ms: number;
  end_ms: number;
  raw_text: string;
  utterance_ids: string[];
  is_merged: boolean;
  status: SegmentStatus;
  explanation: SegmentExplanation | null;
}

export interface MeetingSegmentsResponse {
  meeting_id?: string;
  items?: MeetingSegment[];
  segments?: MeetingSegment[];
}

export interface ExplainNowRequest {
  utterance_id?: string;
  text?: string;
}

export interface ExplainNowResponse {
  segment_id: string;
  meeting_id: string;
  is_merged: boolean;
  status: SegmentStatus;
}

export interface RegenerateSegmentRequest {
  verbosity?: ExplainVerbosity;
}

export interface RegenerateSegmentResponse {
  segment_id: string;
  status: SegmentStatus;
}

export interface SegmentFeedbackRequest {
  feedback: ExplanationFeedback;
}

export interface SegmentFeedbackResponse {
  segment_id: string;
  feedback: ExplanationFeedback;
}

export interface AskMeetingQuestionRequest {
  question: string;
  selected_text?: string;
  segment_id?: string;
}

export interface AskMeetingQuestionResponse {
  ask_id: string;
  meeting_id: string;
  segment_id?: string | null;
  selected_text?: string | null;
  question: string;
  status: AskStatus;
  is_mock: boolean;
}

export interface MeetingQaItem {
  /** Renderer only. Set by a checked done event and dropped on reconnect / REST restore. */
  liveCitationPolicy?: 'checked_v1';
  ask_id: string;
  meeting_id: string;
  segment_id?: string | null;
  selected_text?: string | null;
  question: string;
  answer_md: string;
  citations: CitationItem[];
  model?: string;
  provider?: string;
  is_mock: boolean;
  status: AskStatus;
  error_message?: string | null;
  created_at?: string;
}

export interface MeetingQasResponse {
  meeting_id?: string;
  items?: MeetingQaItem[];
  qas?: MeetingQaItem[];
}

// WebSocket Contract 04 §4 Payloads

export interface WsSegmentCreatedPayload {
  segment_id: string;
  meeting_id: string;
  seq_num: number;
  speaker_id: string;
  speaker_name: string;
  speaker_color: string;
  start_ms: number;
  end_ms: number;
  raw_text: string;
  utterance_ids: string[];
  is_merged: boolean;
  status: SegmentStatus;
}

export interface WsExplainDeltaPayload {
  /** Only authenticated Wave 23 events may opt into checked streaming. */
  citation_policy?: string;
  segment_id: string;
  meeting_id: string;
  section: ExplainSectionKey;
  delta: string;
  is_mock?: boolean;
  /** Attempt this delta belongs to (Contract 04 §4.2, CCR-015); absent means attempt 1. */
  attempt?: number;
}

export interface WsExplainDonePayload {
  /** Only authenticated Wave 23 events may opt into checked streaming. */
  citation_policy?: string;
  segment_id: string;
  meeting_id: string;
  verbosity: ExplainVerbosity;
  sections: ExplanationSections;
  content_md: string;
  citations: CitationItem[];
  model: string;
  provider: string;
  is_mock: boolean;
  used_fallback: boolean;
  latency_ms: number;
  feedback?: ExplanationFeedback;
  error_message?: string | null;
  /** Attempt that produced the final explanation (Contract 04 §4.2, CCR-015); absent means 1. */
  attempt?: number;
}

export interface WsAskDeltaPayload {
  /** Only authenticated Wave 23 events may opt into checked streaming. */
  citation_policy?: string;
  ask_id: string;
  meeting_id: string;
  delta: string;
  is_mock?: boolean;
}

export interface WsAskDonePayload {
  /** Only authenticated Wave 23 events may opt into checked streaming. */
  citation_policy?: string;
  ask_id: string;
  meeting_id: string;
  question: string;
  selected_text?: string | null;
  segment_id?: string | null;
  answer_md: string;
  citations: CitationItem[];
  model: string;
  provider: string;
  is_mock: boolean;
  status?: AskStatus;
  error_message?: string | null;
}

// ============================================================================
// Contract 05 — Summary, History Search, Glossary & Usage (M5 V1.0)
// ============================================================================

export type ConflictReason =
  | 'stale_revision'
  | 'stale_input'
  | 'already_processed'
  | 'inflight_conflict'
  | 'policy_conflict'
  | 'evidence_conflict'
  | 'replace_not_eligible';

export type SummaryTemplateId =
  | 'prd_review'
  | 'weekly_sync'
  | 'tech_design'
  | 'brief_followup';

export interface GenerateMeetingSummaryRequest {
  force_regenerate?: boolean;
  template_id?: SummaryTemplateId;
  expected_revision?: number;
  confirm_overwrite?: boolean;
}

export interface UpdateMeetingSummaryRequest {
  content_md: string;
  expected_revision: number;
}

export interface MeetingSummaryDocument {
  meeting_id: string;
  content_md: string;
  model: string;
  provider: string;
  is_mock: boolean;
  used_map_reduce: boolean;
  template_id: SummaryTemplateId | string;
  revision: number;
  created_at: string;
  updated_at: string;
}

// ============================================================================
// Wave 22 — Structured Action Items (Contract 05 §1.7 & §3.6, CCR-024)
// ============================================================================

export type ActionItemPriority = 'high' | 'medium' | 'low';
export type ActionItemStatus = 'open' | 'done' | 'cancelled';
export type ActionItemStatusFilter = 'open' | 'done' | 'cancelled' | 'all';
export type ActionItemEvidenceStatus = 'verified' | 'unverified';
export type ActionItemOrigin = 'ai' | 'manual';
export type ActionItemReplaceMode = 'keep_edited' | 'replace_all';
export type ActionItemExtractOutcome = 'updated' | 'unchanged' | 'empty';
export type ActionItemsExportFormat = 'md' | 'csv';

export interface ActionItemRecord {
  id: string;
  meeting_id: string;
  title: string;
  owner_speaker_id: string | null;
  owner_name: string;
  due_text: string;
  priority: ActionItemPriority;
  status: ActionItemStatus;
  source_utterance_id: string | null;
  source_start_ms: number | null;
  evidence_quote: string;
  evidence_status: ActionItemEvidenceStatus;
  origin: ActionItemOrigin;
  edited_by_user: boolean;
  model: string;
  provider: string;
  is_mock: boolean;
  created_at: string;
  updated_at: string;
  action_revision: number;
}

export interface ActionItemWithMeeting extends ActionItemRecord {
  meeting_title: string;
  started_at: string | null;
  source_mode: MeetingSourceMode | string;
}

export interface MeetingActionItemsResponse {
  meeting_id: string;
  action_revision: number;
  items: ActionItemRecord[];
}

export interface ActionItemExtractRequest {
  request_id: string;
  expected_revision: number;
  replace_mode?: ActionItemReplaceMode;
  confirm_replace?: boolean;
}

export interface ActionItemsExtractResponse {
  meeting_id: string;
  action_revision: number;
  outcome: ActionItemExtractOutcome;
  extracted_count: number;
  kept_count: number;
  is_mock: boolean;
  items: ActionItemRecord[];
}

export interface ActionItemCreateRequest {
  request_id: string;
  expected_revision: number;
  title: string;
  owner_name?: string;
  owner_speaker_id?: string | null;
  due_text?: string;
  priority?: ActionItemPriority;
  source_utterance_id?: string | null;
}

export interface ActionItemPatchRequest {
  expected_revision: number;
  title?: string;
  owner_name?: string;
  owner_speaker_id?: string | null;
  due_text?: string;
  priority?: ActionItemPriority;
  status?: ActionItemStatus;
}

export interface ActionItemDeleteResponse {
  deleted: boolean;
  id: string;
  action_revision: number;
}

export interface ActionItemsListQuery {
  meeting_id?: string;
  status?: ActionItemStatusFilter;
  owner?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ActionItemsListResponse {
  items: ActionItemWithMeeting[];
  total: number;
}

export interface ActionItemsExportQuery {
  meeting_id?: string;
  status?: ActionItemStatusFilter;
  owner?: string;
  q?: string;
  format?: ActionItemsExportFormat;
}

export interface ExportSummaryMarkdownResult {
  content: string;
  filename: string;
  contentType: string;
}

/** Wave 16 / 20 号增量裁决：纪要导出格式（PDF 由客户端本地打印，不经后端） */
export type SummaryExportFormat = 'md' | 'docx' | 'html';

/** Wave 16 / 20 号增量裁决：转写导出格式 */
export type TranscriptExportFormat = 'srt' | 'vtt' | 'txt' | 'md';

/** Wave 16 / 20 号增量裁决：转写导出通道过滤 */
export type TranscriptExportChannel = 'all' | 'loopback' | 'mic';

export interface ExportFileResult {
  blob: Blob;
  filename: string;
  contentType: string;
}

export interface HistoryMeetingItem {
  id: string;
  title: string;
  status: MeetingRecordStatus | string;
  source_mode: MeetingSourceMode | string;
  started_at: string | null;
  ended_at: string | null;
  duration_s: number;
  speaker_count: number;
  utterance_count: number;
  segment_count: number;
  has_summary: boolean;
}

export interface MeetingListResponse {
  items: HistoryMeetingItem[];
  total: number;
}

export type MeetingSearchHitType = 'utterance' | 'explanation';

export interface MeetingSearchHit {
  meeting_id: string;
  meeting_title: string;
  started_at: string | null;
  hit_type: MeetingSearchHitType;
  utterance_id: string | null;
  segment_id: string | null;
  speaker_name: string | null;
  start_ms: number;
  snippet: string;
}

export interface MeetingSearchResponse {
  query: string;
  items: MeetingSearchHit[];
}

export interface DeleteMeetingResponse {
  deleted: boolean;
  meeting_id: string;
}

export interface KbTermItem {
  id: string;
  kb_id: string;
  term: string;
  definition: string;
  source_chunk_id: string | null;
  source_doc_id: string | null;
  source_doc_name: string | null;
  source_heading_path: string | null;
  created_at: string;
  updated_at: string;
}

export interface KbTermListResponse {
  kb_id: string;
  items: KbTermItem[];
}

export interface CreateKbTermRequest {
  term: string;
  definition: string;
  source_chunk_id?: string | null;
}

export interface UpdateKbTermRequest {
  term?: string;
  definition?: string;
}

export interface DeleteKbTermResponse {
  deleted: boolean;
  term_id: string;
}

export interface ExtractKbTermsResponse {
  kb_id: string;
  extracted_count: number;
  skipped_count: number;
  is_mock: boolean;
  items: KbTermItem[];
}

export interface ActiveTermsResponse {
  items: KbTermItem[];
  hotwords: string[];
}

export interface MeetingUsageStats {
  meeting_id: string;
  asr_duration_s: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  embedding_tokens: number;
  estimated_cost_cny: number;
  has_mock_usage: boolean;
}

export interface TotalUsageStats {
  meeting_count: number;
  asr_duration_s: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  embedding_tokens: number;
  estimated_cost_cny: number;
  has_mock_usage: boolean;
}

export interface UsageSummaryResponse {
  meeting: MeetingUsageStats | null;
  total: TotalUsageStats;
}

export type ProviderUsageRange = '30d' | 'month' | 'all';
export type DailyUsageRange = '7d' | '30d' | 'month';
export type UsageKind = 'asr' | 'llm' | 'embedding';
export type PricingBasis = 'provider_table' | 'generic' | 'mock';
export type PricingUnit = 'hour' | '1k_tokens' | 'mock';

export interface UsageWindow {
  range: string;
  from: string | null;
  to: string;
  tz_offset_minutes: number;
}

export interface UnitPriceRef {
  basis: PricingBasis;
  label: string;
  unit: PricingUnit;
  cny_per_unit: number | null;
  input_cny_per_1k: number | null;
  output_cny_per_1k: number | null;
  updated_at: string;
}

export interface ProviderUsageItem {
  kind: UsageKind;
  provider: string;
  model: string;
  is_mock: boolean;
  record_count: number;
  audio_s: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_cny: number;
  unit_price_ref: UnitPriceRef;
}

export interface ProviderUsageTotal {
  record_count: number;
  asr_duration_s: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  embedding_tokens: number;
  estimated_cost_cny: number;
  has_mock_usage: boolean;
}

export interface UsageByProviderResponse {
  window: UsageWindow;
  pricing_updated_at: string;
  items: ProviderUsageItem[];
  total: ProviderUsageTotal;
}

export interface DailyUsageItem {
  date: string;
  asr_audio_s: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  embedding_tokens: number;
  estimated_cost_cny: number;
  has_mock_usage: boolean;
}

export interface UsageDailyResponse {
  window: UsageWindow;
  days: DailyUsageItem[];
}
