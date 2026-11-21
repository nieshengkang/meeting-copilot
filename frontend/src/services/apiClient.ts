import type {
  ApiErrorCode,
  ApiErrorEnvelope,
  AppSettings,
  AskMeetingQuestionRequest,
  AskMeetingQuestionResponse,
  AudioDevicesResponse,
  ConnectivityTestRequest,
  ConnectivityTestResponse,
  CreateKnowledgeBaseRequest,
  CurrentMeetingResponse,
  DeleteKbDocumentResponse,
  DeleteKnowledgeBaseResponse,
  ExplainNowRequest,
  ExplainNowResponse,
  ExplanationFeedback,
  HealthResponse,
  KbDocumentListResponse,
  KbDocumentPreviewResponse,
  KbDocumentSummary,
  KbDocumentUploadResponse,
  KbSearchRequest,
  KbSearchResponse,
  KnowledgeBaseListResponse,
  KnowledgeBaseSummary,
  MeetingQaItem,
  MeetingQasResponse,
  MeetingSegment,
  MeetingSegmentsResponse,
  MeetingUtterance,
  MeetingUtterancesResponse,
  RegenerateSegmentRequest,
  RegenerateSegmentResponse,
  ReindexKnowledgeBaseResponse,
  ReplayMeetingOptions,
  ReplayMeetingResponse,
  SegmentFeedbackResponse,
  SpeakerInfo,
  UpdateKbDocumentRequest,
  UpdateKnowledgeBaseRequest,
  UploadConflictPolicy,
} from '../types/contract';

export type FetchImpl = typeof fetch;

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

export class LocalCoreApiClient {
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly fetchFn: FetchImpl;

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

  // --------------------------------------------------------------------------
  // Contract 02 — Knowledge Base Management (§4.1)
  // --------------------------------------------------------------------------

  async listKnowledgeBases(): Promise<KnowledgeBaseListResponse> {
    return this.request<KnowledgeBaseListResponse>('/api/v1/kbs', {
      method: 'GET',
      requiresAuth: true,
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

  async listKbDocuments(kbId: string): Promise<KbDocumentSummary[]> {
    const raw = await this.request<KbDocumentListResponse | KbDocumentSummary[]>(
      `/api/v1/kbs/${encodeURIComponent(kbId)}/documents`,
      {
        method: 'GET',
        requiresAuth: true,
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

  async getKbDocumentPreview(docId: string): Promise<KbDocumentPreviewResponse> {
    return this.request<KbDocumentPreviewResponse>(
      `/api/v1/documents/${encodeURIComponent(docId)}`,
      {
        method: 'GET',
        requiresAuth: true,
      },
    );
  }

  async getDocumentDetail(docId: string): Promise<KbDocumentPreviewResponse> {
    return this.getKbDocumentPreview(docId);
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

  async getMeetingUtterances(meetingId: string): Promise<MeetingUtterance[]> {
    const raw = await this.request<MeetingUtterancesResponse | MeetingUtterance[]>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/utterances`,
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

  async getMeetingSegments(meetingId: string): Promise<MeetingSegment[]> {
    const raw = await this.request<MeetingSegmentsResponse | MeetingSegment[]>(
      `/api/v1/meetings/${encodeURIComponent(meetingId)}/segments`,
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

  private async request<T>(
    endpoint: string,
    options: {
      method: 'GET' | 'PUT' | 'POST' | 'PATCH' | 'DELETE';
      requiresAuth: boolean;
      body?: unknown;
    },
  ): Promise<T> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    };

    if (options.requiresAuth) {
      headers['X-MC-Token'] = this.token;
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
    try {
      response = await this.fetchFn(`${this.baseUrl}${endpoint}`, {
        method: options.method,
        headers,
        body: requestBody,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new ApiClientError(`Network error: ${msg}`, 0, 'NETWORK_ERROR');
    }

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    return (await response.json()) as T;
  }
}
