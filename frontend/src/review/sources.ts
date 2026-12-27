import type { LocalCoreApiClient } from '../services/apiClient';
import type { HistoryMeetingItem, KbDocumentSummary } from '../types/contract';
import type { Baseline, Speech } from './model';

/** Deliberately restricted to existing authenticated, local GET operations. */
export type ReviewReader = Pick<LocalCoreApiClient, 'listMeetings' | 'getMeetingUtterances'
  | 'listKnowledgeBases' | 'listKbDocuments' | 'getDocumentDetail'>;

export const PAGE_SIZE = 50;
export const MAX_MEETINGS = 8;
export const MAX_DOCUMENTS = 3;
const MAX_UTTERANCES = 6000;
const MAX_CHUNKS = 400;
const TRANSCRIPT_LIMIT = '转写超过 6,000 句或 24 万字符，请减少会议数量。没有生成部分结果。';
const SOURCE_LIMIT = '已选文档超过 400 个片段或资料总量超过 60 万字符，请减少资料。';

export type MeetingChoice = HistoryMeetingItem & { offset: number };
export type TranscriptSource = Speech & { utteranceId: string };
export type DocumentSource = Baseline & { chunkId: string };
export type Source = TranscriptSource | DocumentSource;

export interface ReviewScope {
  current: MeetingChoice;
  prior: MeetingChoice[];
  documents: KbDocumentSummary[];
  topic: string;
}

export interface ReviewSnapshot {
  scope: ReviewScope;
  speeches: TranscriptSource[];
  baseline: DocumentSource[];
}

export class ScopeError extends Error {}

function time(value: string | null) {
  if (!value || !/T\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(value)) return NaN;
  const date = value.split('T')[0];
  const day = new Date(date);
  if (!Number.isFinite(day.valueOf()) || !day.toISOString().startsWith(date + 'T')) return NaN;
  return Date.parse(value);
}

export function eligibleMeeting(m: HistoryMeetingItem) {
  const start = time(m.started_at);
  const end = time(m.ended_at);
  return m.status === 'ended' && m.source_mode === 'live' && !!m.id &&
    start <= end && end <= Date.now() && Number.isSafeInteger(m.utterance_count) && m.utterance_count > 0;
}

export function eligibleDocument(d: KbDocumentSummary, kbId: string) {
  return d.kb_id === kbId && !!d.id && d.enabled === true && d.status === 'ready' &&
    d.is_mock !== true && Number.isSafeInteger(d.chunk_count) && d.chunk_count > 0;
}

function requireSame(valid: boolean): asserts valid {
  if (!valid) throw new ScopeError('会议或文档已失效或有变更。请刷新并重新选择资料。');
}

function validateScope({ current, prior, documents, topic }: ReviewScope) {
  const meetings = [current, ...prior];
  requireSame(meetings.every(eligibleMeeting) && meetings.length <= MAX_MEETINGS &&
    new Set(meetings.map(m => m.id)).size === meetings.length &&
    prior.every(m => Date.parse(m.started_at!) < Date.parse(current.started_at!)));
  requireSame(documents.length <= MAX_DOCUMENTS &&
    new Set(documents.map(d => d.id)).size === documents.length &&
    documents.every(d => !!d.kb_id && eligibleDocument(d, documents[0].kb_id)));
  // The authenticated catalog already includes counts. Decline the entire
  // request here rather than fetching even one selected body over budget.
  if (meetings.reduce((count, m) => count + m.utterance_count, 0) > MAX_UTTERANCES) {
    throw new ScopeError(TRANSCRIPT_LIMIT);
  }
  if (documents.reduce((count, d) => count + d.chunk_count, 0) > MAX_CHUNKS) {
    throw new ScopeError(SOURCE_LIMIT);
  }
  if (topic.length > 60 || (prior.length && !topic.trim())) {
    throw new ScopeError('跨会追踪需要一个明确的需求关键词，最多 60 字。');
  }
}

// Page movement, rename, deletion, editing and retired library invalidate the snapshot.
// Do not widen a missing selection to the first meeting or all enabled libraries.
async function checkCatalog(api: ReviewReader, scope: ReviewScope, signal: AbortSignal) {
  const meetings = [scope.current, ...scope.prior];
  for (const offset of new Set(meetings.map(m => m.offset))) {
    signal.throwIfAborted();
    const { items } = await api.listMeetings({ limit: PAGE_SIZE, offset }, signal);
    signal.throwIfAborted();
    for (const m of meetings.filter(row => row.offset === offset)) {
      const matching = items.filter(item => item.id === m.id);
      const found = matching[0];
      requireSame(matching.length === 1 && eligibleMeeting(found) &&
        found.started_at === m.started_at && found.ended_at === m.ended_at &&
        found.utterance_count === m.utterance_count && found.title === m.title);
    }
  }
  if (scope.documents.length) {
    signal.throwIfAborted();
    const { items } = await api.listKnowledgeBases(signal);
    signal.throwIfAborted();
    requireSame(items.some(kb => kb.id === scope.documents[0].kb_id && kb.enabled === true));
  }
}

async function confirmScope(api: ReviewReader, scope: ReviewScope, signal: AbortSignal) {
  await checkCatalog(api, scope, signal);
  signal.throwIfAborted();
  if (scope.documents.length) {
    const documents = await api.listKbDocuments(scope.documents[0].kb_id, signal);
    signal.throwIfAborted();
    for (const selected of scope.documents) {
      const matches = documents.filter(doc => doc.id === selected.id);
      requireSame(matches.length === 1 && sameDocument(matches[0], selected));
    }
  }
}

function sameDocument(doc: KbDocumentSummary, selected: KbDocumentSummary) {
  return eligibleDocument(doc, selected.kb_id) && doc.id === selected.id &&
    doc.version === selected.version && doc.updated_at === selected.updated_at &&
    doc.filename === selected.filename && doc.chunk_count === selected.chunk_count;
}

async function readMeeting(api: ReviewReader, meeting: MeetingChoice, signal: AbortSignal): Promise<TranscriptSource[]> {
  const rows = await api.getMeetingUtterances(meeting.id, signal);
  signal.throwIfAborted();
  requireSame(rows.length === meeting.utterance_count &&
    new Set(rows.map(row => row.utterance_id)).size === rows.length);
  return rows.map(row => {
    requireSame(row.meeting_id === meeting.id && !!row.utterance_id && row.is_mock !== true &&
      Number.isSafeInteger(row.start_ms) && row.start_ms >= 0 && typeof row.text === 'string');
    return {
      id: JSON.stringify(['speech', meeting.id, row.utterance_id]),
      utteranceId: row.utterance_id,
      meetingId: meeting.id,
      meetingTitle: meeting.title,
      startedAt: meeting.started_at!,
      startMs: row.start_ms,
      speaker: row.speaker_name || '未命名发言人',
      text: row.text,
    };
  });
}

async function readDocument(api: ReviewReader, selected: KbDocumentSummary, signal: AbortSignal): Promise<DocumentSource[]> {
  const { document: doc, chunks } = await api.getDocumentDetail(selected.id, signal);
  signal.throwIfAborted();
  requireSame(sameDocument(doc, selected) &&
    chunks.length === selected.chunk_count && new Set(chunks.map(row => row.id)).size === chunks.length);
  // The server order and the opaque chunk ID do not determine clause order.
  // Check the complete zero-based sequence on initial read and every reread.
  const ordered = [...chunks].sort((a, b) => a.chunk_index - b.chunk_index);
  return ordered.map((chunk, index) => {
    requireSame(chunk.chunk_index === index && !!chunk.id && typeof chunk.content === 'string');
    return {
      id: JSON.stringify(['document', doc.kb_id, doc.id, doc.version, chunk.id]),
      chunkId: chunk.id,
      chunkIndex: chunk.chunk_index,
      docId: doc.id,
      kbId: doc.kb_id,
      filename: doc.filename,
      version: doc.version,
      heading: chunk.heading_path,
      text: chunk.content,
    };
  });
}

export async function readSnapshot(api: ReviewReader, scope: ReviewScope, signal: AbortSignal): Promise<ReviewSnapshot> {
  signal.throwIfAborted();
  validateScope(scope);
  await confirmScope(api, scope, signal);
  const speeches: TranscriptSource[] = [];
  const baseline: DocumentSource[] = [];
  let length = 0;
  for (const meeting of [...scope.prior, scope.current]) {
    signal.throwIfAborted();
    const rows = await readMeeting(api, meeting, signal);
    length += rows.reduce((sum, row) => sum + row.text.length, 0);
    if (length > 240_000 || speeches.length + rows.length > MAX_UTTERANCES) {
      throw new ScopeError(TRANSCRIPT_LIMIT);
    }
    speeches.push(...rows);
  }
  for (const document of scope.documents) {
    signal.throwIfAborted();
    const rows = await readDocument(api, document, signal);
    length += rows.reduce((sum, row) => sum + row.text.length, 0);
    if (length > 600_000 || baseline.length + rows.length > MAX_CHUNKS) {
      throw new ScopeError(SOURCE_LIMIT);
    }
    baseline.push(...rows);
  }
  await confirmScope(api, scope, signal);
  signal.throwIfAborted();
  return { scope, speeches, baseline };
}

/** A change in any source (even with the same ID) can invalidate a later decision. */
export async function checkSnapshot(api: ReviewReader, snapshot: ReviewSnapshot, signal: AbortSignal) {
  const fresh = await readSnapshot(api, snapshot.scope, signal);
  signal.throwIfAborted();
  requireSame(JSON.stringify(fresh.speeches) === JSON.stringify(snapshot.speeches) &&
    JSON.stringify(fresh.baseline) === JSON.stringify(snapshot.baseline));
}
