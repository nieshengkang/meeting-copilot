/**
 * Wave 29 Batch II single-read three-role snapshot loader & atomic invalidation (M29-FE-001).
 *
 * Strictly implements `planning/ccr/CCR-036/AUDIT_HTTP.md §2 & §5`:
 * - Reuses read-only `sources.ts` eligibility helpers (`eligibleMeeting`, `eligibleDocument`)
 *   and existing authenticated GET methods without modifying `sources.ts`.
 * - Enforces same enabled non-mock KB, `old_doc.doc_id !== new_doc.doc_id`, ended live meeting,
 *   `offset % 50 === 0`, and unified budgets (`6,000` rows / `240,000` transcript UTF-16 /
 *   `400` doc chunks / `600,000` total UTF-16).
 * - Computes exact cross-end `w29.1` SHA-256 canonical digest matching Python & `materials.json`.
 * - Atomic generation invalidation aborts in-flight loads and invokes `onInvalidate()` so
 *   switching `v3 -> v4` (or same-ID content edits) immediately clears stale state.
 */

import type { LocalCoreApiClient } from '../services/apiClient';
import type { HistoryMeetingItem, KbDocumentSummary, MeetingUtterance } from '../types/contract';
import { eligibleDocument, eligibleMeeting } from '../review/sources';

export const AUDIT_CANONICAL_VERSION = 'w29.1';
export const AUDIT_PAGE_LIMIT = 50;
export const AUDIT_MAX_UTTERANCES = 6_000;
export const AUDIT_MAX_TRANSCRIPT_UTF16 = 240_000;
export const AUDIT_MAX_DOC_CHUNKS = 400;
export const AUDIT_MAX_TOTAL_UTF16 = 600_000;

export type AuditScopeReader = Pick<
  LocalCoreApiClient,
  'listMeetings' | 'getMeetingUtterances' | 'listKnowledgeBases' | 'listKbDocuments' | 'getDocumentDetail'
>;

export interface AuditDocChoice {
  doc_id: string;
  kb_id: string;
  version: string;
  title?: string;
}

export interface AuditMeetingChoice {
  meeting_id: string;
  offset: number;
}

export interface AuditScopeSelection {
  kb_id: string;
  old_doc: AuditDocChoice;
  meeting: AuditMeetingChoice;
  new_doc: AuditDocChoice;
}

export interface AuditChunkItem {
  chunk_id: string;
  heading_path: string;
  content: string;
}

export interface LoadedAuditSnapshot {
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

export class AuditSnapshotError extends Error {
  readonly code: 'INVALID_SCOPE' | 'TOO_LARGE' | 'STALE' | 'UNAVAILABLE';

  constructor(code: 'INVALID_SCOPE' | 'TOO_LARGE' | 'STALE' | 'UNAVAILABLE', message: string) {
    super(message);
    this.name = 'AuditSnapshotError';
    this.code = code;
  }
}

export function hasLoneSurrogate(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = i + 1 < value.length ? value.charCodeAt(i + 1) : 0;
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 1;
      } else {
        return true;
      }
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      return true;
    }
  }
  return false;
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

export function validateAuditSelection(selection: AuditScopeSelection): void {
  if (!selection.kb_id?.trim()) {
    throw new AuditSnapshotError('INVALID_SCOPE', '请先选择一个启用中的知识库');
  }
  if (!selection.old_doc?.doc_id || !selection.new_doc?.doc_id) {
    throw new AuditSnapshotError('INVALID_SCOPE', '请选择旧稿与新稿两份文档');
  }
  if (selection.old_doc.doc_id === selection.new_doc.doc_id) {
    throw new AuditSnapshotError('INVALID_SCOPE', '旧稿与新稿不能为同一份文档，禁止同文件覆盖推断');
  }
  if (selection.old_doc.kb_id !== selection.kb_id || selection.new_doc.kb_id !== selection.kb_id) {
    throw new AuditSnapshotError('INVALID_SCOPE', '旧稿与新稿必须属于同一知识库');
  }
  if (hasLoneSurrogate(selection.old_doc.version ?? '') || hasLoneSurrogate(selection.new_doc.version ?? '')) {
    throw new AuditSnapshotError('INVALID_SCOPE', '文档版本号包含非法字符');
  }
  const offset = selection.meeting?.offset;
  if (
    !selection.meeting?.meeting_id ||
    !Number.isSafeInteger(offset) ||
    offset < 0 ||
    offset % AUDIT_PAGE_LIMIT !== 0
  ) {
    throw new AuditSnapshotError('INVALID_SCOPE', '请选择有效的已结束真实会议');
  }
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
    const cid = typeof obj.chunk_id === 'string' && obj.chunk_id ? obj.chunk_id : typeof obj.id === 'string' ? obj.id : '';
    if (!cid || seen.has(cid)) {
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
  chunks: AuditChunkItem[],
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

export async function computeAuditCanonicalDigest(params: {
  kb_id: string;
  old_doc: { doc_id: string; version: string; chunks: AuditChunkItem[] };
  meeting_id: string;
  offset: number;
  utterances: MeetingUtterance[];
  new_doc: { doc_id: string; version: string; chunks: AuditChunkItem[] };
}): Promise<{ snapshot: string; transcriptUtf16: number; totalUtf16: number; totalChunks: number }> {
  const oldBuilt = await buildDocProjection(params.old_doc.doc_id, params.old_doc.version, params.old_doc.chunks);
  const newBuilt = await buildDocProjection(params.new_doc.doc_id, params.new_doc.version, params.new_doc.chunks);

  let transcriptUtf16 = 0;
  const seenUttIds = new Set<string>();
  const meetingRows: Array<[number, string, string, number, number, string]> = [];
  for (let i = 0; i < params.utterances.length; i += 1) {
    const u = params.utterances[i]!;
    if ((u as { is_mock?: boolean }).is_mock === true) {
      throw new AuditSnapshotError('STALE', '存在模拟转写记录，已拒绝');
    }
    if (!u.utterance_id || seenUttIds.has(u.utterance_id)) {
      throw new AuditSnapshotError('STALE', '转写标识缺失或重复');
    }
    seenUttIds.add(u.utterance_id);
    if (u.meeting_id && u.meeting_id !== params.meeting_id) {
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
  const meetingProj: [string, number, number, typeof meetingRows] = [
    params.meeting_id,
    params.offset,
    meetingRows.length,
    meetingRows,
  ];
  const payload = [AUDIT_CANONICAL_VERSION, params.kb_id, oldBuilt.proj, meetingProj, newBuilt.proj];
  const snapshot = await sha256HexUtf8(JSON.stringify(payload));
  return { snapshot, transcriptUtf16, totalUtf16, totalChunks };
}

/** Both the lightweight catalogue and the preview must describe the selected role. */
export function verifyDocumentIdentity(
  selected: AuditDocChoice,
  metadata: { id?: string; doc_id?: string; kb_id?: string; version?: string },
): void {
  if (
    (metadata.id !== undefined && metadata.id !== selected.doc_id) ||
    (metadata.doc_id !== undefined && metadata.doc_id !== selected.doc_id) ||
    (metadata.kb_id !== undefined && metadata.kb_id !== selected.kb_id) ||
    (metadata.version !== undefined && metadata.version !== selected.version)
  ) {
    throw new AuditSnapshotError('STALE', '文档或版本已变更，请刷新重选');
  }
}

export async function loadAuditSnapshot(
  api: AuditScopeReader,
  selection: AuditScopeSelection,
  generation: number,
  signal?: AbortSignal,
): Promise<LoadedAuditSnapshot> {
  validateAuditSelection(selection);
  signal?.throwIfAborted();

  // 1. Validate KB exists, is enabled, and is not mock BEFORE reading any body.
  const kbsRes = await api.listKnowledgeBases(signal);
  signal?.throwIfAborted();
  const kb = (kbsRes.items ?? []).find((item) => item.id === selection.kb_id);
  if (!kb || kb.enabled !== true || (kb as { is_mock?: boolean }).is_mock === true) {
    throw new AuditSnapshotError('INVALID_SCOPE', '所选知识库已禁用、不存在或为模拟库');
  }

  // 2. Validate both documents belong to the exact same KB, are enabled, ready, and non-mock.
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

  // 3. Validate meeting eligibility & utterance budget BEFORE reading full bodies.
  const page1 = await api.listMeetings({ limit: AUDIT_PAGE_LIMIT, offset: selection.meeting.offset }, signal);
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

  // 4. Single read of both documents & utterances.
  const [oldDetail, newDetail, utterances] = await Promise.all([
    api.getDocumentDetail(selection.old_doc.doc_id, signal),
    api.getDocumentDetail(selection.new_doc.doc_id, signal),
    api.getMeetingUtterances(selection.meeting.meeting_id, signal),
  ]);
  signal?.throwIfAborted();

  // 5. Re-check KB, document metadata, and meeting metadata after body reads.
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
    matches2[0]!.title !== mtgBefore.title ||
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
  // The local core returns { document, chunks }. Older in-memory readers
  // expose the same metadata at the top level.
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

  const digested = await computeAuditCanonicalDigest({
    kb_id: selection.kb_id,
    old_doc: { doc_id: selection.old_doc.doc_id, version: selection.old_doc.version, chunks: oldChunks },
    meeting_id: selection.meeting.meeting_id,
    offset: selection.meeting.offset,
    utterances,
    new_doc: { doc_id: selection.new_doc.doc_id, version: selection.new_doc.version, chunks: newChunks },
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
    oldDoc: { doc_id: selection.old_doc.doc_id, version: selection.old_doc.version, chunks: oldChunks },
    newDoc: { doc_id: selection.new_doc.doc_id, version: selection.new_doc.version, chunks: newChunks },
    meeting: mtgBefore,
    utterances,
    totalChunks: digested.totalChunks,
    transcriptUtf16: digested.transcriptUtf16,
    totalUtf16: digested.totalUtf16,
  };
}

/**
 * Atomic generation controller ensuring `v3 -> v4` switch or same-ID content mutation
 * immediately aborts in-flight loads and wipes all prior audit UI / draft / ticket state.
 */
export class AuditSnapshotController {
  private generation = 0;
  private activeAbort: AbortController | null = null;
  private verifyAbort: AbortController | null = null;
  private current: LoadedAuditSnapshot | null = null;
  private readonly onInvalidate: (newGeneration: number) => void;

  constructor(onInvalidate: (newGeneration: number) => void) {
    this.onInvalidate = onInvalidate;
  }

  get currentGeneration(): number {
    return this.generation;
  }

  get activeSnapshot(): LoadedAuditSnapshot | null {
    return this.current;
  }

  invalidate(): number {
    if (this.activeAbort) {
      this.activeAbort.abort();
      this.activeAbort = null;
    }
    if (this.verifyAbort) {
      this.verifyAbort.abort();
      this.verifyAbort = null;
    }
    this.current = null;
    this.generation += 1;
    this.onInvalidate(this.generation);
    return this.generation;
  }

  async selectAndLoad(api: AuditScopeReader, selection: AuditScopeSelection): Promise<LoadedAuditSnapshot | null> {
    const gen = this.invalidate();
    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const loaded = await loadAuditSnapshot(api, selection, gen, controller.signal);
      if (this.generation !== gen || controller.signal.aborted) {
        return null;
      }
      this.current = loaded;
      return loaded;
    } catch (err) {
      if (this.generation !== gen || controller.signal.aborted) {
        return null;
      }
      throw err;
    } finally {
      if (this.activeAbort === controller) {
        this.activeAbort = null;
      }
    }
  }

  async verifyUnchanged(api: AuditScopeReader, selection: AuditScopeSelection): Promise<LoadedAuditSnapshot | null> {
    const expected = this.current;
    if (!expected) {
      throw new AuditSnapshotError('STALE', '尚未加载有效快照');
    }
    const gen = expected.generation;
    if (this.verifyAbort) {
      this.verifyAbort.abort();
    }
    const controller = new AbortController();
    this.verifyAbort = controller;
    let fresh: LoadedAuditSnapshot;
    try {
      fresh = await loadAuditSnapshot(api, selection, gen, controller.signal);
    } catch (err) {
      if (this.generation !== gen || controller.signal.aborted) {
        return null;
      }
      throw err;
    } finally {
      if (this.verifyAbort === controller) {
        this.verifyAbort = null;
      }
    }
    if (this.generation !== gen || controller.signal.aborted) {
      return null;
    }
    if (fresh.snapshot !== expected.snapshot) {
      this.invalidate();
      throw new AuditSnapshotError('STALE', '同名或同 ID 文档内容已变更，已自动清空旧结果');
    }
    return fresh;
  }
}
