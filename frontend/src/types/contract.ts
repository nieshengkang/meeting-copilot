export type ApiErrorCode =
  | 'UNAUTHORIZED'
  | 'VALIDATION_ERROR'
  | 'PROVIDER_NOT_CONFIGURED'
  | 'PROVIDER_AUTH_FAILED'
  | 'PROVIDER_TIMEOUT'
  | 'PROVIDER_UNREACHABLE'
  | 'INTERNAL_ERROR'
  | 'NETWORK_ERROR';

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
}

export interface AsrSettings {
  provider: string;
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
  verbosity: ExplainVerbosity;
  explain_self: boolean;
  pause_seconds: number;
  max_chars: number;
  max_seconds: number;
}

export interface AppSettings {
  audio: AudioSettings;
  asr: AsrSettings;
  llm: LlmSettings;
  embedding: EmbeddingSettings;
  explain: ExplainSettings;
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

// WebSocket Contract 01 §4
export type WsM1EventType = 'status' | 'ping' | 'pong' | 'control' | 'error';

export type WsReservedEventType =
  | 'transcript.partial'
  | 'transcript.final'
  | 'segment.created'
  | 'explain.delta'
  | 'explain.done'
  | 'ask.delta'
  | 'ask.done';

export type WsEventType = WsM1EventType | WsReservedEventType;

export interface WsEnvelope<T extends WsEventType = WsEventType, P = unknown> {
  type: T;
  ts_ms: number;
  seq: number;
  payload: P;
}

export type MeetingState = 'idle' | 'listening' | 'paused';

export interface WsStatusPayload {
  state: MeetingState;
  backend_ready: boolean;
  ws_connected: boolean;
  audio_levels: {
    loopback: number;
    mic: number;
  };
  error: string | null;
}

export interface WsPingPongPayload {
  client_ts_ms: number;
}

export type ControlAction = 'start' | 'pause' | 'stop' | 'explain_now';

export interface WsControlPayload {
  action: ControlAction;
  meeting_title?: string;
}

export interface WsErrorPayload {
  code: string;
  message: string;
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
  },
  asr: {
    provider: 'mock',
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
    verbosity: 'standard',
    explain_self: false,
    pause_seconds: 2.0,
    max_chars: 150,
    max_seconds: 45,
  },
};
