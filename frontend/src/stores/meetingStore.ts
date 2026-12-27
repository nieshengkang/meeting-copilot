import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import type { SendControlOptions } from '../services/wsClient';
import {
  applySegmentFailure,
  buildExplanationMarkdown,
  clampAudioLevel,
  cloneExplanation,
  createEmptyExplanation,
  formatDurationMs,
  hasCompletedExplanation,
  mergeAndDedupeQas,
  matchesCitation,
  safeRagMessage,
  normalizeAttempt,
  sortAndDedupeSegments,
  sortAndDedupeUtterances,
  validateReplayFile,
  type RegenerateSnapshot,
  type ReplayFileValidationResult,
} from './meetingStoreHelpers';
import {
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

export {
  buildExplanationMarkdown,
  clampAudioLevel,
  createEmptyExplanation,
  formatDurationMs,
  mergeAndDedupeQas,
  normalizeAttempt,
  sortAndDedupeSegments,
  sortAndDedupeUtterances,
  validateReplayFile,
  type RegenerateSnapshot,
  type ReplayFileValidationResult,
};

export const LAST_KB_SCOPE_STORAGE_KEY = 'mc.meeting.lastKbScope';
export const BOOKMARKED_SEGMENTS_STORAGE_KEY = 'mc.meeting.bookmarkedSegments';

/**
 * M21-FE-001: 非主窗口入口的“开始实时监听”意图转交通道。
 * 只携带一次性启动意图（不携带同意状态，不写同意），主窗口收到后统一走既有
 * requestStartListening 同意门。无新增 IPC；使用同源 localStorage 的 storage
 * 事件（与既有书签跨窗口同步同一机制）。
 */
export const START_INTENT_STORAGE_KEY = 'mc.meeting.startIntent';
export const START_INTENT_ACK_STORAGE_KEY = 'mc.meeting.startIntentAck';
export const START_INTENT_TTL_MS = 5000;

export type StartEntrySource = 'main' | 'floating' | 'tray' | 'shortcut';

export interface StartIntentRecord {
  id: string;
  source: StartEntrySource;
  issuedAt: number;
}

export interface StartIntentAck {
  id: string;
  handled: boolean;
  reason: string | null;
}

export function issueStartIntent(source: StartEntrySource): StartIntentRecord | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return null;
    }
    const record: StartIntentRecord = {
      id: `start-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
      source,
      issuedAt: Date.now(),
    };
    window.localStorage.setItem(START_INTENT_STORAGE_KEY, JSON.stringify(record));
    return record;
  } catch {
    return null;
  }
}

export function readStartIntent(raw: string | null): StartIntentRecord | null {
  try {
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return null;
    }
    const candidate = parsed as Partial<StartIntentRecord>;
    const sources: StartEntrySource[] = ['main', 'floating', 'tray', 'shortcut'];
    if (typeof candidate.id !== 'string' || candidate.id.length === 0) {
      return null;
    }
    if (!candidate.source || !sources.includes(candidate.source)) {
      return null;
    }
    if (typeof candidate.issuedAt !== 'number' || !Number.isFinite(candidate.issuedAt)) {
      return null;
    }
    const age = Date.now() - candidate.issuedAt;
    if (age < 0 || age > START_INTENT_TTL_MS) {
      return null;
    }
    return {
      id: candidate.id,
      source: candidate.source,
      issuedAt: candidate.issuedAt,
    };
  } catch {
    return null;
  }
}

export function clearStartIntent(): void {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.removeItem(START_INTENT_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors
  }
}

export function writeStartIntentAck(ack: StartIntentAck): void {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(START_INTENT_ACK_STORAGE_KEY, JSON.stringify(ack));
    }
  } catch {
    // Ignore storage quota/sandbox errors
  }
}

export function readStartIntentAck(): StartIntentAck | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return null;
    }
    const raw = window.localStorage.getItem(START_INTENT_ACK_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return null;
    }
    const candidate = parsed as Partial<StartIntentAck>;
    if (typeof candidate.id !== 'string' || typeof candidate.handled !== 'boolean') {
      return null;
    }
    return {
      id: candidate.id,
      handled: candidate.handled,
      reason: typeof candidate.reason === 'string' ? candidate.reason : null,
    };
  } catch {
    return null;
  }
}

export interface BackgroundSummaryState {
  status: 'idle' | 'generating' | 'done' | 'error';
  meetingId: string | null;
  meetingTitle: string;
  error: string | null;
}

/**
 * M21-INT-001：结束协调流程（前端本地状态，非 Contract 状态/事件）。
 * 确认结束 → stopping（已发 stop）→ verifying（收到 idle，按会议 ID 核验 ended）
 * → generating（按会议 ID 生成纪要）→ done / error。
 * 一次流程只锁一个目标会议与一个自动生成选项（确认时快照）。
 */
export type StopFlowPhase = 'idle' | 'stopping' | 'verifying' | 'generating' | 'done' | 'error';

export interface StopFlowState {
  phase: StopFlowPhase;
  flowId: number;
  meetingId: string | null;
  meetingTitle: string;
  autoGenerateSummary: boolean;
  error: string | null;
}

export function createInitialStopFlow(): StopFlowState {
  return {
    phase: 'idle',
    flowId: 0,
    meetingId: null,
    meetingTitle: '',
    autoGenerateSummary: true,
    error: null,
  };
}

export const STOP_FLOW_CLAIM_STORAGE_KEY = 'mc.meeting.stopFlowClaim';
export const STOP_FLOW_CLAIM_TTL_MS = 30_000;
/** 内部兜底等待上限（工程实现值，不是 D1 的「末句确认超时预算」契约值）。 */
export const STOP_END_CONFIRM_TIMEOUT_MS = 25_000;

/**
 * R7: Error codes emitted by `ws_events.py` when `handle_control('start', ...)` fails
 * without a trailing `status` event. Late unrelated errors (explain/ask/segment) must
 * NOT unlock an in-flight start request.
 */
const START_CONTROL_ERROR_CODES = new Set<string>([
  'AUDIO_DEVICE_UNAVAILABLE',
  'REAL_CAPTURE_DISABLED',
  'PROVIDER_NOT_CONFIGURED',
  'PROVIDER_AUTH_FAILED',
  'PROVIDER_TIMEOUT',
  'PROVIDER_UNREACHABLE',
  'NETWORK_DNS_FAILED',
  'NETWORK_PROXY_FAILED',
  'NETWORK_TLS_FAILED',
  'VALIDATION_ERROR',
  'MEETING_ALREADY_ACTIVE',
  'INVALID_STATE_TRANSITION',
  'INTERNAL_ERROR',
]);

interface StopFlowClaimEntry {
  id: string;
  issuedAt: number;
}

interface StopFlowClaimRecord {
  id: string;
  meetingId: string;
  issuedAt: number;
}

function readStopFlowClaims(): Record<string, StopFlowClaimEntry> {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return {};
    }
    const raw = window.localStorage.getItem(STOP_FLOW_CLAIM_STORAGE_KEY);
    if (!raw) {
      return {};
    }
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return {};
    }
    const now = Date.now();
    // Backwards-compatible with legacy single-object format `{ id, meetingId, issuedAt }`.
    const legacy = parsed as Partial<StopFlowClaimRecord>;
    if (
      typeof legacy.id === 'string' &&
      typeof legacy.meetingId === 'string' &&
      typeof legacy.issuedAt === 'number'
    ) {
      return now - legacy.issuedAt < STOP_FLOW_CLAIM_TTL_MS
        ? { [legacy.meetingId]: { id: legacy.id, issuedAt: legacy.issuedAt } }
        : {};
    }
    const wrapper = parsed as { claims?: Record<string, Partial<StopFlowClaimEntry>> };
    const out: Record<string, StopFlowClaimEntry> = {};
    if (wrapper.claims && typeof wrapper.claims === 'object') {
      for (const [mId, entry] of Object.entries(wrapper.claims)) {
        if (
          entry &&
          typeof entry.id === 'string' &&
          typeof entry.issuedAt === 'number' &&
          now - entry.issuedAt < STOP_FLOW_CLAIM_TTL_MS
        ) {
          out[mId] = { id: entry.id, issuedAt: entry.issuedAt };
        }
      }
    }
    return out;
  } catch {
    return {};
  }
}

/** 同源双窗口并发时按会议 ID 领取停会锁：A 会议的锁不阻塞 B 会议结束（R2）。 */
function claimStopFlow(meetingId: string): string | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return `local-${Date.now()}`;
    }
    const claims = readStopFlowClaims();
    if (claims[meetingId]) {
      return null;
    }
    const id = `stop-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    claims[meetingId] = { id, issuedAt: Date.now() };
    window.localStorage.setItem(STOP_FLOW_CLAIM_STORAGE_KEY, JSON.stringify({ claims }));
    return id;
  } catch {
    return `local-${Date.now()}`;
  }
}

function releaseStopFlowClaim(claimId: string | null, meetingId?: string | null): void {
  try {
    if (claimId === null || typeof window === 'undefined' || !window.localStorage) {
      return;
    }
    const claims = readStopFlowClaims();
    let changed = false;
    if (meetingId && claims[meetingId]?.id === claimId) {
      delete claims[meetingId];
      changed = true;
    } else {
      for (const [mId, entry] of Object.entries(claims)) {
        if (entry.id === claimId) {
          delete claims[mId];
          changed = true;
        }
      }
    }
    if (!changed) {
      return;
    }
    if (Object.keys(claims).length === 0) {
      window.localStorage.removeItem(STOP_FLOW_CLAIM_STORAGE_KEY);
    } else {
      window.localStorage.setItem(STOP_FLOW_CLAIM_STORAGE_KEY, JSON.stringify({ claims }));
    }
  } catch {
    // Ignore storage errors
  }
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

export interface RightPreviewState {
  /** Local display intent, unchanged when loading completes. */
  openSeq?: number;
  loading: boolean;
  docId: string | null;
  highlightChunkId: string | null;
  data: KbDocumentPreviewResponse | null;
  error: string | null;
}

export interface AskDraftState {
  owner?: { meetingId: string | null; epoch: number };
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

/**
 * M21-FE-004: WebSocket 重连后的 REST 补拉状态（本地 UI 状态，非 Contract 状态/事件）。
 * phase: idle → pending（连接成功、等 status）→ syncing → done | error（可见可重试）。
 * outcome: active 同一会议仍进行 / ended 离线期间已结束 / no_activity 无活动 / recent_history 最近历史。
 */
export type ReconnectSyncPhase = 'idle' | 'pending' | 'syncing' | 'done' | 'error';
export type ReconnectSyncOutcome = 'active' | 'ended' | 'no_activity' | 'recent_history' | null;

/** R1-01: getCurrentMeeting 失败时保留的重试上下文，允许 null 时重走目标解析。 */
export interface ReconnectRetryContext {
  statusState: MeetingState;
  statusMeetingId: string | null;
  previousMeetingId: string | null;
  previousMeetingState: MeetingState;
}

export interface ReconnectSyncState {
  generation: number;
  phase: ReconnectSyncPhase;
  meetingId: string | null;
  outcome: ReconnectSyncOutcome;
  error: string | null;
  retryContext?: ReconnectRetryContext | null;
}

export function createInitialReconnectSync(): ReconnectSyncState {
  return {
    generation: 0,
    phase: 'idle',
    meetingId: null,
    outcome: null,
    error: null,
    retryContext: null,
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

export interface StopConfirmation {
  surface: 'main' | 'floating';
  meetingId: string;
  meetingEpoch: number;
}

export interface MeetingStoreState {
  meetingId: string | null;
  hydratedMeetingId: string | null;
  /** M21-FE-003: 由 WS 权威 status 建立的当前活动会议 id；idle 时为 null。 */
  activeMeetingId: string | null;
  /** M21-FE-003: 会议上下文代次；切会 / 回 idle 时递增，异步续写前与对象一起核对。 */
  meetingEpoch: number;
  /** M21-FE-003: 历史加载请求代次；同会重复加载只允许最新一代落盘。 */
  historyLoadSeq: number;
  /** M21-FE-004: 最近一次成功建立的连接代次（onopen 递增；只接受最新代次）。 */
  connectionGeneration: number;
  /** An open socket alone does not identify the meeting that a stop command would affect. */
  awaitingSessionStatus: boolean;
  /** M21-FE-004: 重连后 REST 补拉状态（界面可见、失败可重试）。 */
  reconnectSync: ReconnectSyncState;
  meetingTitle: string;
  /** 下场会议的显式输入，不能从回读的会议标题推导。 */
  startTitleDraft: string;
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
  /** M21-FE-001: start dispatched and awaiting backend status; blocks duplicate start. */
  startRequestPending: boolean;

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
  /** M21-INT-001: end-of-meeting coordination state (local only, not a contract state). */
  stopFlow: StopFlowState;
  /** Capture the owner at the time of the request, including tray requests. */
  stopConfirmation: StopConfirmation | null;

  // M18-FE-002 speaker recluster suggestion diff (read-only until the user accepts)
  recluster: ReclusterState;

  lastError: string | null;

  reset: () => void;
  forgetDeletedMeeting: (id: string) => void;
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
  /** M21-INT-001: 结束确认统一入口（主窗/悬浮窗共用）。锁目标会议与自动生成选项并只发一次 stop。 */
  confirmStopMeeting: (
    sendControl: SendControlFn,
    apiClient?: LocalCoreApiClient | null,
    options?: { autoGenerateSummary?: boolean },
  ) => boolean;
  /** M21-INT-001: 收到 status=idle 后按会议 ID 核验 ended → 按会议 ID 生成一次。 */
  continueStopFlowAfterIdle: () => Promise<void>;
  /** M21-INT-001: 托盘/全局入口 → 主窗打开同一个结束确认框（不跳过确认）。 */
  requestStopMeetingConfirmation: (surface?: StopConfirmation['surface']) => void;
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
  /** M21-FE-004: 连接成功回调（connectionStore 在 onConnectionOpened 时调用）。 */
  handleConnectionOpened: (generation: number) => void;
  /** R7: 连接断开回调（释放未确认的 start 锁，允许重连后直接重试）。 */
  handleConnectionLost: () => void;
  /** M21-FE-004: 重连 status 到达后，校验当前会议并 REST 补拉转写/分段/问答。 */
  reconcileAfterReconnect: (
    payload: WsStatusPayload,
    apiClient: LocalCoreApiClient,
    previous?: { meetingId: string | null; meetingState: MeetingState },
  ) => Promise<void>;
  /** M21-FE-004: 补拉失败后的手动重试（只重做 REST 读，不重放任何写命令）。 */
  retryReconnectSync: (apiClient: LocalCoreApiClient) => Promise<void>;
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
    citation: PreviewSource,
    origin?: 'overlay',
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
  activeMeetingId: null as string | null,
  meetingEpoch: 0,
  historyLoadSeq: 0,
  connectionGeneration: 0,
  awaitingSessionStatus: false,
  reconnectSync: createInitialReconnectSync(),
  meetingTitle: '',
  startTitleDraft: '',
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
  startRequestPending: false,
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
  stopFlow: createInitialStopFlow(),
  stopConfirmation: null as StopConfirmation | null,
  recluster: createInitialRecluster(),
  lastError: null as string | null,
};

function buildStartOptions(
  state: MeetingStoreState,
  override?: SendControlOptions | null,
): SendControlOptions {
  const title = (override?.meeting_title ?? state.startTitleDraft).trim();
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

/**
 * M21-FE-003: 迟到事件所属会议是否已不属于当前会话（跨会串入）。
 * 当前会话锚点优先用 activeMeetingId（只由 handleStatusEvent 的权威 status 建立），
 * 再回退 meetingId（兼容直接 setState 的既有测试）。尚无上下文时保留旧行为。
 */
function isStaleMeetingEvent(
  state: Pick<MeetingStoreState, 'activeMeetingId' | 'meetingId' | 'hydratedMeetingId'>,
  meetingId?: string | null,
): boolean {
  if (!meetingId) {
    return false;
  }
  const anchor = state.activeMeetingId ?? state.meetingId;
  return anchor ? meetingId !== anchor : state.hydratedMeetingId === '__idle_checked__';
}

type PreviewSource = Pick<CitationItem, 'doc_id' | 'chunk_id'> &
  Partial<Pick<CitationItem, 'kb_id' | 'version'>> &
  { meeting_id?: string; ask_id?: string; segment_id?: string };

function hasOriginalCitation(state: MeetingStoreState, source: PreviewSource): boolean {
  if (!source.meeting_id || source.meeting_id !== state.meetingId) return false;
  const { segment_id, ask_id } = source;
  const fromCard = typeof segment_id === 'string' && segment_id !== '' && ask_id === undefined;
  const fromAsk = typeof ask_id === 'string' && ask_id !== '' && segment_id === undefined;
  if (!fromCard && !fromAsk) return false;
  const stored = fromCard
    ? state.segments.find(s => s.meeting_id === source.meeting_id && s.segment_id === segment_id)?.explanation?.citations
    : state.qas.find(q => q.meeting_id === source.meeting_id && q.ask_id === ask_id && q.status === 'done')?.citations;
  return Boolean(stored?.some(c => c.doc_id === source.doc_id && c.chunk_id === source.chunk_id &&
    c.version === source.version && c.kb_id === source.kb_id));
}

/** Authoritative snapshots replace a whole result, including empty fields.
 * Track row identity at fetch start so a late GET cannot undo a newer WS run. */
export function mergeReconnectSegments(
  existing: MeetingSegment[],
  snapshot: MeetingSegment[],
  meetingId: string,
  atRequest: MeetingSegment[] = existing,
): MeetingSegment[] {
  const before = new Map(atRequest.map((seg) => [seg.segment_id, seg]));
  const byId = new Map(existing.filter((s) => s.meeting_id === meetingId).map((s) => [s.segment_id, s]));
  for (const raw of snapshot) {
    if (raw.meeting_id && raw.meeting_id !== meetingId) continue;
    const current = byId.get(raw.segment_id);
    if (current && current !== before.get(raw.segment_id)) continue;
    if (current?.is_merged && raw.status === 'pending' &&
        (!raw.is_merged || (raw.utterance_ids?.length ?? 0) < (current.utterance_ids?.length ?? 0))) continue;
    const terminal = raw.status === 'done' || raw.status === 'failed';
    if (current && !terminal && (current.explanation || current.status !== 'pending')) continue;
    if (current?.status === 'done' && raw.status === 'failed') continue;
    const explanation = raw.explanation && {
      ...raw.explanation, liveCitationPolicy: undefined,
      error_message: safeRagMessage(raw.explanation.error_message),
      ...(raw.status === 'failed'
        ? { sections: { talk: '', logic: '', questions: '', relation: '' }, citations: [], content_md: '' }
        : {}),
    };
    byId.set(raw.segment_id, { ...raw, meeting_id: meetingId, explanation });
  }
  return sortAndDedupeSegments([...byId.values()]);
}

export function mergeReconnectQas(
  existing: MeetingQaItem[],
  snapshot: MeetingQaItem[],
  meetingId: string,
  atRequest: MeetingQaItem[] = existing,
): MeetingQaItem[] {
  const before = new Map(atRequest.map((qa) => [qa.ask_id, qa]));
  const byId = new Map(existing.filter((q) => q.meeting_id === meetingId).map((q) => [q.ask_id, q]));
  for (const raw of snapshot) {
    if (raw.meeting_id && raw.meeting_id !== meetingId) continue;
    const current = byId.get(raw.ask_id);
    if (current && current.status !== 'streaming' &&
        (current !== before.get(raw.ask_id) || current.status !== raw.status)) continue;
    if (current && raw.status === 'streaming') continue;
    byId.set(raw.ask_id, {
      ...raw, meeting_id: meetingId, liveCitationPolicy: undefined,
      error_message: safeRagMessage(raw.error_message),
      ...(raw.status === 'done' ? {} : { answer_md: '', citations: [] }),
    });
  }
  return [...byId.values()];
}

/** A terminal GET can be the only completion observed after a disconnect. */
function applySegmentSnapshot(state: MeetingStoreState, segments: MeetingSegment[]) {
  const regeneratingSegmentIds = { ...state.regeneratingSegmentIds };
  const regenerateSnapshots = { ...state.regenerateSnapshots };
  const regeneratePendingClear = { ...state.regeneratePendingClear };
  const renderedAttempts = { ...state.renderedAttempts };
  for (const seg of segments) {
    if (seg.status !== 'done' && seg.status !== 'failed') continue;
    delete regeneratingSegmentIds[seg.segment_id];
    delete regenerateSnapshots[seg.segment_id];
    delete regeneratePendingClear[seg.segment_id];
    delete renderedAttempts[seg.segment_id];
  }
  return { segments, regeneratingSegmentIds, regenerateSnapshots, regeneratePendingClear, renderedAttempts };
}

function clearLiveCitationPolicy(state: MeetingStoreState): Partial<MeetingStoreState> {
  return {
    segments: state.segments.map((seg) => seg.explanation?.liveCitationPolicy
      ? { ...seg, explanation: { ...seg.explanation, liveCitationPolicy: undefined } }
      : seg),
    qas: state.qas.map((qa) => qa.liveCitationPolicy ? { ...qa, liveCitationPolicy: undefined } : qa),
    regenerateSnapshots: Object.fromEntries(Object.entries(state.regenerateSnapshots).map(
      ([id, prior]) => [id, { ...prior, explanation: prior.explanation &&
        { ...prior.explanation, liveCitationPolicy: undefined } }],
    )),
  };
}

/** M21-FE-004: 按 utterance_id 合并 REST 快照（并集去重）。 */
export function mergeReconnectUtterances(
  existing: MeetingUtterance[],
  snapshot: MeetingUtterance[],
  meetingId: string,
): MeetingUtterance[] {
  const byId = new Map<string, MeetingUtterance>();
  for (const item of existing) {
    if (item.meeting_id === meetingId) {
      byId.set(item.utterance_id, item);
    }
  }
  for (const raw of snapshot) {
    const incoming = raw.meeting_id ? raw : { ...raw, meeting_id: meetingId };
    if (incoming.meeting_id !== meetingId) continue;
    const current = byId.get(incoming.utterance_id);
    if (!current) {
      byId.set(incoming.utterance_id, incoming);
      continue;
    }
    // R1-05: 旧快照的短 text 不得覆盖当前更长的 text；当前非空字段优先保留。
    const longerText =
      (incoming.text?.length ?? 0) > (current.text?.length ?? 0)
        ? incoming.text
        : current.text;
    byId.set(incoming.utterance_id, {
      ...current,
      ...incoming,
      text: longerText || current.text || incoming.text,
      speaker_id: incoming.speaker_id || current.speaker_id,
      speaker_name: incoming.speaker_name || current.speaker_name,
      speaker_color: incoming.speaker_color || current.speaker_color,
      channel: incoming.channel || current.channel,
      start_ms: incoming.start_ms ?? current.start_ms,
      end_ms: incoming.end_ms ?? current.end_ms,
      speaker_confidence: incoming.speaker_confidence ?? current.speaker_confidence,
      is_mock: incoming.is_mock ?? current.is_mock,
    });
  }
  return sortAndDedupeUtterances(Array.from(byId.values()));
}

/** R1-02: 重试前/后复核目标会议仍是当前会议（照抄 reconcile 的 active/ended/recent 三条 outcome 守卫）。 */
function isReconnectTargetCurrent(
  state: Pick<MeetingStoreState, 'activeMeetingId' | 'meetingId' | 'hydratedMeetingId'>,
  meetingId: string,
  outcome: ReconnectSyncOutcome,
): boolean {
  if (outcome === 'active') return state.activeMeetingId === meetingId;
  if (outcome === 'ended') return state.hydratedMeetingId === meetingId;
  if (outcome === 'recent_history') return state.meetingId === meetingId;
  return false;
}

/**
 * M21-FE-003: 进入新会时按会议隔离的会话态（转写 / partial / 分段 / attempt / 问答 / 抽屉 / 加载）。
 * 跨会偏好不在其中：selectedKbIds / bookmarkedSegmentIds / backgroundSummary 保持。
 */
function createMeetingViewReset(): Partial<MeetingStoreState> {
  return {
    stopConfirmation: null,
    // R1-02: 进入新会话即清掉上一会的重连补拉状态（其 meetingId/outcome 不再属于当前会议）。
    reconnectSync: createInitialReconnectSync(),
    utterances: [],
    partialsByChannel: {},
    segments: [],
    qas: [],
    renderedAttempts: {},
    regenerateSnapshots: {},
    regeneratePendingClear: {},
    regeneratingSegmentIds: {},
    feedbackSubmittingIds: {},
    askDraft: createInitialAskDraft(),
    rightDrawerTab: 'ask',
    rightPreview: createInitialRightPreview(),
    recluster: createInitialRecluster(),
    renamingSpeakerId: null,
    explainingNow: false,
    askingQuestion: false,
    silenceWarning: false,
    loadingHistory: true,
    audioLevels: { loopback: 0, mic: 0 },
    asrStatus: { loopback: 'idle', mic: 'idle' },
    elapsedMs: 0,
    lastStatusAtMs: null,
    lastError: null,
  };
}

/**
 * 会议结束流程完成后重置实时会议页展示态为默认初始页。
 * - `hydratedMeetingId` 设为 `'__idle_checked__'`，避免 MeetingPage / FloatingOverlayView
 *   与重连补拉因后端 `GET /api/v1/meetings/current` 回退最近结束会议而重新拉回旧内容；
 * - 递增 `meetingEpoch`，让上一场的迟到异步响应失效；
 * - 保留 `backgroundSummary`、`selectedKbIds`、`bookmarkedSegmentIds`、`micEnabled`、`privacyConsentAccepted`。
 */
function createEndedMeetingViewReset(currentEpoch: number): Partial<MeetingStoreState> {
  return {
    ...createMeetingViewReset(),
    meetingId: null,
    hydratedMeetingId: '__idle_checked__',
    meetingTitle: '',
    meetingEpoch: currentEpoch + 1,
    sourceMode: null,
    isMock: false,
    loadingHistory: false,
  };
}

// M21-INT-001 / R2: per-flow runtime map so meeting A's summary never clobbers B's stop claim/client.
let stopFlowSeq = 0;
let stopFlowTimer: ReturnType<typeof setTimeout> | null = null;
const stopFlowRuntimes = new Map<
  number,
  {
    apiClient: LocalCoreApiClient | null;
    claimId: string | null;
    meetingId: string | null;
  }
>();

function clearStopFlowTimer(): void {
  if (stopFlowTimer !== null) {
    clearTimeout(stopFlowTimer);
    stopFlowTimer = null;
  }
}

export function resetStopFlowRuntime(): void {
  clearStopFlowTimer();
  stopFlowRuntimes.clear();
  stopFlowSeq = 0;
}

async function lookupMeetingEndedById(
  apiClient: LocalCoreApiClient,
  meetingId: string,
): Promise<boolean> {
  try {
    if (typeof apiClient.listMeetings === 'function') {
      let offset = 0;
      for (let page = 0; page < 5; page += 1) {
        const res = await apiClient.listMeetings({ limit: 200, offset });
        const items = Array.isArray(res?.items) ? res.items : [];
        const hit = items.find((item) => item.id === meetingId);
        if (hit) {
          return hit.status === 'ended';
        }
        if (items.length === 0 || offset + items.length >= Number(res?.total ?? 0)) {
          break;
        }
        offset += items.length;
      }
    }
  } catch {
    // fall through to getCurrentMeeting
  }
  try {
    if (typeof apiClient.getCurrentMeeting === 'function') {
      const current = await apiClient.getCurrentMeeting();
      const meeting = current?.meeting;
      if (meeting && meeting.id === meetingId) {
        return meeting.status === 'ended';
      }
    }
  } catch {
    // unknown
  }
  return false;
}

/** 按会议 ID 核验 ended（不是只看任意 idle）：最多复核 3 次。 */
async function verifyMeetingEndedById(
  apiClient: LocalCoreApiClient,
  meetingId: string,
): Promise<boolean> {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    if (await lookupMeetingEndedById(apiClient, meetingId)) {
      return true;
    }
    if (attempt < 2) {
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }
  return false;
}

export const useMeetingStore = create<MeetingStoreState>((set, get) => ({
  ...INITIAL_STATE,

  forgetDeletedMeeting: (id) => set((state) => {
    if (id !== state.meetingId && id !== state.hydratedMeetingId) return state;
    return { ...createEndedMeetingViewReset(state.meetingEpoch), activeMeetingId: null };
  }),

  reset: () => {
    resetStopFlowRuntime();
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
    });
  },

  setMeetingTitle: (title) => set((state) =>
    state.meetingState === 'idle' ? { startTitleDraft: title } : state),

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

  confirmStopMeeting: (sendControl, apiClient = null, options) => {
    const state = get();
    if (state.meetingState === 'idle' || state.awaitingSessionStatus) {
      return false;
    }
    const targetMeetingId = state.activeMeetingId ?? state.meetingId ?? null;
    // R2: dedupe stop ONLY for the same target meeting; meeting A generating its summary
    // must never block stopping meeting B.
    const sameMeetingFlow = state.stopFlow.meetingId === targetMeetingId;
    if (
      sameMeetingFlow &&
      (state.stopFlow.phase === 'stopping' ||
        state.stopFlow.phase === 'verifying' ||
        state.stopFlow.phase === 'generating')
    ) {
      return false; // 双击 / 重复确认：同一会议同一次结束只允许一个流程
    }
    let claimId: string | null = null;
    if (targetMeetingId) {
      claimId = claimStopFlow(targetMeetingId);
      if (claimId === null) {
        return false; // 另一个窗口已经领取同会议 stop 流程
      }
    }
    clearStopFlowTimer();
    // F5: If replacing a previous stopping/verifying flow, clean up its runtime and claim.
    const prevFlow = state.stopFlow;
    if (prevFlow.flowId !== 0 && prevFlow.meetingId !== targetMeetingId) {
      const prevRuntime = stopFlowRuntimes.get(prevFlow.flowId);
      if (prevRuntime) {
        stopFlowRuntimes.delete(prevFlow.flowId);
        releaseStopFlowClaim(prevRuntime.claimId, prevFlow.meetingId);
      }
    }
    stopFlowSeq += 1;
    const flowId = stopFlowSeq;
    stopFlowRuntimes.set(flowId, {
      apiClient: apiClient ?? null,
      claimId,
      meetingId: targetMeetingId,
    });
    set({
      stopFlow: {
        phase: 'stopping',
        flowId,
        meetingId: targetMeetingId,
        meetingTitle: state.meetingTitle.trim() || '当前会议',
        autoGenerateSummary: options?.autoGenerateSummary !== false,
        error: null,
      },
    });
    try {
      sendControl('stop');
    } catch (err) {
      clearStopFlowTimer();
      stopFlowRuntimes.delete(flowId);
      releaseStopFlowClaim(claimId, targetMeetingId);
      set((s) =>
        s.stopFlow.flowId === flowId
          ? { stopFlow: { ...s.stopFlow, phase: 'error', error: formatError(err) } }
          : s,
      );
      return false;
    }
    if (targetMeetingId) {
      stopFlowTimer = setTimeout(() => {
        const current = get().stopFlow;
        if (
          current.flowId !== flowId ||
          (current.phase !== 'stopping' && current.phase !== 'verifying')
        ) {
          return;
        }
        set({
          stopFlow: { ...current, phase: 'error', error: '未能确认会议结束，未生成纪要' },
        });
        stopFlowRuntimes.delete(flowId);
        releaseStopFlowClaim(claimId, targetMeetingId);
      }, STOP_END_CONFIRM_TIMEOUT_MS);
    }
    return true;
  },

  continueStopFlowAfterIdle: async () => {
    const flow = get().stopFlow;
    if (flow.phase !== 'stopping') {
      return;
    }
    const flowId = flow.flowId;
    const targetMeetingId = flow.meetingId;
    const runtime = stopFlowRuntimes.get(flowId);
    const claimId = runtime?.claimId ?? null;
    const apiClient = runtime?.apiClient ?? null;
    clearStopFlowTimer();
    set((state) =>
      state.stopFlow.flowId === flowId
        ? { stopFlow: { ...state.stopFlow, phase: 'verifying', error: null } }
        : state,
    );
    if (!targetMeetingId) {
      set((state) =>
        state.stopFlow.flowId === flowId ? { stopFlow: { ...state.stopFlow, phase: 'done' } } : state,
      );
      stopFlowRuntimes.delete(flowId);
      releaseStopFlowClaim(claimId, targetMeetingId);
      return;
    }
    if (!apiClient) {
      set((state) =>
        state.stopFlow.flowId === flowId
          ? { stopFlow: { ...state.stopFlow, phase: 'error', error: '无法确认会议结束状态' } }
          : state,
      );
      stopFlowRuntimes.delete(flowId);
      releaseStopFlowClaim(claimId, targetMeetingId);
      return;
    }
    const confirmed = await verifyMeetingEndedById(apiClient, targetMeetingId);
    if (!confirmed) {
      set((state) =>
        state.stopFlow.flowId === flowId
          ? { stopFlow: { ...state.stopFlow, phase: 'error', error: '未能确认会议已结束，未生成纪要' } }
          : state,
      );
      stopFlowRuntimes.delete(flowId);
      releaseStopFlowClaim(claimId, targetMeetingId);
      return;
    }
    if (!flow.autoGenerateSummary) {
      set((state) => {
        if (state.stopFlow.flowId !== flowId) {
          return state;
        }
        const shouldClearEndedView =
          state.meetingState === 'idle' &&
          state.activeMeetingId === null &&
          (state.meetingId === targetMeetingId || state.meetingId === null);
        return {
          stopFlow: { ...state.stopFlow, phase: 'done' },
          ...(shouldClearEndedView ? createEndedMeetingViewReset(state.meetingEpoch) : {}),
        };
      });
      stopFlowRuntimes.delete(flowId);
      releaseStopFlowClaim(claimId, targetMeetingId);
      return;
    }
    // Meeting is confirmed ended: release its stop claim immediately so background summary
    // generation never blocks any subsequent meeting stop (R2).
    stopFlowRuntimes.delete(flowId);
    releaseStopFlowClaim(claimId, targetMeetingId);
    set((state) =>
      state.stopFlow.flowId === flowId
        ? { stopFlow: { ...state.stopFlow, phase: 'generating', error: null } }
        : state,
    );
    try {
      await get().startBackgroundSummary(apiClient, targetMeetingId, flow.meetingTitle);
    } catch (err) {
      set((state) =>
        state.stopFlow.flowId === flowId
          ? { stopFlow: { ...state.stopFlow, phase: 'error', error: formatError(err) } }
          : state,
      );
      return;
    }
    set((state) => {
      if (state.stopFlow.flowId !== flowId) {
        return state;
      }
      const shouldClearEndedView =
        state.meetingState === 'idle' &&
        state.activeMeetingId === null &&
        (state.meetingId === targetMeetingId || state.meetingId === null);
      return {
        stopFlow: { ...state.stopFlow, phase: 'done' },
        ...(shouldClearEndedView ? createEndedMeetingViewReset(state.meetingEpoch) : {}),
      };
    });
  },

  requestStopMeetingConfirmation: (surface = 'main') =>
    set((state) => {
      const meetingId = state.activeMeetingId ?? state.meetingId;
      if (!meetingId || state.meetingState === 'idle' || state.awaitingSessionStatus) return state;
      return { stopConfirmation: { surface, meetingId, meetingEpoch: state.meetingEpoch } };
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
    const startEpoch = current.meetingEpoch;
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
      if (
        get().kbScopeSyncSeq !== seq ||
        get().meetingEpoch !== startEpoch ||
        get().meetingId !== targetMeetingId
      ) {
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
      if (
        get().kbScopeSyncSeq !== seq ||
        get().meetingEpoch !== startEpoch ||
        get().meetingId !== targetMeetingId
      ) {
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
        owner: state.askDraft.owner ?? { meetingId: state.meetingId, epoch: state.meetingEpoch },
        question,
      },
    })),

  setAskContext: (ctx) =>
    set((state) => ({
      rightDrawerTab: 'ask',
      askDraft: {
        owner: { meetingId: state.meetingId, epoch: state.meetingEpoch },
        question: ctx.question !== undefined ? ctx.question : state.askDraft.question,
        selectedText: ctx.selectedText ?? null,
        segmentId: ctx.segmentId ?? null,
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
      const previousActiveId =
        state.activeMeetingId ?? (state.meetingState === 'idle' ? null : state.meetingId);
      // M21-FE-003: 只有权威 status 的 listening/paused 能建立新的活动会议。
      const enteringNewSession =
        payload.state !== 'idle' &&
        Boolean(incomingMeetingId) &&
        incomingMeetingId !== previousActiveId;
      const leavingSession = payload.state === 'idle' && state.meetingState !== 'idle';
      const displayedId = state.meetingId ?? state.hydratedMeetingId;
      const switchedMeeting =
        Boolean(incomingMeetingId) && Boolean(displayedId) && incomingMeetingId !== displayedId;

      const nextUtterances = enteringNewSession
        ? []
        : switchedMeeting
          ? state.utterances.filter((u) => u.meeting_id === incomingMeetingId)
          : state.utterances;

      const nextSegments = enteringNewSession
        ? []
        : switchedMeeting
          ? state.segments.filter((s) => s.meeting_id === incomingMeetingId)
          : state.segments;

      const nextQas = enteringNewSession
        ? []
        : switchedMeeting
          ? state.qas.filter((q) => q.meeting_id === incomingMeetingId)
          : state.qas;

      const nextPartials =
        payload.state === 'idle' || switchedMeeting || enteringNewSession
          ? {}
          : state.partialsByChannel;

      const nextSourceMode =
        payload.source_mode !== undefined
          ? normalizeSourceMode(payload.source_mode)
          : enteringNewSession
            ? null
            : state.sourceMode;

      const nextIsMock =
        typeof payload.is_mock === 'boolean'
          ? payload.is_mock
          : nextSourceMode === 'mock'
            ? true
            : enteringNewSession
              ? false
              : state.isMock;

      const nextTitle =
        typeof payload.meeting_title === 'string' &&
        payload.meeting_title.trim().length > 0 &&
        payload.state !== 'idle'
          ? payload.meeting_title
          : enteringNewSession
            ? ''
            : state.meetingTitle;

      const startedSuccessfully =
        payload.state === 'listening' &&
        Boolean(incomingMeetingId) &&
        state.pendingStartKbIds !== null;
      if (startedSuccessfully && state.pendingStartKbIds !== null) {
        writeLastKbScope(state.pendingStartKbIds);
      }

      const nextEpoch = enteringNewSession || leavingSession || switchedMeeting
        ? state.meetingEpoch + 1 : state.meetingEpoch;
      const nextActiveMeetingId =
        payload.state === 'idle' ? null : (incomingMeetingId ?? state.activeMeetingId);

      return {
        ...(enteringNewSession || switchedMeeting ? createMeetingViewReset() : {}),
        ...(leavingSession || switchedMeeting ? { askDraft: createInitialAskDraft(), askingQuestion: false } : {}),
        meetingId: incomingMeetingId,
        activeMeetingId: nextActiveMeetingId,
        meetingEpoch: nextEpoch,
        awaitingSessionStatus: payload.state !== 'idle' && !payload.meeting_id && state.awaitingSessionStatus,
        ...(payload.state === 'idle' ? { stopConfirmation: null } : { startTitleDraft: '' }),
        hydratedMeetingId: enteringNewSession ? null : state.hydratedMeetingId,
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
            : enteringNewSession
              ? 0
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
            : payload.state === 'idle' || enteringNewSession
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
          : enteringNewSession
            ? { loopback: 'idle', mic: 'idle' }
            : state.asrStatus,
        partialsByChannel: nextPartials,
        utterances: nextUtterances,
        segments: nextSegments,
        qas: nextQas,
        lastError: payload.error ?? null,
        loadingHistory: enteringNewSession
          ? true
          : payload.state === 'idle'
            ? false
            : state.loadingHistory,
        // 任一状态回执说明上一笔 start 已送达（成功进入 listening 或回到 idle），解除防重锁。
        startRequestPending: false,
      };
    });
    // M21-INT-001：idle 只是候选结束信号；再按会议 ID 核验 ended 才继续（见 continueStopFlowAfterIdle）。
    if (payload.state === 'idle' && get().stopFlow.phase === 'stopping') {
      void get().continueStopFlowAfterIdle();
    }
  },

  handleTranscriptPartial: (payload) => {
    set((state) => {
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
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
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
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
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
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

      // Both windows receive segment.created for a new run of the same segment.
      const restart = existing?.status === 'done' || existing?.status === 'failed';
      const attempts = restart ? { ...state.renderedAttempts } : state.renderedAttempts;
      if (restart) delete attempts[payload.segment_id];
      return {
        ...(restart ? {
          renderedAttempts: attempts,
          regeneratePendingClear: { ...state.regeneratePendingClear, [payload.segment_id]: true },
        } : {}),
        segments: sortAndDedupeSegments([...state.segments, newSeg]),
      };
    });
  },

  handleExplainDelta: (payload) => {
    set((state) => {
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
      if (payload.section === 'relation' && payload.citation_policy !== 'checked_v1') return state;
      const segId = payload.segment_id;
      const existingIdx = state.segments.findIndex((s) => s.segment_id === segId);
      const status = state.segments[existingIdx]?.status;
      if ((status === 'done' || status === 'failed') && !state.regeneratePendingClear[segId]) return state;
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
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
      const existingIdx = state.segments.findIndex(
        (s) => s.segment_id === payload.segment_id,
      );
      const rendered = state.renderedAttempts[payload.segment_id];
      if (rendered !== undefined && normalizeAttempt(payload.attempt) < rendered) return state;
      const prevFeedback: ExplanationFeedback =
        existingIdx >= 0
          ? (state.segments[existingIdx].explanation?.feedback ?? 0)
          : 0;

      const finalExplanation: SegmentExplanation = {
        segment_id: payload.segment_id,
        liveCitationPolicy: payload.citation_policy === 'checked_v1' ? 'checked_v1' : undefined,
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
        feedback: payload.feedback ?? state.regenerateSnapshots[payload.segment_id]?.explanation?.feedback ?? prevFeedback,
        error_message: safeRagMessage(payload.error_message),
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
      if (payload.citation_policy !== 'checked_v1' || isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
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
        if (current.status !== 'streaming') return state;
        nextQas = [...state.qas];
        nextQas[existingIdx] = {
          ...current,
          answer_md: (current.answer_md ?? '') + payload.delta,
          status: 'streaming',
          is_mock: payload.is_mock === true ? true : current.is_mock,
        };
      }

      return {
        qas: nextQas,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleAskDone: (payload) => {
    set((state) => {
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
      const existingIdx = state.qas.findIndex((q) => q.ask_id === payload.ask_id);
      const prev = state.qas[existingIdx];
      if (prev && prev.status !== 'streaming') return state;
      const nextQas = [...state.qas];
      const failed = payload.status === 'failed';
      nextQas[existingIdx < 0 ? nextQas.length : existingIdx] = {
        ask_id: payload.ask_id,
        meeting_id: payload.meeting_id || state.meetingId || '',
        question: payload.question || prev?.question || '',
        selected_text: payload.selected_text ?? null,
        segment_id: payload.segment_id ?? null,
        answer_md: failed ? '' : (payload.answer_md ?? ''),
        citations: failed ? [] : (payload.citations ?? []),
        model: payload.model,
        provider: payload.provider,
        is_mock: Boolean(payload.is_mock),
        status: failed ? 'failed' : 'done',
        error_message: safeRagMessage(payload.error_message),
        liveCitationPolicy: !failed && payload.citation_policy === 'checked_v1' ? 'checked_v1' : undefined,
      };

      return {
        qas: nextQas,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleUtteranceSpeakerUpdated: (payload) => {
    set((state) => {
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
      return {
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
      };
    });
  },

  handleSpeakerUpdated: (payload) => {
    set((state) => {
      if (isStaleMeetingEvent(state, payload.meeting_id)) {
        return state;
      }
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
      const errorMeetingId = payload.meeting_id;
      if (isStaleMeetingEvent(state, errorMeetingId)) {
        return state;
      }
      // 没带 meeting_id 的旧式错误：只在目标实体仍在当前会话里时才处理（迟到旧对象的错误丢弃）。
      if (
        payload.segment_id &&
        !state.segments.some((s) => s.segment_id === payload.segment_id &&
          (s.status === 'streaming' || s.status === 'pending' || state.regeneratePendingClear[s.segment_id]))
      ) {
        return state;
      }
      const priorQa = state.qas.find((q) => q.ask_id === payload.ask_id);
      if (payload.ask_id) {
        if (priorQa && priorQa.status !== 'streaming') return state;
        // Search may fail before any delta and before the HTTP 202 reaches either window.
        if (!priorQa && (!errorMeetingId || errorMeetingId !== state.meetingId)) return state;
      }
      if (payload.code === 'NO_UTTERANCE_TO_EXPLAIN') {
        return {
          explainingNow: false,
          lastError: payload.message || '暂无新内容可解释',
        };
      }
      const formatted = `[${payload.code}] ${payload.message}`;
      let nextSegments = state.segments;
      let nextRegenerating = state.regeneratingSegmentIds;
      let nextExplainingNow = state.explainingNow;
      let nextQas = state.qas;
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

        if (isStaleAttempt) return { lastError: formatted };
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

      if (payload.ask_id) {
        const askId = payload.ask_id;
        const failed: MeetingQaItem = {
          ...(priorQa ?? { ask_id: askId, meeting_id: errorMeetingId!, question: '', is_mock: false }),
          answer_md: '', citations: [], status: 'failed', error_message: payload.message,
        };
        nextQas = priorQa
          ? state.qas.map((qa) => qa.ask_id === askId ? failed : qa)
          : [...state.qas, failed];
      }

      // R7: Start-control errors from ws_events.py carry no trailing `status` event,
      // so release the pending start lock and unconfirmed kb_ids here while ignoring
      // late errors belonging to unrelated operations or meetings.
      const isStartFailure =
        state.meetingState === 'idle' &&
        state.startRequestPending &&
        !errorMeetingId &&
        !payload.segment_id &&
        !payload.ask_id &&
        START_CONTROL_ERROR_CODES.has(payload.code);

      return {
        lastError: formatted,
        segments: nextSegments,
        regeneratingSegmentIds: nextRegenerating,
        regenerateSnapshots: nextSnapshots,
        regeneratePendingClear: nextPendingClear,
        explainingNow: nextExplainingNow,
        // A legacy unscoped error on a known row also ends its old loading
        // state. Scoped errors may precede 202 or belong to another window.
        askingQuestion: priorQa && !errorMeetingId ? false : state.askingQuestion,
        qas: nextQas,
        ...(isStartFailure
          ? {
              startRequestPending: false,
              pendingStartKbIds: null,
            }
          : {}),
      };
    });
  },

  hydrateCurrentMeeting: async (apiClient, targetMeetingId) => {
    const startEpoch = get().meetingEpoch;
    const generation = get().connectionGeneration;
    const loadSeq = get().historyLoadSeq + 1;
    set({ loadingHistory: true, historyLoadSeq: loadSeq });
    try {
      const current =
        typeof apiClient.getCurrentMeeting === 'function'
          ? await apiClient.getCurrentMeeting()
          : { meeting: null };
      // M21-FE-003: 代次核对——期间切会 / 新一轮加载已发生时，本代不再落盘。
      if (get().historyLoadSeq !== loadSeq || get().meetingEpoch !== startEpoch ||
          get().connectionGeneration !== generation) {
        return;
      }
      const meeting = current?.meeting ?? null;
      const resolvedId = meeting?.id ?? targetMeetingId ?? get().meetingId;

      if (!resolvedId) {
        set({
          loadingHistory: false,
          hydratedMeetingId: '__idle_checked__',
        });
        return;
      }

      const beforeFetch = get();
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

      if (get().historyLoadSeq !== loadSeq || get().meetingEpoch !== startEpoch ||
          get().connectionGeneration !== beforeFetch.connectionGeneration) {
        return;
      }
      // 对象核对：只有当前展示对象仍是本次加载对象时才允许写入。
      if (get().meetingId !== null && get().meetingId !== resolvedId) {
        return;
      }

      set((state) => {
        const previousId = state.meetingId ?? state.hydratedMeetingId;
        const changed = Boolean(previousId && previousId !== '__idle_checked__' && previousId !== resolvedId);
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
        const mergedSegments = mergeReconnectSegments(state.segments, segments, resolvedId, beforeFetch.segments);
        const mergedQas = mergeReconnectQas(state.qas, qas, resolvedId, beforeFetch.qas);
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
          ...(changed ? { ...createMeetingViewReset(), meetingEpoch: startEpoch + 1 } : {}),
          meetingId: resolvedId,
          hydratedMeetingId: resolvedId,
          meetingTitle: meeting?.title || (changed ? '' : state.meetingTitle),
          ...(mappedState !== 'idle' ? { startTitleDraft: '' } : {}),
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
          ...(changed ? { segments: mergedSegments } : applySegmentSnapshot(state, mergedSegments)),
          qas: mergedQas,
          loadingHistory: false,
        };
      });
    } catch (err) {
      if (get().historyLoadSeq !== loadSeq || get().meetingEpoch !== startEpoch) {
        return;
      }
      set({
        loadingHistory: false,
        hydratedMeetingId: targetMeetingId ?? get().meetingId ?? '__error__',
        lastError: formatError(err),
      });
    }
  },

  handleConnectionOpened: (generation) => {
    const state = get();
    if (!Number.isFinite(generation) || generation <= state.connectionGeneration) {
      return; // 只接受最新连接代次；乱序 / 重复的旧代次直接忽略
    }
    const isReconnect = state.connectionGeneration > 0;
    const clearStaleStart =
      isReconnect && state.meetingState === 'idle' && state.startRequestPending;
    set({
      ...(isReconnect ? clearLiveCitationPolicy(state) : {}),
      connectionGeneration: generation,
      awaitingSessionStatus: true,
      stopConfirmation: null,
      reconnectSync: isReconnect
        ? { ...createInitialReconnectSync(), generation, phase: 'pending' }
        : createInitialReconnectSync(),
      ...(clearStaleStart ? { startRequestPending: false, pendingStartKbIds: null } : {}),
    });
  },

  handleConnectionLost: () => {
    set((state) => ({
      ...clearLiveCitationPolicy(state),
      awaitingSessionStatus: true,
      stopConfirmation: null,
      ...(state.meetingState === 'idle' && state.startRequestPending
        ? { startRequestPending: false, pendingStartKbIds: null }
        : {}),
    }));
  },

  reconcileAfterReconnect: async (payload, apiClient, previous) => {
    const start = get();
    if (start.reconnectSync.phase !== 'pending') {
      return;
    }
    const generation = start.reconnectSync.generation;
    let startEpoch = start.meetingEpoch;
    if (generation !== start.connectionGeneration) {
      return;
    }
    const isStale = () => {
      const curr = get();
      return (
        curr.connectionGeneration !== generation ||
        curr.reconnectSync.generation !== generation ||
        curr.meetingEpoch !== startEpoch
      );
    };

    const prevMeetingId = previous?.meetingId ?? null;
    const prevMeetingState = previous?.meetingState ?? 'idle';
    // R1-01: 保留本次重连 status / previous 上下文，getCurrentMeeting 失败后 retry 可重走目标解析。
    const retryContext: ReconnectRetryContext = {
      statusState: payload.state,
      statusMeetingId: payload.meeting_id ?? null,
      previousMeetingId: prevMeetingId,
      previousMeetingState: prevMeetingState,
    };
    let targetMeetingId: string | null = null;
    let outcome: ReconnectSyncOutcome = null;

    if (payload.state !== 'idle' && payload.meeting_id) {
      targetMeetingId = payload.meeting_id;
      outcome = 'active';
    } else if (prevMeetingId && prevMeetingState !== 'idle') {
      // 离线期间会议被停止：只对原会议做终态对账，不进入新会
      targetMeetingId = prevMeetingId;
      outcome = 'ended';
    }

    if (!targetMeetingId) {
      if (start.hydratedMeetingId === '__idle_checked__') {
        set((state) =>
          state.connectionGeneration === generation &&
          state.reconnectSync.generation === generation &&
          state.meetingEpoch === startEpoch
            ? {
                reconnectSync: {
                  ...state.reconnectSync,
                  phase: 'done',
                  outcome: 'no_activity',
                  error: null,
                },
              }
            : state,
        );
        return;
      }
      try {
        const current =
          typeof apiClient.getCurrentMeeting === 'function'
            ? await apiClient.getCurrentMeeting()
            : { meeting: null };
        // R3: 同一连接内开始新会会推进 meetingEpoch，必须先核对代次再写入 meetingId/title。
        if (isStale() || (get().activeMeetingId !== null && get().meetingState !== 'idle')) {
          return;
        }
        const recent = current?.meeting ?? null;
        if (recent?.id) {
          targetMeetingId = recent.id;
          outcome = 'recent_history';
          // idle -> idle carries no WS identity. Resolve the actual owner
          // before exposing a new header, even if one of the GETs fails.
          const before = get();
          const oldId = before.meetingId ?? before.hydratedMeetingId ?? prevMeetingId;
          const changed = oldId !== null && oldId !== recent.id;
          const ids = normalizeKbIds(recent.kb_ids ?? []);
          if (changed) startEpoch += 1;
          set({
            ...(changed ? {
              ...createMeetingViewReset(),
              historyLoadSeq: before.historyLoadSeq + 1,
              loadingHistory: false,
              meetingEpoch: startEpoch,
              reconnectSync: before.reconnectSync,
              selectedKbIds: ids, kbScopeSyncedIds: ids, kbScopeInitialized: true,
              sourceMode: normalizeSourceMode(recent.source_mode),
              isMock: recent.is_mock ?? (recent.source_mode === 'mock'),
            } : {}),
            meetingId: recent.id,
            hydratedMeetingId: recent.id,
            meetingTitle: recent.title || (changed ? '' : before.meetingTitle),
          });
          if (isStale()) return;
        } else {
          set((state) =>
            state.connectionGeneration === generation &&
            state.reconnectSync.generation === generation &&
            state.meetingEpoch === startEpoch
              ? {
                  ...(typeof apiClient.getCurrentMeeting === 'function' &&
                    (prevMeetingId || state.hydratedMeetingId)
                    ? createEndedMeetingViewReset(state.meetingEpoch) : {}),
                  reconnectSync: {
                    ...state.reconnectSync,
                    phase: 'done',
                    outcome: 'no_activity',
                    error: null,
                  },
                }
              : state,
          );
          return;
        }
      } catch (err) {
        if (isStale()) return;
        set((state) =>
          state.connectionGeneration === generation &&
          state.reconnectSync.generation === generation &&
          state.meetingEpoch === startEpoch
            ? {
                reconnectSync: {
                  ...state.reconnectSync,
                  phase: 'error',
                  error: formatError(err),
                  retryContext,
                },
              }
            : state,
        );
        return;
      }
    }

    set((state) =>
      state.connectionGeneration === generation &&
      state.reconnectSync.generation === generation &&
      state.meetingEpoch === startEpoch
        ? {
            reconnectSync: {
              ...state.reconnectSync,
              phase: 'syncing',
              meetingId: targetMeetingId,
              outcome,
              error: null,
              retryContext,
            },
          }
        : state,
    );

    try {
      const beforeFetch = get();
      const [utterances, segments, qas] = await Promise.all([
        typeof apiClient.getMeetingUtterances === 'function'
          ? apiClient.getMeetingUtterances(targetMeetingId)
          : Promise.resolve([] as MeetingUtterance[]),
        typeof apiClient.getMeetingSegments === 'function'
          ? apiClient.getMeetingSegments(targetMeetingId)
          : Promise.resolve([] as MeetingSegment[]),
        typeof apiClient.getMeetingQas === 'function'
          ? apiClient.getMeetingQas(targetMeetingId)
          : Promise.resolve([] as MeetingQaItem[]),
      ]);
      if (isStale()) {
        return; // 期间再次重连或同一连接内切会：旧结果作废（R3）
      }
      if (!isReconnectTargetCurrent(get(), targetMeetingId, outcome)) return;

      set((state) => {
        if (
          state.connectionGeneration !== generation ||
          state.reconnectSync.generation !== generation ||
          state.meetingEpoch !== startEpoch ||
          !isReconnectTargetCurrent(state, targetMeetingId, outcome)
        ) {
          return state;
        }
        return {
          utterances: mergeReconnectUtterances(state.utterances, utterances, targetMeetingId),
          ...applySegmentSnapshot(state, mergeReconnectSegments(state.segments, segments, targetMeetingId, beforeFetch.segments)),
          qas: mergeReconnectQas(state.qas, qas, targetMeetingId, beforeFetch.qas),
          reconnectSync: {
            ...state.reconnectSync,
            phase: 'done',
            meetingId: targetMeetingId,
            outcome,
            error: null,
            retryContext: null,
          },
        };
      });
    } catch (err) {
      if (isStale()) return;
      set((state) =>
        state.connectionGeneration === generation &&
        state.reconnectSync.generation === generation &&
        state.meetingEpoch === startEpoch
          ? { reconnectSync: { ...state.reconnectSync, phase: 'error', error: formatError(err) } }
          : state,
      );
    }
  },

  retryReconnectSync: async (apiClient) => {
    const state = get();
    const sync = state.reconnectSync;
    if (sync.phase !== 'error') {
      return;
    }

    // R1-01 / R3: getCurrentMeeting 失败时 meetingId 为 null —— 若已进入新会话则放弃旧重试。
    if (!sync.meetingId) {
      if (state.activeMeetingId !== null && state.meetingState !== 'idle') {
        set({ reconnectSync: createInitialReconnectSync() });
        return;
      }
      const ctx = sync.retryContext;
      if (!ctx) return;
      set({ reconnectSync: { ...sync, phase: 'pending', error: null } });
      await get().reconcileAfterReconnect(
        { state: ctx.statusState, meeting_id: ctx.statusMeetingId } as WsStatusPayload,
        apiClient,
        { meetingId: ctx.previousMeetingId, meetingState: ctx.previousMeetingState },
      );
      return;
    }

    const generation = state.connectionGeneration;
    const startEpoch = state.meetingEpoch;
    const targetMeetingId = sync.meetingId;
    const outcome = sync.outcome;
    const isStale = () => {
      const curr = get();
      return (
        curr.connectionGeneration !== generation ||
        curr.reconnectSync.generation !== generation ||
        curr.meetingEpoch !== startEpoch
      );
    };
    // R1-02: 重试前复核目标会议仍属当前会话（照抄 reconcile 的 active/ended/recent 三条守卫）。
    const anchor = get().activeMeetingId ?? get().meetingId ?? get().hydratedMeetingId;
    if (anchor !== targetMeetingId || !isReconnectTargetCurrent(get(), targetMeetingId, outcome)) {
      set({ reconnectSync: createInitialReconnectSync() });
      return;
    }
    set({ reconnectSync: { ...sync, phase: 'syncing', error: null } });
    try {
      const beforeFetch = get();
      const [utterances, segments, qas] = await Promise.all([
        typeof apiClient.getMeetingUtterances === 'function'
          ? apiClient.getMeetingUtterances(targetMeetingId)
          : Promise.resolve([] as MeetingUtterance[]),
        typeof apiClient.getMeetingSegments === 'function'
          ? apiClient.getMeetingSegments(targetMeetingId)
          : Promise.resolve([] as MeetingSegment[]),
        typeof apiClient.getMeetingQas === 'function'
          ? apiClient.getMeetingQas(targetMeetingId)
          : Promise.resolve([] as MeetingQaItem[]),
      ]);
      if (isStale()) {
        return;
      }
      // R1-02: 在途期间切会也丢弃，不得把 A 的补拉写到 B。
      if (!isReconnectTargetCurrent(get(), targetMeetingId, outcome)) return;
      set((state) => {
        if (
          state.connectionGeneration !== generation ||
          state.reconnectSync.generation !== generation ||
          state.meetingEpoch !== startEpoch ||
          !isReconnectTargetCurrent(state, targetMeetingId, outcome)
        ) {
          return state;
        }
        return {
          utterances: mergeReconnectUtterances(state.utterances, utterances, targetMeetingId),
          ...applySegmentSnapshot(state, mergeReconnectSegments(state.segments, segments, targetMeetingId, beforeFetch.segments)),
          qas: mergeReconnectQas(state.qas, qas, targetMeetingId, beforeFetch.qas),
          reconnectSync: { ...state.reconnectSync, phase: 'done', error: null, retryContext: null },
        };
      });
    } catch (err) {
      if (isStale()) return;
      set((state) =>
        state.connectionGeneration === generation &&
        state.reconnectSync.generation === generation &&
        state.meetingEpoch === startEpoch
          ? { reconnectSync: { ...state.reconnectSync, phase: 'error', error: formatError(err) } }
          : state,
      );
    }
  },

  loadUtterances: async (apiClient, meetingId) => {
    const startEpoch = get().meetingEpoch;
    set({ loadingHistory: true });
    try {
      const items = await apiClient.getMeetingUtterances(meetingId);
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return get().utterances;
      }
      set((state) => {
        const merged = sortAndDedupeUtterances([
          ...state.utterances.filter((u) => u.meeting_id === meetingId),
          ...items,
        ]);
        return {
          utterances: merged,
          loadingHistory: false,
        };
      });
      return get().utterances;
    } catch (err) {
      if (get().meetingEpoch === startEpoch && get().meetingId === meetingId) {
        set({
          loadingHistory: false,
          lastError: formatError(err),
        });
      }
      throw err;
    }
  },

  loadSegments: async (apiClient, meetingId) => {
    const beforeFetch = get();
    const startEpoch = beforeFetch.meetingEpoch;
    try {
      const items = await apiClient.getMeetingSegments(meetingId);
      if (get().connectionGeneration !== beforeFetch.connectionGeneration || get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return get().segments;
      }
      set((state) => ({
        ...applySegmentSnapshot(state, mergeReconnectSegments(state.segments, items, meetingId, beforeFetch.segments)),
      }));
      return get().segments;
    } catch (err) {
      if (get().meetingEpoch === startEpoch && get().meetingId === meetingId) {
        set({ lastError: formatError(err) });
      }
      throw err;
    }
  },

  loadQas: async (apiClient, meetingId) => {
    const beforeFetch = get();
    const startEpoch = beforeFetch.meetingEpoch;
    try {
      const items = await apiClient.getMeetingQas(meetingId);
      if (get().connectionGeneration !== beforeFetch.connectionGeneration || get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return get().qas;
      }
      set((state) => ({
        qas: mergeReconnectQas(state.qas, items, meetingId, beforeFetch.qas),
      }));
      return get().qas;
    } catch (err) {
      if (get().meetingEpoch === startEpoch && get().meetingId === meetingId) {
        set({ lastError: formatError(err) });
      }
      throw err;
    }
  },

  renameSpeaker: async (apiClient, speakerId, newName) => {
    const trimmed = newName.trim();
    if (!trimmed) {
      throw new Error('说话人名称不能为空');
    }
    const startEpoch = get().meetingEpoch;
    const startMeetingId = get().meetingId;
    set({ renamingSpeakerId: speakerId, lastError: null });
    try {
      const updated = await apiClient.renameSpeaker(speakerId, trimmed);
      if (get().meetingEpoch !== startEpoch || get().meetingId !== startMeetingId) {
        return updated;
      }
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
      if (get().meetingEpoch === startEpoch && get().meetingId === startMeetingId) {
        set({
          renamingSpeakerId: null,
          lastError: formatError(err),
        });
      }
      throw err;
    }
  },

  reassignUtteranceSpeaker: async (apiClient, utteranceId, options) => {
    const state = get();
    const meetingId = state.meetingId;
    if (!meetingId) {
      throw new Error('当前没有进行中的会议，无法修改说话人');
    }
    const startEpoch = state.meetingEpoch;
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
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return updated;
      }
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
      if (get().meetingEpoch === startEpoch && get().meetingId === meetingId) {
        set({ lastError: formatError(err) });
      }
      throw err;
    }
  },

  // M18-FE-002 / CCR-018：只读建议 → 用户确认 → 应用
  requestReclusterSuggestions: async (apiClient, meetingId) => {
    const startEpoch = get().meetingEpoch;
    set({
      recluster: {
        ...createInitialRecluster(),
        status: 'loading',
      },
    });
    try {
      const response = await apiClient.suggestSpeakerRecluster(meetingId);
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return [];
      }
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
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return [];
      }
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
    const startEpoch = get().meetingEpoch;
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
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        return response;
      }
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
        if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
          return response;
        }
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
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) {
        throw err;
      }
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
    const startEpoch = get().meetingEpoch;
    set({ explainingNow: true, lastError: null });
    try {
      if (apiClient && meetingId && typeof apiClient.explainNow === 'function') {
        const res = await apiClient.explainNow(meetingId, payload);
        if (get().meetingEpoch === startEpoch && get().meetingId === meetingId) {
          set({ explainingNow: false });
        }
        return res;
      }
      if (sendControl) {
        sendControl('explain_now');
      }
      set({ explainingNow: false });
      return null;
    } catch (err) {
      if (get().meetingEpoch !== startEpoch || get().meetingId !== meetingId) return null;
      const empty = typeof err === 'object' && err !== null &&
        'code' in err && err.code === 'NO_UTTERANCE_TO_EXPLAIN';
      const message = empty ? '暂无新内容可解释' : '解释请求失败，请检查连接和模型配置。未自动重发。';
      set({ explainingNow: false, lastError: message });
      // Shortcuts and both windows may show the thrown message in a toast.
      throw Object.assign(new Error(message), empty ? { code: 'NO_UTTERANCE_TO_EXPLAIN' } : {});
    }
  },

  regenerateSegment: async (apiClient, segmentId, verbosity) => {
    const current = get();
    if (current.regeneratingSegmentIds[segmentId] ||
        current.segments.some((seg) => seg.segment_id === segmentId && seg.status === 'streaming')) {
      return { segment_id: segmentId, status: 'streaming' };
    }
    const startEpoch = get().meetingEpoch;
    const startMeetingId = get().meetingId;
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
      if (get().meetingEpoch !== startEpoch || get().meetingId !== startMeetingId ||
          !get().regeneratingSegmentIds[segmentId]) {
        throw err;
      }
      // The HTTP call failed, but the backend may still have accepted the regenerate (lost
      // response / timeout). Restore the previous explanation for display, yet keep the snapshot
      // and the "next delta clears first" capability so a late run is neither concatenated onto
      // the restored explanation nor lost when it fails (review M2).
      set((state) => {
        const nextMap = { ...state.regeneratingSegmentIds };
        delete nextMap[segmentId];
        const nextRenderedAttempts = { ...state.renderedAttempts };
        delete nextRenderedAttempts[segmentId];
        const status = err instanceof ApiClientError ? err.status :
          Number(/^([45]\d\d)\b/.exec(err instanceof Error ? err.message : '')?.[1]);
        const message = `重生成请求失败${status ? '（HTTP ' + status + '）' : ''}，请检查连接。`;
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
    const startEpoch = get().meetingEpoch;
    const startMeetingId = get().meetingId;
    set((state) => ({
      feedbackSubmittingIds: { ...state.feedbackSubmittingIds, [segmentId]: true },
      lastError: null,
    }));
    try {
      const res = await apiClient.submitSegmentFeedback(segmentId, feedback);
      if (get().meetingEpoch !== startEpoch || get().meetingId !== startMeetingId) {
        return res;
      }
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
      if (get().meetingEpoch === startEpoch && get().meetingId === startMeetingId) {
        set((state) => {
          const nextMap = { ...state.feedbackSubmittingIds };
          delete nextMap[segmentId];
          return {
            feedbackSubmittingIds: nextMap,
            lastError: formatError(err),
          };
        });
      }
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
    if (state.askingQuestion) throw new Error('正在提交追问，请稍候');
    const startEpoch = state.meetingEpoch;

    // A supplied source replaces the previous one atomically.
    const owner = state.askDraft.owner;
    if (!options && owner && (owner.meetingId !== targetMeetingId || owner.epoch !== startEpoch)) {
      set({ askDraft: createInitialAskDraft(), lastError: '原会议已切换，请重新提问' });
      throw new Error('原会议已切换，请重新提问');
    }
    const { selectedText, segmentId } = options ?? state.askDraft;
    if (segmentId && !state.segments.some((seg) =>
      seg.segment_id === segmentId && seg.meeting_id === targetMeetingId)) {
      set({ lastError: '关联段落已失效，请重新选择' });
      throw new Error('关联段落已失效，请重新选择');
    }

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

      if (res.meeting_id && res.meeting_id !== targetMeetingId) throw new Error('追问响应与当前会议不匹配');
      if (get().meetingEpoch !== startEpoch || get().meetingId !== targetMeetingId) {
        return res;
      }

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
            question: prev.question || res.question || questionText,
            segment_id: res.segment_id ?? segmentId ?? prev.segment_id,
            selected_text: res.selected_text ?? selectedText ?? prev.selected_text,
            is_mock: prev.status === 'done' ? prev.is_mock : Boolean(res.is_mock) || prev.is_mock,
          };
        }

        return {
          askingQuestion: false,
          qas: nextQas,
          askDraft: curr.askDraft === state.askDraft ? createInitialAskDraft() : curr.askDraft,
          isMock: res.is_mock === true ? true : curr.isMock,
        };
      });

      return res;
    } catch (err) {
      if (get().meetingEpoch === startEpoch && get().meetingId === targetMeetingId) {
        set({
          askingQuestion: false,
          lastError: err instanceof ApiClientError && err.status === 404
            ? '当前会议或关联段落已失效，请重新选择。'
            : '追问提交失败，请检查连接和模型配置。未自动重发。',
        });
      }
      throw err;
    }
  },

  openCitationPreview: async (apiClient, citation, origin) => {
    const pending: RightPreviewState = {
      openSeq: (get().rightPreview.openSeq ?? 0) + 1,
      loading: true, docId: citation.doc_id, highlightChunkId: citation.chunk_id,
      data: null, error: null,
    };
    const fromOverlay = origin === 'overlay' || 'meeting_id' in citation ||
      'segment_id' in citation || 'ask_id' in citation;
    const stillOwned = () => !fromOverlay || hasOriginalCitation(get(), citation);
    if (typeof citation.version !== 'string' || !citation.kb_id || !citation.chunk_id || !stillOwned()) {
      set({ rightDrawerTab: 'preview', rightPreview: {
        ...pending, loading: false, error: '无法确定原出处版本或归属，请在对应记录中重新打开。',
      } });
      return null;
    }
    set({ rightDrawerTab: 'preview', rightPreview: pending });
    try {
      const data = typeof apiClient.getDocumentDetail === 'function'
        ? await apiClient.getDocumentDetail(citation.doc_id)
        : await apiClient.getKbDocumentPreview(citation.doc_id);
      if (get().rightPreview !== pending) return null;
      if (!stillOwned() || !matchesCitation(data, citation)) {
        set({ rightPreview: { ...pending, loading: false, error: '原出处已失效，文档或分块已变更。' } });
        return null;
      }
      set({ rightPreview: { ...pending, loading: false, data } });
      return data;
    } catch (err) {
      if (get().rightPreview !== pending) return null;
      const error = err instanceof ApiClientError && err.status !== 404
        ? '暂时无法打开原出处，请稍后重试。' : '原出处已失效或暂时不可用。';
      set({ rightPreview: { ...pending, loading: false, error } });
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
    if (state.meetingState !== 'idle' || state.startRequestPending) {
      return false;
    }
    if (!state.privacyConsentAccepted) {
      if (state.privacyModalOpen) {
        // 同一确认窗口只接受第一次请求；后到的重复申请不得覆盖待确认参数。
        return false;
      }
      set({
        privacyModalOpen: true,
        pendingStartOptions: { ...options, meeting_title: options?.meeting_title ?? state.startTitleDraft },
      });
      return false;
    }

    const startPayload = buildStartOptions(state, options);
    const actualKbIds = normalizeKbIds(startPayload.kb_ids ?? []);
    set({ lastError: null, pendingStartKbIds: actualKbIds, startRequestPending: true });
    try {
      sendControl('start', startPayload);
    } catch (err) {
      set({ startRequestPending: false, pendingStartKbIds: null });
      throw err;
    }
    return true;
  },

  confirmPrivacyConsent: (sendControl) => {
    const state = get();
    // 只有当前确实弹着同意框时确认才生效：双击确认只发一次 start。
    if (!state.privacyModalOpen) {
      return;
    }
    const startPayload = buildStartOptions(state, state.pendingStartOptions);
    const actualKbIds = normalizeKbIds(startPayload.kb_ids ?? []);
    set({
      privacyConsentAccepted: true,
      privacyModalOpen: false,
      pendingStartOptions: null,
      pendingStartKbIds: actualKbIds,
      startRequestPending: true,
      lastError: null,
    });
    try {
      sendControl('start', startPayload);
    } catch (err) {
      set({ startRequestPending: false, pendingStartKbIds: null });
      throw err;
    }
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

    const startEpoch = get().meetingEpoch;
    set({ replaying: true, replayError: null, replayNotice: null, lastError: null });
    try {
      const response = await apiClient.startReplayMeeting(file, options);
      if (get().meetingEpoch !== startEpoch) {
        return response;
      }
      const resolvedTitle = options?.meetingTitle?.trim() || file.name;
      set((state) => {
        const switched = state.meetingId !== response.meeting_id;
        return {
          replaying: false,
          meetingId: response.meeting_id,
          activeMeetingId: response.meeting_id,
          meetingEpoch: switched ? state.meetingEpoch + 1 : state.meetingEpoch,
          hydratedMeetingId: response.meeting_id,
          meetingTitle: resolvedTitle,
          startTitleDraft: '',
          sourceMode: normalizeSourceMode(response.source_mode) ?? 'replay',
          isMock: response.is_mock,
          elapsedMs: switched ? 0 : state.elapsedMs,
          partialsByChannel: switched ? {} : state.partialsByChannel,
          utterances: switched ? [] : state.utterances,
          segments: switched ? [] : state.segments,
          qas: switched ? [] : state.qas,
          ...(switched ? createMeetingViewReset() : {}),
          ...(switched ? { loadingHistory: state.loadingHistory } : {}),
          replayNotice: `模拟回放已启动（${response.meeting_id}，共 ${response.frame_count} 帧，预计 ${formatDurationMs(response.duration_ms)}）`,
        };
      });
      return response;
    } catch (err) {
      if (get().meetingEpoch === startEpoch) {
        set({
          replaying: false,
          replayError: formatError(err),
        });
      }
      throw err;
    }
  },
}));
