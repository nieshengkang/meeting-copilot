import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import type { SendControlOptions } from '../services/wsClient';
import {
  REPLAY_ALLOWED_FILE_EXTENSIONS,
  REPLAY_MAX_FILE_SIZE_BYTES,
  type AskMeetingQuestionResponse,
  type AsrChannelStatus,
  type AudioChannel,
  type CitationItem,
  type ControlAction,
  type ExplainNowRequest,
  type ExplainNowResponse,
  type ExplainVerbosity,
  type ExplanationFeedback,
  type KbDocumentPreviewResponse,
  type KnowledgeBaseSummary,
  type MeetingKbScopeResponse,
  type MeetingQaItem,
  type MeetingSegment,
  type MeetingSourceMode,
  type MeetingState,
  type MeetingUtterance,
  type ReclusterApplyResponse,
  type ReclusterAssignment,
  type ReclusterSuggestion,
  isReclusterChange,
  type RegenerateSegmentResponse,
  type ReplayMeetingOptions,
  type ReplayMeetingResponse,
  type SegmentExplanation,
  type SegmentFeedbackResponse,
  type SegmentStatus,
  type SpeakerInfo,
  type WsAskDeltaPayload,
  type WsAskDonePayload,
  type WsErrorPayload,
  type WsExplainDeltaPayload,
  type WsExplainDonePayload,
  type WsSegmentCreatedPayload,
  type WsSpeakerUpdatedPayload,
  type WsStatusPayload,
  type WsTranscriptFinalPayload,
  type WsTranscriptPartialPayload,
  type WsUtteranceSpeakerUpdatedPayload,
} from '../types/contract';

export const LAST_KB_SCOPE_STORAGE_KEY = 'mc.meeting.lastKbScope';
export const BOOKMARKED_SEGMENTS_STORAGE_KEY = 'mc.meeting.bookmarkedSegments';

export interface BackgroundSummaryState {
  status: 'idle' | 'generating' | 'done' | 'error';
  meetingId: string | null;
  meetingTitle: string;
  error: string | null;
}

export function readBookmarkedSegments(): Record<string, boolean> {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return {};
    }
    const raw = window.localStorage.getItem(BOOKMARKED_SEGMENTS_STORAGE_KEY);
    if (!raw) {
      return {};
    }
    const parsed: unknown = JSON.parse(raw);
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const out: Record<string, boolean> = {};
      for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
        if (v === true) {
          out[k] = true;
        }
      }
      return out;
    }
    return {};
  } catch {
    return {};
  }
}

export function writeBookmarkedSegments(map: Record<string, boolean>): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return;
    }
    const cleaned: Record<string, boolean> = {};
    for (const [k, v] of Object.entries(map)) {
      if (v) {
        cleaned[k] = true;
      }
    }
    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify(cleaned));
  } catch {
    // Ignore storage errors
  }
}

export function normalizeKbIds(kbIds: readonly string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of kbIds) {
    const trimmed = String(raw).trim();
    if (trimmed.length > 0 && !seen.has(trimmed)) {
      seen.add(trimmed);
      out.push(trimmed);
    }
  }
  return out;
}

/**
 * Reads `mc.meeting.lastKbScope` from localStorage.
 * Returns `null` when never set (or corrupted), and `[]` when explicitly saved empty.
 */
export function readLastKbScope(): string[] | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return null;
    }
    const raw = window.localStorage.getItem(LAST_KB_SCOPE_STORAGE_KEY);
    if (raw === null) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return normalizeKbIds(parsed.filter((item): item is string => typeof item === 'string'));
    }
    return null;
  } catch {
    return null;
  }
}

export function writeLastKbScope(kbIds: readonly string[]): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return;
    }
    const canonical = normalizeKbIds(kbIds);
    window.localStorage.setItem(LAST_KB_SCOPE_STORAGE_KEY, JSON.stringify(canonical));
  } catch {
    // Ignore storage quota/sandbox errors
  }
}

export function resolveFallbackKbScope(
  enabledKbs: readonly Pick<KnowledgeBaseSummary, 'id' | 'enabled'>[],
): string[] {
  const active = enabledKbs.filter((kb) => kb.enabled);
  if (active.some((kb) => kb.id === 'default')) {
    return ['default'];
  }
  if (active.length > 0) {
    return [active[0].id];
  }
  return [];
}

export function resolveInitialKbScope(
  enabledKbs: readonly Pick<KnowledgeBaseSummary, 'id' | 'enabled'>[],
  savedScope: string[] | null,
): { kbIds: string[]; notice: string | null } {
  const active = enabledKbs.filter((kb) => kb.enabled);
  if (savedScope === null) {
    return { kbIds: resolveFallbackKbScope(active), notice: null };
  }
  if (savedScope.length === 0) {
    // Explicitly saved empty means "search all enabled KBs" — do NOT force default
    return { kbIds: [], notice: null };
  }
  const activeIds = new Set(active.map((kb) => kb.id));
  const valid = normalizeKbIds(savedScope).filter((id) => activeIds.has(id));
  if (valid.length > 0) {
    return {
      kbIds: valid,
      notice:
        valid.length < savedScope.length
          ? '已自动移除上次使用中已停用或删除的知识库'
          : null,
    };
  }
  return {
    kbIds: resolveFallbackKbScope(active),
    notice: '上次使用的知识库已停用或删除，已自动回退默认知识库',
  };
}

export type SendControlFn = (
  action: ControlAction,
  meetingTitleOrOptions?: string | SendControlOptions,
) => void;

export interface ReplayFileValidationResult {
  valid: boolean;
  code?: 'UNSUPPORTED_AUDIO_FORMAT' | 'FILE_TOO_LARGE';
  message?: string;
}

export interface RightPreviewState {
  loading: boolean;
  docId: string | null;
  highlightChunkId: string | null;
  data: KbDocumentPreviewResponse | null;
  error: string | null;
}

export interface AskDraftState {
  question: string;
  selectedText: string | null;
  segmentId: string | null;
}

/**
 * M18-FE-002 / CCR-018：会议结束全局重聚类的建议 diff 状态。
 * 建议接口只读；只有用户点「接受」才会调用应用接口。
 */
export type ReclusterStatus = 'idle' | 'loading' | 'ready' | 'applying' | 'error';

export interface ReclusterState {
  status: ReclusterStatus;
  /** 仅归属发生变化的句子（`current_speaker_id !== suggested_speaker_id`） */
  suggestions: ReclusterSuggestion[];
  clusterCount: number;
  utteranceCount: number;
  error: string | null;
  /** 最近一次成功应用的条数；`null` 表示尚未应用 */
  appliedCount: number | null;
}

export function createInitialRecluster(): ReclusterState {
  return {
    status: 'idle',
    suggestions: [],
    clusterCount: 0,
    utteranceCount: 0,
    error: null,
    appliedCount: null,
  };
}

/** 重聚类接口错误（409 / 404 / 422 / 401 / 网络）的可读提示 */
export function formatReclusterError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 409 || err.code === 'MEETING_ALREADY_ACTIVE') {
      return '会议进行中，暂不可重新聚类，请先结束会议';
    }
    if (err.status === 404 || err.code === 'MEETING_NOT_FOUND') {
      return '未找到该会议，可能已被删除';
    }
    if (err.status === 422 || err.code === 'VALIDATION_ERROR') {
      return `重聚类请求校验未通过：${err.message}`;
    }
    if (err.status === 401 || err.code === 'UNAUTHORIZED') {
      return '本地引擎鉴权未通过，请重启客户端后重试';
    }
    if (err.code === 'NETWORK_ERROR' || err.status === 0) {
      return '未能连接本地引擎，请确认引擎已启动';
    }
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

/** 建议 diff → 应用接口的 `assignments`（新说话人传 `new_<n>` 占位 key） */
export function buildReclusterAssignments(
  suggestions: readonly ReclusterSuggestion[],
): ReclusterAssignment[] {
  return suggestions
    .filter(isReclusterChange)
    .map((item) => ({
      utterance_id: item.utterance_id,
      speaker_id: item.suggested_speaker_id,
    }));
}

export const PRESET_QUICK_QUESTIONS: readonly string[] = [
  '举个例子',
  '和老逻辑有啥区别',
  '对开发 / 测试意味着什么',
] as const;

export function formatDurationMs(ms: number): string {
  const safeMs = Number.isFinite(ms) && ms > 0 ? Math.floor(ms) : 0;
  const totalSeconds = Math.floor(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((n) => String(n).padStart(2, '0')).join(':');
}

export function clampAudioLevel(level: number | undefined): number {
  if (typeof level !== 'number' || !Number.isFinite(level)) {
    return 0;
  }
  return Math.min(1, Math.max(0, level));
}

export function validateReplayFile(
  file: Pick<File, 'name' | 'size'>,
): ReplayFileValidationResult {
  const lowerName = file.name.trim().toLowerCase();
  const hasAllowedExt = REPLAY_ALLOWED_FILE_EXTENSIONS.some((ext) =>
    lowerName.endsWith(ext),
  );
  if (!hasAllowedExt) {
    return {
      valid: false,
      code: 'UNSUPPORTED_AUDIO_FORMAT',
      message: `不支持的模拟音频格式「${file.name}」，仅支持 PCM .wav 或 .json 剧本文件`,
    };
  }
  if (file.size > REPLAY_MAX_FILE_SIZE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      code: 'FILE_TOO_LARGE',
      message: `文件「${file.name}」大小 ${sizeMb} MB，超过 50 MB 上限`,
    };
  }
  return { valid: true };
}

export function sortAndDedupeUtterances(items: MeetingUtterance[]): MeetingUtterance[] {
  const byId = new Map<string, MeetingUtterance>();
  for (const item of items) {
    byId.set(item.utterance_id, item);
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.start_ms !== b.start_ms) {
      return a.start_ms - b.start_ms;
    }
    if (a.end_ms !== b.end_ms) {
      return a.end_ms - b.end_ms;
    }
    return a.utterance_id.localeCompare(b.utterance_id);
  });
}

export function createEmptyExplanation(
  segmentId: string,
  verbosity: ExplainVerbosity = 'standard',
  isMock = false,
): SegmentExplanation {
  return {
    segment_id: segmentId,
    verbosity,
    sections: {
      talk: '',
      logic: '',
      relation: '',
      questions: '',
    },
    content_md: '',
    citations: [],
    model: '',
    provider: isMock ? 'mock' : '',
    is_mock: isMock,
    used_fallback: false,
    latency_ms: 0,
    feedback: 0,
    error_message: null,
  };
}

/** Normalize an optional `attempt` (Contract 04 §4.2 / CCR-015); absent or invalid means attempt 1. */
export function normalizeAttempt(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 1
    ? Math.floor(value)
    : 1;
}

/** Segment state captured right before a regenerate starts, restored when the regenerate fails. */
export interface RegenerateSnapshot {
  explanation: SegmentExplanation | null;
  status: SegmentStatus;
}

/** A finalized / persisted explanation, as opposed to a half-streamed one (sections only). */
function hasCompletedExplanation(
  exp: SegmentExplanation | null | undefined,
): exp is SegmentExplanation {
  return Boolean(
    exp &&
      (exp.content_md.trim() !== '' || exp.model.trim() !== '' || exp.citations.length > 0),
  );
}

function cloneExplanation(exp: SegmentExplanation): SegmentExplanation {
  return { ...exp, sections: { ...exp.sections }, citations: [...exp.citations] };
}

/**
 * Apply a terminal failure to one segment (M17-FE-001).
 * - With a regenerate snapshot: restore the previous explanation so a usable one is never lost,
 *   and surface the failure through `error_message` as a non-blocking notice.
 * - Without a snapshot but with a completed explanation on screen (e.g. hydrated while the backend
 *   was regenerating): keep it with a transient notice — the backend keeps the persisted previous
 *   explanation on a failed regenerate (H2), so this must not become a failed card.
 * - Otherwise (first explain failed): drop the half-streamed sections and keep only the error
 *   message, restoring the pre-streaming "failed card is empty" behaviour.
 */
function applySegmentFailure(
  segments: MeetingSegment[],
  segmentId: string,
  message: string,
  snapshot: RegenerateSnapshot | undefined,
  isMock: boolean,
): MeetingSegment[] {
  return segments.map((seg) => {
    if (seg.segment_id !== segmentId) {
      return seg;
    }
    if (snapshot) {
      if (snapshot.status === 'done' && snapshot.explanation) {
        return {
          ...seg,
          status: 'done',
          explanation: { ...snapshot.explanation, error_message: message },
        };
      }
      return {
        ...seg,
        status: 'failed',
        explanation: {
          ...createEmptyExplanation(segmentId, 'standard', isMock),
          error_message: message,
        },
      };
    }
    if (hasCompletedExplanation(seg.explanation)) {
      return {
        ...seg,
        status: 'done',
        explanation: { ...seg.explanation, error_message: message },
      };
    }
    return {
      ...seg,
      status: 'failed',
      explanation: {
        ...(seg.explanation ?? createEmptyExplanation(segmentId, 'standard', isMock)),
        sections: { talk: '', logic: '', relation: '', questions: '' },
        content_md: '',
        citations: [],
        error_message: message,
      },
    };
  });
}

export function sortAndDedupeSegments(items: MeetingSegment[]): MeetingSegment[] {
  const byId = new Map<string, MeetingSegment>();
  for (const item of items) {
    const prev = byId.get(item.segment_id);
    if (!prev) {
      byId.set(item.segment_id, item);
    } else {
      byId.set(item.segment_id, {
        ...prev,
        ...item,
        explanation: item.explanation ?? prev.explanation,
      });
    }
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.seq_num !== b.seq_num) {
      return a.seq_num - b.seq_num;
    }
    if (a.start_ms !== b.start_ms) {
      return a.start_ms - b.start_ms;
    }
    return a.segment_id.localeCompare(b.segment_id);
  });
}

export function mergeAndDedupeQas(items: MeetingQaItem[]): MeetingQaItem[] {
  const byId = new Map<string, MeetingQaItem>();
  for (const item of items) {
    const prev = byId.get(item.ask_id);
    if (!prev) {
      byId.set(item.ask_id, item);
    } else {
      byId.set(item.ask_id, {
        ...prev,
        ...item,
        question: item.question || prev.question,
        answer_md: item.answer_md || prev.answer_md,
        citations:
          item.citations && item.citations.length > 0 ? item.citations : prev.citations,
      });
    }
  }
  return Array.from(byId.values());
}

export function buildExplanationMarkdown(
  segment: MeetingSegment,
  verbosity: ExplainVerbosity = 'standard',
): string {
  const exp = segment.explanation;
  if (!exp) {
    return segment.raw_text;
  }
  const lines: string[] = [
    `## 发言解释 #${segment.seq_num} [${formatDurationMs(segment.start_ms)}] ${segment.speaker_name}`,
    `> 原文：${segment.raw_text}`,
    '',
    '### 🗣 他在说什么',
    exp.sections.talk || '（暂无）',
  ];

  if (verbosity !== 'concise') {
    lines.push(
      '',
      '### 🧩 业务逻辑',
      exp.sections.logic || '（暂无）',
      '',
      '### 📚 和以往需求的关系',
      exp.sections.relation || '知识库中未找到相关内容',
    );
  }

  lines.push('', '### ❓ 你可以问', exp.sections.questions || '（暂无）');

  if (exp.citations && exp.citations.length > 0) {
    lines.push('', '### 📎 关联知识库出处');
    for (const cit of exp.citations) {
      lines.push(`- 📎 ${cit.doc_name} › ${cit.heading_path}`);
    }
  }

  return lines.join('\n');
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

function normalizeSourceMode(value: string | null | undefined): MeetingSourceMode | null {
  if (value === 'live' || value === 'replay' || value === 'mock') {
    return value;
  }
  return null;
}

function createInitialRightPreview(): RightPreviewState {
  return {
    loading: false,
    docId: null,
    highlightChunkId: null,
    data: null,
    error: null,
  };
}

function createInitialAskDraft(): AskDraftState {
  return {
    question: '',
    selectedText: null,
    segmentId: null,
  };
}

export interface MeetingStoreState {
  meetingId: string | null;
  hydratedMeetingId: string | null;
  meetingTitle: string;
  selectedKbIds: string[];
  meetingState: MeetingState;
  elapsedMs: number;
  lastStatusAtMs: number | null;
  sourceMode: MeetingSourceMode | null;
  isMock: boolean;
  micEnabled: boolean;
  silenceWarning: boolean;
  audioLevels: {
    loopback: number;
    mic: number;
  };
  asrStatus: {
    loopback: AsrChannelStatus;
    mic: AsrChannelStatus;
  };

  partialsByChannel: Partial<Record<AudioChannel, WsTranscriptPartialPayload>>;
  utterances: MeetingUtterance[];
  segments: MeetingSegment[];
  qas: MeetingQaItem[];

  loadingHistory: boolean;
  renamingSpeakerId: string | null;
  explainingNow: boolean;
  regeneratingSegmentIds: Record<string, boolean>;
  /** Previous segment state captured when `regenerateSegment` starts (M17-FE-001). */
  regenerateSnapshots: Record<string, RegenerateSnapshot>;
  /** Regenerate started but no delta has arrived yet: clear sections before the first delta. */
  regeneratePendingClear: Record<string, boolean>;
  /** Last rendered `attempt` per segment (M17-FE-002); absent means nothing rendered yet. */
  renderedAttempts: Record<string, number>;
  feedbackSubmittingIds: Record<string, boolean>;
  askingQuestion: boolean;

  askDraft: AskDraftState;
  rightDrawerTab: 'ask' | 'preview';
  rightPreview: RightPreviewState;

  // Non-sensitive in-memory privacy compliance consent gate (NEVER persists secrets)
  privacyConsentAccepted: boolean;
  privacyModalOpen: boolean;
  pendingStartOptions: SendControlOptions | null;

  // Audio/script replay upload state
  replaying: boolean;
  replayNotice: string | null;
  replayError: string | null;

  // M7-FE-001 KB scope persistence & mid-meeting sync state
  kbScopeInitialized: boolean;
  kbScopeSyncedIds: string[];
  kbScopeSyncSeq: number;
  kbScopeSyncing: boolean;
  kbScopeNotice: string | null;
  pendingStartKbIds: string[] | null;

  // M8-FE-001 / M8-FE-004 Bookmarks & background summary state
  bookmarkedSegmentIds: Record<string, boolean>;
  backgroundSummary: BackgroundSummaryState;

  // M18-FE-002 speaker recluster suggestion diff (read-only until the user accepts)
  recluster: ReclusterState;

  lastError: string | null;

  reset: () => void;
  setMeetingTitle: (title: string) => void;
  setSelectedKbIds: (kbIds: string[]) => void;
  toggleSelectedKbId: (kbId: string) => void;
  toggleBookmarkSegment: (segmentId: string) => boolean;
  syncBookmarksFromStorage: () => void;
  startBackgroundSummary: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
    meetingTitle: string,
  ) => Promise<void>;
  clearBackgroundSummary: () => void;
  initKbScopeFromAvailable: (
    enabledKbs: readonly Pick<KnowledgeBaseSummary, 'id' | 'enabled'>[],
  ) => void;
  syncMeetingKbScope: (
    apiClient: LocalCoreApiClient,
    kbIds: string[],
  ) => Promise<MeetingKbScopeResponse | null>;
  clearKbScopeNotice: () => void;
  setMicEnabledLocal: (enabled: boolean) => void;
  setRightDrawerTab: (tab: 'ask' | 'preview') => void;
  setAskDraftQuestion: (question: string) => void;
  setAskContext: (ctx: {
    selectedText?: string | null;
    segmentId?: string | null;
    question?: string;
  }) => void;
  clearAskContext: () => void;
  clearError: () => void;
  clearReplayFeedback: () => void;

  handleStatusEvent: (payload: WsStatusPayload) => void;
  handleTranscriptPartial: (payload: WsTranscriptPartialPayload) => void;
  handleTranscriptFinal: (payload: WsTranscriptFinalPayload) => void;
  handleSegmentCreated: (payload: WsSegmentCreatedPayload) => void;
  handleExplainDelta: (payload: WsExplainDeltaPayload) => void;
  handleExplainDone: (payload: WsExplainDonePayload) => void;
  handleAskDelta: (payload: WsAskDeltaPayload) => void;
  handleAskDone: (payload: WsAskDonePayload) => void;
  handleUtteranceSpeakerUpdated: (payload: WsUtteranceSpeakerUpdatedPayload) => void;
  handleSpeakerUpdated: (payload: WsSpeakerUpdatedPayload) => void;
  handleWsError: (payload: WsErrorPayload) => void;

  hydrateCurrentMeeting: (
    apiClient: LocalCoreApiClient,
    targetMeetingId?: string | null,
  ) => Promise<void>;
  loadUtterances: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
  ) => Promise<MeetingUtterance[]>;
  loadSegments: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
  ) => Promise<MeetingSegment[]>;
  loadQas: (apiClient: LocalCoreApiClient, meetingId: string) => Promise<MeetingQaItem[]>;
  renameSpeaker: (
    apiClient: LocalCoreApiClient,
    speakerId: string,
    newName: string,
  ) => Promise<SpeakerInfo>;
  reassignUtteranceSpeaker: (
    apiClient: LocalCoreApiClient,
    utteranceId: string,
    options: { targetSpeakerId?: string; newSpeakerName?: string; rebindVoiceprint?: boolean },
  ) => Promise<MeetingUtterance>;
  /** M18-FE-002：拉取只读重聚类建议（幂等；失败时 `recluster.error` 为可读文案） */
  requestReclusterSuggestions: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
  ) => Promise<ReclusterSuggestion[]>;
  /** M18-FE-002：用户确认后应用建议，并刷新转写 / 解释（派生段）/ 追问 */
  applyReclusterSuggestions: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
  ) => Promise<ReclusterApplyResponse>;
  /** M18-FE-002：「放弃」仅清空本地建议，不产生任何请求或数据变更 */
  discardReclusterSuggestions: () => void;

  triggerExplainNow: (
    apiClient: LocalCoreApiClient | null,
    sendControl?: SendControlFn | null,
    payload?: ExplainNowRequest,
  ) => Promise<ExplainNowResponse | null>;
  regenerateSegment: (
    apiClient: LocalCoreApiClient,
    segmentId: string,
    verbosity?: ExplainVerbosity,
  ) => Promise<RegenerateSegmentResponse>;
  submitSegmentFeedback: (
    apiClient: LocalCoreApiClient,
    segmentId: string,
    feedback: ExplanationFeedback,
  ) => Promise<SegmentFeedbackResponse>;
  askQuestion: (
    apiClient: LocalCoreApiClient,
    question?: string,
    options?: { selectedText?: string | null; segmentId?: string | null },
  ) => Promise<AskMeetingQuestionResponse>;
  openCitationPreview: (
    apiClient: LocalCoreApiClient,
    citation: Pick<CitationItem, 'doc_id' | 'chunk_id'>,
  ) => Promise<KbDocumentPreviewResponse | null>;
  closeCitationPreview: () => void;

  requestStartListening: (
    sendControl: SendControlFn,
    options?: SendControlOptions,
  ) => boolean;
  confirmPrivacyConsent: (sendControl: SendControlFn) => void;
  cancelPrivacyConsent: () => void;
  toggleMic: (sendControl: SendControlFn | null) => void;

  startReplay: (
    apiClient: LocalCoreApiClient,
    file: File,
    options?: ReplayMeetingOptions,
  ) => Promise<ReplayMeetingResponse>;
}

const INITIAL_STATE = {
  meetingId: null as string | null,
  hydratedMeetingId: null as string | null,
  meetingTitle: '',
  selectedKbIds: [] as string[],
  meetingState: 'idle' as MeetingState,
  elapsedMs: 0,
  lastStatusAtMs: null as number | null,
  sourceMode: null as MeetingSourceMode | null,
  isMock: false,
  micEnabled: true,
  silenceWarning: false,
  audioLevels: { loopback: 0, mic: 0 },
  asrStatus: { loopback: 'idle' as AsrChannelStatus, mic: 'idle' as AsrChannelStatus },
  partialsByChannel: {} as Partial<Record<AudioChannel, WsTranscriptPartialPayload>>,
  utterances: [] as MeetingUtterance[],
  segments: [] as MeetingSegment[],
  qas: [] as MeetingQaItem[],
  loadingHistory: false,
  renamingSpeakerId: null as string | null,
  explainingNow: false,
  regeneratingSegmentIds: {} as Record<string, boolean>,
  regenerateSnapshots: {} as Record<string, RegenerateSnapshot>,
  regeneratePendingClear: {} as Record<string, boolean>,
  renderedAttempts: {} as Record<string, number>,
  feedbackSubmittingIds: {} as Record<string, boolean>,
  askingQuestion: false,
  askDraft: createInitialAskDraft(),
  rightDrawerTab: 'ask' as 'ask' | 'preview',
  rightPreview: createInitialRightPreview(),
  privacyConsentAccepted: false,
  privacyModalOpen: false,
  pendingStartOptions: null as SendControlOptions | null,
  replaying: false,
  replayNotice: null as string | null,
  replayError: null as string | null,
  kbScopeInitialized: false,
  kbScopeSyncedIds: [] as string[],
  kbScopeSyncSeq: 0,
  kbScopeSyncing: false,
  kbScopeNotice: null as string | null,
  pendingStartKbIds: null as string[] | null,
  bookmarkedSegmentIds: readBookmarkedSegments(),
  backgroundSummary: {
    status: 'idle',
    meetingId: null,
    meetingTitle: '',
    error: null,
  } as BackgroundSummaryState,
  recluster: createInitialRecluster(),
  lastError: null as string | null,
};

function buildStartOptions(
  state: MeetingStoreState,
  override?: SendControlOptions | null,
): SendControlOptions {
  const title = (override?.meeting_title ?? state.meetingTitle).trim();
  const options: SendControlOptions = {
    mic_enabled: override?.mic_enabled ?? state.micEnabled,
  };
  if (title) {
    options.meeting_title = title;
  }
  const kbIds =
    override?.kb_ids && override.kb_ids.length > 0
      ? override.kb_ids
      : state.selectedKbIds;
  if (kbIds && kbIds.length > 0) {
    options.kb_ids = kbIds;
  }
  if (override?.source_mode) {
    options.source_mode = override.source_mode;
  }
  return options;
}

export const useMeetingStore = create<MeetingStoreState>((set, get) => ({
  ...INITIAL_STATE,

  reset: () =>
    set({
      ...INITIAL_STATE,
      selectedKbIds: [],
      audioLevels: { loopback: 0, mic: 0 },
      asrStatus: { loopback: 'idle', mic: 'idle' },
      partialsByChannel: {},
      utterances: [],
      segments: [],
      qas: [],
      regeneratingSegmentIds: {},
      regenerateSnapshots: {},
      regeneratePendingClear: {},
      renderedAttempts: {},
      feedbackSubmittingIds: {},
      askDraft: createInitialAskDraft(),
      rightPreview: createInitialRightPreview(),
      recluster: createInitialRecluster(),
    }),

  setMeetingTitle: (title) => set({ meetingTitle: title }),

  setSelectedKbIds: (kbIds) =>
    set({
      selectedKbIds: normalizeKbIds(kbIds),
      kbScopeInitialized: true,
    }),

  toggleSelectedKbId: (kbId) =>
    set((state) => {
      const exists = state.selectedKbIds.includes(kbId);
      return {
        selectedKbIds: exists
          ? state.selectedKbIds.filter((id) => id !== kbId)
          : [...state.selectedKbIds, kbId],
        kbScopeInitialized: true,
      };
    }),

  toggleBookmarkSegment: (segmentId) => {
    const prev = Boolean(get().bookmarkedSegmentIds[segmentId]);
    const next = !prev;
    const updated = { ...get().bookmarkedSegmentIds };
    if (next) {
      updated[segmentId] = true;
    } else {
      delete updated[segmentId];
    }
    writeBookmarkedSegments(updated);
    set({ bookmarkedSegmentIds: updated });
    return next;
  },

  syncBookmarksFromStorage: () => {
    set({ bookmarkedSegmentIds: readBookmarkedSegments() });
  },

  startBackgroundSummary: async (apiClient, meetingId, meetingTitle) => {
    set({
      backgroundSummary: {
        status: 'generating',
        meetingId,
        meetingTitle,
        error: null,
      },
    });
    try {
      await apiClient.generateMeetingSummary(meetingId);
      set((state) =>
        state.backgroundSummary.meetingId === meetingId
          ? {
              backgroundSummary: {
                status: 'done',
                meetingId,
                meetingTitle,
                error: null,
              },
            }
          : state,
      );
    } catch (err) {
      const message = formatError(err);
      set((state) =>
        state.backgroundSummary.meetingId === meetingId
          ? {
              backgroundSummary: {
                status: 'error',
                meetingId,
                meetingTitle,
                error: message,
              },
            }
          : state,
      );
      throw err;
    }
  },

  clearBackgroundSummary: () =>
    set({
      backgroundSummary: {
        status: 'idle',
        meetingId: null,
        meetingTitle: '',
        error: null,
      },
    }),

  initKbScopeFromAvailable: (enabledKbs) =>
    set((state) => {
      // Never overwrite an active/hydrated meeting's authoritative scope
      if (state.kbScopeInitialized || state.meetingId !== null || state.meetingState !== 'idle') {
        return state;
      }
      const { kbIds, notice } = resolveInitialKbScope(enabledKbs, readLastKbScope());
      return {
        selectedKbIds: kbIds,
        kbScopeSyncedIds: kbIds,
        kbScopeInitialized: true,
        kbScopeNotice: notice,
      };
    }),

  syncMeetingKbScope: async (apiClient, kbIds) => {
    const current = get();
    const targetMeetingId = current.meetingId;
    const normalized = normalizeKbIds(kbIds);
    const seq = current.kbScopeSyncSeq + 1;

    set({
      selectedKbIds: normalized,
      kbScopeInitialized: true,
      kbScopeSyncSeq: seq,
      kbScopeSyncing: Boolean(targetMeetingId),
    });

    if (!targetMeetingId || typeof apiClient.updateMeetingKbScope !== 'function') {
      return null;
    }

    try {
      const res = await apiClient.updateMeetingKbScope(targetMeetingId, normalized);
      // Only apply if no newer toggle/request superseded this one
      if (get().kbScopeSyncSeq !== seq) {
        return res;
      }
      const canonical = normalizeKbIds(res.kb_ids);
      writeLastKbScope(canonical);
      set({
        selectedKbIds: canonical,
        kbScopeSyncedIds: canonical,
        kbScopeSyncing: false,
        kbScopeNotice: null,
      });
      return res;
    } catch (err) {
      // Stale failure must not roll back a newer request
      if (get().kbScopeSyncSeq !== seq) {
        return null;
      }
      const rollbackIds = get().kbScopeSyncedIds;
      set({
        selectedKbIds: rollbackIds,
        kbScopeSyncing: false,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  clearKbScopeNotice: () => set({ kbScopeNotice: null }),

  setMicEnabledLocal: (enabled) => set({ micEnabled: enabled }),

  setRightDrawerTab: (tab) => set({ rightDrawerTab: tab }),

  setAskDraftQuestion: (question) =>
    set((state) => ({
      askDraft: {
        ...state.askDraft,
        question,
      },
    })),

  setAskContext: (ctx) =>
    set((state) => ({
      rightDrawerTab: 'ask',
      askDraft: {
        question: ctx.question !== undefined ? ctx.question : state.askDraft.question,
        selectedText:
          ctx.selectedText !== undefined
            ? ctx.selectedText
            : state.askDraft.selectedText,
        segmentId:
          ctx.segmentId !== undefined ? ctx.segmentId : state.askDraft.segmentId,
      },
    })),

  clearAskContext: () =>
    set((state) => ({
      askDraft: {
        ...state.askDraft,
        selectedText: null,
        segmentId: null,
      },
    })),

  clearError: () => set({ lastError: null }),

  clearReplayFeedback: () => set({ replayNotice: null, replayError: null }),

  handleStatusEvent: (payload) => {
    set((state) => {
      const incomingMeetingId =
        payload.meeting_id !== undefined ? payload.meeting_id : state.meetingId;
      const switchedMeeting =
        Boolean(incomingMeetingId) &&
        Boolean(state.meetingId) &&
        incomingMeetingId !== state.meetingId;

      const nextUtterances = switchedMeeting
        ? state.utterances.filter((u) => u.meeting_id === incomingMeetingId)
        : state.utterances;

      const nextSegments = switchedMeeting
        ? state.segments.filter((s) => s.meeting_id === incomingMeetingId)
        : state.segments;

      const nextQas = switchedMeeting
        ? state.qas.filter((q) => q.meeting_id === incomingMeetingId)
        : state.qas;

      const nextPartials =
        payload.state === 'idle' || switchedMeeting ? {} : state.partialsByChannel;

      const nextSourceMode =
        payload.source_mode !== undefined
          ? normalizeSourceMode(payload.source_mode)
          : state.sourceMode;

      const nextIsMock =
        typeof payload.is_mock === 'boolean'
          ? payload.is_mock
          : nextSourceMode === 'mock'
            ? true
            : state.isMock;

      const nextTitle =
        typeof payload.meeting_title === 'string' &&
        payload.meeting_title.trim().length > 0 &&
        payload.state !== 'idle'
          ? payload.meeting_title
          : state.meetingTitle;

      const startedSuccessfully =
        payload.state === 'listening' &&
        Boolean(incomingMeetingId) &&
        state.pendingStartKbIds !== null;
      if (startedSuccessfully && state.pendingStartKbIds !== null) {
        writeLastKbScope(state.pendingStartKbIds);
      }

      return {
        meetingId: incomingMeetingId,
        meetingTitle: nextTitle,
        meetingState: payload.state,
        ...(startedSuccessfully && state.pendingStartKbIds !== null
          ? {
              kbScopeSyncedIds: state.pendingStartKbIds,
              pendingStartKbIds: null,
            }
          : payload.state === 'idle' && state.meetingState !== 'idle'
            ? { pendingStartKbIds: null }
            : {}),
        elapsedMs:
          typeof payload.elapsed_ms === 'number'
            ? Math.max(0, payload.elapsed_ms)
            : state.elapsedMs,
        lastStatusAtMs: Date.now(),
        sourceMode: nextSourceMode,
        isMock: nextIsMock,
        micEnabled:
          typeof payload.mic_enabled === 'boolean'
            ? payload.mic_enabled
            : state.micEnabled,
        silenceWarning:
          typeof payload.silence_warning === 'boolean'
            ? payload.silence_warning
            : payload.state === 'idle'
              ? false
              : state.silenceWarning,
        audioLevels: {
          loopback: clampAudioLevel(payload.audio_levels?.loopback),
          mic: clampAudioLevel(payload.audio_levels?.mic),
        },
        asrStatus: payload.asr_status
          ? {
              loopback: payload.asr_status.loopback ?? state.asrStatus.loopback,
              mic: payload.asr_status.mic ?? state.asrStatus.mic,
            }
          : state.asrStatus,
        partialsByChannel: nextPartials,
        utterances: nextUtterances,
        segments: nextSegments,
        qas: nextQas,
        lastError: payload.error ?? null,
      };
    });
  },

  handleTranscriptPartial: (payload) => {
    set((state) => {
      const switchedMeeting =
        Boolean(payload.meeting_id) &&
        Boolean(state.meetingId) &&
        payload.meeting_id !== state.meetingId;

      const nextPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
        switchedMeeting ? {} : { ...state.partialsByChannel };

      if (payload.text.trim().length === 0) {
        delete nextPartials[payload.channel];
      } else {
        nextPartials[payload.channel] = payload;
      }

      return {
        meetingId: payload.meeting_id || state.meetingId,
        utterances: switchedMeeting
          ? state.utterances.filter((u) => u.meeting_id === payload.meeting_id)
          : state.utterances,
        segments: switchedMeeting
          ? state.segments.filter((s) => s.meeting_id === payload.meeting_id)
          : state.segments,
        qas: switchedMeeting
          ? state.qas.filter((q) => q.meeting_id === payload.meeting_id)
          : state.qas,
        partialsByChannel: nextPartials,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleTranscriptFinal: (payload) => {
    set((state) => {
      const switchedMeeting =
        Boolean(payload.meeting_id) &&
        Boolean(state.meetingId) &&
        payload.meeting_id !== state.meetingId;

      const nextPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
        switchedMeeting ? {} : { ...state.partialsByChannel };
      delete nextPartials[payload.channel];

      const baseUtterances = switchedMeeting
        ? state.utterances.filter((u) => u.meeting_id === payload.meeting_id)
        : state.utterances;

      const nextUtterances = sortAndDedupeUtterances([
        ...baseUtterances,
        {
          utterance_id: payload.utterance_id,
          meeting_id: payload.meeting_id,
          speaker_id: payload.speaker_id,
          speaker_name: payload.speaker_name,
          speaker_color: payload.speaker_color,
          channel: payload.channel,
          text: payload.text,
          start_ms: payload.start_ms,
          end_ms: payload.end_ms,
          speaker_confidence:
            typeof payload.speaker_confidence === 'number'
              ? payload.speaker_confidence
              : 1,
          is_mock: payload.is_mock,
        },
      ]);

      return {
        meetingId: payload.meeting_id || state.meetingId,
        partialsByChannel: nextPartials,
        utterances: nextUtterances,
        segments: switchedMeeting
          ? state.segments.filter((s) => s.meeting_id === payload.meeting_id)
          : state.segments,
        qas: switchedMeeting
          ? state.qas.filter((q) => q.meeting_id === payload.meeting_id)
          : state.qas,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleSegmentCreated: (payload) => {
    set((state) => {
      const existing = state.segments.find((s) => s.segment_id === payload.segment_id);
      const newSeg: MeetingSegment = {
        segment_id: payload.segment_id,
        meeting_id: payload.meeting_id,
        seq_num: payload.seq_num,
        speaker_id: payload.speaker_id,
        speaker_name: payload.speaker_name,
        speaker_color: payload.speaker_color,
        start_ms: payload.start_ms,
        end_ms: payload.end_ms,
        raw_text: payload.raw_text,
        utterance_ids: payload.utterance_ids ?? [],
        is_merged: Boolean(payload.is_merged),
        status: payload.status ?? 'streaming',
        explanation: existing?.explanation ?? null,
      };

      return {
        meetingId: payload.meeting_id || state.meetingId,
        segments: sortAndDedupeSegments([...state.segments, newSeg]),
      };
    });
  },

  handleExplainDelta: (payload) => {
    set((state) => {
      const segId = payload.segment_id;
      const attempt = normalizeAttempt(payload.attempt);
      const prevAttempt = state.renderedAttempts[segId];
      // A delta from an older attempt than the one already rendered is stale (a newer attempt is
      // in flight): ignore it, consistent with the stale-error policy (Contract 04 §4.2 / CCR-015).
      if (prevAttempt !== undefined && attempt < prevAttempt) {
        return state;
      }
      // Clear and render only when the attempt advances, when nothing was rendered for this
      // segment yet, or when the first delta of a regenerate arrives; within the same attempt
      // deltas are appended (M17-FE-001 / M17-FE-002).
      const shouldReset =
        state.regeneratePendingClear[segId] === true ||
        prevAttempt === undefined ||
        attempt > prevAttempt;

      const existingIdx = state.segments.findIndex((s) => s.segment_id === segId);
      const existingSeg = existingIdx >= 0 ? state.segments[existingIdx] : null;

      // No local regenerate snapshot, yet a completed explanation is on screen (e.g. hydrated
      // while the backend was regenerating): keep it so a failed run can be restored (H2).
      let nextSnapshots = state.regenerateSnapshots;
      if (
        shouldReset &&
        existingSeg &&
        !nextSnapshots[segId] &&
        hasCompletedExplanation(existingSeg.explanation)
      ) {
        nextSnapshots = {
          ...state.regenerateSnapshots,
          [segId]: { explanation: cloneExplanation(existingSeg.explanation), status: 'done' },
        };
      }

      const baseExplanation = shouldReset
        ? createEmptyExplanation(
            segId,
            existingSeg?.explanation?.verbosity ?? 'standard',
            existingSeg?.explanation?.is_mock ?? Boolean(payload.is_mock),
          )
        : (existingSeg?.explanation ??
          createEmptyExplanation(segId, 'standard', Boolean(payload.is_mock)));

      const nextExplanation: SegmentExplanation = {
        ...baseExplanation,
        sections: {
          ...baseExplanation.sections,
          [payload.section]: (baseExplanation.sections[payload.section] ?? '') + payload.delta,
        },
        is_mock: payload.is_mock === true ? true : baseExplanation.is_mock,
      };

      let nextSegments: MeetingSegment[];

      if (existingIdx < 0) {
        const placeholder: MeetingSegment = {
          segment_id: segId,
          meeting_id: payload.meeting_id || state.meetingId || '',
          seq_num: state.segments.length + 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 0,
          end_ms: 0,
          raw_text: '',
          utterance_ids: [],
          is_merged: false,
          status: 'streaming',
          explanation: nextExplanation,
        };
        nextSegments = sortAndDedupeSegments([...state.segments, placeholder]);
      } else {
        const currentSeg = state.segments[existingIdx];
        const updatedSeg: MeetingSegment = {
          ...currentSeg,
          status: 'streaming',
          explanation: nextExplanation,
        };
        nextSegments = [...state.segments];
        nextSegments[existingIdx] = updatedSeg;
      }

      const nextPendingClear = { ...state.regeneratePendingClear };
      delete nextPendingClear[segId];

      return {
        meetingId: payload.meeting_id || state.meetingId,
        segments: nextSegments,
        renderedAttempts: { ...state.renderedAttempts, [segId]: attempt },
        regenerateSnapshots: nextSnapshots,
        regeneratePendingClear: nextPendingClear,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleExplainDone: (payload) => {
    set((state) => {
      const existingIdx = state.segments.findIndex(
        (s) => s.segment_id === payload.segment_id,
      );
      const prevFeedback: ExplanationFeedback =
        existingIdx >= 0
          ? (state.segments[existingIdx].explanation?.feedback ?? 0)
          : 0;

      const finalExplanation: SegmentExplanation = {
        segment_id: payload.segment_id,
        verbosity: payload.verbosity ?? 'standard',
        sections: {
          talk: payload.sections?.talk ?? '',
          logic: payload.sections?.logic ?? '',
          relation: payload.sections?.relation ?? '',
          questions: payload.sections?.questions ?? '',
        },
        content_md: payload.content_md ?? '',
        citations: payload.citations ?? [],
        model: payload.model ?? '',
        provider: payload.provider ?? '',
        is_mock: Boolean(payload.is_mock),
        used_fallback: Boolean(payload.used_fallback),
        latency_ms: payload.latency_ms ?? 0,
        feedback: payload.feedback ?? prevFeedback,
        error_message: payload.error_message ?? null,
      };

      let nextSegments: MeetingSegment[];
      if (existingIdx < 0) {
        const created: MeetingSegment = {
          segment_id: payload.segment_id,
          meeting_id: payload.meeting_id || state.meetingId || '',
          seq_num: state.segments.length + 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 0,
          end_ms: 0,
          raw_text: '',
          utterance_ids: [],
          is_merged: false,
          status: 'done',
          explanation: finalExplanation,
        };
        nextSegments = sortAndDedupeSegments([...state.segments, created]);
      } else {
        nextSegments = [...state.segments];
        nextSegments[existingIdx] = {
          ...state.segments[existingIdx],
          status: 'done',
          explanation: finalExplanation,
        };
      }

      const nextRegenerating = { ...state.regeneratingSegmentIds };
      delete nextRegenerating[payload.segment_id];

      // A completed attempt is authoritative: drop the regenerate snapshot / pending clear and
      // remember the attempt that produced the final explanation (M17-FE-001 / M17-FE-002).
      const nextSnapshots = { ...state.regenerateSnapshots };
      delete nextSnapshots[payload.segment_id];
      const nextPendingClear = { ...state.regeneratePendingClear };
      delete nextPendingClear[payload.segment_id];

      return {
        meetingId: payload.meeting_id || state.meetingId,
        segments: nextSegments,
        regeneratingSegmentIds: nextRegenerating,
        regenerateSnapshots: nextSnapshots,
        regeneratePendingClear: nextPendingClear,
        renderedAttempts: {
          ...state.renderedAttempts,
          [payload.segment_id]: normalizeAttempt(payload.attempt),
        },
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleAskDelta: (payload) => {
    set((state) => {
      const existingIdx = state.qas.findIndex((q) => q.ask_id === payload.ask_id);
      let nextQas: MeetingQaItem[];

      if (existingIdx < 0) {
        const newQa: MeetingQaItem = {
          ask_id: payload.ask_id,
          meeting_id: payload.meeting_id || state.meetingId || '',
          question: '',
          answer_md: payload.delta,
          citations: [],
          is_mock: Boolean(payload.is_mock),
          status: 'streaming',
        };
        nextQas = [...state.qas, newQa];
      } else {
        const current = state.qas[existingIdx];
        nextQas = [...state.qas];
        nextQas[existingIdx] = {
          ...current,
          answer_md: (current.answer_md ?? '') + payload.delta,
          status: 'streaming',
          is_mock: payload.is_mock === true ? true : current.is_mock,
        };
      }

      return {
        meetingId: payload.meeting_id || state.meetingId,
        qas: nextQas,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleAskDone: (payload) => {
    set((state) => {
      const existingIdx = state.qas.findIndex((q) => q.ask_id === payload.ask_id);
      let nextQas: MeetingQaItem[];

      if (existingIdx < 0) {
        const created: MeetingQaItem = {
          ask_id: payload.ask_id,
          meeting_id: payload.meeting_id || state.meetingId || '',
          segment_id: payload.segment_id ?? null,
          selected_text: payload.selected_text ?? null,
          question: payload.question ?? '',
          answer_md: payload.answer_md ?? '',
          citations: payload.citations ?? [],
          model: payload.model,
          provider: payload.provider,
          is_mock: Boolean(payload.is_mock),
          status: payload.status ?? 'done',
          error_message: payload.error_message ?? null,
        };
        nextQas = [...state.qas, created];
      } else {
        const prev = state.qas[existingIdx];
        nextQas = [...state.qas];
        nextQas[existingIdx] = {
          ...prev,
          question: payload.question || prev.question,
          selected_text: payload.selected_text ?? prev.selected_text,
          segment_id: payload.segment_id ?? prev.segment_id,
          answer_md: payload.answer_md ?? prev.answer_md,
          citations: payload.citations ?? prev.citations,
          model: payload.model ?? prev.model,
          provider: payload.provider ?? prev.provider,
          is_mock: Boolean(payload.is_mock),
          status: payload.status ?? 'done',
          error_message: payload.error_message ?? null,
        };
      }

      return {
        meetingId: payload.meeting_id || state.meetingId,
        qas: nextQas,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleUtteranceSpeakerUpdated: (payload) => {
    set((state) => ({
      utterances: state.utterances.map((item) =>
        item.utterance_id === payload.utterance_id
          ? {
              ...item,
              speaker_id: payload.speaker_id,
              speaker_name: payload.speaker_name,
              speaker_color: payload.speaker_color,
              speaker_confidence: payload.speaker_confidence,
              text: payload.text || item.text,
              start_ms: payload.start_ms ?? item.start_ms,
              end_ms: payload.end_ms ?? item.end_ms,
            }
          : item,
      ),
    }));
  },

  handleSpeakerUpdated: (payload) => {
    set((state) => {
      const speakerId = payload.speaker_id || payload.id;
      const name = payload.name || payload.speaker_name;
      const color = payload.color;
      const nextUtterances = state.utterances.map((item) =>
        item.speaker_id === speakerId
          ? { ...item, speaker_name: name, speaker_color: color }
          : item,
      );
      const nextSegments = state.segments.map((seg) =>
        seg.speaker_id === speakerId
          ? { ...seg, speaker_name: name, speaker_color: color }
          : seg,
      );
      const nextPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> = {};
      for (const channel of ['loopback', 'mic'] as const) {
        const entry = state.partialsByChannel[channel];
        nextPartials[channel] =
          entry && entry.speaker_id === speakerId
            ? { ...entry, speaker_name: name, speaker_color: color }
            : entry;
      }
      return {
        utterances: nextUtterances,
        segments: nextSegments,
        partialsByChannel: nextPartials,
      };
    });
  },

  handleWsError: (payload) => {
    set((state) => {
      const formatted = `[${payload.code}] ${payload.message}`;
      let nextSegments = state.segments;
      let nextRegenerating = state.regeneratingSegmentIds;
      let nextExplainingNow = state.explainingNow;
      let nextQas = state.qas;
      let nextAskingQuestion = state.askingQuestion;
      let nextSnapshots = state.regenerateSnapshots;
      let nextPendingClear = state.regeneratePendingClear;

      if (payload.segment_id) {
        const segId = payload.segment_id;
        const attempt = normalizeAttempt(payload.attempt);
        const renderedAttempt = state.renderedAttempts[segId];
        // An error from an older attempt than the one already rendered is stale (a newer attempt
        // is still in flight): leave the segment untouched.
        const isStaleAttempt =
          payload.attempt !== undefined &&
          renderedAttempt !== undefined &&
          attempt < renderedAttempt;

        if (!isStaleAttempt) {
          nextSegments = applySegmentFailure(
            state.segments,
            segId,
            payload.message,
            state.regenerateSnapshots[segId],
            state.isMock,
          );
          nextSnapshots = { ...state.regenerateSnapshots };
          delete nextSnapshots[segId];
          nextPendingClear = { ...state.regeneratePendingClear };
          delete nextPendingClear[segId];
          if (nextRegenerating[segId]) {
            nextRegenerating = { ...nextRegenerating };
            delete nextRegenerating[segId];
          }
          nextExplainingNow = false;
        }
      }

      if (payload.ask_id) {
        const askId = payload.ask_id;
        nextQas = state.qas.map((qa) =>
          qa.ask_id === askId
            ? {
                ...qa,
                status: 'failed',
                error_message: payload.message,
              }
            : qa,
        );
        nextAskingQuestion = false;
      }

      return {
        lastError: formatted,
        segments: nextSegments,
        regeneratingSegmentIds: nextRegenerating,
        regenerateSnapshots: nextSnapshots,
        regeneratePendingClear: nextPendingClear,
        explainingNow: nextExplainingNow,
        qas: nextQas,
        askingQuestion: nextAskingQuestion,
      };
    });
  },

  hydrateCurrentMeeting: async (apiClient, targetMeetingId) => {
    set({ loadingHistory: true });
    try {
      const current =
        typeof apiClient.getCurrentMeeting === 'function'
          ? await apiClient.getCurrentMeeting()
          : { meeting: null };
      const meeting = current?.meeting ?? null;
      const resolvedId = meeting?.id ?? targetMeetingId ?? get().meetingId;

      if (!resolvedId) {
        set({
          loadingHistory: false,
          hydratedMeetingId: '__idle_checked__',
        });
        return;
      }

      const [utterances, segments, qas] = await Promise.all([
        typeof apiClient.getMeetingUtterances === 'function'
          ? apiClient.getMeetingUtterances(resolvedId)
          : Promise.resolve([] as MeetingUtterance[]),
        typeof apiClient.getMeetingSegments === 'function'
          ? apiClient.getMeetingSegments(resolvedId)
          : Promise.resolve([] as MeetingSegment[]),
        typeof apiClient.getMeetingQas === 'function'
          ? apiClient.getMeetingQas(resolvedId)
          : Promise.resolve([] as MeetingQaItem[]),
      ]);

      set((state) => {
        const mappedState: MeetingState =
          meeting?.status === 'active'
            ? 'listening'
            : meeting?.status === 'paused'
              ? 'paused'
              : state.meetingState;

        const mergedUtterances = sortAndDedupeUtterances([
          ...state.utterances.filter((u) => u.meeting_id === resolvedId),
          ...utterances,
        ]);
        const mergedSegments = sortAndDedupeSegments([
          ...state.segments.filter((s) => s.meeting_id === resolvedId),
          ...segments,
        ]);
        const mergedQas = mergeAndDedupeQas([
          ...state.qas.filter((q) => q.meeting_id === resolvedId),
          ...qas,
        ]);
        const normalizedMode = normalizeSourceMode(meeting?.source_mode);

        // M7-FE-001 AC-3: Existing meeting's persisted kb_ids is ALWAYS authoritative (including [])
        const hasAuthoritativeKbIds = meeting !== null && meeting !== undefined;
        const authoritativeKbIds = Array.isArray(meeting?.kb_ids)
          ? normalizeKbIds(meeting.kb_ids)
          : [];
        const nextSelectedKbIds = hasAuthoritativeKbIds
          ? authoritativeKbIds
          : state.selectedKbIds;

        return {
          meetingId: resolvedId,
          hydratedMeetingId: resolvedId,
          meetingTitle: meeting?.title || state.meetingTitle,
          selectedKbIds: nextSelectedKbIds,
          kbScopeSyncedIds: hasAuthoritativeKbIds
            ? authoritativeKbIds
            : state.kbScopeSyncedIds,
          kbScopeInitialized: hasAuthoritativeKbIds ? true : state.kbScopeInitialized,
          meetingState: state.meetingState === 'idle' ? mappedState : state.meetingState,
          sourceMode: normalizedMode ?? state.sourceMode,
          isMock:
            typeof meeting?.is_mock === 'boolean'
              ? meeting.is_mock
              : normalizedMode === 'mock'
                ? true
                : state.isMock,
          elapsedMs:
            state.elapsedMs === 0 && typeof meeting?.duration_s === 'number'
              ? Math.max(0, Math.round(meeting.duration_s * 1000))
              : state.elapsedMs,
          utterances: mergedUtterances,
          segments: mergedSegments,
          qas: mergedQas,
          loadingHistory: false,
        };
      });
    } catch (err) {
      set({
        loadingHistory: false,
        hydratedMeetingId: targetMeetingId ?? get().meetingId ?? '__error__',
        lastError: formatError(err),
      });
    }
  },

  loadUtterances: async (apiClient, meetingId) => {
    set({ loadingHistory: true });
    try {
      const items = await apiClient.getMeetingUtterances(meetingId);
      set((state) => {
        const merged = sortAndDedupeUtterances([
          ...state.utterances.filter((u) => u.meeting_id === meetingId),
          ...items,
        ]);
        return {
          meetingId,
          utterances: merged,
          loadingHistory: false,
        };
      });
      return get().utterances;
    } catch (err) {
      set({
        loadingHistory: false,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  loadSegments: async (apiClient, meetingId) => {
    try {
      const items = await apiClient.getMeetingSegments(meetingId);
      set((state) => ({
        meetingId,
        segments: sortAndDedupeSegments([
          ...state.segments.filter((s) => s.meeting_id === meetingId),
          ...items,
        ]),
      }));
      return get().segments;
    } catch (err) {
      set({ lastError: formatError(err) });
      throw err;
    }
  },

  loadQas: async (apiClient, meetingId) => {
    try {
      const items = await apiClient.getMeetingQas(meetingId);
      set((state) => ({
        meetingId,
        qas: mergeAndDedupeQas([
          ...state.qas.filter((q) => q.meeting_id === meetingId),
          ...items,
        ]),
      }));
      return get().qas;
    } catch (err) {
      set({ lastError: formatError(err) });
      throw err;
    }
  },

  renameSpeaker: async (apiClient, speakerId, newName) => {
    const trimmed = newName.trim();
    if (!trimmed) {
      throw new Error('说话人名称不能为空');
    }
    set({ renamingSpeakerId: speakerId, lastError: null });
    try {
      const updated = await apiClient.renameSpeaker(speakerId, trimmed);
      const resolvedName = updated.name?.trim() || trimmed;
      set((state) => {
        const updatedUtterances = state.utterances.map((u) =>
          u.speaker_id === speakerId
            ? {
                ...u,
                speaker_name: resolvedName,
                speaker_color: updated.color ?? u.speaker_color,
              }
            : u,
        );
        const updatedSegments = state.segments.map((s) =>
          s.speaker_id === speakerId
            ? {
                ...s,
                speaker_name: resolvedName,
                speaker_color: updated.color ?? s.speaker_color,
              }
            : s,
        );
        const updatedPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
          {};
        for (const channel of ['loopback', 'mic'] as const) {
          const entry = state.partialsByChannel[channel];
          if (entry) {
            updatedPartials[channel] =
              entry.speaker_id === speakerId
                ? {
                    ...entry,
                    speaker_name: resolvedName,
                    speaker_color: updated.color ?? entry.speaker_color,
                  }
                : entry;
          }
        }
        return {
          utterances: updatedUtterances,
          segments: updatedSegments,
          partialsByChannel: updatedPartials,
          renamingSpeakerId: null,
        };
      });
      return updated;
    } catch (err) {
      set({
        renamingSpeakerId: null,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  reassignUtteranceSpeaker: async (apiClient, utteranceId, options) => {
    const state = get();
    const meetingId = state.meetingId;
    if (!meetingId) {
      throw new Error('当前没有进行中的会议，无法修改说话人');
    }
    const targetSpeakerId = options.targetSpeakerId?.trim();
    const newSpeakerName = options.newSpeakerName?.trim();
    if (Boolean(targetSpeakerId) === Boolean(newSpeakerName)) {
      throw new Error('请选择已有参会人或填写新的参会人名称');
    }
    set({ lastError: null });
    try {
      const updated = await apiClient.updateUtteranceSpeaker(meetingId, utteranceId, {
        ...(targetSpeakerId ? { target_speaker_id: targetSpeakerId } : {}),
        ...(newSpeakerName ? { new_speaker_name: newSpeakerName } : {}),
        rebind_voiceprint: Boolean(options.rebindVoiceprint),
      });
      set((curr) => ({
        utterances: curr.utterances.map((item) =>
          item.utterance_id === updated.utterance_id
            ? {
                ...item,
                speaker_id: updated.speaker_id,
                speaker_name: updated.speaker_name,
                speaker_color: updated.speaker_color,
                speaker_confidence: updated.speaker_confidence ?? 1,
                text: updated.text ?? item.text,
                start_ms: updated.start_ms ?? item.start_ms,
                end_ms: updated.end_ms ?? item.end_ms,
              }
            : item,
        ),
      }));
      return updated;
    } catch (err) {
      set({ lastError: formatError(err) });
      throw err;
    }
  },

  // M18-FE-002 / CCR-018：只读建议 → 用户确认 → 应用
  requestReclusterSuggestions: async (apiClient, meetingId) => {
    set({
      recluster: {
        ...createInitialRecluster(),
        status: 'loading',
      },
    });
    try {
      const response = await apiClient.suggestSpeakerRecluster(meetingId);
      const rawSuggestions = Array.isArray(response?.suggestions) ? response.suggestions : [];
      const suggestions = rawSuggestions.filter(isReclusterChange);
      set({
        recluster: {
          status: 'ready',
          suggestions,
          clusterCount: Number(response?.cluster_count ?? 0),
          utteranceCount: Number(response?.utterance_count ?? 0),
          error: null,
          appliedCount: null,
        },
      });
      return suggestions;
    } catch (err) {
      set({
        recluster: {
          ...createInitialRecluster(),
          status: 'error',
          error: formatReclusterError(err),
        },
      });
      throw err;
    }
  },

  applyReclusterSuggestions: async (apiClient, meetingId) => {
    const { recluster } = get();
    const assignments = buildReclusterAssignments(recluster.suggestions);
    if (assignments.length === 0) {
      throw new Error('当前没有需要应用的归属建议');
    }
    set({
      recluster: {
        ...recluster,
        status: 'applying',
        error: null,
      },
    });
    try {
      const response = await apiClient.applySpeakerRecluster(meetingId, assignments);
      const appliedCount = Number(response?.updated_count ?? assignments.length);
      // Applied: drop the diff immediately so it can never be applied twice
      set({
        recluster: {
          ...createInitialRecluster(),
          appliedCount,
        },
      });
      // Refresh transcript, derived segments (explanations) and QAs so the UI matches the backend
      try {
        await Promise.all([
          get().loadUtterances(apiClient, meetingId),
          get().loadSegments(apiClient, meetingId),
          get().loadQas(apiClient, meetingId),
        ]);
      } catch (refreshErr) {
        set({
          recluster: {
            ...createInitialRecluster(),
            appliedCount,
            status: 'error',
            error: `建议已应用，但刷新界面数据失败：${formatReclusterError(refreshErr)}`,
          },
        });
      }
      return response;
    } catch (err) {
      // Apply itself failed: keep the suggestion diff on screen so the user can retry or discard
      set({
        recluster: {
          ...get().recluster,
          status: 'error',
          error: formatReclusterError(err),
        },
      });
      throw err;
    }
  },

  discardReclusterSuggestions: () => {
    // Purely local: no request, no data change (CCR-018 §2.3)
    set({ recluster: createInitialRecluster() });
  },

  triggerExplainNow: async (apiClient, sendControl, payload) => {
    const meetingId = get().meetingId;
    set({ explainingNow: true, lastError: null });
    try {
      if (apiClient && meetingId && typeof apiClient.explainNow === 'function') {
        const res = await apiClient.explainNow(meetingId, payload);
        set({ explainingNow: false });
        return res;
      }
      if (sendControl) {
        sendControl('explain_now');
      }
      set({ explainingNow: false });
      return null;
    } catch (err) {
      set({
        explainingNow: false,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  regenerateSegment: async (apiClient, segmentId, verbosity) => {
    set((state) => {
      const target = state.segments.find((s) => s.segment_id === segmentId);
      const nextSnapshots = { ...state.regenerateSnapshots };
      // Keep the earliest snapshot on rapid re-clicks so the last usable explanation survives
      // even if the second attempt fails too (M17-FE-001).
      if (target && !nextSnapshots[segmentId]) {
        nextSnapshots[segmentId] = {
          explanation: target.explanation
            ? {
                ...target.explanation,
                sections: { ...target.explanation.sections },
                citations: [...target.explanation.citations],
              }
            : null,
          status: target.status,
        };
      }
      const nextRenderedAttempts = { ...state.renderedAttempts };
      delete nextRenderedAttempts[segmentId];

      return {
        regeneratingSegmentIds: { ...state.regeneratingSegmentIds, [segmentId]: true },
        regenerateSnapshots: nextSnapshots,
        regeneratePendingClear: { ...state.regeneratePendingClear, [segmentId]: true },
        renderedAttempts: nextRenderedAttempts,
        lastError: null,
        segments: state.segments.map((s) =>
          s.segment_id === segmentId
            ? {
                ...s,
                status: 'streaming',
                explanation: createEmptyExplanation(
                  segmentId,
                  verbosity ?? s.explanation?.verbosity ?? 'standard',
                  s.explanation?.is_mock ?? state.isMock,
                ),
              }
            : s,
        ),
      };
    });

    try {
      const res = await apiClient.regenerateSegment(
        segmentId,
        verbosity ? { verbosity } : undefined,
      );
      return res;
    } catch (err) {
      // The HTTP call failed, but the backend may still have accepted the regenerate (lost
      // response / timeout). Restore the previous explanation for display, yet keep the snapshot
      // and the "next delta clears first" capability so a late run is neither concatenated onto
      // the restored explanation nor lost when it fails (review M2).
      set((state) => {
        const nextMap = { ...state.regeneratingSegmentIds };
        delete nextMap[segmentId];
        const nextRenderedAttempts = { ...state.renderedAttempts };
        delete nextRenderedAttempts[segmentId];
        const message = formatError(err);
        return {
          regeneratingSegmentIds: nextMap,
          regeneratePendingClear: { ...state.regeneratePendingClear, [segmentId]: true },
          renderedAttempts: nextRenderedAttempts,
          lastError: message,
          segments: applySegmentFailure(
            state.segments,
            segmentId,
            message,
            state.regenerateSnapshots[segmentId],
            state.isMock,
          ),
        };
      });
      throw err;
    }
  },

  submitSegmentFeedback: async (apiClient, segmentId, feedback) => {
    set((state) => ({
      feedbackSubmittingIds: { ...state.feedbackSubmittingIds, [segmentId]: true },
      lastError: null,
    }));
    try {
      const res = await apiClient.submitSegmentFeedback(segmentId, feedback);
      set((state) => {
        const nextMap = { ...state.feedbackSubmittingIds };
        delete nextMap[segmentId];
        return {
          feedbackSubmittingIds: nextMap,
          segments: state.segments.map((s) =>
            s.segment_id === segmentId && s.explanation
              ? {
                  ...s,
                  explanation: {
                    ...s.explanation,
                    feedback: res.feedback,
                  },
                }
              : s,
          ),
        };
      });
      return res;
    } catch (err) {
      set((state) => {
        const nextMap = { ...state.feedbackSubmittingIds };
        delete nextMap[segmentId];
        return {
          feedbackSubmittingIds: nextMap,
          lastError: formatError(err),
        };
      });
      throw err;
    }
  },

  askQuestion: async (apiClient, questionOverride, options) => {
    const state = get();
    const questionText = (questionOverride ?? state.askDraft.question).trim();
    if (!questionText) {
      throw new Error('追问内容不能为空');
    }
    const targetMeetingId = state.meetingId;
    if (!targetMeetingId) {
      throw new Error('当前没有进行中或已加载的会议，无法发起追问');
    }

    const selectedText =
      options?.selectedText !== undefined
        ? options.selectedText
        : state.askDraft.selectedText;
    const segmentId =
      options?.segmentId !== undefined ? options.segmentId : state.askDraft.segmentId;

    set({
      askingQuestion: true,
      rightDrawerTab: 'ask',
      lastError: null,
    });

    try {
      const res = await apiClient.askMeetingQuestion(targetMeetingId, {
        question: questionText,
        ...(selectedText ? { selected_text: selectedText } : {}),
        ...(segmentId ? { segment_id: segmentId } : {}),
      });

      set((curr) => {
        const existingIdx = curr.qas.findIndex((q) => q.ask_id === res.ask_id);
        let nextQas: MeetingQaItem[];
        if (existingIdx < 0) {
          const item: MeetingQaItem = {
            ask_id: res.ask_id,
            meeting_id: res.meeting_id || targetMeetingId,
            segment_id: res.segment_id ?? segmentId ?? null,
            selected_text: res.selected_text ?? selectedText ?? null,
            question: res.question || questionText,
            answer_md: '',
            citations: [],
            is_mock: Boolean(res.is_mock),
            status: res.status ?? 'streaming',
          };
          nextQas = [...curr.qas, item];
        } else {
          const prev = curr.qas[existingIdx];
          nextQas = [...curr.qas];
          nextQas[existingIdx] = {
            ...prev,
            question: res.question || questionText,
            segment_id: res.segment_id ?? segmentId ?? prev.segment_id,
            selected_text: res.selected_text ?? selectedText ?? prev.selected_text,
            is_mock: Boolean(res.is_mock) || prev.is_mock,
          };
        }

        return {
          askingQuestion: false,
          qas: nextQas,
          askDraft: createInitialAskDraft(),
          isMock: res.is_mock === true ? true : curr.isMock,
        };
      });

      return res;
    } catch (err) {
      set({
        askingQuestion: false,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  openCitationPreview: async (apiClient, citation) => {
    set((state) => ({
      rightDrawerTab: 'preview',
      rightPreview: {
        loading: true,
        docId: citation.doc_id,
        highlightChunkId: citation.chunk_id,
        data:
          state.rightPreview.docId === citation.doc_id
            ? state.rightPreview.data
            : null,
        error: null,
      },
    }));

    try {
      const fetchDoc =
        typeof apiClient.getDocumentDetail === 'function'
          ? (id: string) => apiClient.getDocumentDetail(id)
          : (id: string) => apiClient.getKbDocumentPreview(id);

      const data = await fetchDoc(citation.doc_id);
      set((state) => ({
        rightPreview: {
          ...state.rightPreview,
          loading: false,
          docId: citation.doc_id,
          highlightChunkId: citation.chunk_id,
          data,
          error: null,
        },
      }));
      return data;
    } catch (err) {
      const message = formatError(err);
      set((state) => ({
        rightPreview: {
          ...state.rightPreview,
          loading: false,
          error: message,
        },
      }));
      return null;
    }
  },

  closeCitationPreview: () =>
    set({
      rightDrawerTab: 'ask',
      rightPreview: createInitialRightPreview(),
    }),

  requestStartListening: (sendControl, options) => {
    const state = get();
    if (!state.privacyConsentAccepted) {
      set({
        privacyModalOpen: true,
        pendingStartOptions: options ?? null,
      });
      return false;
    }

    const startPayload = buildStartOptions(state, options);
    const actualKbIds = normalizeKbIds(startPayload.kb_ids ?? []);
    set({ lastError: null, pendingStartKbIds: actualKbIds });
    sendControl('start', startPayload);
    return true;
  },

  confirmPrivacyConsent: (sendControl) => {
    const state = get();
    const startPayload = buildStartOptions(state, state.pendingStartOptions);
    const actualKbIds = normalizeKbIds(startPayload.kb_ids ?? []);
    set({
      privacyConsentAccepted: true,
      privacyModalOpen: false,
      pendingStartOptions: null,
      pendingStartKbIds: actualKbIds,
      lastError: null,
    });
    sendControl('start', startPayload);
  },

  cancelPrivacyConsent: () => {
    set({
      privacyModalOpen: false,
      pendingStartOptions: null,
      pendingStartKbIds: null,
    });
  },

  toggleMic: (sendControl) => {
    const state = get();
    const nextEnabled = !state.micEnabled;
    set({ micEnabled: nextEnabled, lastError: null });
    if (sendControl && state.meetingState !== 'idle') {
      sendControl('toggle_mic', { mic_enabled: nextEnabled });
    }
  },

  startReplay: async (apiClient, file, options) => {
    const validation = validateReplayFile(file);
    if (!validation.valid) {
      const err = new ApiClientError(
        validation.message ?? '不支持的文件格式',
        400,
        validation.code ?? 'UNSUPPORTED_AUDIO_FORMAT',
      );
      set({ replayError: formatError(err), replayNotice: null });
      throw err;
    }

    set({ replaying: true, replayError: null, replayNotice: null, lastError: null });
    try {
      const response = await apiClient.startReplayMeeting(file, options);
      const resolvedTitle = options?.meetingTitle?.trim() || file.name;
      set((state) => {
        const switched = state.meetingId !== response.meeting_id;
        return {
          replaying: false,
          meetingId: response.meeting_id,
          hydratedMeetingId: response.meeting_id,
          meetingTitle: resolvedTitle,
          sourceMode: normalizeSourceMode(response.source_mode) ?? 'replay',
          isMock: response.is_mock,
          elapsedMs: switched ? 0 : state.elapsedMs,
          partialsByChannel: switched ? {} : state.partialsByChannel,
          utterances: switched ? [] : state.utterances,
          segments: switched ? [] : state.segments,
          qas: switched ? [] : state.qas,
          replayNotice: `模拟回放已启动（${response.meeting_id}，共 ${response.frame_count} 帧，预计 ${formatDurationMs(response.duration_ms)}）`,
        };
      });
      return response;
    } catch (err) {
      set({
        replaying: false,
        replayError: formatError(err),
      });
      throw err;
    }
  },
}));
