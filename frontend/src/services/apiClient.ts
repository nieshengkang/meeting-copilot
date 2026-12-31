import {
  AgentContractError,
  areSlotArraysEqual,
  extractValidatedCandidateSlots,
  HANDOFF_PERMIT_TTL_SEC,
  isSlotArraySubset,
  PREPARE_MAX_SLOTS,
  validateAuditResumed,
  validateCapabilities,
  validateCreated,
  validateHandoffResumed,
  validateLineageResumed,
  validatePublicStatus,
  validateReleased,
  validateResumed,
  validateSlotArrayStrict,
  validateStatus,
  validateSubmitted,
  validateTerminal,
  validateValidationResumed,
  type AgentCapabilities,
  type AgentCandidatesRequest,
  type AgentCreatedResponse,
  type AgentCreateRequest,
  type AgentReleasedResponse,
  type AgentResumedResponse,
  type AgentResumeRequest,
  type AgentStatusResponse,
  type AgentSubmittedResponse,
  type AgentTaskKind,
  type AgentTerminalResponse,
  type AuditCandidatesRequest,
  type AuditCreateRequest,
  type AuditResumedResponse,
  type AuditResumeRequest,
  type HandoffCandidatesRequest,
  type HandoffCreateRequest,
  type HandoffResumedResponse,
  type HandoffResumeRequest,
  type LineageCandidatesRequest,
  type LineageCreateRequest,
  type LineageResumedResponse,
  type LineageResumeRequest,
  type ValidationCandidatesRequest,
  type ValidationCreateRequest,
  type ValidationResumedResponse,
  type ValidationResumeRequest,
} from '../agent/api';
import type {
  ActionItemCreateRequest,
  ActionItemDeleteResponse,
  ActionItemExtractRequest,
  ActionItemPatchRequest,
  ActionItemRecord,
  ActionItemsExportFormat,
  ActionItemsExportQuery,
  ActionItemsExtractResponse,
  ActionItemsListQuery,
  ActionItemsListResponse,
  ActiveTermsResponse,
  ApiErrorCode,
  ApiErrorEnvelope,
  AppSettings,
  AskMeetingQuestionRequest,
  AskMeetingQuestionResponse,
  AudioDevicesResponse,
  ConnectivityTestRequest,
  ConnectivityTestResponse,
  CreateKbTermRequest,
  CreateKnowledgeBaseRequest,
  CurrentMeetingResponse,
  DailyUsageRange,
  DeleteKbDocumentResponse,
  DeleteKbTermResponse,
  DeleteKnowledgeBaseResponse,
  DeleteMeetingResponse,
  ExplainNowRequest,
  ExplainNowResponse,
  ExplanationFeedback,
  ExportFileResult,
  ExportSummaryMarkdownResult,
  ExtractKbTermsResponse,
  GenerateMeetingSummaryRequest,
  HealthResponse,
  KbDocumentListResponse,
  KbDocumentPreviewResponse,
  KbDocumentSummary,
  KbDocumentUploadResponse,
  KbSearchRequest,
  KbSearchResponse,
  KbTermItem,
  KbTermListResponse,
  KnowledgeBaseListResponse,
  KnowledgeBaseSummary,
  MeetingActionItemsResponse,
  MeetingKbScopeResponse,
  MeetingListResponse,
  MeetingQaItem,
  MeetingQasResponse,
  MeetingSearchResponse,
  MeetingSegment,
  MeetingSegmentsResponse,
  MeetingSummaryDocument,
  MeetingUtterance,
  MeetingUtterancesResponse,
  NetworkDiagnoseRequest,
  NetworkDiagnoseResponse,
  ProviderUsageRange,
  ReclusterApplyResponse,
  ReclusterAssignment,
  ReclusterSuggestResponse,
  RegenerateSegmentRequest,
  RegenerateSegmentResponse,
  ReindexKnowledgeBaseResponse,
  ReplayMeetingOptions,
  ReplayMeetingResponse,
  SegmentFeedbackResponse,
  SpeakerInfo,
  SpeakerListResponse,
  SummaryExportFormat,
  TranscriptExportChannel,
  TranscriptExportFormat,
  UpdateKbDocumentRequest,
  UpdateKbTermRequest,
  UpdateKnowledgeBaseRequest,
  UpdateMeetingSummaryRequest,
  UpdateUtteranceSpeakerRequest,
  UploadConflictPolicy,
  UsageByProviderResponse,
  UsageDailyResponse,
  UsageSummaryResponse,
  VoiceprintClearResponse,
} from '../types/contract';

export type FetchImpl = typeof fetch;

/** Wave 16 / 20 号增量裁决：各导出格式的 Accept 头 */
const SUMMARY_EXPORT_ACCEPT: Record<SummaryExportFormat, string> = {
  md: 'text/markdown, text/plain;q=0.9, */*;q=0.8',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document, */*;q=0.8',
  html: 'text/html, text/plain;q=0.9, */*;q=0.8',
};

const TRANSCRIPT_EXPORT_ACCEPT: Record<TranscriptExportFormat, string> = {
  srt: 'text/plain, */*;q=0.8',
  vtt: 'text/vtt, text/plain;q=0.9, */*;q=0.8',
  txt: 'text/plain, */*;q=0.8',
  md: 'text/markdown, text/plain;q=0.9, */*;q=0.8',
};

const ACTION_ITEMS_EXPORT_ACCEPT: Record<ActionItemsExportFormat, string> = {
  md: 'text/markdown, text/plain;q=0.9, */*;q=0.8',
  csv: 'text/csv, text/plain;q=0.9, */*;q=0.8',
};

interface DownloadedExportFile {
  bytes: ArrayBuffer;
  filename: string;
  contentType: string;
}

function sanitizeDownloadFilename(name: string, fallback: string): string {
  const cleaned = name
    .replace(/[\x00-\x1f\x7f]+/g, '')
    .replace(/[\\/]+/g, '_')
    .trim();
  return cleaned || fallback;
}

/** 解析 `Content-Disposition`，优先 `filename*=UTF-8''`（保证中文文件名不乱码） */
function parseContentDispositionFilename(disposition: string, fallback: string): string {
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;\r\n]+)/i);
  const plainMatch = disposition.match(/filename="?([^";\r\n]+)"?/i);
  if (utf8Match && utf8Match[1]) {
    try {
      return sanitizeDownloadFilename(decodeURIComponent(utf8Match[1]), fallback);
    } catch {
      return sanitizeDownloadFilename(utf8Match[1], fallback);
    }
  }
  if (plainMatch && plainMatch[1]) {
    return sanitizeDownloadFilename(plainMatch[1], fallback);
  }
  return fallback;
}

function ensureFileExtension(filename: string, extension: string): string {
  const trimmed = filename.trim() || `export.${extension}`;
  return trimmed.toLowerCase().endsWith(`.${extension}`) ? trimmed : `${trimmed}.${extension}`;
}

/** `meeting-copilot-diagnostics-YYYY-MM-DD.zip`（本机日期） */
function buildDiagnosticsFallbackFilename(now: Date = new Date()): string {
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return `meeting-copilot-diagnostics-${year}-${month}-${day}.zip`;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode | string;
  readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code: ApiErrorCode | string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface ApiClientConfig {
  baseUrl: string;
  token: string;
  fetchFn?: FetchImpl;
}

function normalizeBaseUrl(url: string): string {
  return url.replace(/\/+$/, '');
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  const fallbackMessage = `Request failed with HTTP ${response.status}`;
  let code: ApiErrorCode | string =
    response.status === 401
      ? 'UNAUTHORIZED'
      : response.status === 404
        ? 'NOT_FOUND'
        : response.status === 409
          ? 'CONFLICT'
          : response.status === 413
            ? 'FILE_TOO_LARGE'
            : response.status === 422
              ? 'VALIDATION_ERROR'
              : 'INTERNAL_ERROR';
  let message = fallbackMessage;
  let details: Record<string, unknown> | undefined;

  try {
    const raw = (await response.json()) as Partial<ApiErrorEnvelope> & {
      detail?: string;
    };
    if (raw.error && typeof raw.error === 'object') {
      if (typeof raw.error.code === 'string' && raw.error.code.length > 0) {
        code = raw.error.code;
      }
      if (typeof raw.error.message === 'string' && raw.error.message.length > 0) {
        message = raw.error.message;
      }
      if (raw.error.details && typeof raw.error.details === 'object') {
        details = raw.error.details;
      }
    } else if (typeof raw.detail === 'string') {
      message = raw.detail;
    }
  } catch {
    // Response was not JSON; use fallback
  }

  return new ApiClientError(message, response.status, code, details);
}

// Both renderer windows use the same origin. Serialize full settings writes with
// the overlay's read-modify-write so an old floating window cannot restore a provider.
const SETTINGS_WRITE_LOCK = 'meeting-copilot.settings.write';

export class LocalCoreApiClient {
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly fetchFn: FetchImpl;
  private readonly agentTaskKinds = new Map<
    string,
    {
      kind: AgentTaskKind;
      generation: number;
      submittedSlots?: readonly number[];
      pauseId?: string;
      waitingSlots?: readonly number[];
    }
  >();
  private readonly agentSessionMaxGen = new Map<string, number>();
  private readonly pendingAgentCreates = new Set<{ sessionId: string }>();

  constructor(config: ApiClientConfig) {
    this.baseUrl = normalizeBaseUrl(config.baseUrl);
    this.token = config.token;
    this.fetchFn = config.fetchFn ?? ((input, init) => fetch(input, init));
  }

  async getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>('/api/v1/health', {
      method: 'GET',
      requiresAuth: false,
    });
  }

  async getSettings(): Promise<AppSettings> {
    return this.request<AppSettings>('/api/v1/settings', {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async updateSettings(settings: AppSettings): Promise<AppSettings> {
    const locks = globalThis.navigator?.locks;
    return locks
      ? locks.request(SETTINGS_WRITE_LOCK, () => this.putSettings(settings))
      : this.putSettings(settings);
  }

  async updateOverlayVerbosity(verbosity: AppSettings['explain']['verbosity']): Promise<AppSettings> {
    const locks = globalThis.navigator?.locks;
    if (!locks) throw new Error('无法协调双窗设置，请在主窗口调整解释详略。');
    return locks.request(SETTINGS_WRITE_LOCK, async () => {
      const current = await this.getSettings();
      if (current.explain.verbosity === verbosity) return current;
      return this.putSettings({ ...current, explain: { ...current.explain, verbosity } });
    });
  }

  private putSettings(settings: AppSettings): Promise<AppSettings> {
    return this.request<AppSettings>('/api/v1/settings', {
      method: 'PUT',
      requiresAuth: true,
      body: settings,
    });
  }

  async testConnectivity(
    request: ConnectivityTestRequest,
  ): Promise<ConnectivityTestResponse> {
    return this.request<ConnectivityTestResponse>('/api/v1/connectivity/test', {
      method: 'POST',
      requiresAuth: true,
      body: {
        target: request.target,
        ...(request.profile_id ? { profile_id: request.profile_id } : {}),
        timeout_ms: request.timeout_ms ?? 5000,
      },
    });
  }

  async diagnoseNetwork(
    request: NetworkDiagnoseRequest = {},
  ): Promise<NetworkDiagnoseResponse> {
    return this.request<NetworkDiagnoseResponse>('/api/v1/network/diagnose', {
      method: 'POST',
      requiresAuth: true,
      body: { timeout_ms: request.timeout_ms ?? 5000 },
    });
  }

  // --------------------------------------------------------------------------
  // Contract 02 — Knowledge Base Management (§4.1)
  // --------------------------------------------------------------------------

  async listKnowledgeBases(signal?: AbortSignal): Promise<KnowledgeBaseListResponse> {
    return this.request<KnowledgeBaseListResponse>('/api/v1/kbs', {
      method: 'GET',
      requiresAuth: true,
      signal,
    });
  }

  async createKnowledgeBase(
    payload: CreateKnowledgeBaseRequest,
  ): Promise<KnowledgeBaseSummary> {
    return this.request<KnowledgeBaseSummary>('/api/v1/kbs', {
      method: 'POST',
      requiresAuth: true,
      body: {
        name: payload.name,
        description: payload.description ?? '',
      },
    });
  }

  async updateKnowledgeBase(
    kbId: string,
    payload: UpdateKnowledgeBaseRequest,
  ): Promise<KnowledgeBaseSummary> {
    return this.request<KnowledgeBaseSummary>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: payload,
      },
    );
  }

  async deleteKnowledgeBase(kbId: string): Promise<DeleteKnowledgeBaseResponse> {
    return this.request<DeleteKnowledgeBaseResponse>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  async reindexKnowledgeBase(kbId: string): Promise<ReindexKnowledgeBaseResponse> {
    return this.request<ReindexKnowledgeBaseResponse>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/reindex`,
      {
        method: 'POST',
        requiresAuth: true,
      },
    );
  }

  // --------------------------------------------------------------------------
  // Contract 02 — Document Upload & Management (§4.2)
  // --------------------------------------------------------------------------

  async listKbDocuments(kbId: string, signal?: AbortSignal): Promise<KbDocumentSummary[]> {
    const raw = await this.request<KbDocumentListResponse | KbDocumentSummary[]>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/documents`,
      {
        method: 'GET',
        requiresAuth: true,
        signal,
      },
    );
    if (Array.isArray(raw)) {
      return raw;
    }
    return Array.isArray(raw.items) ? raw.items : [];
  }

  async uploadKbDocument(
    kbId: string,
    file: File,
    conflictPolicy: UploadConflictPolicy = 'ask',
  ): Promise<KbDocumentUploadResponse> {
    const formData = new FormData();
    formData.append('file', file, file.name);
    formData.append('conflict_policy', conflictPolicy);

    return this.request<KbDocumentUploadResponse>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/documents/upload`,
      {
        method: 'POST',
        requiresAuth: true,
        body: formData,
      },
    );
  }

  async getKbDocumentPreview(docId: string, signal?: AbortSignal): Promise<KbDocumentPreviewResponse> {
    return this.request<KbDocumentPreviewResponse>(
      `/api/v1/documents/${encodeURIComponent(docId)}`,
      {
        method: 'GET',
        requiresAuth: true,
        signal,
      },
    );
  }

  async getDocumentDetail(docId: string, signal?: AbortSignal): Promise<KbDocumentPreviewResponse> {
    return this.getKbDocumentPreview(docId, signal);
  }

  async updateKbDocument(
    docId: string,
    payload: UpdateKbDocumentRequest,
  ): Promise<KbDocumentSummary> {
    return this.request<KbDocumentSummary>(
      `/api/v1/documents/${encodeURIComponent(docId)}`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: payload,
      },
    );
  }

  async reparseKbDocument(docId: string): Promise<KbDocumentSummary> {
    return this.request<KbDocumentSummary>(
      `/api/v1/documents/${encodeURIComponent(docId)}/reparse`,
      {
        method: 'POST',
        requiresAuth: true,
      },
    );
  }

  async deleteKbDocument(docId: string): Promise<DeleteKbDocumentResponse> {
    return this.request<DeleteKbDocumentResponse>(
      `/api/v1/documents/${encodeURIComponent(docId)}`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  // --------------------------------------------------------------------------
  // Contract 02 — Hybrid Search (§4.3)
  // --------------------------------------------------------------------------

  async searchKnowledgeBase(payload: KbSearchRequest): Promise<KbSearchResponse> {
    const body: KbSearchRequest = {
      query: payload.query,
      top_k: payload.top_k ?? 5,
    };
    if (payload.kb_ids && payload.kb_ids.length > 0) {
      body.kb_ids = payload.kb_ids;
    }
    if (payload.meeting_topic && payload.meeting_topic.trim().length > 0) {
      body.meeting_topic = payload.meeting_topic.trim();
    }
    if (payload.terms && payload.terms.length > 0) {
      body.terms = payload.terms;
    }

    return this.request<KbSearchResponse>('/api/v1/kb/search', {
      method: 'POST',
      requiresAuth: true,
      body,
    });
  }

  // --------------------------------------------------------------------------
  // Contract 03 — Realtime Audio, Meetings & Replay (§4)
  // --------------------------------------------------------------------------

  async getAudioDevices(): Promise<AudioDevicesResponse> {
    return this.request<AudioDevicesResponse>('/api/v1/audio/devices', {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async getCurrentMeeting(): Promise<CurrentMeetingResponse> {
    return this.request<CurrentMeetingResponse>('/api/v1/meetings/current', {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async updateMeetingKbScope(
    meetingId: string,
    kbIds: string[],
  ): Promise<MeetingKbScopeResponse> {
    return this.request<MeetingKbScopeResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/kb-scope`,
      {
        method: 'PUT',
        requiresAuth: true,
        body: { kb_ids: kbIds },
      },
    );
  }

  async getMeetingUtterances(meetingId: string, signal?: AbortSignal): Promise<MeetingUtterance[]> {
    const raw = await this.request<MeetingUtterancesResponse | MeetingUtterance[]>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/utterances`,
      {
        method: 'GET',
        requiresAuth: true,
        signal,
      },
    );
    if (Array.isArray(raw)) {
      return raw;
    }
    if (Array.isArray(raw.items)) {
      return raw.items;
    }
    if (Array.isArray(raw.utterances)) {
      return raw.utterances;
    }
    return [];
  }

  async renameSpeaker(speakerId: string, name: string): Promise<SpeakerInfo> {
    return this.request<SpeakerInfo>(
      `/api/v1/speakers/${encodeURIComponent(speakerId)}`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: { name: name.trim() },
      },
    );
  }

  async listSpeakers(params?: {
    scope?: 'persistent' | 'meeting';
    meetingId?: string;
  }): Promise<SpeakerInfo[]> {
    const qs = new URLSearchParams();
    if (params?.scope) {
      qs.set('scope', params.scope);
    }
    if (params?.meetingId) {
      qs.set('meeting_id', params.meetingId);
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const response = await this.request<SpeakerListResponse>(
      `/api/v1/speakers${suffix}`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
    return Array.isArray(response.items) ? response.items : [];
  }

  async updateUtteranceSpeaker(
    meetingId: string,
    utteranceId: string,
    payload: UpdateUtteranceSpeakerRequest,
  ): Promise<MeetingUtterance> {
    return this.request<MeetingUtterance>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/utterances/${encodeURIComponent(utteranceId)}/speaker`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: {
          ...(payload.target_speaker_id
            ? { target_speaker_id: payload.target_speaker_id }
            : {}),
          ...(payload.new_speaker_name
            ? { new_speaker_name: payload.new_speaker_name }
            : {}),
          rebind_voiceprint: Boolean(payload.rebind_voiceprint),
        },
      },
    );
  }

  async clearSpeakerVoiceprint(speakerId: string): Promise<VoiceprintClearResponse> {
    return this.request<VoiceprintClearResponse>(
      `/api/v1/speakers/${encodeURIComponent(speakerId)}/voiceprint`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  async clearAllSpeakerVoiceprints(): Promise<VoiceprintClearResponse> {
    return this.request<VoiceprintClearResponse>('/api/v1/speakers/voiceprints', {
      method: 'DELETE',
      requiresAuth: true,
    });
  }

  /**
   * Wave 18 / CCR-018：会议结束全局重聚类建议（只读、幂等）。
   * 会议进行中后端返回 `409 MEETING_ALREADY_ACTIVE`。
   */
  async suggestSpeakerRecluster(meetingId: string): Promise<ReclusterSuggestResponse> {
    return this.request<ReclusterSuggestResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/speakers/recluster`,
      {
        method: 'POST',
        requiresAuth: true,
        body: {},
      },
    );
  }

  /**
   * Wave 18 / CCR-018：显式应用重聚类建议（必须由用户确认后调用）。
   * `speaker_id` 为既有说话人 id 或建议接口返回的 `new_<n>` 占位 key。
   */
  async applySpeakerRecluster(
    meetingId: string,
    assignments: ReclusterAssignment[],
  ): Promise<ReclusterApplyResponse> {
    return this.request<ReclusterApplyResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/speakers/recluster/apply`,
      {
        method: 'POST',
        requiresAuth: true,
        body: { assignments },
      },
    );
  }

  async startReplayMeeting(
    file: File,
    options?: ReplayMeetingOptions,
  ): Promise<ReplayMeetingResponse> {
    const formData = new FormData();
    formData.append('file', file, file.name);
    const title = options?.meetingTitle?.trim() || file.name;
    formData.append('meeting_title', title);
    formData.append('channel', options?.channel ?? 'loopback');
    formData.append('speed', String(options?.speed ?? 1.0));

    return this.request<ReplayMeetingResponse>('/api/v1/meetings/replay', {
      method: 'POST',
      requiresAuth: true,
      body: formData,
    });
  }

  // --------------------------------------------------------------------------
  // Contract 04 — Semantic Segments, RAG Explain & Follow-up Ask (§3)
  // --------------------------------------------------------------------------

  async getMeetingSegments(meetingId: string, signal?: AbortSignal): Promise<MeetingSegment[]> {
    const raw = await this.request<MeetingSegmentsResponse | MeetingSegment[]>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/segments`,
      {
        method: 'GET',
        requiresAuth: true,
        signal,
      },
    );
    if (Array.isArray(raw)) {
      return raw;
    }
    if (Array.isArray(raw.items)) {
      return raw.items;
    }
    if (Array.isArray(raw.segments)) {
      return raw.segments;
    }
    return [];
  }

  async explainNow(
    meetingId: string,
    payload?: ExplainNowRequest,
  ): Promise<ExplainNowResponse> {
    const body: ExplainNowRequest = {};
    if (payload?.utterance_id) {
      body.utterance_id = payload.utterance_id;
    }
    if (payload?.text && payload.text.trim().length > 0) {
      body.text = payload.text.trim();
    }
    return this.request<ExplainNowResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/explain-now`,
      {
        method: 'POST',
        requiresAuth: true,
        body,
      },
    );
  }

  async regenerateSegment(
    segmentId: string,
    payload?: RegenerateSegmentRequest,
  ): Promise<RegenerateSegmentResponse> {
    const body: RegenerateSegmentRequest = {};
    if (payload?.verbosity) {
      body.verbosity = payload.verbosity;
    }
    return this.request<RegenerateSegmentResponse>(
      `/api/v1/segments/${encodeURIComponent(segmentId)}/regenerate`,
      {
        method: 'POST',
        requiresAuth: true,
        body,
      },
    );
  }

  async submitSegmentFeedback(
    segmentId: string,
    feedback: ExplanationFeedback,
  ): Promise<SegmentFeedbackResponse> {
    return this.request<SegmentFeedbackResponse>(
      `/api/v1/segments/${encodeURIComponent(segmentId)}/feedback`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: { feedback },
      },
    );
  }

  async askMeetingQuestion(
    meetingId: string,
    payload: AskMeetingQuestionRequest,
  ): Promise<AskMeetingQuestionResponse> {
    const body: AskMeetingQuestionRequest = {
      question: payload.question.trim(),
    };
    if (payload.selected_text && payload.selected_text.trim().length > 0) {
      body.selected_text = payload.selected_text.trim();
    }
    if (payload.segment_id && payload.segment_id.trim().length > 0) {
      body.segment_id = payload.segment_id.trim();
    }
    return this.request<AskMeetingQuestionResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/ask`,
      {
        method: 'POST',
        requiresAuth: true,
        body,
      },
    );
  }

  async getMeetingQas(meetingId: string): Promise<MeetingQaItem[]> {
    const raw = await this.request<MeetingQasResponse | MeetingQaItem[]>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/qas`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
    if (Array.isArray(raw)) {
      return raw;
    }
    if (Array.isArray(raw.items)) {
      return raw.items;
    }
    if (Array.isArray(raw.qas)) {
      return raw.qas;
    }
    return [];
  }

  // --------------------------------------------------------------------------
  // Contract 05 — Summary, History Search, Glossary & Usage (§3)
  // --------------------------------------------------------------------------

  async generateMeetingSummary(
    meetingId: string,
    payload?: GenerateMeetingSummaryRequest,
  ): Promise<MeetingSummaryDocument> {
    const body: Record<string, unknown> = {
      force_regenerate: Boolean(payload?.force_regenerate),
    };
    if (payload?.template_id !== undefined) {
      body.template_id = payload.template_id;
    }
    if (payload?.expected_revision !== undefined) {
      body.expected_revision = payload.expected_revision;
    }
    if (payload?.confirm_overwrite !== undefined) {
      body.confirm_overwrite = Boolean(payload.confirm_overwrite);
    }
    return this.request<MeetingSummaryDocument>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary`,
      {
        method: 'POST',
        requiresAuth: true,
        body,
      },
    );
  }

  async getMeetingSummary(meetingId: string): Promise<MeetingSummaryDocument> {
    return this.request<MeetingSummaryDocument>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
  }

  async updateMeetingSummary(
    meetingId: string,
    payload: UpdateMeetingSummaryRequest,
  ): Promise<MeetingSummaryDocument> {
    return this.request<MeetingSummaryDocument>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary`,
      {
        method: 'PUT',
        requiresAuth: true,
        body: {
          content_md: payload.content_md,
          expected_revision: payload.expected_revision,
        },
      },
    );
  }

  // --------------------------------------------------------------------------
  // Wave 22 — Structured Action Items (Contract 05 §3.6, CCR-024 G1-08)
  // --------------------------------------------------------------------------

  async getMeetingActionItems(meetingId: string): Promise<MeetingActionItemsResponse> {
    return this.request<MeetingActionItemsResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/action-items`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
  }

  async extractMeetingActionItems(
    meetingId: string,
    payload: ActionItemExtractRequest,
  ): Promise<ActionItemsExtractResponse> {
    const body: Record<string, unknown> = {
      request_id: payload.request_id,
      expected_revision: payload.expected_revision,
      replace_mode: payload.replace_mode ?? 'keep_edited',
    };
    if (payload.confirm_replace !== undefined) {
      body.confirm_replace = Boolean(payload.confirm_replace);
    }
    return this.request<ActionItemsExtractResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/action-items/extract`,
      {
        method: 'POST',
        requiresAuth: true,
        body,
      },
    );
  }

  async createMeetingActionItem(
    meetingId: string,
    payload: ActionItemCreateRequest,
  ): Promise<ActionItemRecord> {
    return this.request<ActionItemRecord>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/action-items`,
      {
        method: 'POST',
        requiresAuth: true,
        body: payload,
      },
    );
  }

  async listActionItems(query?: ActionItemsListQuery): Promise<ActionItemsListResponse> {
    const params = new URLSearchParams();
    if (query?.meeting_id) {
      params.set('meeting_id', query.meeting_id);
    }
    if (query?.status) {
      params.set('status', query.status);
    }
    if (query?.owner && query.owner.trim()) {
      params.set('owner', query.owner.trim());
    }
    if (query?.q && query.q.trim()) {
      params.set('q', query.q.trim());
    }
    if (typeof query?.limit === 'number' && Number.isFinite(query.limit)) {
      params.set('limit', String(Math.trunc(query.limit)));
    }
    if (typeof query?.offset === 'number' && Number.isFinite(query.offset)) {
      params.set('offset', String(Math.trunc(query.offset)));
    }
    const qs = params.toString();
    const endpoint = qs ? `/api/v1/action-items?${qs}` : '/api/v1/action-items';
    return this.request<ActionItemsListResponse>(endpoint, {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async exportActionItems(query?: ActionItemsExportQuery): Promise<ExportFileResult> {
    const format: ActionItemsExportFormat = query?.format ?? 'md';
    const params = new URLSearchParams();
    if (query?.meeting_id) {
      params.set('meeting_id', query.meeting_id);
    }
    if (query?.status) {
      params.set('status', query.status);
    }
    if (query?.owner && query.owner.trim()) {
      params.set('owner', query.owner.trim());
    }
    if (query?.q && query.q.trim()) {
      params.set('q', query.q.trim());
    }
    params.set('format', format);
    const endpoint = `/api/v1/action-items/export?${params.toString()}`;
    const file = await this.downloadExportFile(
      endpoint,
      ACTION_ITEMS_EXPORT_ACCEPT[format],
      `action-items.${format}`,
      format,
      format === 'csv' ? 'text/csv; charset=utf-8' : 'text/markdown; charset=utf-8',
    );
    return {
      blob: new Blob([file.bytes], { type: file.contentType }),
      filename: file.filename,
      contentType: file.contentType,
    };
  }

  async updateActionItem(
    itemId: string,
    payload: ActionItemPatchRequest,
  ): Promise<ActionItemRecord> {
    return this.request<ActionItemRecord>(
      `/api/v1/action-items/${encodeURIComponent(itemId)}`,
      {
        method: 'PATCH',
        requiresAuth: true,
        body: payload,
      },
    );
  }

  async deleteActionItem(
    itemId: string,
    expectedRevision: number,
  ): Promise<ActionItemDeleteResponse> {
    const qs = new URLSearchParams({ expected_revision: String(expectedRevision) }).toString();
    return this.request<ActionItemDeleteResponse>(
      `/api/v1/action-items/${encodeURIComponent(itemId)}?${qs}`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  async exportMeetingSummaryMarkdown(
    meetingId: string,
  ): Promise<ExportSummaryMarkdownResult> {
    const endpoint = `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary/export`;
    const file = await this.downloadExportFile(
      endpoint,
      SUMMARY_EXPORT_ACCEPT.md,
      `meeting-summary-${meetingId}.md`,
      'md',
      'text/markdown; charset=utf-8',
    );
    return {
      content: new TextDecoder('utf-8').decode(file.bytes),
      filename: file.filename,
      contentType: file.contentType,
    };
  }

  /** Wave 16 / 20 号增量裁决：按格式导出纪要（`md` / `docx` / `html`） */
  async exportMeetingSummary(
    meetingId: string,
    format: SummaryExportFormat = 'md',
  ): Promise<ExportFileResult> {
    const qs = new URLSearchParams({ format }).toString();
    const endpoint = `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary/export?${qs}`;
    const file = await this.downloadExportFile(
      endpoint,
      SUMMARY_EXPORT_ACCEPT[format],
      `meeting-summary-${meetingId}.${format}`,
      format,
    );
    return {
      blob: new Blob([file.bytes], { type: file.contentType }),
      filename: file.filename,
      contentType: file.contentType,
    };
  }

  /** Wave 16 / 20 号增量裁决：导出纪要 HTML 文本（供客户端本地打印 PDF） */
  async exportMeetingSummaryHtml(
    meetingId: string,
  ): Promise<{ html: string; filename: string }> {
    const qs = new URLSearchParams({ format: 'html' }).toString();
    const endpoint = `/api/v1/meetings/${encodeURIComponent(meetingId)}/summary/export?${qs}`;
    const file = await this.downloadExportFile(
      endpoint,
      SUMMARY_EXPORT_ACCEPT.html,
      `meeting-summary-${meetingId}.html`,
      'html',
      'text/html; charset=utf-8',
    );
    return {
      html: new TextDecoder('utf-8').decode(file.bytes),
      filename: file.filename,
    };
  }

  /** Wave 16 / 20 号增量裁决：按格式导出转写（`srt` / `vtt` / `txt` / `md`） */
  async exportMeetingTranscript(
    meetingId: string,
    format: TranscriptExportFormat,
    channel: TranscriptExportChannel = 'all',
  ): Promise<ExportFileResult> {
    const qs = new URLSearchParams({ format, channel }).toString();
    const endpoint = `/api/v1/meetings/${encodeURIComponent(meetingId)}/transcript/export?${qs}`;
    const file = await this.downloadExportFile(
      endpoint,
      TRANSCRIPT_EXPORT_ACCEPT[format],
      `meeting-transcript-${meetingId}.${format}`,
      format,
    );
    return {
      blob: new Blob([file.bytes], { type: file.contentType }),
      filename: file.filename,
      contentType: file.contentType,
    };
  }

  /**
   * Wave 18 / CCR-014：一键导出脱敏诊断包（`GET /api/v1/diagnostics/export`，需 `X-MC-Token`）。
   * 后端返回 `application/zip`；文件名优先取 `Content-Disposition`
   * （`meeting-copilot-diagnostics-YYYY-MM-DD.zip`），缺失时用本机日期兜底。
   */
  async exportDiagnosticsBundle(): Promise<ExportFileResult> {
    const file = await this.downloadExportFile(
      '/api/v1/diagnostics/export',
      'application/zip, application/octet-stream;q=0.8',
      buildDiagnosticsFallbackFilename(),
      'zip',
      'application/zip',
    );
    return {
      blob: new Blob([file.bytes], { type: file.contentType }),
      filename: file.filename,
      contentType: file.contentType,
    };
  }

  private async downloadExportFile(
    endpoint: string,
    accept: string,
    fallbackFilename: string,
    extension: string,
    defaultContentType = 'application/octet-stream',
  ): Promise<DownloadedExportFile> {
    let response: Response;
    try {
      response = await this.fetchFn(`${this.baseUrl}${endpoint}`, {
        method: 'GET',
        cache: 'no-store',
        headers: {
          Accept: accept,
          'X-MC-Token': this.token,
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new ApiClientError(`Network error: ${msg}`, 0, 'NETWORK_ERROR');
    }

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    const bytes = await response.arrayBuffer();
    const contentType = response.headers.get('content-type') ?? defaultContentType;
    const disposition = response.headers.get('content-disposition') ?? '';
    const filename = ensureFileExtension(
      parseContentDispositionFilename(disposition, fallbackFilename),
      extension,
    );

    return { bytes, filename, contentType };
  }

  async listMeetings(params?: {
    limit?: number;
    offset?: number;
  }, signal?: AbortSignal): Promise<MeetingListResponse> {
    const limit = params?.limit ?? 50;
    const offset = params?.offset ?? 0;
    const qs = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    return this.request<MeetingListResponse>(`/api/v1/meetings?${qs.toString()}`, {
      method: 'GET',
      requiresAuth: true,
      signal,
    });
  }

  async searchMeetings(query: string, limit = 30): Promise<MeetingSearchResponse> {
    const qs = new URLSearchParams({
      q: query.trim(),
      limit: String(limit),
    });
    return this.request<MeetingSearchResponse>(
      `/api/v1/meetings/search?${qs.toString()}`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
  }

  async deleteMeeting(meetingId: string): Promise<DeleteMeetingResponse> {
    return this.request<DeleteMeetingResponse>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  async listKbTerms(kbId: string): Promise<KbTermListResponse> {
    return this.request<KbTermListResponse>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/terms`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
  }

  async createKbTerm(
    kbId: string,
    payload: CreateKbTermRequest,
  ): Promise<KbTermItem> {
    return this.request<KbTermItem>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/terms`,
      {
        method: 'POST',
        requiresAuth: true,
        body: {
          term: payload.term.trim(),
          definition: payload.definition.trim(),
          ...(payload.source_chunk_id !== undefined
            ? { source_chunk_id: payload.source_chunk_id }
            : {}),
        },
      },
    );
  }

  async updateTerm(
    termId: string,
    payload: UpdateKbTermRequest,
  ): Promise<KbTermItem> {
    const body: UpdateKbTermRequest = {};
    if (payload.term !== undefined) {
      body.term = payload.term.trim();
    }
    if (payload.definition !== undefined) {
      body.definition = payload.definition.trim();
    }
    return this.request<KbTermItem>(`/api/v1/terms/${encodeURIComponent(termId)}`, {
      method: 'PATCH',
      requiresAuth: true,
      body,
    });
  }

  async deleteTerm(termId: string): Promise<DeleteKbTermResponse> {
    return this.request<DeleteKbTermResponse>(
      `/api/v1/terms/${encodeURIComponent(termId)}`,
      {
        method: 'DELETE',
        requiresAuth: true,
      },
    );
  }

  async extractKbTerms(kbId: string): Promise<ExtractKbTermsResponse> {
    return this.request<ExtractKbTermsResponse>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/terms/extract`,
      {
        method: 'POST',
        requiresAuth: true,
      },
    );
  }

  async getActiveTerms(kbIds?: string[]): Promise<ActiveTermsResponse> {
    const filtered = (kbIds ?? []).map((id) => id.trim()).filter(Boolean);
    const endpoint =
      filtered.length > 0
        ? `/api/v1/terms/active?${new URLSearchParams({ kb_ids: filtered.join(',') }).toString()}`
        : '/api/v1/terms/active';
    return this.request<ActiveTermsResponse>(endpoint, {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async getUsageSummary(meetingId?: string | null): Promise<UsageSummaryResponse> {
    const trimmed = meetingId?.trim();
    const endpoint = trimmed
      ? `/api/v1/usage/summary?${new URLSearchParams({ meeting_id: trimmed }).toString()}`
      : '/api/v1/usage/summary';
    return this.request<UsageSummaryResponse>(endpoint, {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async getUsageByProvider(options?: {
    range?: ProviderUsageRange;
    tzOffsetMinutes?: number;
    includeMock?: boolean;
  }): Promise<UsageByProviderResponse> {
    const params = new URLSearchParams();
    if (options?.range) {
      params.set('range', options.range);
    }
    if (typeof options?.tzOffsetMinutes === 'number' && Number.isFinite(options.tzOffsetMinutes)) {
      params.set('tz_offset_minutes', String(Math.trunc(options.tzOffsetMinutes)));
    }
    if (typeof options?.includeMock === 'boolean') {
      params.set('include_mock', String(options.includeMock));
    }
    const qs = params.toString();
    const endpoint = qs ? `/api/v1/usage/by-provider?${qs}` : '/api/v1/usage/by-provider';
    return this.request<UsageByProviderResponse>(endpoint, {
      method: 'GET',
      requiresAuth: true,
    });
  }

  async getUsageDaily(options?: {
    range?: DailyUsageRange;
    tzOffsetMinutes?: number;
    includeMock?: boolean;
  }): Promise<UsageDailyResponse> {
    const params = new URLSearchParams();
    if (options?.range) {
      params.set('range', options.range);
    }
    if (typeof options?.tzOffsetMinutes === 'number' && Number.isFinite(options.tzOffsetMinutes)) {
      params.set('tz_offset_minutes', String(Math.trunc(options.tzOffsetMinutes)));
    }
    if (typeof options?.includeMock === 'boolean') {
      params.set('include_mock', String(options.includeMock));
    }
    const qs = params.toString();
    const endpoint = qs ? `/api/v1/usage/daily?${qs}` : '/api/v1/usage/daily';
    return this.request<UsageDailyResponse>(endpoint, {
      method: 'GET',
      requiresAuth: true,
    });
  }

  // --------------------------------------------------------------------------
  // Wave 28 — CCR-035 Agent Prepare Routes (dual-gated, no-store, local only)
  // --------------------------------------------------------------------------

  private assertAgentHex32(value: string): void {
    if (typeof value !== 'string' || !/^[a-f0-9]{32}$/.test(value)) {
      throw new AgentContractError();
    }
  }

  private assertAgentGeneration(value: number): void {
    if (typeof value !== 'number' || !Number.isInteger(value) || value < 1 || value > 2_147_483_647) {
      throw new AgentContractError();
    }
  }

  private bindAgentTaskKind(
    sessionId: string,
    taskId: string,
    kind: AgentTaskKind,
    generation: number,
  ): void {
    const prefix = `${sessionId}:`;
    const key = `${prefix}${taskId}`;
    const maxGen = this.agentSessionMaxGen.get(sessionId) ?? 0;
    // A generation is bound once. A repeated 201 cannot reset a submitted
    // candidate set or restore rights after cancellation / release.
    if (generation <= maxGen) {
      return;
    }
    const existing = this.agentTaskKinds.get(key);
    if (existing && existing.generation >= generation) {
      return;
    }
    if (this.agentSessionMaxGen.size >= 256 && !this.agentSessionMaxGen.has(sessionId)) {
      const oldestSession = this.agentSessionMaxGen.keys().next().value;
      if (oldestSession !== undefined) {
        this.agentSessionMaxGen.delete(oldestSession);
      }
    }
    this.agentSessionMaxGen.set(sessionId, generation);
    for (const [k, entry] of this.agentTaskKinds) {
      if (k.startsWith(prefix) && entry.generation < generation) {
        this.agentTaskKinds.delete(k);
      }
    }
    if (this.agentTaskKinds.size >= 256 && !this.agentTaskKinds.has(key)) {
      const oldestKey = this.agentTaskKinds.keys().next().value;
      if (oldestKey !== undefined) {
        this.agentTaskKinds.delete(oldestKey);
      }
    }
    this.agentTaskKinds.set(key, { kind, generation });
  }

  private clearAgentBindingOnTerminalError(key: string, err: unknown, expectedGeneration?: number): void {
    const existing = this.agentTaskKinds.get(key);
    if (expectedGeneration !== undefined && (!existing || existing.generation !== expectedGeneration)) {
      return;
    }
    const isTerminalHttp =
      err instanceof ApiClientError &&
      (err.status === 404 ||
        err.status === 410 ||
        err.status === 0 ||
        (err.status === 409 && err.code === 'AGENT_STALE'));
    const isNetworkOrAbort = !(err instanceof ApiClientError) && !(err instanceof AgentContractError);
    if (isTerminalHttp || isNetworkOrAbort) {
      this.agentTaskKinds.delete(key);
    }
  }

  clearAgentSessionBindings(sessionId?: string): void {
    for (const request of this.pendingAgentCreates) {
      if (sessionId === undefined || request.sessionId === sessionId) {
        this.pendingAgentCreates.delete(request);
      }
    }
    if (sessionId === undefined) {
      this.agentTaskKinds.clear();
      this.agentSessionMaxGen.clear();
      return;
    }
    this.agentSessionMaxGen.delete(sessionId);
    const prefix = `${sessionId}:`;
    for (const k of this.agentTaskKinds.keys()) {
      if (k.startsWith(prefix)) {
        this.agentTaskKinds.delete(k);
      }
    }
  }

  private async requestAgentJson(
    endpoint: string,
    options: {
      method: 'GET' | 'POST' | 'DELETE';
      body?: unknown;
      signal?: AbortSignal;
      agentSession?: string;
      agentGeneration?: number;
    },
  ): Promise<unknown> {
    try {
      return await this.request<unknown>(endpoint, {
        ...options,
        requiresAuth: true,
      });
    } catch (err) {
      if (err instanceof SyntaxError) {
        throw new AgentContractError();
      }
      throw err;
    }
  }

  async getAgentCapabilities(signal?: AbortSignal): Promise<AgentCapabilities> {
    const raw = await this.requestAgentJson('/api/v1/agent/capabilities', {
      method: 'GET',
      signal,
    });
    return validateCapabilities(raw);
  }

  async createAgentTask(
    sessionId: string,
    payload:
      | AgentCreateRequest
      | AuditCreateRequest
      | LineageCreateRequest
      | ValidationCreateRequest
      | HandoffCreateRequest,
    signal?: AbortSignal,
  ): Promise<AgentCreatedResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentGeneration(payload.generation);
    if (
      payload.kind === 'handoff' &&
      payload.scope.draft_version !== 'v3' &&
      payload.scope.draft_version !== 'v4'
    ) {
      throw new AgentContractError();
    }
    const request = { sessionId };
    this.pendingAgentCreates.add(request);
    try {
      const raw = await this.requestAgentJson('/api/v1/agent/tasks', {
        method: 'POST',
        agentSession: sessionId,
        body: payload,
        signal,
      });
      const created = validateCreated(raw);
      if (created.generation !== payload.generation || created.snapshot !== payload.snapshot) {
        throw new AgentContractError();
      }
      if (this.pendingAgentCreates.has(request) && !signal?.aborted) {
        this.bindAgentTaskKind(sessionId, created.task_id, payload.kind, created.generation);
      }
      return created;
    } finally {
      this.pendingAgentCreates.delete(request);
    }
  }

  async submitAgentCandidates(
    sessionId: string,
    taskId: string,
    payload:
      | AgentCandidatesRequest
      | AuditCandidatesRequest
      | LineageCandidatesRequest
      | ValidationCandidatesRequest
      | HandoffCandidatesRequest,
    signal?: AbortSignal,
  ): Promise<AgentSubmittedResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(payload.generation);
    const key = `${sessionId}:${taskId}`;
    const bound = this.agentTaskKinds.get(key);
    if (!bound || bound.generation !== payload.generation || bound.submittedSlots !== undefined) {
      throw new AgentContractError();
    }
    const hasPreviewDigest =
      Object.prototype.hasOwnProperty.call(payload, 'preview_digest') &&
      (payload as { preview_digest?: unknown }).preview_digest !== undefined;
    if (bound.kind === 'handoff') {
      const pd = (payload as { preview_digest?: unknown }).preview_digest;
      if (typeof pd !== 'string' || !/^[a-f0-9]{64}$/.test(pd)) {
        throw new AgentContractError();
      }
    } else if (hasPreviewDigest) {
      throw new AgentContractError();
    }
    const validatedSlots = extractValidatedCandidateSlots(bound.kind, payload.items);
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}/candidates`, {
        method: 'POST',
        agentSession: sessionId,
        body: payload,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, payload.generation);
      throw err;
    }
    const submitted = validateSubmitted(raw);
    if (submitted.task_id !== taskId || submitted.generation !== payload.generation) {
      throw new AgentContractError();
    }
    if (bound.kind === 'handoff' && submitted.state !== 'WAITING_INPUT') {
      throw new AgentContractError();
    }
    if (submitted.state === 'DONE') {
      if (this.agentTaskKinds.get(key) === bound) {
        this.agentTaskKinds.delete(key);
      }
    } else {
      const current = this.agentTaskKinds.get(key);
      if (current && current.generation === payload.generation) {
        current.submittedSlots = Object.freeze([...validatedSlots]);
      }
    }
    return submitted;
  }

  async getAgentTaskStatus(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentStatusResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(generation);
    const key = `${sessionId}:${taskId}`;
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}`, {
        method: 'GET',
        agentSession: sessionId,
        agentGeneration: generation,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, generation);
      throw err;
    }
    const bound = this.agentTaskKinds.get(key);
    const trusted = bound && bound.generation === generation ? bound : undefined;
    if (!trusted) {
      const publicStatus = validatePublicStatus(raw);
      if (publicStatus.task_id !== taskId || publicStatus.generation !== generation) {
        throw new AgentContractError();
      }
      return publicStatus;
    }
    const parsed = validateStatus(raw, trusted.kind);
    if (parsed.task_id !== taskId || parsed.generation !== generation) {
      throw new AgentContractError();
    }
    if (parsed.state === 'RUNNING') {
      return parsed;
    }
    if (parsed.state !== 'WAITING_INPUT') {
      if (this.agentTaskKinds.get(key) === trusted) {
        this.agentTaskKinds.delete(key);
      }
      return parsed;
    }
    if (trusted.submittedSlots === undefined || !isSlotArraySubset(parsed.slots, trusted.submittedSlots)) {
      throw new AgentContractError();
    }
    if (trusted.pauseId === undefined) {
      trusted.pauseId = parsed.pause_id;
      trusted.waitingSlots = Object.freeze([...parsed.slots]);
    } else if (
      parsed.pause_id !== trusted.pauseId ||
      trusted.waitingSlots === undefined ||
      !areSlotArraysEqual(parsed.slots, trusted.waitingSlots)
    ) {
      throw new AgentContractError();
    }
    return parsed;
  }

  async resumeAgentTask(
    sessionId: string,
    taskId: string,
    payload: AgentResumeRequest,
    signal?: AbortSignal,
  ): Promise<AgentResumedResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(payload.generation);
    const key = `${sessionId}:${taskId}`;
    const bound = this.agentTaskKinds.get(key);
    if (
      !bound ||
      bound.kind !== 'prepare' ||
      bound.generation !== payload.generation ||
      bound.pauseId === undefined ||
      bound.waitingSlots === undefined ||
      payload.pause_id !== bound.pauseId
    ) {
      throw new AgentContractError();
    }
    const reqSlots = validateSlotArrayStrict(payload.selected_slots, 0, PREPARE_MAX_SLOTS, PREPARE_MAX_SLOTS);
    if (!isSlotArraySubset(reqSlots, bound.waitingSlots)) {
      throw new AgentContractError();
    }
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}/resume`, {
        method: 'POST',
        agentSession: sessionId,
        body: payload,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, payload.generation);
      throw err;
    }
    const parsed = validateResumed(raw);
    if (parsed.task_id !== taskId || parsed.generation !== payload.generation) {
      throw new AgentContractError();
    }
    if (reqSlots.length === 0) {
      if (parsed.state !== 'CANCELLED' || parsed.selected_slots.length !== 0) {
        throw new AgentContractError();
      }
    } else if (parsed.state !== 'DONE' || !areSlotArraysEqual(parsed.selected_slots, reqSlots)) {
      throw new AgentContractError();
    }
    if (this.agentTaskKinds.get(key) === bound) {
      this.agentTaskKinds.delete(key);
    }
    return parsed;
  }

  private async resumeActionTask<
    TRes extends {
      task_id: string;
      generation: number;
      state: 'DONE' | 'CANCELLED';
      action: 'keep_pending' | 'reselect' | 'cancel';
      pending_slots: number[];
    },
  >(
    expectedKind: 'audit' | 'lineage' | 'validation',
    sessionId: string,
    taskId: string,
    payload: AuditResumeRequest | LineageResumeRequest | ValidationResumeRequest,
    validator: (raw: unknown) => TRes,
    signal?: AbortSignal,
  ): Promise<TRes> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(payload.generation);
    const key = `${sessionId}:${taskId}`;
    const bound = this.agentTaskKinds.get(key);
    if (
      !bound ||
      bound.kind !== expectedKind ||
      bound.generation !== payload.generation ||
      bound.pauseId === undefined ||
      bound.waitingSlots === undefined ||
      payload.pause_id !== bound.pauseId ||
      (payload.action !== 'keep_pending' && payload.action !== 'reselect' && payload.action !== 'cancel')
    ) {
      throw new AgentContractError();
    }
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}/resume`, {
        method: 'POST',
        agentSession: sessionId,
        body: payload,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, payload.generation);
      throw err;
    }
    const parsed = validator(raw);
    if (
      parsed.task_id !== taskId ||
      parsed.generation !== payload.generation ||
      parsed.action !== payload.action
    ) {
      throw new AgentContractError();
    }
    if (payload.action === 'keep_pending') {
      if (parsed.state !== 'DONE' || !areSlotArraysEqual(parsed.pending_slots, bound.waitingSlots)) {
        throw new AgentContractError();
      }
    } else if (parsed.state !== 'CANCELLED' || parsed.pending_slots.length !== 0) {
      throw new AgentContractError();
    }
    if (this.agentTaskKinds.get(key) === bound) {
      this.agentTaskKinds.delete(key);
    }
    return parsed;
  }

  async resumeAuditTask(
    sessionId: string,
    taskId: string,
    payload: AuditResumeRequest,
    signal?: AbortSignal,
  ): Promise<AuditResumedResponse> {
    return this.resumeActionTask('audit', sessionId, taskId, payload, validateAuditResumed, signal);
  }

  async resumeLineageTask(
    sessionId: string,
    taskId: string,
    payload: LineageResumeRequest,
    signal?: AbortSignal,
  ): Promise<LineageResumedResponse> {
    return this.resumeActionTask('lineage', sessionId, taskId, payload, validateLineageResumed, signal);
  }

  async resumeValidationTask(
    sessionId: string,
    taskId: string,
    payload: ValidationResumeRequest,
    signal?: AbortSignal,
  ): Promise<ValidationResumedResponse> {
    return this.resumeActionTask(
      'validation',
      sessionId,
      taskId,
      payload,
      validateValidationResumed,
      signal,
    );
  }

  async resumeHandoffTask(
    sessionId: string,
    taskId: string,
    payload: HandoffResumeRequest,
    signal?: AbortSignal,
  ): Promise<HandoffResumedResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(payload.generation);
    const key = `${sessionId}:${taskId}`;
    const bound = this.agentTaskKinds.get(key);
    if (
      !bound ||
      bound.kind !== 'handoff' ||
      bound.generation !== payload.generation ||
      bound.pauseId === undefined ||
      bound.waitingSlots === undefined ||
      payload.pause_id !== bound.pauseId ||
      (payload.action !== 'issue_copy_permit' &&
        payload.action !== 'reselect' &&
        payload.action !== 'cancel') ||
      !/^[a-f0-9]{64}$/.test(payload.preview_digest)
    ) {
      throw new AgentContractError();
    }
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}/resume`, {
        method: 'POST',
        agentSession: sessionId,
        body: payload,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, payload.generation);
      throw err;
    }
    const parsed = validateHandoffResumed(raw);
    if (
      parsed.task_id !== taskId ||
      parsed.generation !== payload.generation ||
      parsed.action !== payload.action
    ) {
      throw new AgentContractError();
    }
    if (payload.action === 'issue_copy_permit') {
      if (
        parsed.state !== 'DONE' ||
        parsed.copy_permit.preview_digest !== payload.preview_digest ||
        parsed.copy_permit.expires_in_sec !== HANDOFF_PERMIT_TTL_SEC
      ) {
        throw new AgentContractError();
      }
    } else if (parsed.state !== 'CANCELLED' || parsed.pending_slots.length !== 0) {
      throw new AgentContractError();
    }
    if (this.agentTaskKinds.get(key) === bound) {
      this.agentTaskKinds.delete(key);
    }
    return parsed;
  }

  async cancelAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentTerminalResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(generation);
    const key = `${sessionId}:${taskId}`;
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}/cancel`, {
        method: 'POST',
        agentSession: sessionId,
        body: { generation },
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, generation);
      throw err;
    }
    const parsed = validateTerminal(raw);
    if (parsed.task_id !== taskId || parsed.generation !== generation) {
      throw new AgentContractError();
    }
    const current = this.agentTaskKinds.get(key);
    if (current && current.generation === generation) {
      this.agentTaskKinds.delete(key);
    }
    return parsed;
  }

  async releaseAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentReleasedResponse> {
    this.assertAgentHex32(sessionId);
    this.assertAgentHex32(taskId);
    this.assertAgentGeneration(generation);
    const key = `${sessionId}:${taskId}`;
    let raw: unknown;
    try {
      raw = await this.requestAgentJson(`/api/v1/agent/tasks/${taskId}`, {
        method: 'DELETE',
        agentSession: sessionId,
        agentGeneration: generation,
        signal,
      });
    } catch (err) {
      this.clearAgentBindingOnTerminalError(key, err, generation);
      throw err;
    }
    const parsed = validateReleased(raw);
    const current = this.agentTaskKinds.get(key);
    if (current && current.generation === generation) {
      this.agentTaskKinds.delete(key);
    }
    return parsed;
  }

  private async request<T>(
    endpoint: string,
    options: {
      method: 'GET' | 'PUT' | 'POST' | 'PATCH' | 'DELETE';
      requiresAuth: boolean;
      body?: unknown;
      signal?: AbortSignal;
      agentSession?: string;
      agentGeneration?: number;
    },
  ): Promise<T> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    };

    if (options.requiresAuth) {
      headers['X-MC-Token'] = this.token;
    }

    if (options.agentSession !== undefined) {
      headers['X-MC-Agent-Session'] = options.agentSession;
    }

    if (options.agentGeneration !== undefined) {
      headers['X-MC-Agent-Generation'] = String(options.agentGeneration);
    }

    const isFormData =
      typeof FormData !== 'undefined' && options.body instanceof FormData;

    let requestBody: BodyInit | undefined;
    if (isFormData) {
      // Leave Content-Type unset so fetch automatically sets multipart/form-data with boundary
      requestBody = options.body as FormData;
    } else if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      requestBody = JSON.stringify(options.body);
    }

    let response: Response;
    options.signal?.throwIfAborted();
    try {
      response = await this.fetchFn(`${this.baseUrl}${endpoint}`, {
        method: options.method,
        // Review rechecks must see the current record. Keep local transcripts
        // and document bodies out of Chromium's HTTP disk cache.
        cache: 'no-store',
        headers,
        body: requestBody,
        ...(options.signal && { signal: options.signal }),
      });
    } catch (err) {
      options.signal?.throwIfAborted();
      const msg = err instanceof Error ? err.message : String(err);
      throw new ApiClientError(`Network error: ${msg}`, 0, 'NETWORK_ERROR');
    }

    options.signal?.throwIfAborted();
    if (!response.ok) {
      const error = await parseErrorResponse(response);
      options.signal?.throwIfAborted();
      throw error;
    }

    const result = (await response.json()) as T;
    options.signal?.throwIfAborted();
    return result;
  }
}
