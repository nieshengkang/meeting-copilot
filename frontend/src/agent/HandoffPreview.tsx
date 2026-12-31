/**
 * Wave 32 Batch III minimal verbatim preview & one-time manual copy flow (`M32-FE-002`).
 *
 * Strictly enforces `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §2.1–2.2`:
 * - NEVER directly imports `./McpGuide`; accepts optional `mcpGuide?: ReactNode` slot injected by `Workspace.tsx`.
 * - Zero Node/FS/Electron/bridge imports, zero browser web-storage persistence,
 *   zero auto-send to Codex, zero automatic MCP process launch.
 * - Strict editing <-> preview isolation: `confirmCopy` is unreachable in `editing` stage; verbatim `<pre>`
 *   preserves all blank lines; mandatory clipboard risk warning is always shown before confirmation.
 * - Works locally without internet, MCP, or Codex; when local `handoff` backend is absent/unreachable,
 *   retains local edit + preview and disables confirm-copy `fail-closed`.
 * - Enforces all 6 permit invalidation triggers and NEVER renders forbidden claims
 *   (`已提交` / `已创建任务` / `已执行` / `已发送给 Codex`).
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Button } from '../components/ui';
import type { DocInput, MeetingUtteranceInput, WeakClue } from '../review/agent/clauses';
import {
  buildHandoffDraft,
  HANDOFF_MAX_ITEMS,
  reconcileEditedHandoffDraft,
  toHandoffCandidates,
  type HandoffDocInput,
  type HandoffDraft,
  type HandoffUiSource,
  type ReconciledHandoffDraftResult,
} from '../review/agent/handoffDraft';
import { scanHandoffSentinels } from '../review/agent/handoffSanitizer';
import type { DraftVersion } from '../review/agent/scenarios';
import type { AcceptanceTestCase } from '../review/agent/testCases';
import { eligibleDocument, eligibleMeeting } from '../review/sources';
import type {
  HistoryMeetingItem,
  KbDocumentSummary,
  KnowledgeBaseSummary,
  MeetingUtterance,
} from '../types/contract';
import {
  classifyAgentError,
  HANDOFF_PERMIT_TTL_SEC,
  type AgentCreatedResponse,
  type AgentReleasedResponse,
  type AgentStatusResponse,
  type AgentSubmittedResponse,
  type AgentTerminalResponse,
  type CopyPermitSpec,
  type HandoffCandidatesRequest,
  type HandoffCreateRequest,
  type HandoffResumedResponse,
  type HandoffResumeRequest,
} from './api';
import {
  computePreviewDigest,
  CopyGuardController,
  defaultMonotonicClock,
  normalizeVerbatimText,
  sha256HexUtf8,
  type ClipboardWriter,
  type CopyInvalidationReason,
} from './copyGuard';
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

export const HANDOFF_CANONICAL_VERSION = 'w32.1';
const HANDOFF_MAX_OFFSET = 2_147_483_600;
const HANDOFF_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const STRICT_ISO_RE =
  /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|([+-])(\d{2}):(\d{2}))$/;

export const MANDATORY_CLIPBOARD_RISK_NOTICE =
  '系统剪贴板可能被其他应用读取或同步；确认后仅复制当前逐字预览文本到本机剪贴板，不会自动发送给 Codex，已复制内容无法撤回。';

export type HandoffUiStage =
  | 'editing'
  | 'preparing_preview'
  | 'preview'
  | 'copying'
  | 'copied'
  | 'failed';

export interface HandoffFlowMaterials {
  readonly kbId: string;
  readonly oldDoc: HandoffDocInput;
  readonly meetingUtterances: readonly MeetingUtteranceInput[];
  readonly newDoc: HandoffDocInput;
  readonly initialDraftVersion?: DraftVersion;
  readonly initialSnapshotKey?: string;
  readonly topicLabel?: string;
  readonly goalText?: string;
  readonly testCases?: readonly AcceptanceTestCase[];
  readonly extraWeakClues?: readonly WeakClue[];
  readonly meetingMeta?: {
    readonly id: string;
    readonly title?: string | null;
    readonly offset?: number;
    readonly started_at: string;
    readonly ended_at: string;
  };
}

export interface HandoffApiTransport {
  createAgentTask(
    sessionId: string,
    payload: HandoffCreateRequest,
    signal?: AbortSignal,
  ): Promise<AgentCreatedResponse>;
  submitAgentCandidates(
    sessionId: string,
    taskId: string,
    payload: HandoffCandidatesRequest,
    signal?: AbortSignal,
  ): Promise<AgentSubmittedResponse>;
  getAgentTaskStatus(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentStatusResponse>;
  resumeHandoffTask(
    sessionId: string,
    taskId: string,
    payload: HandoffResumeRequest,
    signal?: AbortSignal,
  ): Promise<HandoffResumedResponse>;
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

export type HandoffFlowApi = Partial<AuditScopeReader> & Partial<HandoffApiTransport>;

export type HandoffPermitProvider = (params: {
  readonly draftVersion: DraftVersion;
  readonly previewDigest: string;
  readonly frozenText: string;
}) => Promise<CopyPermitSpec & { readonly issuedAtMs?: number }>;

export interface HandoffPreviewProps {
  readonly api?: HandoffFlowApi | null;
  readonly knowledgeBases?: readonly KnowledgeBaseSummary[];
  readonly onSelectKb?: (id: string) => void;
  readonly documents?: readonly KbDocumentSummary[];
  readonly meetings?: ReadonlyArray<HistoryMeetingItem & { offset?: number }>;
  readonly initialSelection?: Partial<AuditScopeSelection>;
  readonly initialMaterials?: HandoffFlowMaterials | null;
  readonly initialDraftVersion?: DraftVersion;
  /** Optional slot injected by parent (`Workspace.tsx`); HandoffPreview NEVER imports `McpGuide`. */
  readonly mcpGuide?: ReactNode;
  readonly clipboardWriter?: ClipboardWriter | null;
  /** Test-only permit provider bypassing network when unit-testing `copyGuard` with fake clocks. */
  readonly permitProvider?: HandoffPermitProvider;
  readonly clock?: () => number;
  readonly darkMode?: boolean;
  readonly isActive?: boolean;
  readonly invalidationNonce?: number;
  readonly onStageChange?: (stage: HandoffUiStage) => void;
  readonly onPermitAvailabilityChange?: (available: boolean) => void;
}

interface ActiveHandoffTaskRef {
  readonly sessionId: string;
  readonly taskId: string;
  readonly generation: number;
  readonly snapshot: string;
  readonly previewDigest: string;
  pauseId: string | null;
  donePermitIssued: boolean;
}

interface LoadedHandoffScope {
  readonly kbId: string;
  readonly oldDoc: HandoffDocInput;
  readonly newDoc: HandoffDocInput;
  readonly meeting: Pick<
    HistoryMeetingItem,
    'id' | 'title' | 'status' | 'source_mode' | 'started_at' | 'ended_at' | 'utterance_count'
  >;
  readonly meetingOffset: number;
  readonly meetingUtterances: readonly MeetingUtteranceInput[];
  readonly utterances: readonly MeetingUtterance[];
  readonly snapshotByVersion: Partial<Record<DraftVersion, string>>;
  readonly topicLabel?: string;
  readonly goalText?: string;
  readonly testCases?: readonly AcceptanceTestCase[];
  readonly extraWeakClues?: readonly WeakClue[];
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

async function buildDocProjection(
  docId: string,
  version: string,
  chunks: readonly AuditChunkItem[],
): Promise<{ proj: [string, string, Array<[string, string, string]>] }> {
  const rows: Array<[string, string, string]> = [];
  for (const c of chunks) {
    if (hasLoneSurrogate(c.chunk_id) || hasLoneSurrogate(c.heading_path) || hasLoneSurrogate(c.content)) {
      throw new AuditSnapshotError('INVALID_SCOPE', '文档内容包含孤立代理码元');
    }
    rows.push([c.chunk_id, c.heading_path || '', await sha256HexUtf8(c.content)]);
  }
  rows.sort((a, b) => {
    if (a[0] !== b[0]) return a[0] < b[0] ? -1 : 1;
    if (a[1] !== b[1]) return a[1] < b[1] ? -1 : 1;
    return 0;
  });
  return { proj: [docId, version || '', rows] };
}

/**
 * Computes the exact cross-end `w32.1` SHA-256 canonical digest matching
 * `backend/app/agent/scope.py#canonical_handoff_digest` (`HANDOFF_HTTP.md §2`).
 *
 * Payload order:
 * `["w32.1", kb_id, old_doc_proj, meeting_proj, new_doc_proj, draft_version]`
 */
export async function computeHandoffCanonicalDigest(params: {
  readonly kb_id: string;
  readonly old_doc: { readonly doc_id: string; readonly version: string; readonly chunks: readonly AuditChunkItem[] };
  readonly meeting: {
    readonly meeting_id: string;
    readonly offset: number;
    readonly title?: string | null;
    readonly started_at: string;
    readonly ended_at: string;
  };
  readonly utterances: readonly MeetingUtterance[];
  readonly new_doc: { readonly doc_id: string; readonly version: string; readonly chunks: readonly AuditChunkItem[] };
  readonly draft_version: DraftVersion;
}): Promise<{ snapshot: string; transcriptUtf16: number; totalUtf16: number; totalChunks: number }> {
  if (
    !HANDOFF_ID_RE.test(params.kb_id) ||
    !HANDOFF_ID_RE.test(params.old_doc.doc_id) ||
    !HANDOFF_ID_RE.test(params.new_doc.doc_id) ||
    !HANDOFF_ID_RE.test(params.meeting.meeting_id) ||
    params.old_doc.doc_id === params.new_doc.doc_id ||
    (params.draft_version !== 'v3' && params.draft_version !== 'v4')
  ) {
    throw new AuditSnapshotError('INVALID_SCOPE', '交接作用域或草稿版本参数非法');
  }
  if (hasLoneSurrogate(params.old_doc.version ?? '') || hasLoneSurrogate(params.new_doc.version ?? '')) {
    throw new AuditSnapshotError('INVALID_SCOPE', '文档版本号包含孤立代理码元');
  }

  const totalChunks = params.old_doc.chunks.length + params.new_doc.chunks.length;
  if (totalChunks > AUDIT_MAX_DOC_CHUNKS || params.utterances.length > AUDIT_MAX_UTTERANCES) {
    throw new AuditSnapshotError('TOO_LARGE', '资料超过 400 个文档片段或 6,000 句转写上限');
  }
  const transcriptUtf16 = params.utterances.reduce((n, row) => n + (row.text?.length ?? 0), 0);
  const totalUtf16 = [...params.old_doc.chunks, ...params.new_doc.chunks]
    .reduce((n, chunk) => n + chunk.content.length, transcriptUtf16);
  if (transcriptUtf16 > AUDIT_MAX_TRANSCRIPT_UTF16 || totalUtf16 > AUDIT_MAX_TOTAL_UTF16) {
    throw new AuditSnapshotError('TOO_LARGE', '主会转写超过 240,000 字符或三份材料合计超过 600,000 字符上限');
  }

  const oldBuilt = await buildDocProjection(params.old_doc.doc_id, params.old_doc.version, params.old_doc.chunks);
  const newBuilt = await buildDocProjection(params.new_doc.doc_id, params.new_doc.version, params.new_doc.chunks);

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

  const seenUttIds = new Set<string>();
  const meetingRows: Array<[number, string, string, number, number, string]> = [];
  for (let i = 0; i < params.utterances.length; i += 1) {
    const u = params.utterances[i]!;
    if ((u as { is_mock?: boolean }).is_mock === true) {
      throw new AuditSnapshotError('STALE', '存在模拟转写记录，已拒绝');
    }
    if (!u.utterance_id || !HANDOFF_ID_RE.test(u.utterance_id) || seenUttIds.has(u.utterance_id)) {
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
    meetingRows.push([i, u.utterance_id, speakerId, u.start_ms, u.end_ms, await sha256HexUtf8(text)]);
  }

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
    HANDOFF_CANONICAL_VERSION,
    params.kb_id,
    oldBuilt.proj,
    meetingProj,
    newBuilt.proj,
    params.draft_version,
  ];
  const snapshot = await sha256HexUtf8(JSON.stringify(payload));
  return { snapshot, transcriptUtf16, totalUtf16, totalChunks };
}

function hasScopeReader(api: HandoffFlowApi | null | undefined): api is AuditScopeReader {
  if (!api) return false;
  return (
    typeof api.listKnowledgeBases === 'function' &&
    typeof api.listKbDocuments === 'function' &&
    typeof api.listMeetings === 'function' &&
    typeof api.getDocumentDetail === 'function' &&
    typeof api.getMeetingUtterances === 'function'
  );
}

function hasFullHandoffTransport(
  api: HandoffFlowApi | null | undefined,
): api is HandoffApiTransport {
  if (!api) return false;
  return (
    typeof api.createAgentTask === 'function' &&
    typeof api.submitAgentCandidates === 'function' &&
    typeof api.getAgentTaskStatus === 'function' &&
    typeof api.resumeHandoffTask === 'function' &&
    typeof api.cancelAgentTask === 'function' &&
    typeof api.releaseAgentTask === 'function'
  );
}

function toContractUtterances(
  meetingId: string,
  rows: readonly MeetingUtteranceInput[],
): MeetingUtterance[] {
  return rows.map((u, idx) => ({
    utterance_id: u.utterance_id,
    meeting_id: meetingId,
    speaker_id: 'spk-1',
    speaker_name: u.speaker_name ?? '发言人',
    speaker_color: '#2563eb',
    channel: 'loopback',
    text: u.text,
    start_ms: typeof u.start_ms === 'number' ? u.start_ms : idx * 1000,
    end_ms: typeof u.end_ms === 'number' ? u.end_ms : idx * 1000 + 1000,
  }));
}

function toMeetingUtteranceInputs(rows: readonly MeetingUtterance[]): MeetingUtteranceInput[] {
  return rows.map((u, idx) => ({
    utterance_id: u.utterance_id,
    speaker_name: u.speaker_name,
    text: u.text,
    start_ms: u.start_ms,
    end_ms: u.end_ms,
    row: idx,
    row_index: idx,
  }));
}

function normalizeDocChunks(rawDetail: unknown): AuditChunkItem[] {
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
    if (!cid || !HANDOFF_ID_RE.test(cid) || seen.has(cid)) {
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

function buildLoadedScopeFromMaterials(materials: HandoffFlowMaterials): LoadedHandoffScope {
  const meetingId = materials.meetingMeta?.id ?? 'mtg_handoff_local';
  const offset = materials.meetingMeta?.offset ?? 0;
  const startedAt = materials.meetingMeta?.started_at ?? '2026-12-30T09:00:00Z';
  const endedAt = materials.meetingMeta?.ended_at ?? '2026-12-30T10:00:00Z';
  const initialVer = materials.initialDraftVersion ?? 'v4';
  return {
    kbId: materials.kbId,
    oldDoc: materials.oldDoc,
    newDoc: materials.newDoc,
    meeting: {
      id: meetingId,
      title: materials.meetingMeta?.title ?? '需求评审主会',
      status: 'ended',
      source_mode: 'live',
      started_at: startedAt,
      ended_at: endedAt,
      utterance_count: materials.meetingUtterances.length,
    },
    meetingOffset: offset,
    meetingUtterances: materials.meetingUtterances,
    utterances: toContractUtterances(meetingId, materials.meetingUtterances),
    snapshotByVersion: materials.initialSnapshotKey
      ? { [initialVer]: materials.initialSnapshotKey }
      : {},
    topicLabel: materials.topicLabel,
    goalText: materials.goalText,
    testCases: materials.testCases,
    extraWeakClues: materials.extraWeakClues,
  };
}

async function loadHandoffScopeFromReader(
  api: AuditScopeReader,
  selection: AuditScopeSelection,
  draftVersion: DraftVersion,
  signal?: AbortSignal,
): Promise<LoadedHandoffScope> {
  validateAuditSelection(selection);
  if (
    !HANDOFF_ID_RE.test(selection.kb_id) ||
    !HANDOFF_ID_RE.test(selection.old_doc.doc_id) ||
    !HANDOFF_ID_RE.test(selection.new_doc.doc_id) ||
    !HANDOFF_ID_RE.test(selection.meeting.meeting_id) ||
    selection.meeting.offset > HANDOFF_MAX_OFFSET
  ) {
    throw new AuditSnapshotError('INVALID_SCOPE', '作用域标识或分页偏移超出允许范围');
  }
  signal?.throwIfAborted();

  const kbsRes = await api.listKnowledgeBases(signal);
  signal?.throwIfAborted();
  const kb = (kbsRes.items ?? []).find((item) => item.id === selection.kb_id);
  if (!kb || kb.enabled !== true || (kb as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('INVALID_SCOPE', '所选知识库已禁用、不存在或为模拟库');
  }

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

  const [oldDetail, newDetail, utterances] = await Promise.all([
    api.getDocumentDetail(selection.old_doc.doc_id, signal),
    api.getDocumentDetail(selection.new_doc.doc_id, signal),
    api.getMeetingUtterances(selection.meeting.meeting_id, signal),
  ]);
  signal?.throwIfAborted();

  const [kbsAfterRes, docsAfter, page2] = await Promise.all([
    api.listKnowledgeBases(signal),
    api.listKbDocuments(selection.kb_id, signal),
    api.listMeetings({ limit: AUDIT_PAGE_LIMIT, offset: selection.meeting.offset }, signal),
  ]);
  signal?.throwIfAborted();

  const kbAfter = (kbsAfterRes.items ?? []).find((item) => item.id === selection.kb_id);
  if (!kbAfter || kbAfter.enabled !== true || (kbAfter as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('STALE', '读取期间知识库已禁用或变更，请刷新重选');
  }
  const docMapAfter = new Map<string, KbDocumentSummary>(docsAfter.map((d) => [d.id, d]));
  const oldAfter = docMapAfter.get(selection.old_doc.doc_id);
  const newAfter = docMapAfter.get(selection.new_doc.doc_id);
  if (
    !oldAfter ||
    !eligibleDocument(oldAfter, selection.kb_id) ||
    oldAfter.chunk_count !== oldMeta.chunk_count ||
    oldAfter.version !== oldMeta.version ||
    !newAfter ||
    !eligibleDocument(newAfter, selection.kb_id) ||
    newAfter.chunk_count !== newMeta.chunk_count ||
    newAfter.version !== newMeta.version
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
    throw new AuditSnapshotError('STALE', '读取期间主会元数据已变化，请刷新重选');
  }
  if (utterances.length !== mtgBefore.utterance_count) {
    throw new AuditSnapshotError('STALE', '主会转写条数与目录不一致，请刷新重选');
  }

  verifyDocumentIdentity(selection.old_doc, oldDetail.document ?? oldDetail);
  verifyDocumentIdentity(selection.new_doc, newDetail.document ?? newDetail);
  const oldChunks = normalizeDocChunks(oldDetail);
  const newChunks = normalizeDocChunks(newDetail);
  if (oldChunks.length !== oldMeta.chunk_count || newChunks.length !== newMeta.chunk_count) {
    throw new AuditSnapshotError('STALE', '文档切片数与目录不一致，请刷新重选');
  }
  if (oldChunks.length + newChunks.length > AUDIT_MAX_DOC_CHUNKS) {
    throw new AuditSnapshotError('TOO_LARGE', '两份文档合计超过 400 个切片上限');
  }

  const digested = await computeHandoffCanonicalDigest({
    kb_id: selection.kb_id,
    old_doc: { doc_id: selection.old_doc.doc_id, version: selection.old_doc.version, chunks: oldChunks },
    meeting: {
      meeting_id: selection.meeting.meeting_id,
      offset: selection.meeting.offset,
      title: mtgBefore.title ?? '',
      started_at: mtgBefore.started_at ?? '',
      ended_at: mtgBefore.ended_at ?? '',
    },
    utterances,
    new_doc: { doc_id: selection.new_doc.doc_id, version: selection.new_doc.version, chunks: newChunks },
    draft_version: draftVersion,
  });

  const oldDoc: HandoffDocInput = {
    doc_id: selection.old_doc.doc_id,
    version: selection.old_doc.version,
    title: oldMeta.filename,
    chunks: oldChunks,
  };
  const newDoc: HandoffDocInput = {
    doc_id: selection.new_doc.doc_id,
    version: selection.new_doc.version,
    title: newMeta.filename,
    chunks: newChunks,
  };

  return {
    kbId: selection.kb_id,
    oldDoc,
    newDoc,
    meeting: mtgBefore,
    meetingOffset: selection.meeting.offset,
    meetingUtterances: toMeetingUtteranceInputs(utterances),
    utterances,
    snapshotByVersion: { [draftVersion]: digested.snapshot },
  };
}

function toAuditChunks(doc: DocInput): AuditChunkItem[] {
  return doc.chunks.map((c) => ({
    chunk_id: c.chunk_id,
    heading_path: c.heading_path ?? '',
    content: c.content,
  }));
}

function isBackendUnavailableError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return true;
  const maybeStatus = (err as { status?: unknown }).status;
  if (typeof maybeStatus === 'number') {
    return maybeStatus === 0 || maybeStatus === 404 || maybeStatus === 503 || maybeStatus >= 500;
  }
  return true;
}

export function HandoffPreview({
  api = null,
  knowledgeBases = [],
  onSelectKb,
  documents = [],
  meetings = [],
  initialSelection,
  initialMaterials,
  initialDraftVersion,
  mcpGuide,
  clipboardWriter,
  permitProvider,
  clock,
  darkMode = false,
  isActive = true,
  invalidationNonce = 0,
  onStageChange,
  onPermitAvailabilityChange,
}: HandoffPreviewProps) {
  const initialVersion: DraftVersion =
    initialDraftVersion ?? initialMaterials?.initialDraftVersion ?? 'v4';
  const [draftVersion, setDraftVersion] = useState<DraftVersion>(initialVersion);
  const [selectedKbId, setSelectedKbId] = useState(
    initialSelection?.kb_id ?? initialMaterials?.kbId ?? '',
  );
  const [selectedOldDocId, setSelectedOldDocId] = useState(
    initialSelection?.old_doc?.doc_id ?? initialMaterials?.oldDoc.doc_id ?? '',
  );
  const [selectedNewDocId, setSelectedNewDocId] = useState(
    initialSelection?.new_doc?.doc_id ?? initialMaterials?.newDoc.doc_id ?? '',
  );
  const [selectedMeetingId, setSelectedMeetingId] = useState(
    initialSelection?.meeting?.meeting_id ?? initialMaterials?.meetingMeta?.id ?? '',
  );

  const [loadedScope, setLoadedScope] = useState<LoadedHandoffScope | null>(() =>
    initialMaterials ? buildLoadedScopeFromMaterials(initialMaterials) : null,
  );
  const [stage, setStage] = useState<HandoffUiStage>('editing');
  const [editorText, setEditorText] = useState('');
  const [frozenPreviewText, setFrozenPreviewText] = useState<string | null>(null);
  const [previewDigest, setPreviewDigest] = useState<string | null>(null);
  const [riskAcknowledged, setRiskAcknowledged] = useState(false);
  const [backendConnected, setBackendConnected] = useState(false);
  const [backendNotice, setBackendNotice] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [showSources, setShowSources] = useState(false);
  const [scopeLoading, setScopeLoading] = useState(false);

  const sessionRef = useRef<AgentSessionController | null>(null);
  if (sessionRef.current === null) {
    sessionRef.current = new AgentSessionController({
      initialSessionId: createAgentSessionId(),
      onTimeout: () => {
        setScopeLoading(false);
        setFrozenPreviewText(null);
        setPreviewDigest(null);
        setStage('editing');
        setErrorBanner('读取材料或核验交接预览超时，请重试。');
      },
    });
  }
  const copyGuardRef = useRef<CopyGuardController | null>(null);
  if (copyGuardRef.current === null) {
    copyGuardRef.current = new CopyGuardController({
      clock,
      clipboardWriter,
    });
  }
  useEffect(() => {
    copyGuardRef.current?.setClipboardWriter(clipboardWriter);
  }, [clipboardWriter]);

  const activeTaskRef = useRef<ActiveHandoffTaskRef | null>(null);
  const lifecycleRef = useRef(0);
  const copyInFlightRef = useRef(false);
  const prevNonceRef = useRef(invalidationNonce);
  const stageRef = useRef<HandoffUiStage>(stage);
  stageRef.current = stage;

  useEffect(() => {
    onStageChange?.(stage);
  }, [stage, onStageChange]);

  const activeDraft = useMemo<HandoffDraft | null>(() => {
    if (!loadedScope) return null;
    return buildHandoffDraft({
      draftVersion,
      oldDoc: loadedScope.oldDoc,
      meetingUtterances: loadedScope.meetingUtterances,
      newDoc: loadedScope.newDoc,
      topicLabel: loadedScope.topicLabel,
      goalText: loadedScope.goalText,
      testCases: loadedScope.testCases,
      extraWeakClues: loadedScope.extraWeakClues,
    });
  }, [loadedScope, draftVersion]);

  const reconciled = useMemo<ReconciledHandoffDraftResult | null>(() => {
    if (!activeDraft) return null;
    return reconcileEditedHandoffDraft(activeDraft, {
      editedPlainText: editorText,
    });
  }, [activeDraft, editorText]);

  const bestEffortCancelBackendTask = useCallback(
    async (taskRef: ActiveHandoffTaskRef | null) => {
      if (!taskRef || !hasFullHandoffTransport(api)) return;
      try {
        if (taskRef.pauseId) {
          await api.resumeHandoffTask(taskRef.sessionId, taskRef.taskId, {
            generation: taskRef.generation,
            snapshot: taskRef.snapshot,
            pause_id: taskRef.pauseId,
            action: 'cancel',
            preview_digest: taskRef.previewDigest,
          });
          return;
        }
        await api.cancelAgentTask(taskRef.sessionId, taskRef.taskId, taskRef.generation);
      } catch {
        // Task may already be released/expired/stale or server unreachable.
      }
    },
    [api],
  );

  const invalidatePermitAndState = useCallback(
    (
      reason: CopyInvalidationReason,
      opts?: { readonly keepMessage?: string; readonly returnToEditing?: boolean },
    ) => {
      lifecycleRef.current++;
      copyInFlightRef.current = false;
      setScopeLoading(false);
      sessionRef.current?.invalidate();
      copyGuardRef.current?.revoke(reason);
      onPermitAvailabilityChange?.(false);

      const pendingTask = activeTaskRef.current;
      activeTaskRef.current = null;
      if (pendingTask) {
        void bestEffortCancelBackendTask(pendingTask);
      }

      setFrozenPreviewText(null);
      setPreviewDigest(null);
      setRiskAcknowledged(false);
      setBackendConnected(false);

      const prevStage = stageRef.current;
      if (opts?.returnToEditing !== false && prevStage !== 'editing') {
        stageRef.current = 'editing';
        setStage('editing');
      }
      if (opts?.keepMessage) {
        setStatusMessage(opts.keepMessage);
      } else if (prevStage === 'preview' || prevStage === 'copied') {
        setStatusMessage('旧逐字预览与复制许可已失效，如需复制请重新生成逐字预览。');
      }
    },
    [bestEffortCancelBackendTask, onPermitAvailabilityChange],
  );

  // Sync loadedScope when initialMaterials prop identity changes (e.g. scope/material deletion or swap).
  const initialMatRef = useRef(initialMaterials);
  useLayoutEffect(() => {
    if (initialMaterials === initialMatRef.current) return;
    initialMatRef.current = initialMaterials;
    invalidatePermitAndState('scope_or_version_changed');
    if (initialMaterials) {
      const scope = buildLoadedScopeFromMaterials(initialMaterials);
      setLoadedScope(scope);
      const nextVer = initialMaterials.initialDraftVersion ?? 'v4';
      setDraftVersion(nextVer);
      const rebuilt = buildHandoffDraft({
        draftVersion: nextVer,
        oldDoc: scope.oldDoc,
        meetingUtterances: scope.meetingUtterances,
        newDoc: scope.newDoc,
        topicLabel: scope.topicLabel,
        goalText: scope.goalText,
        testCases: scope.testCases,
        extraWeakClues: scope.extraWeakClues,
      });
      setEditorText(rebuilt.plainText);
      setErrorBanner(null);
      setStatusMessage(`已按当前 ${nextVer} 资料重建四段最小交接草稿。`);
    } else {
      setLoadedScope(null);
      setEditorText('');
      setErrorBanner('当前选中资料已移除，已清空并作废旧复制许可。');
    }
  }, [initialMaterials, invalidatePermitAndState]);

  // Populate editorText once on first mount when initialMaterials is provided.
  const seededEditorRef = useRef(false);
  useEffect(() => {
    if (!seededEditorRef.current && activeDraft) {
      seededEditorRef.current = true;
      setEditorText(activeDraft.plainText);
    }
  }, [activeDraft]);

  // Trigger 3a: Window blur invalidates active permit/preview immediately.
  useEffect(() => {
    function handleWindowBlur() {
      if (
        stageRef.current === 'preview' ||
        stageRef.current === 'preparing_preview' ||
        stageRef.current === 'copying' ||
        activeTaskRef.current !== null ||
        copyGuardRef.current?.hasValidPermit()
      ) {
        invalidatePermitAndState('window_or_tab_leave', {
          keepMessage: '窗口失去焦点，已自动作废旧逐字预览与复制许可。',
        });
      }
    }
    function handleVisibility() {
      if (document.hidden) handleWindowBlur();
    }
    window.addEventListener('blur', handleWindowBlur);
    window.addEventListener('pagehide', handleWindowBlur);
    document.addEventListener('visibilitychange', handleVisibility);
    return () => {
      window.removeEventListener('blur', handleWindowBlur);
      window.removeEventListener('pagehide', handleWindowBlur);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [invalidatePermitAndState]);

  // Trigger 3b: Parent tab leave, Escape, workspace close (via invalidationNonce or isActive=false).
  useLayoutEffect(() => {
    if (prevNonceRef.current !== invalidationNonce) {
      prevNonceRef.current = invalidationNonce;
      invalidatePermitAndState('window_or_tab_leave', {
        keepMessage: '已离开交接视图，旧预览与复制许可已失效。',
      });
    }
  }, [invalidationNonce, invalidatePermitAndState]);

  useLayoutEffect(() => {
    if (!isActive && (stageRef.current !== 'editing' || activeTaskRef.current !== null)) {
      invalidatePermitAndState('window_or_tab_leave');
    }
  }, [isActive, invalidatePermitAndState]);

  // Trigger 3c: Unmount cleanup revokes local permit, aborts session controller, and cancels pending backend task.
  useLayoutEffect(() => {
    const ctrl = sessionRef.current;
    const guard = copyGuardRef.current;
    return () => {
      lifecycleRef.current++;
      stageRef.current = 'editing';
      copyInFlightRef.current = false;
      ctrl?.resetSession();
      guard?.revoke('window_or_tab_leave');
      const pendingTask = activeTaskRef.current;
      activeTaskRef.current = null;
      if (pendingTask) {
        void bestEffortCancelBackendTask(pendingTask);
      }
    };
  }, [bestEffortCancelBackendTask]);

  // Trigger 6 (live): Material sentinel injection immediately revokes any active permit.
  useEffect(() => {
    if (!reconciled) return;
    if (reconciled.blocked && (stageRef.current === 'preview' || copyGuardRef.current?.hasValidPermit())) {
      invalidatePermitAndState('material_or_sentinel_blocked', {
        keepMessage: '检测到禁发哨兵或非法字符，已阻止预览与复制并作废旧许可。',
      });
    }
  }, [reconciled, invalidatePermitAndState]);

  function clearSelectionResult() {
    invalidatePermitAndState('scope_or_version_changed');
    setLoadedScope(null);
    setEditorText('');
    setShowSources(false);
    setStatusMessage(null);
    setErrorBanner(null);
    setBackendNotice(null);
  }

  async function handleLoadSelectedMaterials() {
    if (!hasScopeReader(api)) {
      setErrorBanner('未提供只读资料读取接口，无法在线加载文档与转写。');
      return;
    }
    const oldMeta = docsInKb.find((d) => d.id === selectedOldDocId);
    const newMeta = docsInKb.find((d) => d.id === selectedNewDocId);
    const mtgMeta = eligibleMtgs.find((m) => m.id === selectedMeetingId);
    if (!selectedKbId || !oldMeta || !newMeta || oldMeta.id === newMeta.id || !mtgMeta) {
      setErrorBanner('请先在当前启用知识库内选择旧稿、新稿与已结束真实会议。');
      return;
    }
    clearSelectionResult();
    setScopeLoading(true);
    setErrorBanner(null);
    const op = sessionRef.current!.beginOperation();
    try {
      const scope = await loadHandoffScopeFromReader(
        api,
        {
          kb_id: selectedKbId,
          old_doc: { doc_id: oldMeta.id, kb_id: selectedKbId, version: oldMeta.version ?? 'v1' },
          meeting: { meeting_id: mtgMeta.id, offset: mtgMeta.offset ?? 0 },
          new_doc: { doc_id: newMeta.id, kb_id: selectedKbId, version: newMeta.version ?? 'v4' },
        },
        draftVersion,
        op.signal,
      );
      op.finish();
      if (!op.isCurrent()) return;
      setLoadedScope(scope);
      const nextDraft = buildHandoffDraft({
        draftVersion,
        oldDoc: scope.oldDoc,
        meetingUtterances: scope.meetingUtterances,
        newDoc: scope.newDoc,
      });
      setEditorText(nextDraft.plainText);
      setStatusMessage(`已加载 ${draftVersion} 三方选区并生成最小交接草稿。`);
    } catch (err) {
      op.finish();
      if (!op.isCurrent()) return;
      if (err instanceof AuditSnapshotError) {
        setErrorBanner(err.message);
      } else {
        setErrorBanner(classifyAgentError(err).message);
      }
    } finally {
      if (op.isCurrent()) setScopeLoading(false);
    }
  }

  function handleVersionSwitch(nextVersion: DraftVersion) {
    if (nextVersion === draftVersion) return;
    invalidatePermitAndState('scope_or_version_changed', {
      keepMessage: `已独立切换至 ${nextVersion} 草稿视图，旧版本预览与复制许可已失效。`,
    });
    setDraftVersion(nextVersion);
    setErrorBanner(null);
    if (loadedScope) {
      const nextDraft = buildHandoffDraft({
        draftVersion: nextVersion,
        oldDoc: loadedScope.oldDoc,
        meetingUtterances: loadedScope.meetingUtterances,
        newDoc: loadedScope.newDoc,
        topicLabel: loadedScope.topicLabel,
        goalText: loadedScope.goalText,
        testCases: loadedScope.testCases,
        extraWeakClues: loadedScope.extraWeakClues,
      });
      setEditorText(nextDraft.plainText);
    }
  }

  function handleEditorChange(nextValue: string) {
    setEditorText(nextValue);
    setErrorBanner(null);
    if (
      stageRef.current !== 'editing' ||
      frozenPreviewText !== null ||
      activeTaskRef.current !== null ||
      copyGuardRef.current?.hasValidPermit()
    ) {
      invalidatePermitAndState('text_edited', {
        keepMessage: '草稿内容已改动，旧预览与复制许可已作废，请重新生成逐字预览。',
      });
    }
  }

  async function resolveSnapshotAndScope(
    scope: LoadedHandoffScope,
    ver: DraftVersion,
  ): Promise<{ snapshot: string; kbId: string }> {
    const cached = scope.snapshotByVersion[ver];
    if (cached && /^[a-f0-9]{64}$/.test(cached)) {
      return { snapshot: cached, kbId: scope.kbId };
    }
    const digested = await computeHandoffCanonicalDigest({
      kb_id: scope.kbId,
      old_doc: {
        doc_id: scope.oldDoc.doc_id,
        version: scope.oldDoc.version,
        chunks: toAuditChunks(scope.oldDoc),
      },
      meeting: {
        meeting_id: scope.meeting.id,
        offset: scope.meetingOffset,
        title: scope.meeting.title ?? '',
        started_at: scope.meeting.started_at ?? '',
        ended_at: scope.meeting.ended_at ?? '',
      },
      utterances: scope.utterances,
      new_doc: {
        doc_id: scope.newDoc.doc_id,
        version: scope.newDoc.version,
        chunks: toAuditChunks(scope.newDoc),
      },
      draft_version: ver,
    });
    return { snapshot: digested.snapshot, kbId: scope.kbId };
  }

  async function handleGeneratePreview() {
    if (!isActive || stageRef.current === 'preparing_preview' || stageRef.current === 'copying') return;
    if (!loadedScope || !activeDraft) {
      setErrorBanner('当前暂无已核对的三方资料选区，请先选择或加载资料。');
      return;
    }

    setErrorBanner(null);
    setStatusMessage(null);
    setBackendNotice(null);

    const normRes = normalizeVerbatimText(editorText);
    if (!normRes.ok) {
      invalidatePermitAndState('material_or_sentinel_blocked');
      setErrorBanner(normRes.message);
      return;
    }

    const latestReconciled = reconcileEditedHandoffDraft(activeDraft, {
      editedPlainText: normRes.text,
    });
    if (!latestReconciled.encoding.ok) {
      invalidatePermitAndState('material_or_sentinel_blocked');
      setErrorBanner(
        latestReconciled.encoding.violations[0]?.message ?? '交接文本包含控制字符、孤立代理码元或超长溢出。',
      );
      return;
    }
    if (!latestReconciled.sentinelResult.clean) {
      invalidatePermitAndState('material_or_sentinel_blocked');
      const hit = latestReconciled.sentinelResult.matches[0];
      setErrorBanner(
        `触发禁发哨兵拦截（${hit?.category ?? 'sentinel'}）：${hit?.message ?? '请移除敏感片段后重试。'}`,
      );
      return;
    }
    if (!latestReconciled.structureValid) {
      invalidatePermitAndState('text_edited');
      setErrorBanner(
        '交接文本必须完整包含【目标】【已明确规则】【验收标准】【待确认事项】四段，且段落前不得有未归类正文。',
      );
      return;
    }

    if (latestReconciled.reconciledDraft.items.length > HANDOFF_MAX_ITEMS) {
      invalidatePermitAndState('text_edited');
      setErrorBanner(`交接草稿最多允许 ${HANDOFF_MAX_ITEMS} 条，请精简后重新生成预览。`);
      return;
    }

    // Freeze exactly the evidence-reviewed text. Recheck after adding pending
    // labels, which can push an otherwise valid draft over the preview limit.
    const reviewed = latestReconciled.reviewedPlainText;
    const reviewCheck = scanHandoffSentinels(reviewed, { extraNames: activeDraft.extraSpeakerNames });
    if (!reviewCheck.clean) {
      invalidatePermitAndState('material_or_sentinel_blocked');
      setErrorBanner(reviewCheck.matches[0]?.message ?? '复核后的交接文字不可复制，请检查后重试。');
      return;
    }
    const epoch = ++lifecycleRef.current;
    stageRef.current = 'preparing_preview';
    setStage('preparing_preview');
    let computedDigest: string;
    try {
      computedDigest = await computePreviewDigest(reviewed);
      if (epoch !== lifecycleRef.current) return;
    } catch (err) {
      if (epoch !== lifecycleRef.current) return;
      invalidatePermitAndState('material_or_sentinel_blocked');
      setErrorBanner(err instanceof Error ? err.message : '预览摘要计算失败。');
      return;
    }

    // Reset prior task/permit cleanly before entering preview.
    const oldTask = activeTaskRef.current;
    activeTaskRef.current = null;
    if (oldTask) {
      void bestEffortCancelBackendTask(oldTask);
    }
    copyGuardRef.current?.revoke('return_to_edit');
    onPermitAvailabilityChange?.(false);

    setEditorText(reviewed);
    setFrozenPreviewText(reviewed);
    setPreviewDigest(computedDigest);
    setRiskAcknowledged(false);

    // Explicit test-only permitProvider bypasses network handshake while keeping state machine strict.
    if (permitProvider) {
      setBackendConnected(true);
      setBackendNotice('当前使用受控测试许可提供器（10s 一次性许可）。');
      setStage('preview');
      setStatusMessage('已生成逐字预览，请阅读风险告知并确认。');
      return;
    }

    if (!hasFullHandoffTransport(api)) {
      setBackendConnected(false);
      setBackendNotice('未连通本机核验服务，当前仅限本地编辑与预览（确认复制已按安全策略禁用）。');
      setStage('preview');
      return;
    }

    const op = sessionRef.current!.beginOperation();
    let createdTaskId: string | null = null;
    let snapshot = '';
    try {
      const resolved = await resolveSnapshotAndScope(loadedScope, draftVersion);
      snapshot = resolved.snapshot;
      if (!op.isCurrent()) return;

      const requestId = createAgentSessionId();
      const created = await api.createAgentTask(
        op.sessionId,
        {
          request_id: requestId,
          kind: 'handoff',
          generation: op.generation,
          scope: {
            kb_id: resolved.kbId,
            old_doc: { doc_id: loadedScope.oldDoc.doc_id, version: loadedScope.oldDoc.version },
            meeting: { meeting_id: loadedScope.meeting.id, offset: loadedScope.meetingOffset },
            new_doc: { doc_id: loadedScope.newDoc.doc_id, version: loadedScope.newDoc.version },
            draft_version: draftVersion,
          },
          snapshot,
        },
        op.signal,
      );
      createdTaskId = created.task_id;
      if (!op.isCurrent()) return;

      const candidateItems = toHandoffCandidates(latestReconciled.reconciledDraft);
      const submitted = await api.submitAgentCandidates(
        op.sessionId,
        created.task_id,
        {
          generation: op.generation,
          snapshot,
          preview_digest: computedDigest,
          items: candidateItems,
        },
        op.signal,
      );
      if (submitted.state !== 'WAITING_INPUT') {
        throw new Error('交接预览未进入人审等待态');
      }
      if (!op.isCurrent()) return;

      const st = await api.getAgentTaskStatus(op.sessionId, created.task_id, op.generation, op.signal);
      op.finish();
      if (!op.isCurrent()) return;

      if (st.state !== 'WAITING_INPUT') {
        if (st.state === 'STALE') clearSelectionResult();
        else invalidatePermitAndState('scope_or_version_changed');
        setErrorBanner('任务未处于等待确认状态，已取消本次预览，请刷新选区重试。');
        return;
      }

      activeTaskRef.current = {
        sessionId: op.sessionId,
        taskId: created.task_id,
        generation: op.generation,
        snapshot,
        previewDigest: computedDigest,
        pauseId: st.pause_id,
        donePermitIssued: false,
      };
      createdTaskId = null; // ownership moved to activeTaskRef
      setBackendConnected(true);
      setBackendNotice('本机核验服务已签发人审待确认凭据；仅在勾选下方风险告知并确认后申请一次性复制许可。');
      setStage('preview');
      setStatusMessage('已生成逐字预览，请核对内容及风险告知。');
    } catch (err) {
      op.finish();
      if (!op.isCurrent()) return;
      const classified = classifyAgentError(err);
      if (classified.kind === 'stale' || classified.kind === 'conflict') {
        if (classified.kind === 'stale') clearSelectionResult();
        else invalidatePermitAndState('scope_or_version_changed');
        setErrorBanner(classified.message);
        return;
      }
      if (isBackendUnavailableError(err)) {
        setBackendConnected(false);
        setBackendNotice('未连通本机核验服务，当前仅限本地编辑与预览（确认复制已按安全策略禁用）。');
        setStage('preview');
        return;
      }
      invalidatePermitAndState('material_or_sentinel_blocked');
      setErrorBanner(classified.message);
    } finally {
      // A transport may finish even after its AbortSignal has been cancelled.
      if (createdTaskId) {
        void bestEffortCancelBackendTask({
          sessionId: op.sessionId, taskId: createdTaskId, generation: op.generation,
          snapshot, previewDigest: computedDigest, pauseId: null, donePermitIssued: false,
        });
      }
    }
  }

  function handleReturnToEdit() {
    invalidatePermitAndState('return_to_edit', {
      keepMessage: '已返回编辑态，旧逐字预览与复制许可已失效。',
      returnToEditing: true,
    });
    setErrorBanner(null);
  }

  async function handleConfirmCopyOnce() {
    if (copyInFlightRef.current) return;
    if (!isActive || stageRef.current !== 'preview' || !frozenPreviewText || !previewDigest || !riskAcknowledged) {
      return;
    }
    const taskRef = activeTaskRef.current;
    if (!permitProvider && (!taskRef?.pauseId || !hasFullHandoffTransport(api))) {
      setErrorBanner('未获取本机人审确认凭据，已按安全策略禁用复制。');
      return;
    }

    // Acquire synchronous in-flight lock BEFORE any async await (W32-05-01 double-click guarantee).
    const epoch = lifecycleRef.current;
    const currentCopy = () => epoch === lifecycleRef.current &&
      activeTaskRef.current === taskRef && stageRef.current === 'copying';
    const requestedAtMs = (clock ?? defaultMonotonicClock)();
    copyInFlightRef.current = true;
    stageRef.current = 'copying';
    setStage('copying');
    setErrorBanner(null);

    try {
      let issuedPermit: CopyPermitSpec & { readonly issuedAtMs?: number };
      if (permitProvider) {
        issuedPermit = await permitProvider({
          draftVersion,
          previewDigest,
          frozenText: frozenPreviewText,
        });
      } else if (hasFullHandoffTransport(api) && taskRef?.pauseId) {
        const res = await api.resumeHandoffTask(taskRef.sessionId, taskRef.taskId, {
          generation: taskRef.generation,
          snapshot: taskRef.snapshot,
          pause_id: taskRef.pauseId,
          action: 'issue_copy_permit',
          preview_digest: previewDigest,
        });
        if (res.state !== 'DONE') {
          throw new Error('服务端未签发一次性复制许可');
        }
        issuedPermit = res.copy_permit;
        taskRef.donePermitIssued = true;
        taskRef.pauseId = null;
      } else {
        throw new Error('未获取本机人审确认凭据，已按安全策略禁用复制。');
      }

      if (!currentCopy()) {
        if (taskRef?.donePermitIssued) void bestEffortCancelBackendTask(taskRef);
        return;
      }
      if (issuedPermit.preview_digest !== previewDigest || issuedPermit.expires_in_sec !== HANDOFF_PERMIT_TTL_SEC) {
        invalidatePermitAndState('scope_or_version_changed');
        setErrorBanner('复制许可摘要或有效期不匹配，已废弃并中止复制。');
        return;
      }

      copyGuardRef.current!.issuePermit({
        receiptId: issuedPermit.receipt_id,
        previewDigest: issuedPermit.preview_digest,
        frozenText: frozenPreviewText,
        ttlMs: issuedPermit.expires_in_sec * 1000,
        issuedAtMs: issuedPermit.issuedAtMs ?? requestedAtMs,
      });
      onPermitAvailabilityChange?.(copyGuardRef.current!.hasValidPermit());

      const copyResult = await copyGuardRef.current!.executeCopyOnce({
        expectedDigest: previewDigest,
        expectedText: frozenPreviewText,
        extraNames: activeDraft?.extraSpeakerNames,
      });
      if (!currentCopy()) return;
      onPermitAvailabilityChange?.(false);

      if (!copyResult.ok) {
        // Keep visible editorText and frozenPreviewText intact on failure; revoke old permit cleanly.
        if (taskRef) void bestEffortCancelBackendTask(taskRef);
        activeTaskRef.current = null;
        setRiskAcknowledged(false);
        setBackendConnected(false);
        stageRef.current = 'failed';
        setStage('failed');
        setErrorBanner(copyResult.message);
        return;
      }

      activeTaskRef.current = null;
      setRiskAcknowledged(false);
      stageRef.current = 'copied';
      setStage('copied');
      setStatusMessage(
        '已完成单次手动复制至本机剪贴板（仅写入当前逐字预览文本 1 次，不会自动发送给 Codex，旧许可已消费失效）。',
      );
    } catch (err) {
      if (!currentCopy()) return;
      if (taskRef) void bestEffortCancelBackendTask(taskRef);
      copyGuardRef.current?.revoke('scope_or_version_changed');
      onPermitAvailabilityChange?.(false);
      activeTaskRef.current = null;
      setRiskAcknowledged(false);
      setBackendConnected(false);
      stageRef.current = 'failed';
      setStage('failed');
      const classified = classifyAgentError(err);
      if (classified.kind === 'stale') {
        clearSelectionResult();
        setErrorBanner(classified.message);
      } else {
        setErrorBanner('未能从本机核验服务取得有效复制许可，未写入剪贴板，当前草稿仍保留。');
      }
    } finally {
      if (epoch === lifecycleRef.current) copyInFlightRef.current = false;
    }
  }

  const enabledKbs = useMemo(
    () => knowledgeBases.filter((k) => k.enabled && !(k as { is_mock?: boolean }).is_mock),
    [knowledgeBases],
  );
  const docsInKb = useMemo(
    () => documents.filter((d) => !!selectedKbId && eligibleDocument(d, selectedKbId)),
    [documents, selectedKbId],
  );
  const eligibleMtgs = useMemo(
    () => meetings.filter((m) => eligibleMeeting(m) && !(m as { is_mock?: boolean }).is_mock),
    [meetings],
  );

  const rootCls = darkMode
    ? 'bg-slate-950 text-slate-100 border-slate-700'
    : 'bg-white text-slate-900 border-slate-200 dark:bg-slate-950 dark:text-slate-100 dark:border-slate-700';
  const cardCls = darkMode
    ? 'bg-slate-900 border-slate-700 text-slate-100'
    : 'bg-slate-50 border-slate-200 text-slate-900 dark:bg-slate-900 dark:border-slate-700 dark:text-slate-100';
  const inputCls = darkMode
    ? 'bg-slate-950 border-slate-700 text-slate-100'
    : 'bg-white border-slate-300 text-slate-900 dark:bg-slate-950 dark:border-slate-700 dark:text-slate-100';
  const mutedCls = darkMode ? 'text-slate-400' : 'text-slate-600 dark:text-slate-400';

  const confirmDisabled =
    stage !== 'preview' ||
    !riskAcknowledged ||
    (!backendConnected && !permitProvider) ||
    copyInFlightRef.current;

  const sourceEntries = useMemo(() => {
    if (!reconciled) return [] as Array<[string, readonly HandoffUiSource[]]>;
    return Object.entries(reconciled.uiSourcesByItemId).filter(([, list]) => list.length > 0);
  }, [reconciled]);

  return (
    <div
      data-testid="w32-handoff-preview"
      data-stage={stage}
      data-draft-version={draftVersion}
      className={`rounded-lg border p-4 space-y-4 ${rootCls}`}
    >
      {/* Header & Version Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-700">
        <div>
          <h4 className="text-sm font-semibold">Codex 交接草稿与逐字手动复制（隔离态）</h4>
          <p className={`text-xs ${mutedCls}`}>
            仅输出四段去标识化纯文本；支持来源仅限本机界面核对，禁止直接发送或写持久化存储。
          </p>
        </div>
        <div className="flex items-center gap-1.5" role="group" aria-label="交接目标稿版本">
          {(['v3', 'v4'] as const).map((ver) => (
            <button
              key={ver}
              type="button"
              data-testid={`handoff-version-${ver}`}
              aria-pressed={draftVersion === ver}
              onClick={() => handleVersionSwitch(ver)}
              className={`rounded px-2.5 py-1 text-xs font-medium ${
                draftVersion === ver
                  ? 'bg-indigo-600 text-white'
                  : 'border border-slate-300 text-slate-700 dark:border-slate-600 dark:text-slate-200'
              }`}
            >
              {ver}
            </button>
          ))}
        </div>
      </div>

      {/* Scope Picker (when runtime supplies selectors) */}
      {!initialMaterials && (enabledKbs.length > 0 || docsInKb.length > 0 || eligibleMtgs.length > 0) && (
        <div className={`rounded-md border p-3 space-y-2 text-xs ${cardCls}`} data-testid="handoff-scope-picker">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
            <select
              aria-label="知识库"
              value={selectedKbId}
              onChange={(e) => {
                clearSelectionResult();
                setSelectedKbId(e.target.value);
                setSelectedOldDocId('');
                setSelectedNewDocId('');
                onSelectKb?.(e.target.value);
              }}
              className={`rounded border px-2 py-1 ${inputCls}`}
            >
              <option value="">选择知识库</option>
              {enabledKbs.map((kb) => (
                <option key={kb.id} value={kb.id}>
                  {kb.name}
                </option>
              ))}
            </select>
            <select
              aria-label="旧稿文档"
              value={selectedOldDocId}
              onChange={(e) => {
                clearSelectionResult();
                setSelectedOldDocId(e.target.value);
              }}
              className={`rounded border px-2 py-1 ${inputCls}`}
            >
              <option value="">选择旧稿</option>
              {docsInKb.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename} ({d.version ?? 'v1'})
                </option>
              ))}
            </select>
            <select
              aria-label="新稿文档"
              value={selectedNewDocId}
              onChange={(e) => {
                clearSelectionResult();
                setSelectedNewDocId(e.target.value);
              }}
              className={`rounded border px-2 py-1 ${inputCls}`}
            >
              <option value="">选择新稿</option>
              {docsInKb.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.filename} ({d.version ?? 'v4'})
                </option>
              ))}
            </select>
            <select
              aria-label="已结束真实会议"
              value={selectedMeetingId}
              onChange={(e) => {
                clearSelectionResult();
                setSelectedMeetingId(e.target.value);
              }}
              className={`rounded border px-2 py-1 ${inputCls}`}
            >
              <option value="">选择主会</option>
              {eligibleMtgs.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.title || m.id}
                </option>
              ))}
            </select>
          </div>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={scopeLoading}
            onClick={() => void handleLoadSelectedMaterials()}
          >
            {scopeLoading ? '正在加载三方选区…' : '加载三方选区并生成草稿'}
          </Button>
        </div>
      )}

      {/* Alerts */}
      {errorBanner && (
        <div
          role="alert"
          data-testid="handoff-error-banner"
          className="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-100"
        >
          {errorBanner}
        </div>
      )}
      {statusMessage && (
        <div
          data-testid="handoff-status-message"
          className="rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-950 dark:border-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-100"
        >
          {statusMessage}
        </div>
      )}
      {backendNotice && (
        <div
          data-testid="handoff-backend-notice"
          className={`rounded-md border px-3 py-2 text-xs ${cardCls}`}
        >
          {backendNotice}
        </div>
      )}

      {/* Editing Area (visible in editing/failed/copied or alongside state for visibility guarantee) */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="handoff-draft-editor" className="text-xs font-semibold">
            编辑四段交接草稿（当前仅保存于页面内存）
          </label>
          <span className={`text-[11px] ${mutedCls}`}>
            {editorText.length} / 16,384 字符
          </span>
        </div>
        <textarea
          id="handoff-draft-editor"
          data-testid="handoff-draft-editor"
          rows={12}
          value={editorText}
          onChange={(e) => handleEditorChange(e.target.value)}
          className={`w-full rounded-md border p-2.5 font-mono text-xs leading-relaxed ${inputCls}`}
          placeholder="【目标】&#10;..."
        />

        {/* Sentinel & Unverified Edits Live Reconciliation Feedback */}
        {reconciled && !reconciled.sentinelResult.clean && (
          <div
            role="alert"
            data-testid="handoff-sentinel-alert"
            className="rounded-md border border-rose-400 bg-rose-50 px-3 py-2 text-xs text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-100"
          >
            <strong>禁发哨兵拦截：</strong>
            {reconciled.sentinelResult.matches[0]?.message ?? '包含禁止输出片段，已阻止进入逐字预览。'}
          </div>
        )}
        {reconciled && reconciled.hasUnverifiedEdits && (
          <div
            data-testid="handoff-unverified-edits-notice"
            className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-100 space-y-1"
          >
            <div className="font-semibold">
              检测到未在当前选区重新核实的编辑内容，已自动降级标为「本人补充（待确认）」：
            </div>
            <ul className="list-disc pl-4 space-y-0.5">
              {reconciled.unverifiedItems.map((u) => (
                <li key={u.id}>{u.text}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            data-testid="handoff-preview-btn"
            disabled={!loadedScope || stage === 'preparing_preview' || stage === 'copying'}
            onClick={() => void handleGeneratePreview()}
          >
            {stage === 'preparing_preview' ? '正在核验选区与生成预览…' : '生成逐字预览'}
          </Button>
          {sourceEntries.length > 0 && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              data-testid="handoff-toggle-sources-btn"
              onClick={() => setShowSources((v) => !v)}
            >
              {showSources ? '收起支持来源（仅本机核对）' : `查看支持来源（${sourceEntries.length} 项，绝不写入正文）`}
            </Button>
          )}
        </div>
      </div>

      {/* Support Sources Viewer (UI-only, isolated from plainText) */}
      {showSources && sourceEntries.length > 0 && (
        <aside
          data-testid="handoff-sources-panel"
          className={`rounded-md border p-3 space-y-2 text-xs ${cardCls}`}
        >
          <div className="font-semibold">支持来源追溯（仅界面核对，绝不进入交接纯文本）</div>
          <ul className="space-y-1.5">
            {sourceEntries.map(([itemId, sources]) => (
              <li key={itemId} className="rounded border border-slate-200 p-2 dark:border-slate-700">
                <div className="font-mono text-[11px] opacity-80">{itemId}</div>
                <ul className="mt-1 space-y-0.5 pl-3 list-disc">
                  {sources.map((src, idx) => (
                    <li key={`${itemId}-${src.role}-${src.refId}-${idx}`}>
                      <span className="font-medium">[{src.role}]</span>{' '}
                      <code>{src.refId}</code>
                      {src.timeLabel ? ` (${src.timeLabel})` : ''}：{src.quote}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </aside>
      )}

      {/* Verbatim Preview & Confirmation Panel (strictly separated from editing!) */}
      {(stage === 'preview' || stage === 'copying' || stage === 'copied' || stage === 'failed') &&
        frozenPreviewText !== null && (
          <section
            aria-label="逐字预览与手动确认复制"
            data-testid="handoff-verbatim-section"
            className={`rounded-md border p-3.5 space-y-3 ${cardCls}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h5 className="text-xs font-semibold">逐字预览文本（原样保留空行，将按此内容原字复制）</h5>
              {previewDigest && (
                <code className="text-[11px] opacity-75" data-testid="handoff-preview-digest">
                  SHA-256: {previewDigest.slice(0, 12)}…
                </code>
              )}
            </div>

            <pre
              data-testid="handoff-verbatim-preview"
              className={`max-h-72 overflow-auto rounded border p-3 font-mono text-xs whitespace-pre-wrap leading-relaxed ${inputCls}`}
            >
              {frozenPreviewText}
            </pre>

            {/* Mandatory Clipboard Risk Notice */}
            <div
              role="note"
              data-testid="handoff-risk-notice"
              className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-100"
            >
              {MANDATORY_CLIPBOARD_RISK_NOTICE}
            </div>

            <label className="flex items-start gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                data-testid="handoff-risk-checkbox"
                checked={riskAcknowledged}
                disabled={stage !== 'preview'}
                onChange={(e) => setRiskAcknowledged(e.target.checked)}
                className="mt-0.5"
              />
              <span>我已知晓剪贴板风险及外部披露后果，仅申请单次手动复制上述逐字预览文本。</span>
            </label>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                data-testid="handoff-confirm-copy-btn"
                disabled={confirmDisabled}
                onClick={() => void handleConfirmCopyOnce()}
              >
                {stage === 'copying' ? '正在写入本机剪贴板…' : '确认复制一次'}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                data-testid="handoff-back-edit-btn"
                onClick={handleReturnToEdit}
              >
                返回编辑
              </Button>
            </div>
          </section>
        )}

      {/* Optional Decoupled MCP Guide Slot (never directly imported) */}
      {mcpGuide !== undefined && mcpGuide !== null && (
        <div data-testid="handoff-mcp-guide-slot">{mcpGuide}</div>
      )}
    </div>
  );
}
