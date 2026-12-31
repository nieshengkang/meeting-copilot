/**
 * Wave 31 Batch IV end-to-end validation flow integrating `Checks`, `CounterExample`,
 * `Impact`, `MaterialPicker`, `w31.1` canonical digest & `kind="validation"` task lifecycle,
 * and optional desktop `agentMaterial` read-only proxy (`M31-INT-001`).
 *
 * Guarantees (`W31-07-01` .. `W31-07-04`):
 * - Locks `draftVersion` (`v4` by default or inferred from `newDoc`) and current order inputs
 *   (`orderType`, `paymentState`, `elapsedMinutes`) across `checks <-> counter <-> impact <-> materials`
 *   round-trips; NEVER silently reverts `v4 -> v3`.
 * - Gates `window.copilotBridge?.agentMaterial` behind BOTH `isW31LocalFilesBuildEnabled(...)`
 *   AND runtime bridge presence (`isAgentMaterialBridgeAvailable()`).
 * - Immediately invokes `agentMaterial.revoke`, zeroes all code snippets, line numbers, and
 *   file-derived conclusions on user revoke, `v4 <-> v3` switch, scope/meeting switch,
 *   same-name replacement mismatch, or `stale`/`revoked` status, while keeping pure no-code
 *   business checklists manually rebuildable.
 * - Submits strictly opaque `ValidationCandidateItem[]` (zero code snippets, filenames, paths,
 *   `grantId`, or `materialRef`) to backend `kind="validation"` endpoints.
 * - Zero browser storage persistence and zero Node/FS imports.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { DocInput, MeetingUtteranceInput } from '../review/agent/clauses';
import type { OrderType, PaymentState } from '../review/agent/evaluate';
import {
  clearCodeEvidenceFromAssessment,
  evaluateImpactAssessment,
  IMPACT_CATEGORIES,
  isAgentMaterialBridgeAvailable,
  sanitizeMaterialDisplayName,
  type ImpactAssessmentResult,
  type ImpactMaterialStatus,
  type TargetObjectScope,
} from '../review/agent/impact';
import type { DraftVersion } from '../review/agent/scenarios';
import { buildBenchmarkTestCases, type TestCaseSuiteResult } from '../review/agent/testCases';
import { eligibleDocument, eligibleMeeting } from '../review/sources';
import type {
  AgentMaterialAuthorizedFile,
  AgentMaterialCategory,
  AgentMaterialMatchedFile,
  AgentMaterialPickPreviewFile,
  AgentMaterialRejectedEntry,
} from '../types/bridge';
import type {
  HistoryMeetingItem,
  KbDocumentSummary,
  KnowledgeBaseSummary,
  MeetingUtterance,
} from '../types/contract';
import {
  classifyAgentError,
  extractValidatedCandidateSlots,
  type AgentCreatedResponse,
  type AgentReleasedResponse,
  type AgentStatusResponse,
  type AgentSubmittedResponse,
  type AgentTerminalResponse,
  type ValidationCandidatesRequest,
  type ValidationCreateRequest,
  type ValidationResumeAction,
  type ValidationResumedResponse,
  type ValidationResumeRequest,
} from './api';
import { Checks } from './Checks';
import { CounterExample } from './CounterExample';
import { Impact } from './Impact';
import { MaterialPicker } from './MaterialPicker';
import { isW31LocalFilesBuildEnabled } from './registry';
import { AgentSessionController, createAgentSessionId } from './session';
import {
  AUDIT_MAX_DOC_CHUNKS,
  AUDIT_MAX_TOTAL_UTF16,
  AUDIT_MAX_TRANSCRIPT_UTF16,
  AUDIT_MAX_UTTERANCES,
  AUDIT_PAGE_LIMIT,
  AuditSnapshotError,
  hasLoneSurrogate,
  validateAuditSelection,
  verifyDocumentIdentity,
  type AuditChunkItem,
  type AuditScopeReader,
  type AuditScopeSelection,
} from './snapshot';
import { addAgendaQuestion } from './AgendaDraft';
import {
  createEphemeralAgendaDraft,
  removeCheckCaseFromAgendaDraft,
  resetEphemeralAgendaDraft,
  type AgendaDraftItem,
  type AgendaDraftState,
  type TrialJumpHandle,
} from './trialLink';

export const VALIDATION_CANONICAL_VERSION = 'w31.1';
const VALIDATION_MAX_OFFSET = 2_147_483_600;
const VALIDATION_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const STRICT_ISO_RE =
  /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|([+-])(\d{2}):(\d{2}))$/;

export type ValidationFlowStage = 'checks' | 'counter' | 'impact' | 'materials';

export type ValidationTaskStatus =
  | 'idle'
  | 'loading'
  | 'ready'
  | 'waiting_input'
  | 'kept_pending'
  | 'cancelled'
  | 'stale'
  | 'error';

export interface ValidationApiTransport {
  createAgentTask(
    sessionId: string,
    payload: ValidationCreateRequest,
    signal?: AbortSignal,
  ): Promise<AgentCreatedResponse>;
  submitAgentCandidates(
    sessionId: string,
    taskId: string,
    payload: ValidationCandidatesRequest,
    signal?: AbortSignal,
  ): Promise<AgentSubmittedResponse>;
  getAgentTaskStatus(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentStatusResponse>;
  resumeValidationTask(
    sessionId: string,
    taskId: string,
    payload: ValidationResumeRequest,
    signal?: AbortSignal,
  ): Promise<ValidationResumedResponse>;
  cancelAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentTerminalResponse>;
  releaseAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentReleasedResponse>;
}

export type ValidationFlowApi = AuditScopeReader & Partial<ValidationApiTransport>;

export interface LoadedValidationSnapshot {
  generation: number;
  scope: {
    kb_id: string;
    old_doc: { doc_id: string; version: string };
    meeting: { meeting_id: string; offset: number };
    new_doc: { doc_id: string; version: string };
  };
  snapshot: string;
  oldDoc: { doc_id: string; version: string; chunks: AuditChunkItem[] };
  newDoc: { doc_id: string; version: string; chunks: AuditChunkItem[] };
  meeting: HistoryMeetingItem;
  utterances: MeetingUtterance[];
  totalChunks: number;
  transcriptUtf16: number;
  totalUtf16: number;
}

export interface ActiveValidationTask {
  sessionId: string;
  taskId: string;
  generation: number;
  snapshot: string;
  pauseId: string | null;
  pendingSlots: number[];
}

export interface ValidationOrderInput {
  orderType: OrderType;
  paymentState: PaymentState;
  elapsedMinutes: number;
}

export interface ValidationFlowMaterials {
  kbId: string;
  oldDoc: DocInput;
  meetingUtterances: MeetingUtteranceInput[];
  newDoc: DocInput;
  initialSnapshotKey?: string;
  meetingMeta?: {
    id: string;
    title?: string | null;
    offset?: number;
    started_at: string;
    ended_at: string;
  };
}

export interface ValidationFlowProps {
  api?: ValidationFlowApi | null;
  knowledgeBases?: KnowledgeBaseSummary[];
  onSelectKb?: (id: string) => void;
  documents?: KbDocumentSummary[];
  meetings?: Array<HistoryMeetingItem & { offset: number }>;
  initialSelection?: {
    kbId?: string;
    oldDocId?: string;
    meetingId?: string;
    meetingOffset?: number;
    newDocId?: string;
  };
  initialMaterials?: ValidationFlowMaterials;
  initialDraftVersion?: DraftVersion;
  initialOrderType?: OrderType;
  initialPaymentState?: PaymentState;
  initialElapsedMinutes?: number;
  initialStage?: ValidationFlowStage;
  controlledStage?: ValidationFlowStage;
  stageSyncNonce?: number;
  onStageChange?: (stage: ValidationFlowStage) => void;
  autoStartTask?: boolean;
  darkMode?: boolean;
  agentBuildEnabled?: boolean;
  auditBuildEnabled?: boolean;
  lineageBuildEnabled?: boolean;
  validationBuildEnabled?: boolean;
  localFilesBuildEnabled?: boolean;
  targetObjectScope?: TargetObjectScope;
  onTaskStateChange?: (status: ValidationTaskStatus) => void;
}

interface PendingMaterialPick {
  pickToken: string;
  scopeSnapshot: string;
  files: AgentMaterialPickPreviewFile[];
  rejected: AgentMaterialRejectedEntry[];
}

const STAGE_TABS: ReadonlyArray<{ id: ValidationFlowStage; label: string }> = [
  { id: 'checks', label: '验收用例' },
  { id: 'counter', label: '反例推演' },
  { id: 'impact', label: '研发影响' },
  { id: 'materials', label: '材料与授权' },
];

const ORDER_LABELS: Record<OrderType, string> = {
  normal: '普通订单',
  seckill: '秒杀订单',
  stock: '存量订单',
};

const PAYMENT_LABELS: Record<PaymentState, string> = {
  unpaid_confirmed: '确认未付',
  paid: '已支付',
  payment_unknown: '支付态未知',
};

function inferDraftVersion(version: string | undefined): DraftVersion {
  if (typeof version === 'string' && /^v?3\b/i.test(version.trim())) {
    return 'v3';
  }
  return 'v4';
}

function clampMinutes(raw: number): number {
  if (!Number.isFinite(raw)) return 18;
  return Math.max(0, Math.min(35, Math.round(raw)));
}

function parseStrictIsoMs(value: string | null | undefined): number {
  if (typeof value !== 'string') return NaN;
  const match = STRICT_ISO_RE.exec(value);
  if (!match) return NaN;
  const datePart = match[1]!;
  const day = new Date(`${datePart}T00:00:00.000Z`);
  if (!Number.isFinite(day.valueOf()) || !day.toISOString().startsWith(`${datePart}T`)) {
    return NaN;
  }
  if (match[2]) {
    const tzHours = Number(match[3]);
    const tzMinutes = Number(match[4]);
    if (tzHours > 23 || tzMinutes > 59) return NaN;
  }
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? Math.trunc(ms) : NaN;
}

function toUtcIsoMs(value: string | null | undefined): string {
  const ms = parseStrictIsoMs(value);
  if (!Number.isFinite(ms)) {
    throw new AuditSnapshotError('INVALID_SCOPE', '会议时间戳格式非法');
  }
  return new Date(ms).toISOString();
}

async function sha256HexUtf8(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const cryptoObj = globalThis.crypto;
  if (!cryptoObj?.subtle) {
    throw new AuditSnapshotError('UNAVAILABLE', '当前环境不支持 SHA-256 校验');
  }
  const hashBuf = await cryptoObj.subtle.digest('SHA-256', bytes);
  const arr = new Uint8Array(hashBuf);
  let hex = '';
  for (let i = 0; i < arr.length; i += 1) {
    hex += arr[i]!.toString(16).padStart(2, '0');
  }
  return hex;
}

function normalizeChunks(rawDetail: unknown): AuditChunkItem[] {
  const chunksRaw = (rawDetail as { chunks?: unknown[] } | null)?.chunks;
  if (!Array.isArray(chunksRaw) || chunksRaw.length === 0) {
    throw new AuditSnapshotError('STALE', '文档切片为空或已失效，请刷新重选');
  }
  const seen = new Set<string>();
  const out: AuditChunkItem[] = [];
  for (const raw of chunksRaw) {
    const obj = raw as { chunk_id?: unknown; id?: unknown; heading_path?: unknown; content?: unknown };
    const cid =
      typeof obj.chunk_id === 'string' && obj.chunk_id
        ? obj.chunk_id
        : typeof obj.id === 'string'
          ? obj.id
          : '';
    if (!cid || !VALIDATION_ID_RE.test(cid) || seen.has(cid)) {
      throw new AuditSnapshotError('STALE', '文档切片标识异常或重复');
    }
    seen.add(cid);
    const heading = typeof obj.heading_path === 'string' ? obj.heading_path : '';
    const content = typeof obj.content === 'string' ? obj.content : '';
    if (hasLoneSurrogate(cid) || hasLoneSurrogate(heading) || hasLoneSurrogate(content)) {
      throw new AuditSnapshotError('INVALID_SCOPE', '文档内容包含孤立代理码元');
    }
    out.push({ chunk_id: cid, heading_path: heading, content });
  }
  return out;
}

async function buildDocProjection(
  docId: string,
  version: string,
  chunks: readonly AuditChunkItem[],
): Promise<{ proj: [string, string, Array<[string, string, string]>]; utf16: number }> {
  let utf16 = 0;
  const rows: Array<[string, string, string]> = [];
  for (const c of chunks) {
    utf16 += c.content.length;
    rows.push([c.chunk_id, c.heading_path || '', await sha256HexUtf8(c.content)]);
  }
  rows.sort((a, b) => {
    if (a[0] !== b[0]) return a[0] < b[0] ? -1 : 1;
    if (a[1] !== b[1]) return a[1] < b[1] ? -1 : 1;
    return 0;
  });
  return { proj: [docId, version || '', rows], utf16 };
}

/**
 * Computes the exact cross-end `w31.1` SHA-256 canonical digest matching
 * `backend/app/agent/scope.py#compute_w31_canonical_digest` (`VALIDATION_HTTP.md §2`).
 *
 * 7-element `meeting_proj`:
 * `[meeting_id, offset, title ?? "", utcMsIso(started_at), utcMsIso(ended_at), rows.length, rows]`
 */
export async function computeValidationCanonicalDigest(params: {
  kb_id: string;
  old_doc: { doc_id: string; version: string; chunks: readonly AuditChunkItem[] };
  meeting: {
    meeting_id: string;
    offset: number;
    title?: string | null;
    started_at: string;
    ended_at: string;
  };
  utterances: readonly MeetingUtterance[];
  new_doc: { doc_id: string; version: string; chunks: readonly AuditChunkItem[] };
}): Promise<{ snapshot: string; transcriptUtf16: number; totalUtf16: number; totalChunks: number }> {
  if (
    !VALIDATION_ID_RE.test(params.kb_id) ||
    !VALIDATION_ID_RE.test(params.old_doc.doc_id) ||
    !VALIDATION_ID_RE.test(params.new_doc.doc_id) ||
    !VALIDATION_ID_RE.test(params.meeting.meeting_id)
  ) {
    throw new AuditSnapshotError('INVALID_SCOPE', '作用域标识格式非法');
  }
  const oldBuilt = await buildDocProjection(
    params.old_doc.doc_id,
    params.old_doc.version,
    params.old_doc.chunks,
  );
  const newBuilt = await buildDocProjection(
    params.new_doc.doc_id,
    params.new_doc.version,
    params.new_doc.chunks,
  );

  const title = typeof params.meeting.title === 'string' ? params.meeting.title : '';
  if (hasLoneSurrogate(title)) {
    throw new AuditSnapshotError('INVALID_SCOPE', '会议标题包含孤立代理码元');
  }
  const startedMs = parseStrictIsoMs(params.meeting.started_at);
  const endedMs = parseStrictIsoMs(params.meeting.ended_at);
  if (!Number.isFinite(startedMs) || !Number.isFinite(endedMs) || startedMs > endedMs) {
    throw new AuditSnapshotError('INVALID_SCOPE', '会议时间范围非法');
  }
  const startedIso = toUtcIsoMs(params.meeting.started_at);
  const endedIso = toUtcIsoMs(params.meeting.ended_at);

  let transcriptUtf16 = 0;
  const seenUttIds = new Set<string>();
  const meetingRows: Array<[number, string, string, number, number, string]> = [];
  for (let i = 0; i < params.utterances.length; i += 1) {
    const u = params.utterances[i]!;
    if ((u as { is_mock?: boolean }).is_mock === true) {
      throw new AuditSnapshotError('STALE', '存在模拟转写记录，已拒绝');
    }
    if (!u.utterance_id || !VALIDATION_ID_RE.test(u.utterance_id) || seenUttIds.has(u.utterance_id)) {
      throw new AuditSnapshotError('STALE', '转写标识缺失、非法或重复');
    }
    seenUttIds.add(u.utterance_id);
    if (u.meeting_id && u.meeting_id !== params.meeting.meeting_id) {
      throw new AuditSnapshotError('STALE', '转写归属会议不一致');
    }
    if (
      typeof u.start_ms !== 'number' ||
      !Number.isSafeInteger(u.start_ms) ||
      u.start_ms < 0 ||
      typeof u.end_ms !== 'number' ||
      !Number.isSafeInteger(u.end_ms) ||
      u.end_ms < u.start_ms
    ) {
      throw new AuditSnapshotError('STALE', '转写时间戳异常');
    }
    const text = typeof u.text === 'string' ? u.text : '';
    const speakerId = typeof u.speaker_id === 'string' ? u.speaker_id : '';
    if (hasLoneSurrogate(u.utterance_id) || hasLoneSurrogate(speakerId) || hasLoneSurrogate(text)) {
      throw new AuditSnapshotError('INVALID_SCOPE', '转写内容包含孤立代理码元');
    }
    transcriptUtf16 += text.length;
    meetingRows.push([i, u.utterance_id, speakerId, u.start_ms, u.end_ms, await sha256HexUtf8(text)]);
  }

  const totalChunks = params.old_doc.chunks.length + params.new_doc.chunks.length;
  const totalUtf16 = transcriptUtf16 + oldBuilt.utf16 + newBuilt.utf16;
  const meetingProj: [string, number, string, string, string, number, typeof meetingRows] = [
    params.meeting.meeting_id,
    params.meeting.offset,
    title,
    startedIso,
    endedIso,
    meetingRows.length,
    meetingRows,
  ];
  const payload = [
    VALIDATION_CANONICAL_VERSION,
    params.kb_id,
    oldBuilt.proj,
    meetingProj,
    newBuilt.proj,
  ];
  const snapshot = await sha256HexUtf8(JSON.stringify(payload));
  return { snapshot, transcriptUtf16, totalUtf16, totalChunks };
}

export async function loadValidationSnapshot(
  api: AuditScopeReader,
  selection: AuditScopeSelection,
  generation: number,
  signal?: AbortSignal,
): Promise<LoadedValidationSnapshot> {
  validateAuditSelection(selection);
  if (
    !VALIDATION_ID_RE.test(selection.kb_id) ||
    !VALIDATION_ID_RE.test(selection.old_doc.doc_id) ||
    !VALIDATION_ID_RE.test(selection.new_doc.doc_id) ||
    !VALIDATION_ID_RE.test(selection.meeting.meeting_id) ||
    selection.meeting.offset > VALIDATION_MAX_OFFSET
  ) {
    throw new AuditSnapshotError('INVALID_SCOPE', '作用域标识或分页偏移超出允许范围');
  }
  signal?.throwIfAborted();

  // 1. Validate KB exists, enabled, non-mock before reading body.
  const kbsRes = await api.listKnowledgeBases(signal);
  signal?.throwIfAborted();
  const kb = (kbsRes.items ?? []).find((item) => item.id === selection.kb_id);
  if (!kb || kb.enabled !== true || (kb as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('INVALID_SCOPE', '所选知识库已禁用、不存在或为模拟库');
  }

  // 2. Validate both documents belong to the same KB and pre-check chunk count budget.
  const docs = await api.listKbDocuments(selection.kb_id, signal);
  signal?.throwIfAborted();
  const docMap = new Map<string, KbDocumentSummary>(docs.map((d) => [d.id, d]));
  const oldMeta = docMap.get(selection.old_doc.doc_id);
  const newMeta = docMap.get(selection.new_doc.doc_id);
  if (!oldMeta || !eligibleDocument(oldMeta, selection.kb_id)) {
    throw new AuditSnapshotError('INVALID_SCOPE', '旧稿不可用或不属于当前知识库');
  }
  if (!newMeta || !eligibleDocument(newMeta, selection.kb_id)) {
    throw new AuditSnapshotError('INVALID_SCOPE', '新稿不可用或不属于当前知识库');
  }
  verifyDocumentIdentity(selection.old_doc, oldMeta);
  verifyDocumentIdentity(selection.new_doc, newMeta);
  if (oldMeta.chunk_count + newMeta.chunk_count > AUDIT_MAX_DOC_CHUNKS) {
    throw new AuditSnapshotError('TOO_LARGE', '两份文档合计超过 400 个切片上限，未读取正文');
  }

  // 3. Validate meeting metadata and utterance budget before reading full body.
  const page1 = await api.listMeetings(
    { limit: AUDIT_PAGE_LIMIT, offset: selection.meeting.offset },
    signal,
  );
  signal?.throwIfAborted();
  const matches1 = (page1.items ?? []).filter((m) => m.id === selection.meeting.meeting_id);
  if (matches1.length !== 1) {
    throw new AuditSnapshotError('STALE', '所选主会已移动或不存在');
  }
  const mtgBefore = matches1[0]!;
  if (!eligibleMeeting(mtgBefore) || (mtgBefore as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('INVALID_SCOPE', '主会必须为已结束的真实 live 会议');
  }
  if (mtgBefore.utterance_count > AUDIT_MAX_UTTERANCES) {
    throw new AuditSnapshotError('TOO_LARGE', '主会转写超过 6,000 句上限，未读取正文');
  }

  // 4. Read full bodies.
  const [oldDetail, newDetail, utterances] = await Promise.all([
    api.getDocumentDetail(selection.old_doc.doc_id, signal),
    api.getDocumentDetail(selection.new_doc.doc_id, signal),
    api.getMeetingUtterances(selection.meeting.meeting_id, signal),
  ]);
  signal?.throwIfAborted();

  // 5. Post-read metadata consistency re-check (409 / STALE on any drift).
  const [kbsAfterRes, docsAfter, page2] = await Promise.all([
    api.listKnowledgeBases(signal),
    api.listKbDocuments(selection.kb_id, signal),
    api.listMeetings({ limit: AUDIT_PAGE_LIMIT, offset: selection.meeting.offset }, signal),
  ]);
  signal?.throwIfAborted();
  const kbAfter = (kbsAfterRes.items ?? []).find((item) => item.id === selection.kb_id);
  if (!kbAfter || kbAfter.enabled !== true || (kbAfter as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('STALE', '读取期间知识库已变更或禁用，请刷新重选');
  }
  const docMapAfter = new Map<string, KbDocumentSummary>(docsAfter.map((d) => [d.id, d]));
  const oldAfter = docMapAfter.get(selection.old_doc.doc_id);
  const newAfter = docMapAfter.get(selection.new_doc.doc_id);
  if (
    !oldAfter ||
    !eligibleDocument(oldAfter, selection.kb_id) ||
    oldAfter.chunk_count !== oldMeta.chunk_count ||
    !newAfter ||
    !eligibleDocument(newAfter, selection.kb_id) ||
    newAfter.chunk_count !== newMeta.chunk_count
  ) {
    throw new AuditSnapshotError('STALE', '读取期间文档元数据已变更，请刷新重选');
  }
  const matches2 = (page2.items ?? []).filter((m) => m.id === selection.meeting.meeting_id);
  if (
    matches2.length !== 1 ||
    !eligibleMeeting(matches2[0]!) ||
    (matches2[0] as { is_mock?: boolean }).is_mock === true ||
    matches2[0]!.utterance_count !== mtgBefore.utterance_count ||
    (matches2[0]!.title ?? '') !== (mtgBefore.title ?? '') ||
    matches2[0]!.started_at !== mtgBefore.started_at ||
    matches2[0]!.ended_at !== mtgBefore.ended_at
  ) {
    throw new AuditSnapshotError('STALE', '读取期间主会发生变化，已取消本次核查');
  }
  if (utterances.length !== mtgBefore.utterance_count) {
    throw new AuditSnapshotError('STALE', '主会句数与目录不一致，请刷新重选');
  }

  verifyDocumentIdentity(selection.old_doc, oldAfter);
  verifyDocumentIdentity(selection.new_doc, newAfter);
  verifyDocumentIdentity(selection.old_doc, oldDetail.document ?? oldDetail);
  verifyDocumentIdentity(selection.new_doc, newDetail.document ?? newDetail);
  const oldChunks = normalizeChunks(oldDetail);
  const newChunks = normalizeChunks(newDetail);
  if (oldChunks.length !== oldMeta.chunk_count || newChunks.length !== newMeta.chunk_count) {
    throw new AuditSnapshotError('STALE', '文档切片数与目录不一致，请刷新重选');
  }
  if (oldChunks.length + newChunks.length > AUDIT_MAX_DOC_CHUNKS) {
    throw new AuditSnapshotError('TOO_LARGE', '两份文档合计超过 400 个切片上限');
  }

  const digested = await computeValidationCanonicalDigest({
    kb_id: selection.kb_id,
    old_doc: {
      doc_id: selection.old_doc.doc_id,
      version: selection.old_doc.version,
      chunks: oldChunks,
    },
    meeting: {
      meeting_id: selection.meeting.meeting_id,
      offset: selection.meeting.offset,
      title: mtgBefore.title ?? '',
      started_at: mtgBefore.started_at ?? '',
      ended_at: mtgBefore.ended_at ?? '',
    },
    utterances,
    new_doc: {
      doc_id: selection.new_doc.doc_id,
      version: selection.new_doc.version,
      chunks: newChunks,
    },
  });

  if (digested.transcriptUtf16 > AUDIT_MAX_TRANSCRIPT_UTF16) {
    throw new AuditSnapshotError('TOO_LARGE', '主会转写超过 240,000 字符上限');
  }
  if (digested.totalUtf16 > AUDIT_MAX_TOTAL_UTF16) {
    throw new AuditSnapshotError('TOO_LARGE', '三份材料合计超过 600,000 字符上限');
  }

  return {
    generation,
    scope: {
      kb_id: selection.kb_id,
      old_doc: { doc_id: selection.old_doc.doc_id, version: selection.old_doc.version },
      meeting: { meeting_id: selection.meeting.meeting_id, offset: selection.meeting.offset },
      new_doc: { doc_id: selection.new_doc.doc_id, version: selection.new_doc.version },
    },
    snapshot: digested.snapshot,
    oldDoc: {
      doc_id: selection.old_doc.doc_id,
      version: selection.old_doc.version,
      chunks: oldChunks,
    },
    newDoc: {
      doc_id: selection.new_doc.doc_id,
      version: selection.new_doc.version,
      chunks: newChunks,
    },
    meeting: mtgBefore,
    utterances,
    totalChunks: digested.totalChunks,
    transcriptUtf16: digested.transcriptUtf16,
    totalUtf16: digested.totalUtf16,
  };
}

function hasFullValidationTransport(
  api: ValidationFlowApi | null | undefined,
): api is AuditScopeReader & ValidationApiTransport {
  if (!api) return false;
  return (
    typeof api.createAgentTask === 'function' &&
    typeof api.submitAgentCandidates === 'function' &&
    typeof api.getAgentTaskStatus === 'function' &&
    typeof api.resumeValidationTask === 'function' &&
    typeof api.cancelAgentTask === 'function' &&
    typeof api.releaseAgentTask === 'function'
  );
}

function toMeetingUtteranceInputs(rows: readonly MeetingUtterance[]): MeetingUtteranceInput[] {
  return rows.map((u, idx) => ({
    utterance_id: u.utterance_id,
    speaker_id: u.speaker_id,
    speaker_name: u.speaker_name,
    text: u.text,
    start_ms: u.start_ms,
    end_ms: u.end_ms,
    row: idx,
    row_index: idx,
  }));
}

function toContractUtterances(
  meetingId: string,
  rows: readonly MeetingUtteranceInput[],
): MeetingUtterance[] {
  return rows.map((u, idx) => ({
    utterance_id: u.utterance_id,
    meeting_id: meetingId,
    speaker_id: u.speaker_id ?? '',
    speaker_name: u.speaker_name ?? '发言人',
    speaker_color: '#2563eb',
    channel: 'loopback',
    text: u.text,
    start_ms: typeof u.start_ms === 'number' ? u.start_ms : idx * 1000,
    end_ms: typeof u.end_ms === 'number' ? u.end_ms : idx * 1000 + 1000,
  }));
}

function buildSuiteForMaterials(
  materials: ValidationFlowMaterials,
  draftVersion: DraftVersion,
): TestCaseSuiteResult {
  return buildBenchmarkTestCases({
    oldDoc: materials.oldDoc,
    meetingUtterances: materials.meetingUtterances,
    newDoc: materials.newDoc,
    draftVersion,
  });
}

function detectSameNameMaterialSwap(
  matchedFiles: readonly AgentMaterialMatchedFile[],
  expectedRefs: readonly string[],
  expectedByName: Readonly<Record<string, string>>,
): boolean {
  for (const file of matchedFiles) {
    if (expectedRefs.length > 0 && !expectedRefs.includes(file.materialRef)) {
      return true;
    }
    const cleanName = sanitizeMaterialDisplayName(file.displayName);
    const expected = expectedByName[cleanName] ?? expectedByName[file.displayName];
    if (expected !== undefined && expected !== file.materialRef) {
      return true;
    }
  }
  return false;
}

export function ValidationFlow({
  api = null,
  knowledgeBases = [],
  onSelectKb,
  documents = [],
  meetings = [],
  initialSelection,
  initialMaterials,
  initialDraftVersion,
  initialOrderType = 'normal',
  initialPaymentState = 'unpaid_confirmed',
  initialElapsedMinutes = 18,
  initialStage,
  controlledStage,
  stageSyncNonce,
  onStageChange,
  autoStartTask = false,
  darkMode = false,
  agentBuildEnabled,
  auditBuildEnabled,
  lineageBuildEnabled,
  validationBuildEnabled,
  localFilesBuildEnabled,
  targetObjectScope,
  onTaskStateChange,
}: ValidationFlowProps) {
  const localFilesBuildAllowed = isW31LocalFilesBuildEnabled(
    agentBuildEnabled,
    auditBuildEnabled,
    lineageBuildEnabled,
    validationBuildEnabled,
    localFilesBuildEnabled,
  );
  const canUseLocalFiles = localFilesBuildAllowed && isAgentMaterialBridgeAvailable();

  const resolvedInitialDraft: DraftVersion =
    initialDraftVersion ?? inferDraftVersion(initialMaterials?.newDoc.version);

  const [selectedKbId, setSelectedKbId] = useState(
    initialSelection?.kbId ?? initialMaterials?.kbId ?? '',
  );
  const [oldDocId, setOldDocId] = useState(
    initialSelection?.oldDocId ?? initialMaterials?.oldDoc.doc_id ?? '',
  );
  const [meetingId, setMeetingId] = useState(
    initialSelection?.meetingId ?? initialMaterials?.meetingMeta?.id ?? '',
  );
  const [meetingOffset, setMeetingOffset] = useState(
    initialSelection?.meetingOffset ?? initialMaterials?.meetingMeta?.offset ?? 0,
  );
  const [newDocId, setNewDocId] = useState(
    initialSelection?.newDocId ?? initialMaterials?.newDoc.doc_id ?? '',
  );

  const [draftVersion, setDraftVersion] = useState<DraftVersion>(resolvedInitialDraft);
  const [orderInputs, setOrderInputs] = useState<ValidationOrderInput>({
    orderType: initialOrderType,
    paymentState: initialPaymentState,
    elapsedMinutes: clampMinutes(initialElapsedMinutes),
  });

  const [stage, setStage] = useState<ValidationFlowStage>(
    controlledStage ?? initialStage ?? (initialMaterials ? 'checks' : 'materials'),
  );
  const prevControlledRef = useRef<{ stage?: ValidationFlowStage; nonce?: number }>({
    stage: controlledStage,
    nonce: stageSyncNonce,
  });

  useEffect(() => {
    if (
      controlledStage !== undefined &&
      (prevControlledRef.current.stage !== controlledStage ||
        prevControlledRef.current.nonce !== stageSyncNonce)
    ) {
      prevControlledRef.current = { stage: controlledStage, nonce: stageSyncNonce };
      setStage(controlledStage);
    }
  }, [controlledStage, stageSyncNonce]);

  const navigateStage = useCallback(
    (nextStage: ValidationFlowStage) => {
      setStage(nextStage);
      onStageChange?.(nextStage);
    },
    [onStageChange],
  );

  const [materials, setMaterials] = useState<ValidationFlowMaterials | null>(
    initialMaterials ?? null,
  );
  const [suite, setSuite] = useState<TestCaseSuiteResult | null>(() =>
    initialMaterials && inferDraftVersion(initialMaterials.newDoc.version) === resolvedInitialDraft
      ? buildSuiteForMaterials(initialMaterials, resolvedInitialDraft)
      : null,
  );
  const initialSnapshot = initialMaterials?.initialSnapshotKey ?? '0'.repeat(64);
  const [snapshotKey, setSnapshotKey] = useState<string>(initialSnapshot);
  const [sourceRevision, setSourceRevision] = useState<number>(1);
  const [sourcesWithdrawn, setSourcesWithdrawn] = useState<boolean>(false);
  const [focusedCaseId, setFocusedCaseId] = useState<string | null>(null);
  const [focusNonce, setFocusNonce] = useState<number>(0);
  const [jumpNonce, setJumpNonce] = useState<number>(0);
  const [agendaDraft, setAgendaDraft] = useState<AgendaDraftState>(() =>
    createEphemeralAgendaDraft(initialSnapshot),
  );
  const [selectedImpactCategory, setSelectedImpactCategory] =
    useState<AgentMaterialCategory>('timeout_constant');

  const [taskStatus, setTaskStatus] = useState<ValidationTaskStatus>(
    suite ? 'ready' : 'idle',
  );
  const [taskError, setTaskError] = useState<string | null>(null);
  const [activeTask, setActiveTask] = useState<ActiveValidationTask | null>(null);

  const [materialStatus, setMaterialStatus] = useState<ImpactMaterialStatus>(() =>
    canUseLocalFiles ? 'unrequested' : 'unavailable',
  );
  const [pendingPick, setPendingPick] = useState<PendingMaterialPick | null>(null);
  const [selectedPreviewIds, setSelectedPreviewIds] = useState<string[]>([]);
  const [authorizedFiles, setAuthorizedFiles] = useState<AgentMaterialAuthorizedFile[]>([]);
  const [matchedFiles, setMatchedFiles] = useState<AgentMaterialMatchedFile[]>([]);
  const [materialNotice, setMaterialNotice] = useState<string | null>(null);

  const clearBusinessScope = useCallback(() => {
    setMaterials(null);
    setSuite(null);
    setSnapshotKey('0'.repeat(64));
    setFocusedCaseId(null);
    setAgendaDraft(createEphemeralAgendaDraft('0'.repeat(64)));
    setSourceRevision((r) => r + 1);
    setJumpNonce((n) => n + 1);
    setActiveTask(null);
  }, []);

  const sessionCtrlRef = useRef<AgentSessionController | null>(null);
  if (sessionCtrlRef.current === null) {
    sessionCtrlRef.current = new AgentSessionController();
  }
  const activeTaskRef = useRef<ActiveValidationTask | null>(null);
  activeTaskRef.current = activeTask;
  const grantIdRef = useRef<string | null>(null);
  const hasPickOrGrantRef = useRef<boolean>(false);
  const pickingRef = useRef(false);
  const materialOpSeqRef = useRef<number>(0);
  const apiRef = useRef<ValidationFlowApi | null>(api);
  apiRef.current = api;

  useEffect(() => {
    onTaskStateChange?.(taskStatus);
  }, [taskStatus, onTaskStateChange]);

  // Keep materialStatus aligned if local files gate becomes unavailable.
  useEffect(() => {
    if (!canUseLocalFiles && materialStatus !== 'unavailable') {
      grantIdRef.current = null;
      materialOpSeqRef.current += 1;
      hasPickOrGrantRef.current = false;
      pickingRef.current = false;
      setPendingPick(null);
      setSelectedPreviewIds([]);
      setAuthorizedFiles([]);
      setMatchedFiles([]);
      setMaterialStatus('unavailable');
    } else if (canUseLocalFiles && materialStatus === 'unavailable') {
      setMaterialStatus('unrequested');
    }
  }, [canUseLocalFiles, materialStatus]);

  const cleanupBackendTaskBestEffort = useCallback(
    async (flowApi: ValidationFlowApi | null | undefined, task: ActiveValidationTask | null) => {
      if (!task || !hasFullValidationTransport(flowApi)) return;
      try {
        await flowApi.cancelAgentTask(task.sessionId, task.taskId, task.generation);
      } catch {
        // Best-effort task cleanup
      }
      try {
        await flowApi.releaseAgentTask(task.sessionId, task.taskId, task.generation);
      } catch {
        // Best-effort task cleanup
      }
    },
    [],
  );

  const revokeLocalMaterials = useCallback(
    (
      nextStatus: Exclude<ImpactMaterialStatus, 'authorized'>,
      notice?: string | null,
      options?: { forceBridgeRevoke?: boolean },
    ) => {
      const currentGrantId = grantIdRef.current;
      const shouldInvokeBridge =
        canUseLocalFiles &&
        (options?.forceBridgeRevoke === true ||
          Boolean(currentGrantId) ||
          hasPickOrGrantRef.current || pickingRef.current);

      materialOpSeqRef.current += 1;
      grantIdRef.current = null;
      hasPickOrGrantRef.current = false;
      pickingRef.current = false;
      setPendingPick(null);
      setSelectedPreviewIds([]);
      setAuthorizedFiles([]);
      setMatchedFiles([]);
      setMaterialStatus(nextStatus);
      if (notice !== undefined) {
        setMaterialNotice(notice);
      }

      if (shouldInvokeBridge && typeof window !== 'undefined') {
        const bridge = window.copilotBridge?.agentMaterial;
        if (bridge && typeof bridge.revoke === 'function') {
          void bridge
            .revoke(currentGrantId ? { grantId: currentGrantId } : undefined)
            .catch(() => {});
        }
      }
    },
    [canUseLocalFiles],
  );

  // Invalidate synchronously before a late pick/authorize/match can restore the
  // previous grant. The native picker itself can blur the main window, so clear
  // any earlier grant *before* opening it and let only that dialog finish.
  useLayoutEffect(() => {
    if (!canUseLocalFiles) return;
    const clearFiles = () => {
      if (!hasPickOrGrantRef.current && !pickingRef.current) return;
      revokeLocalMaterials('revoked', '文件授权已撤销，需要时请重新选择文件。');
    };
    const onBlur = () => {
      if (!pickingRef.current) clearFiles();
    };
    const onVisibility = () => {
      if (document.hidden || document.visibilityState === 'hidden') clearFiles();
    };
    window.addEventListener('blur', onBlur);
    window.addEventListener('w31-materials-revoked', clearFiles);
    window.addEventListener('pagehide', clearFiles);
    document.addEventListener('freeze', clearFiles);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.removeEventListener('blur', onBlur);
      window.removeEventListener('w31-materials-revoked', clearFiles);
      window.removeEventListener('pagehide', clearFiles);
      document.removeEventListener('freeze', clearFiles);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [canUseLocalFiles, revokeLocalMaterials]);

  // Cleanup active backend task & local file authorization on unmount.
  useLayoutEffect(() => {
    const sess = sessionCtrlRef.current;
    return () => {
      void cleanupBackendTaskBestEffort(apiRef.current, activeTaskRef.current);
      sess?.resetSession();
      materialOpSeqRef.current += 1;
      if (
        canUseLocalFiles &&
        (grantIdRef.current || hasPickOrGrantRef.current || pickingRef.current) &&
        typeof window !== 'undefined' &&
        typeof window.copilotBridge?.agentMaterial?.revoke === 'function'
      ) {
        void window.copilotBridge.agentMaterial
          .revoke(grantIdRef.current ? { grantId: grantIdRef.current } : undefined)
          .catch(() => {});
      }
    };
  }, [canUseLocalFiles, cleanupBackendTaskBestEffort]);

  // Compute canonical w31.1 digest when initialMaterials are provided.
  useEffect(() => {
    if (!initialMaterials) return;
    const session = sessionCtrlRef.current!;
    const { sessionId, generation } = session;
    let cancelled = false;
    const meta = initialMaterials.meetingMeta ?? {
      id: 'mtg_initial',
      title: '',
      offset: 0,
      started_at: '2026-12-28T06:00:00.000Z',
      ended_at: '2026-12-28T06:30:00.000Z',
    };
    const contractUtts = toContractUtterances(meta.id, initialMaterials.meetingUtterances);
    void computeValidationCanonicalDigest({
      kb_id: initialMaterials.kbId,
      old_doc: {
        doc_id: initialMaterials.oldDoc.doc_id,
        version: initialMaterials.oldDoc.version,
        chunks: initialMaterials.oldDoc.chunks,
      },
      meeting: {
        meeting_id: meta.id,
        offset: meta.offset ?? 0,
        title: meta.title ?? '',
        started_at: meta.started_at,
        ended_at: meta.ended_at,
      },
      utterances: contractUtts,
      new_doc: {
        doc_id: initialMaterials.newDoc.doc_id,
        version: initialMaterials.newDoc.version,
        chunks: initialMaterials.newDoc.chunks,
      },
    })
      .then((res) => {
        if (cancelled || !session.isCurrent(sessionId, generation)) return;
        setSnapshotKey(res.snapshot);
        setAgendaDraft(createEphemeralAgendaDraft(res.snapshot));
      })
      .catch(() => {
        // Keep deterministic placeholder when test fixture omits timestamps
      });
    return () => {
      cancelled = true;
    };
  }, [initialMaterials]);

  const submitValidationTaskToBackend = useCallback(
    async (
      flowApi: ValidationFlowApi,
      params: {
        scope: LoadedValidationSnapshot['scope'];
        snapshot: string;
        targetSuite: TestCaseSuiteResult;
      },
    ) => {
      if (!hasFullValidationTransport(flowApi)) return;
      const sess = sessionCtrlRef.current!;
      const prevTask = activeTaskRef.current;
      void cleanupBackendTaskBestEffort(flowApi, prevTask);
      const op = sess.beginOperation();
      setTaskStatus('loading');
      setTaskError(null);

      try {
        const created = await flowApi.createAgentTask(
          op.sessionId,
          {
            request_id: createAgentSessionId(),
            kind: 'validation',
            generation: op.generation,
            scope: params.scope,
            snapshot: params.snapshot,
          },
          op.signal,
        );
        if (!op.isCurrent()) {
          void cleanupBackendTaskBestEffort(flowApi, {
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: created.generation,
            snapshot: created.snapshot,
            pauseId: null,
            pendingSlots: [],
          });
          return;
        }

        // Strictly opaque business candidates ONLY (zero code snippets, filenames, paths, or grantIds).
        const candidates = params.targetSuite.toCandidates();
        extractValidatedCandidateSlots('validation', candidates);

        const submitted = await flowApi.submitAgentCandidates(
          op.sessionId,
          created.task_id,
          {
            generation: created.generation,
            snapshot: created.snapshot,
            items: candidates,
          },
          op.signal,
        );
        if (!op.isCurrent()) {
          void cleanupBackendTaskBestEffort(flowApi, {
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: created.generation,
            snapshot: created.snapshot,
            pauseId: null,
            pendingSlots: [],
          });
          return;
        }

        if (submitted.state === 'WAITING_INPUT') {
          const st = await flowApi.getAgentTaskStatus(
            op.sessionId,
            created.task_id,
            created.generation,
            op.signal,
          );
          if (!op.isCurrent()) {
            void cleanupBackendTaskBestEffort(flowApi, {
              sessionId: op.sessionId,
              taskId: created.task_id,
              generation: created.generation,
              snapshot: created.snapshot,
              pauseId: null,
              pendingSlots: [],
            });
            return;
          }
          if (st.state === 'WAITING_INPUT') {
            setTaskStatus('waiting_input');
            setActiveTask({
              sessionId: op.sessionId,
              taskId: created.task_id,
              generation: created.generation,
              snapshot: created.snapshot,
              pauseId: st.pause_id,
              pendingSlots: [...st.slots],
            });
          } else if (st.state !== 'DONE') {
            revokeLocalMaterials('stale', '核查任务已失效，请重新选取材料。');
            clearBusinessScope();
            setSourcesWithdrawn(true);
            setTaskStatus('stale');
            setActiveTask(null);
          } else {
            setTaskStatus('ready');
            setActiveTask({
              sessionId: op.sessionId,
              taskId: created.task_id,
              generation: created.generation,
              snapshot: created.snapshot,
              pauseId: null,
              pendingSlots: [],
            });
          }
        } else {
          setTaskStatus('ready');
          setActiveTask({
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: created.generation,
            snapshot: created.snapshot,
            pauseId: null,
            pendingSlots: [],
          });
        }
        op.finish();
      } catch (err) {
        if (!op.isCurrent()) return;
        op.finish();
        const recovery = classifyAgentError(err);
        if (recovery.shouldClearDraft) {
          clearBusinessScope();
          revokeLocalMaterials(recovery.kind === 'stale' ? 'stale' : 'revoked', recovery.message);
        }
        if (recovery.kind === 'stale') {
          setSourcesWithdrawn(true);
          setTaskStatus('stale');
          setTaskError(recovery.message);
          setActiveTask(null);
        } else {
          setTaskStatus('error');
          setTaskError(recovery.message);
        }
      }
    },
    [cleanupBackendTaskBestEffort, revokeLocalMaterials, clearBusinessScope],
  );

  // Optional autoStartTask when initialMaterials + full transport are explicitly requested.
  const autoStartedRef = useRef(false);
  useEffect(() => {
    if (
      !autoStartTask ||
      autoStartedRef.current ||
      !initialMaterials ||
      !api ||
      !hasFullValidationTransport(api) ||
      snapshotKey === '0'.repeat(64) ||
      !suite
    ) {
      return;
    }
    autoStartedRef.current = true;
    const meta = initialMaterials.meetingMeta ?? {
      id: 'mtg_initial',
      offset: 0,
    };
    void submitValidationTaskToBackend(api, {
      scope: {
        kb_id: initialMaterials.kbId,
        old_doc: {
          doc_id: initialMaterials.oldDoc.doc_id,
          version: initialMaterials.oldDoc.version,
        },
        meeting: {
          meeting_id: meta.id,
          offset: meta.offset ?? 0,
        },
        new_doc: {
          doc_id: initialMaterials.newDoc.doc_id,
          version: initialMaterials.newDoc.version,
        },
      },
      snapshot: snapshotKey,
      targetSuite: suite,
    });
  }, [autoStartTask, initialMaterials, api, snapshotKey, suite, submitValidationTaskToBackend]);

  const startValidationFromSelection = useCallback(async () => {
    if (!api) return;
    if (!selectedKbId || !oldDocId || !meetingId || !newDocId || oldDocId === newDocId) return;

    const oldMeta = documents.find((d) => d.id === oldDocId);
    const newMeta = documents.find((d) => d.id === newDocId);
    if (!oldMeta || !newMeta) return;
    const oldVer = oldMeta.version;
    const newVer = newMeta.version;
    const nextDraft = inferDraftVersion(newVer);

    revokeLocalMaterials(
      canUseLocalFiles ? 'unrequested' : 'unavailable',
      null,
      { forceBridgeRevoke: canUseLocalFiles },
    );
    clearBusinessScope();
    setSourcesWithdrawn(false);
    setTaskStatus('loading');
    setTaskError(null);

    const prevTask = activeTaskRef.current;
    void cleanupBackendTaskBestEffort(api, prevTask);
    const op = sessionCtrlRef.current!.beginOperation();

    try {
      const loaded = await loadValidationSnapshot(
        api,
        {
          kb_id: selectedKbId,
          old_doc: { doc_id: oldDocId, kb_id: selectedKbId, version: oldVer },
          meeting: { meeting_id: meetingId, offset: meetingOffset },
          new_doc: { doc_id: newDocId, kb_id: selectedKbId, version: newVer },
        },
        op.generation,
        op.signal,
      );
      if (!op.isCurrent()) {
        op.finish();
        return;
      }

      const nextMaterials: ValidationFlowMaterials = {
        kbId: loaded.scope.kb_id,
        oldDoc: loaded.oldDoc,
        meetingUtterances: toMeetingUtteranceInputs(loaded.utterances),
        newDoc: loaded.newDoc,
        meetingMeta: {
          id: loaded.meeting.id,
          title: loaded.meeting.title,
          offset: loaded.scope.meeting.offset,
          started_at: loaded.meeting.started_at ?? '',
          ended_at: loaded.meeting.ended_at ?? '',
        },
      };
      const nextSuite = buildSuiteForMaterials(nextMaterials, nextDraft);
      setMaterials(nextMaterials);
      setDraftVersion(nextDraft);
      setSnapshotKey(loaded.snapshot);
      setAgendaDraft(createEphemeralAgendaDraft(loaded.snapshot));
      setSuite(nextSuite);
      setTaskStatus('ready');
      op.finish();

      if (hasFullValidationTransport(api)) {
        await submitValidationTaskToBackend(api, {
          scope: loaded.scope,
          snapshot: loaded.snapshot,
          targetSuite: nextSuite,
        });
      }
      navigateStage('checks');
    } catch (err) {
      if (!op.isCurrent()) return;
      op.finish();
      const msg = err instanceof Error ? err.message : '加载三方验证材料失败';
      const isStale = err instanceof AuditSnapshotError && err.code === 'STALE';
      setTaskStatus(isStale ? 'stale' : 'error');
      setTaskError(msg);
      if (isStale) {
        revokeLocalMaterials('stale', msg);
      }
    }
  }, [
    api,
    canUseLocalFiles,
    cleanupBackendTaskBestEffort,
    clearBusinessScope,
    documents,
    meetingId,
    meetingOffset,
    navigateStage,
    newDocId,
    oldDocId,
    revokeLocalMaterials,
    selectedKbId,
    submitValidationTaskToBackend,
  ]);

  const handleResumeValidation = useCallback(
    async (action: ValidationResumeAction) => {
      const task = activeTaskRef.current;
      if (!task || !api || !hasFullValidationTransport(api)) return;
      const current = () => sessionCtrlRef.current?.isCurrent(task.sessionId, task.generation) &&
        activeTaskRef.current === task;

      if (action === 'reselect' || action === 'cancel') {
        if (task.pauseId) {
          try {
            await api.resumeValidationTask(task.sessionId, task.taskId, {
              generation: task.generation,
              snapshot: task.snapshot,
              pause_id: task.pauseId,
              action,
            });
          } catch {
            // Proceed with local cleanup if backend already expired/released
          }
        }
        if (!current()) return;
        clearBusinessScope();
        setTaskStatus('cancelled');
        revokeLocalMaterials(canUseLocalFiles ? 'unrequested' : 'unavailable', null);
        if (action === 'reselect') {
          navigateStage('materials');
        }
        return;
      }

      if (!task.pauseId) return;
      try {
        const res = await api.resumeValidationTask(task.sessionId, task.taskId, {
          generation: task.generation,
          snapshot: task.snapshot,
          pause_id: task.pauseId,
          action: 'keep_pending',
        });
        if (!current()) return;
        setActiveTask({ ...task, pauseId: null, pendingSlots: [...res.pending_slots] });
        setTaskStatus('kept_pending');
        setTaskError(null);
      } catch (err) {
        if (!current()) return;
        const recovery = classifyAgentError(err);
        if (recovery.shouldClearDraft) {
          clearBusinessScope();
          revokeLocalMaterials(recovery.kind === 'stale' ? 'stale' : 'revoked', recovery.message);
        }
        if (recovery.kind === 'stale') {
          setSourcesWithdrawn(true);
          setTaskStatus('stale');
        } else {
          setTaskStatus('error');
        }
        setTaskError(recovery.message);
        setActiveTask(null);
      }
    },
    [api, canUseLocalFiles, navigateStage, revokeLocalMaterials, clearBusinessScope],
  );

  // Explicit draft version switch (`v4 <-> v3`):
  // Immediately revokes local code authorization, clears all code lines/snippets,
  // collapses Checks drilldowns, invalidates handles, and resets ephemeral agenda draft.
  const handleSwitchDraftVersion = useCallback(
    (nextVersion: DraftVersion) => {
      if (nextVersion === draftVersion) return;
      const hadAuthorizedOrPending =
        grantIdRef.current !== null ||
        materialStatus === 'authorized' ||
        pendingPick !== null;

      revokeLocalMaterials(
        hadAuthorizedOrPending
          ? 'revoked'
          : canUseLocalFiles
            ? 'unrequested'
            : 'unavailable',
        hadAuthorizedOrPending
          ? `版本已切换（${draftVersion} -> ${nextVersion}），已立即撤销文件授权并清零代码片段与派生结论。`
          : null,
        { forceBridgeRevoke: hadAuthorizedOrPending },
      );

      void cleanupBackendTaskBestEffort(apiRef.current, activeTaskRef.current);
      sessionCtrlRef.current?.invalidate();
      setActiveTask(null);

      setDraftVersion(nextVersion);
      setFocusedCaseId(null);
      setSourceRevision((r) => r + 1);
      setJumpNonce((n) => n + 1);
      setAgendaDraft(createEphemeralAgendaDraft(snapshotKey));
      // A different simulated draft cannot inherit the selected document's evidence.
      const sameVersion = materials && inferDraftVersion(materials.newDoc.version) === nextVersion;
      setSuite(sameVersion ? buildSuiteForMaterials(materials, nextVersion) : null);
      setTaskStatus(sameVersion ? 'ready' : 'idle');
      setTaskError(null);
    },
    [
      canUseLocalFiles,
      cleanupBackendTaskBestEffort,
      draftVersion,
      materialStatus,
      materials,
      pendingPick,
      revokeLocalMaterials,
      snapshotKey,
    ],
  );

  const handleScopeResetOnPickerChange = useCallback(() => {
    const hadAuth = grantIdRef.current !== null || materialStatus === 'authorized' || pendingPick !== null;
    revokeLocalMaterials(
      hadAuth ? 'revoked' : canUseLocalFiles ? 'unrequested' : 'unavailable',
      hadAuth ? '评审范围已变更，已立即撤销文件授权并清零代码片段。' : null,
      { forceBridgeRevoke: hadAuth },
    );
    void cleanupBackendTaskBestEffort(apiRef.current, activeTaskRef.current);
    sessionCtrlRef.current?.invalidate();
    clearBusinessScope();
    setTaskStatus('idle');
    setTaskError(null);
  }, [
    canUseLocalFiles,
    cleanupBackendTaskBestEffort,
    materialStatus,
    pendingPick,
    revokeLocalMaterials,
    clearBusinessScope,
  ]);

  // Only the selected, current document version can own a file grant.
  const canPickForScope = canUseLocalFiles && !!suite && !sourcesWithdrawn &&
    (taskStatus === 'ready' || taskStatus === 'waiting_input' || taskStatus === 'kept_pending');

  // Local code material bridge actions (strictly dual-gated).
  const handleRequestMaterialPick = useCallback(async () => {
    if (!canPickForScope || typeof window === 'undefined') return;
    const bridge = window.copilotBridge?.agentMaterial;
    if (!bridge) return;

    if (pickingRef.current) return;
    revokeLocalMaterials('unrequested', null);
    const seq = ++materialOpSeqRef.current;
    pickingRef.current = true;

    try {
      const res = await bridge.pick({
        scopeSnapshot: snapshotKey,
        purpose: 'impact_check',
      });
      if (materialOpSeqRef.current !== seq) {
        return;
      }
      pickingRef.current = false;
      if (!res.ok) {
        if (res.code === 'stale') {
          revokeLocalMaterials('stale', '文件选择时作用域已失效（stale），已清零代码片段。');
        } else if (res.code === 'revoked') {
          revokeLocalMaterials('revoked', '文件授权已撤销，已清零代码片段。');
        } else {
          revokeLocalMaterials(
            'denied',
            res.code === 'cancelled'
              ? '已取消文件选择，当前保持纯业务无代码检查模式。'
              : '未授予本机代码读取权限，当前保持纯业务无代码检查模式。',
          );
        }
        return;
      }

      hasPickOrGrantRef.current = true;
      setPendingPick({
        pickToken: res.pickToken,
        scopeSnapshot: snapshotKey,
        files: res.files,
        rejected: res.rejected,
      });
      setSelectedPreviewIds(res.files.map((f) => f.previewId));
      if (res.files.length === 0) {
        setMaterialNotice('所选文件未通过安全预检（扩展名/配额/敏感规则），请检查后重试或使用无代码检查。');
      }
      navigateStage('materials');
    } catch {
      if (materialOpSeqRef.current !== seq) return;
      revokeLocalMaterials('denied', '无法调起本机只读文件代理，当前使用纯业务无代码检查清单。');
    }
  }, [canPickForScope, navigateStage, revokeLocalMaterials, snapshotKey]);

  const handleConfirmAuthorizeAndMatch = useCallback(async () => {
    if (!canUseLocalFiles || !pendingPick || typeof window === 'undefined') return;
    const bridge = window.copilotBridge?.agentMaterial;
    if (!bridge) return;

    const seq = ++materialOpSeqRef.current;
    const currentPick = pendingPick;
    const approvedIds = [...selectedPreviewIds];
    if (approvedIds.length === 0) {
      revokeLocalMaterials('denied', '未确认任何文件，已取消授权并保持纯业务无代码检查。', {
        forceBridgeRevoke: true,
      });
      return;
    }

    try {
      const authRes = await bridge.authorize({
        pickToken: currentPick.pickToken,
        scopeSnapshot: currentPick.scopeSnapshot,
        approvedPreviewIds: approvedIds,
      });
      if (materialOpSeqRef.current !== seq) {
        if (authRes.ok) {
          void bridge.revoke({ grantId: authRes.grantId }).catch(() => {});
        }
        return;
      }
      if (!authRes.ok) {
        if (authRes.code === 'stale') {
          revokeLocalMaterials('stale', '文件在授权期间发生变更（stale），代码片段已清零。');
        } else if (authRes.code === 'revoked') {
          revokeLocalMaterials('revoked', '授权票据已失效（revoked），代码片段已清零。');
        } else {
          revokeLocalMaterials('denied', '授权未完成或被拒绝，已维持无代码检查清单。');
        }
        return;
      }

      grantIdRef.current = authRes.grantId;
      const matchRes = await bridge.match({
        grantId: authRes.grantId,
        scopeSnapshot: authRes.scopeSnapshot,
        categories: [...IMPACT_CATEGORIES],
      });
      if (materialOpSeqRef.current !== seq) {
        void bridge.revoke({ grantId: authRes.grantId }).catch(() => {});
        return;
      }
      if (!matchRes.ok) {
        if (matchRes.code === 'stale') {
          revokeLocalMaterials(
            'stale',
            '文件在读取匹配前发生磁盘变更（TOCTOU stale），已自动撤销并清零全部代码行号。',
            { forceBridgeRevoke: true },
          );
        } else if (matchRes.code === 'revoked') {
          revokeLocalMaterials('revoked', '文件授权已撤销，已清零全部代码行号与片段。', {
            forceBridgeRevoke: true,
          });
        } else {
          revokeLocalMaterials('denied', '只读匹配未能完成，已清零全部代码片段。', {
            forceBridgeRevoke: true,
          });
        }
        return;
      }

      const expectedRefs = authRes.files.map((f) => f.materialRef);
      const expectedByName: Record<string, string> = {};
      for (const f of authRes.files) {
        expectedByName[sanitizeMaterialDisplayName(f.displayName)] = f.materialRef;
      }
      if (detectSameNameMaterialSwap(matchRes.files, expectedRefs, expectedByName)) {
        revokeLocalMaterials(
          'stale',
          '检测到同名文件句柄标识不一致（疑似同名替换），已立即撤销授权并移除全部代码行号与派生结论。',
          { forceBridgeRevoke: true },
        );
        return;
      }

      setPendingPick(null);
      setSelectedPreviewIds([]);
      setAuthorizedFiles(authRes.files);
      setMatchedFiles(matchRes.files);
      setMaterialStatus('authorized');
      setMaterialNotice(null);
      navigateStage('impact');
    } catch {
      if (materialOpSeqRef.current !== seq) return;
      revokeLocalMaterials('denied', '读取本机文件授权失败，已清零代码片段。', {
        forceBridgeRevoke: true,
      });
    }
  }, [canUseLocalFiles, navigateStage, pendingPick, revokeLocalMaterials, selectedPreviewIds]);

  const handleRematchAuthorizedFiles = useCallback(async () => {
    if (!canUseLocalFiles || !grantIdRef.current || typeof window === 'undefined') return;
    const bridge = window.copilotBridge?.agentMaterial;
    if (!bridge) return;

    const currentGrantId = grantIdRef.current;
    const seq = ++materialOpSeqRef.current;
    try {
      const matchRes = await bridge.match({
        grantId: currentGrantId,
        scopeSnapshot: snapshotKey,
        categories: [...IMPACT_CATEGORIES],
      });
      if (materialOpSeqRef.current !== seq) return;
      if (!matchRes.ok) {
        revokeLocalMaterials(
          matchRes.code === 'revoked' ? 'revoked' : 'stale',
          matchRes.code === 'revoked'
            ? '文件授权已撤销，代码片段与行号已清零。'
            : '授权文件已发生变更或过期（stale），已立即撤销并清零全部代码行号与派生结论。',
          { forceBridgeRevoke: true },
        );
        return;
      }
      const expectedRefs = authorizedFiles.map((f) => f.materialRef);
      const expectedByName: Record<string, string> = {};
      for (const f of authorizedFiles) {
        expectedByName[sanitizeMaterialDisplayName(f.displayName)] = f.materialRef;
      }
      if (detectSameNameMaterialSwap(matchRes.files, expectedRefs, expectedByName)) {
        revokeLocalMaterials(
          'stale',
          '检测到同名文件句柄标识变化（疑似同名替换），已立即撤销并移除全部代码行号与派生结论。',
          { forceBridgeRevoke: true },
        );
        return;
      }
      setMatchedFiles(matchRes.files);
      setMaterialNotice('已完成只读重核与匹配更新。');
    } catch {
      if (materialOpSeqRef.current !== seq) return;
      revokeLocalMaterials('stale', '文件重核异常，已撤销授权并清零代码片段。', {
        forceBridgeRevoke: true,
      });
    }
  }, [authorizedFiles, canUseLocalFiles, revokeLocalMaterials, snapshotKey]);

  const handleRebuildNoCodeChecklist = useCallback(() => {
    const nextMaterialStatus: Exclude<ImpactMaterialStatus, 'authorized'> = canUseLocalFiles
      ? 'unrequested'
      : 'unavailable';
    revokeLocalMaterials(
      nextMaterialStatus,
      '已手动重建无代码业务检查清单（零本机代码片段与行号）。',
    );
    setSourceRevision((r) => r + 1);
    if (materials && !sourcesWithdrawn && inferDraftVersion(materials.newDoc.version) === draftVersion) {
      setSuite(buildSuiteForMaterials(materials, draftVersion));
    }
  }, [canUseLocalFiles, draftVersion, materials, revokeLocalMaterials, sourcesWithdrawn]);

  const effectiveTargetObjectScope = useMemo<TargetObjectScope | undefined>(() => {
    if (authorizedFiles.length === 0 && !targetObjectScope) {
      return undefined;
    }
    const expectedRefsFromAuth = authorizedFiles.map((f) => f.materialRef);
    const expectedByNameFromAuth: Record<string, string> = {};
    for (const f of authorizedFiles) {
      expectedByNameFromAuth[sanitizeMaterialDisplayName(f.displayName)] = f.materialRef;
    }
    const mergedRefs =
      targetObjectScope?.expectedMaterialRefs && targetObjectScope.expectedMaterialRefs.length > 0
        ? targetObjectScope.expectedMaterialRefs
        : expectedRefsFromAuth.length > 0
          ? expectedRefsFromAuth
          : undefined;
    const mergedByName =
      targetObjectScope?.expectedMaterialRefByName || Object.keys(expectedByNameFromAuth).length > 0
        ? {
            ...expectedByNameFromAuth,
            ...(targetObjectScope?.expectedMaterialRefByName ?? {}),
          }
        : undefined;
    return {
      ...targetObjectScope,
      ...(mergedRefs ? { expectedMaterialRefs: mergedRefs } : {}),
      ...(mergedByName ? { expectedMaterialRefByName: mergedByName } : {}),
    };
  }, [authorizedFiles, targetObjectScope]);

  const impactAssessment = useMemo<ImpactAssessmentResult>(() => {
    const evaluated = evaluateImpactAssessment({
      evidenceContext: suite?.evidenceContext,
      cases: suite?.cases,
      draftVersion,
      snapshotKey,
      materialStatus,
      matchedFiles: materialStatus === 'authorized' ? matchedFiles : [],
      targetObjectScope: effectiveTargetObjectScope,
    });
    if (materialStatus !== 'authorized') {
      return clearCodeEvidenceFromAssessment(
        evaluated,
        materialStatus === 'revoked'
          ? 'revoked'
          : materialStatus === 'stale'
            ? 'stale'
            : 'no_permission',
        materialStatus,
      );
    }
    return evaluated;
  }, [
    draftVersion,
    effectiveTargetObjectScope,
    matchedFiles,
    materialStatus,
    snapshotKey,
    suite,
  ]);

  const handleJumpToCounterExample = useCallback(
    (handle: TrialJumpHandle) => {
      setOrderInputs({
        orderType: handle.orderType,
        paymentState: handle.paymentState,
        elapsedMinutes: clampMinutes(handle.elapsedMinutes),
      });
      setJumpNonce((n) => n + 1);
      navigateStage('counter');
    },
    [navigateStage],
  );

  const handleJumpToRelatedCase = useCallback(
    (caseId: string) => {
      setFocusedCaseId(caseId);
      setFocusNonce((n) => n + 1);
      navigateStage('checks');
    },
    [navigateStage],
  );

  const handleAddAgendaItem = useCallback((item: AgendaDraftItem) => {
    setAgendaDraft((prev) => addAgendaQuestion(prev, item).state);
  }, []);

  const handleRemoveAgendaItem = useCallback((key: string) => {
    setAgendaDraft((prev) => removeCheckCaseFromAgendaDraft(prev, key));
  }, []);

  const handleClearAgendaDraft = useCallback(() => {
    setAgendaDraft((prev) => resetEphemeralAgendaDraft(prev, snapshotKey));
  }, [snapshotKey]);

  const handleCounterExampleInteraction = useCallback((target: HTMLElement | null) => {
    if (!target) return;
    const el = target.closest<HTMLElement>('[data-testid]');
    const testId = el?.getAttribute('data-testid');
    if (!testId) return;
    if (testId === 'ce-draft-v3' || testId === 'ce-draft-v4') {
      handleSwitchDraftVersion(testId === 'ce-draft-v3' ? 'v3' : 'v4');
      return;
    }
    if (testId === 'ce-order-normal' || testId === 'ce-order-seckill' || testId === 'ce-order-stock') {
      const nextOrder = testId.replace('ce-order-', '') as OrderType;
      setOrderInputs((prev) => ({ ...prev, orderType: nextOrder }));
      return;
    }
    if (
      testId === 'ce-payment-unpaid_confirmed' ||
      testId === 'ce-payment-paid' ||
      testId === 'ce-payment-payment_unknown'
    ) {
      const nextPayment = testId.replace('ce-payment-', '') as PaymentState;
      setOrderInputs((prev) => ({ ...prev, paymentState: nextPayment }));
      return;
    }
    if (testId.startsWith('ce-preset-')) {
      const mins = Number(testId.replace('ce-preset-', ''));
      if (Number.isFinite(mins)) {
        setOrderInputs((prev) => ({ ...prev, elapsedMinutes: clampMinutes(mins) }));
      }
      return;
    }
    if (testId === 'ce-minutes-slider' && target instanceof HTMLInputElement) {
      const mins = Number(target.value);
      if (Number.isFinite(mins)) {
        setOrderInputs((prev) => ({ ...prev, elapsedMinutes: clampMinutes(mins) }));
      }
    }
  }, [handleSwitchDraftVersion]);

  const rootCls = darkMode
    ? 'border-slate-700 bg-slate-950 text-slate-100'
    : 'border-slate-200 bg-white text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100';
  const cardCls = darkMode
    ? 'border-slate-700 bg-slate-900 text-slate-100'
    : 'border-slate-200 bg-slate-50 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100';
  const mutedCls = darkMode ? 'text-slate-400' : 'text-slate-600 dark:text-slate-400';

  return (
    <div
      data-testid="w31-validation-flow"
      data-draft-version={draftVersion}
      data-stage={stage}
      data-material-status={materialStatus}
      className={`space-y-4 rounded-xl border p-4 ${rootCls}`}
    >
      {/* Top lock / version / order / stage navigation header */}
      <div className={`space-y-3 rounded-lg border p-3 ${cardCls}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold">Wave 31 业务核验联动</span>
            <span
              data-testid="w31-locked-draft-badge"
              className="rounded border border-indigo-400/60 bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-900 dark:border-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-200"
            >
              锁定版本：{draftVersion}
            </span>
            <span data-testid="w31-locked-order-badge" className={mutedCls}>
              当前订单输入：{ORDER_LABELS[orderInputs.orderType]} ·{' '}
              {PAYMENT_LABELS[orderInputs.paymentState]} · {orderInputs.elapsedMinutes} 分钟
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="核验草稿版本切换">
            <span className={`text-[11px] ${mutedCls}`}>切换版本：</span>
            {(['v4', 'v3'] as const).map((ver) => (
              <button
                key={ver}
                type="button"
                data-testid={`w31-draft-${ver}`}
                aria-pressed={draftVersion === ver}
                onClick={() => handleSwitchDraftVersion(ver)}
                className={`rounded border px-2 py-0.5 text-xs font-medium ${
                  draftVersion === ver
                    ? 'border-indigo-600 bg-indigo-600 text-white'
                    : 'border-slate-300 bg-white text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
                }`}
              >
                {ver}
              </button>
            ))}
          </div>
        </div>

        {/* Sub-stage tabs: checks <-> counter <-> impact <-> materials */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div role="tablist" aria-label="Wave 31 联动阶段" className="flex flex-wrap gap-1.5">
            {STAGE_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                data-testid={`w31-flow-tab-${tab.id}`}
                aria-selected={stage === tab.id}
                onClick={() => navigateStage(tab.id)}
                className={`rounded-md border px-3 py-1 text-xs font-medium transition ${
                  stage === tab.id
                    ? 'border-indigo-600 bg-indigo-600 text-white'
                    : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <span data-testid="w31-task-status" className={`text-[11px] ${mutedCls}`}>
            核验状态：{taskStatus} · 摘要：{snapshotKey.slice(0, 12)}…
          </span>
        </div>
      </div>

      {/* Waiting-input human review strip */}
      {taskStatus === 'waiting_input' && (
        <div
          role="region"
          aria-label="验收核查人审分流"
          data-testid="w31-waiting-input-bar"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
        >
          <span>存在待补条件用例（slots: {activeTask?.pendingSlots.join(', ')}），请选择处理方式</span>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              data-testid="w31-resume-reselect"
              onClick={() => void handleResumeValidation('reselect')}
              className="rounded border border-slate-300 bg-white px-2.5 py-1 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              重新选材
            </button>
            <button
              type="button"
              data-testid="w31-resume-keep-pending"
              onClick={() => void handleResumeValidation('keep_pending')}
              className="rounded border border-amber-400 bg-amber-100 px-2.5 py-1 font-medium text-amber-950 dark:border-amber-600 dark:bg-amber-900 dark:text-amber-100"
            >
              保留待核
            </button>
            <button
              type="button"
              data-testid="w31-resume-cancel"
              onClick={() => void handleResumeValidation('cancel')}
              className="rounded border border-slate-300 bg-white px-2.5 py-1 text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
            >
              取消
            </button>
          </div>
        </div>
      )}

      {taskError && (
        <p
          role="alert"
          data-testid="w31-task-error"
          className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-200"
        >
          {taskError}
        </p>
      )}

      {materialNotice && (
        <p
          role="status"
          data-testid="w31-material-notice"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200"
        >
          {materialNotice}
        </p>
      )}

      {/* Stage 1: Checks */}
      {stage === 'checks' && (
        <Checks
          suite={suite}
          snapshotKey={snapshotKey}
          draftVersion={draftVersion}
          sourceRevision={sourceRevision}
          sourcesWithdrawn={sourcesWithdrawn}
          focusedCaseId={focusedCaseId}
          focusNonce={focusNonce}
          darkMode={darkMode}
          agendaDraft={agendaDraft}
          onJumpToCounterExample={handleJumpToCounterExample}
          onAddAgendaItem={handleAddAgendaItem}
          onRemoveAgendaItem={handleRemoveAgendaItem}
          onClearAgendaDraft={handleClearAgendaDraft}
        />
      )}

      {/* Stage 2: CounterExample (unmodified component with exact key & locked draftVersion/orderInputs) */}
      {stage === 'counter' && (
        <div
          data-testid="w31-counter-stage"
          onClick={(ev) => handleCounterExampleInteraction(ev.target as HTMLElement | null)}
          onChange={(ev) => handleCounterExampleInteraction(ev.target as HTMLElement | null)}
        >
          <CounterExample
            key={`${snapshotKey}-${jumpNonce}`}
            snapshotKey={snapshotKey}
            initialDraft={draftVersion}
            initialOrderType={orderInputs.orderType}
            initialPaymentState={orderInputs.paymentState}
            initialMinutes={orderInputs.elapsedMinutes}
            darkMode={darkMode}
          />
        </div>
      )}

      {/* Stage 3: Impact */}
      {stage === 'impact' && (
        <Impact
          assessment={impactAssessment}
          materialStatus={materialStatus}
          selectedCategory={selectedImpactCategory}
          onSelectCategory={setSelectedImpactCategory}
          darkMode={darkMode}
          onRevokeAuthorization={() =>
            revokeLocalMaterials(
              'revoked',
              '已撤销文件授权，全部代码片段与行号已立即清零。',
              { forceBridgeRevoke: true },
            )
          }
          onRebuildNoCodeChecklist={handleRebuildNoCodeChecklist}
          onJumpToRelatedCase={handleJumpToRelatedCase}
          onRequestMaterialPick={canPickForScope ? () => void handleRequestMaterialPick() : undefined}
        />
      )}

      {/* Stage 4: Materials & Controlled Local Code Bridge */}
      {stage === 'materials' && (
        <div data-testid="w31-materials-stage" className="space-y-4">
          <MaterialPicker
            knowledgeBases={knowledgeBases}
            documents={documents}
            meetings={meetings}
            selectedKbId={selectedKbId}
            oldDocId={oldDocId}
            meetingId={meetingId}
            newDocId={newDocId}
            error={taskError}
            disabled={taskStatus === 'loading'}
            onKbChange={(kb) => {
              setSelectedKbId(kb);
              onSelectKb?.(kb);
              setOldDocId('');
              setNewDocId('');
              handleScopeResetOnPickerChange();
            }}
            onOldDocChange={(doc) => {
              setOldDocId(doc);
              handleScopeResetOnPickerChange();
            }}
            onMeetingChange={(mId, offset) => {
              setMeetingId(mId);
              setMeetingOffset(offset);
              handleScopeResetOnPickerChange();
            }}
            onNewDocChange={(doc) => {
              setNewDocId(doc);
              const meta = documents.find((d) => d.id === doc);
              const nextVer = inferDraftVersion((meta as { version?: string } | undefined)?.version);
              setDraftVersion(nextVer);
              handleScopeResetOnPickerChange();
            }}
            onSubmit={() => void startValidationFromSelection()}
          />

          <section
            aria-label="本机参考代码只读授权"
            data-testid="w31-local-files-panel"
            className={`space-y-3 rounded-lg border p-4 text-xs ${cardCls}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold">本机参考代码只读定位（独立子门禁隔离）</h3>
                <p className={mutedCls}>
                  仅在授权构建且主窗口聚焦时可用；不扫描目录、不上传代码、任何换版/撤权/stale 即刻清零。
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {canUseLocalFiles ? (
                  <>
                    <button
                      type="button"
                      data-testid="w31-material-pick-btn"
                      disabled={!canPickForScope}
                      title={canPickForScope ? undefined : '请先为当前版本完成三方核查'}
                      onClick={() => void handleRequestMaterialPick()}
                      className="rounded-md bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-700 disabled:opacity-50"
                    >
                      选择本机参考代码（只读）
                    </button>
                    {materialStatus === 'authorized' && (
                      <>
                        <button
                          type="button"
                          data-testid="w31-material-rematch-btn"
                          onClick={() => void handleRematchAuthorizedFiles()}
                          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100"
                        >
                          重新核验文件匹配
                        </button>
                        <button
                          type="button"
                          data-testid="w31-material-revoke-btn"
                          onClick={() =>
                            revokeLocalMaterials(
                              'revoked',
                              '已撤销文件授权，全部代码片段与行号已立即清零。',
                              { forceBridgeRevoke: true },
                            )
                          }
                          className="rounded-md border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-200"
                        >
                          撤销文件授权
                        </button>
                      </>
                    )}
                  </>
                ) : (
                  <span data-testid="w31-local-files-unavailable" className={mutedCls}>
                    本机文件桥未开启，已自动处于纯业务无代码检查模式（不索取本地项目路径）。
                  </span>
                )}
              </div>
            </div>

            {pendingPick && (
              <div
                data-testid="w31-material-preview-panel"
                className="space-y-2 rounded-md border border-sky-300 bg-white p-3 dark:border-sky-700 dark:bg-slate-950"
              >
                <div className="font-semibold">预览待授权文件（仅显示文件名与字节数）</div>
                {pendingPick.files.length > 0 && (
                  <ul className="space-y-1">
                    {pendingPick.files.map((f) => {
                      const checked = selectedPreviewIds.includes(f.previewId);
                      return (
                        <li key={f.previewId} className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            aria-label={`授权 ${f.displayName}`}
                            onChange={(e) => {
                              setSelectedPreviewIds((prev) =>
                                e.target.checked
                                  ? [...prev, f.previewId]
                                  : prev.filter((id) => id !== f.previewId),
                              );
                            }}
                          />
                          <code>{f.displayName}</code>
                          <span className={mutedCls}>
                            ({f.ext} · {f.sizeBytes} B)
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                )}
                {pendingPick.rejected.length > 0 && (
                  <p className="text-amber-700 dark:text-amber-300">
                    已拒绝条目：{pendingPick.rejected.map((r) => r.reasonCode).join(', ')}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    data-testid="w31-material-authorize-btn"
                    disabled={selectedPreviewIds.length === 0}
                    onClick={() => void handleConfirmAuthorizeAndMatch()}
                    className="rounded-md bg-indigo-600 px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
                  >
                    确认授权只读匹配
                  </button>
                  <button
                    type="button"
                    data-testid="w31-material-cancel-pick-btn"
                    onClick={() =>
                      revokeLocalMaterials(
                        'denied',
                        '已取消文件预览授权，当前使用无代码业务检查清单。',
                        { forceBridgeRevoke: true },
                      )
                    }
                    className="rounded-md border border-slate-300 bg-white px-3 py-1 text-xs text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200"
                  >
                    取消
                  </button>
                </div>
              </div>
            )}

            {materialStatus === 'authorized' && authorizedFiles.length > 0 && (
              <div data-testid="w31-material-authorized-summary" className="flex flex-wrap gap-2">
                <span>已授权只读文件：</span>
                {authorizedFiles.map((f) => (
                  <code
                    key={f.materialRef}
                    className="rounded border border-slate-300 bg-white px-1.5 py-0.5 dark:border-slate-600 dark:bg-slate-800"
                  >
                    {f.displayName}（{f.lineCount} 行）
                  </code>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

export default ValidationFlow;
