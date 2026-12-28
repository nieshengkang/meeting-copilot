/**
 * Single-read historical scope loader & canonical SHA-256 digester (M28-FE-002).
 *
 * Strictly implements `planning/ccr/CCR-035/HTTP.md §3` and reproduces all 8
 * cross-end vectors in `planning/ccr/CCR-035/source-vectors.json`.
 * Builds BOTH canonical digest/row index and ReviewSnapshot from ONE raw read.
 */

import type { LocalCoreApiClient } from '../services/apiClient';
import type { HistoryMeetingItem, MeetingUtterance } from '../types/contract';
import type { ReviewSnapshot, TranscriptSource } from '../review/sources';

export const CANONICAL_VERSION = 'w28.1';
export const PREPARE_PAGE_LIMIT = 50;
export const PREPARE_MAX_OFFSET = 2_147_483_600;
export const PREPARE_MAX_UTTERANCES = 6_000;
export const PREPARE_MAX_UTF16_UNITS = 240_000;

const ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const VALID_CHANNELS = new Set(['loopback', 'mic']);
const ISO_TZ_RE = /T\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;

export type PrepareScopeReader = Pick<LocalCoreApiClient, 'listMeetings' | 'getMeetingUtterances'>;

export interface PrepareScopeInput {
  meeting_id: string;
  offset: number;
}

export interface PrepareUtteranceRow {
  row: number;
  utterance_id: string;
  meeting_id: string;
  speaker_id: string;
  speaker_name: string;
  channel: 'loopback' | 'mic';
  start_ms: number;
  end_ms: number;
  text: string;
  sourceId: string;
}

export interface LoadedPrepareSource {
  scope: PrepareScopeInput;
  meeting: HistoryMeetingItem;
  digest: string;
  utf16Units: number;
  rows: PrepareUtteranceRow[];
  snapshot: ReviewSnapshot;
}

export class PrepareSourceError extends Error {
  readonly code: 'INVALID_SCOPE' | 'STALE' | 'TOO_LARGE' | 'UNAVAILABLE';

  constructor(code: 'INVALID_SCOPE' | 'STALE' | 'TOO_LARGE' | 'UNAVAILABLE', message: string) {
    super(message);
    this.name = 'PrepareSourceError';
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

export function utf16Length(value: string): number {
  return value.length;
}

function assertCleanString(value: unknown, allowEmpty = true): string {
  if (typeof value !== 'string') {
    throw new PrepareSourceError('STALE', '历史资料字段异常，请重新选择');
  }
  if (!allowEmpty && value.length === 0) {
    throw new PrepareSourceError('STALE', '历史资料字段缺失，请重新选择');
  }
  if (hasLoneSurrogate(value)) {
    throw new PrepareSourceError('STALE', '历史资料包含非法字符，请重新选择');
  }
  return value;
}

function assertSafeInt(value: unknown, minimum: number, maximum: number = Number.MAX_SAFE_INTEGER): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < minimum || value > maximum) {
    throw new PrepareSourceError('STALE', '历史资料数值异常，请重新选择');
  }
  return value;
}

function assertNoSurrogatesRecursive(value: unknown): void {
  if (typeof value === 'string') {
    if (hasLoneSurrogate(value)) {
      throw new PrepareSourceError('INVALID_SCOPE', '资料包含孤立代理码元');
    }
  } else if (Array.isArray(value)) {
    for (const item of value) {
      assertNoSurrogatesRecursive(item);
    }
  } else if (typeof value === 'object' && value !== null) {
    for (const [k, v] of Object.entries(value)) {
      if (hasLoneSurrogate(k)) {
        throw new PrepareSourceError('INVALID_SCOPE', '资料包含孤立代理码元');
      }
      assertNoSurrogatesRecursive(v);
    }
  }
}

function parseAwareIsoMs(raw: unknown): number {
  const text = assertCleanString(raw, false);
  if (!ISO_TZ_RE.test(text)) {
    throw new PrepareSourceError('STALE', '历史会议缺少时区时间戳');
  }
  const ms = Date.parse(text);
  if (!Number.isFinite(ms)) {
    throw new PrepareSourceError('STALE', '历史会议时间无效');
  }
  return ms;
}

export function validatePrepareScope(scope: PrepareScopeInput): void {
  if (!scope || typeof scope.meeting_id !== 'string' || !ID_RE.test(scope.meeting_id)) {
    throw new PrepareSourceError('INVALID_SCOPE', '会议标识格式无效');
  }
  if (
    typeof scope.offset !== 'number' ||
    !Number.isSafeInteger(scope.offset) ||
    scope.offset < 0 ||
    scope.offset > PREPARE_MAX_OFFSET ||
    scope.offset % PREPARE_PAGE_LIMIT !== 0
  ) {
    throw new PrepareSourceError('INVALID_SCOPE', '分页偏移必须为 50 的非负整数倍');
  }
}

export async function computeCanonicalSnapshotDigest(projection: unknown[]): Promise<string> {
  assertNoSurrogatesRecursive(projection);
  const serialized = JSON.stringify(projection);
  const bytes = new TextEncoder().encode(serialized);
  const cryptoObj = globalThis.crypto;
  if (!cryptoObj?.subtle) {
    throw new PrepareSourceError('UNAVAILABLE', '当前环境不支持 SHA-256 校验');
  }
  const hashBuf = await cryptoObj.subtle.digest('SHA-256', bytes);
  const hashBytes = new Uint8Array(hashBuf);
  let hex = '';
  for (let i = 0; i < hashBytes.length; i += 1) {
    hex += hashBytes[i]!.toString(16).padStart(2, '0');
  }
  return hex;
}

function extractMetaTuple(
  meta: HistoryMeetingItem,
  meetingId: string,
  nowMs: number,
): [string, string, string, string, string, string, number] {
  if ((meta as { is_mock?: boolean }).is_mock === true) {
    throw new PrepareSourceError('STALE', '模拟会议不可用于准备核验');
  }
  const id = assertCleanString(meta.id, false);
  if (id !== meetingId) {
    throw new PrepareSourceError('STALE', '会议标识不匹配');
  }
  const title = assertCleanString(meta.title, true);
  const status = assertCleanString(meta.status, false);
  const sourceMode = assertCleanString(meta.source_mode, false);
  if (status !== 'ended' || sourceMode !== 'live') {
    throw new PrepareSourceError('STALE', '仅支持已结束的真实会议');
  }
  const startedRaw = assertCleanString(meta.started_at, false);
  const endedRaw = assertCleanString(meta.ended_at, false);
  const startedMs = parseAwareIsoMs(startedRaw);
  const endedMs = parseAwareIsoMs(endedRaw);
  if (!(startedMs <= endedMs && endedMs <= nowMs)) {
    throw new PrepareSourceError('STALE', '会议起止时间无效或位于未来');
  }
  const uttCount = assertSafeInt(meta.utterance_count, 1, PREPARE_MAX_UTTERANCES);
  return [id, title, status, sourceMode, startedRaw, endedRaw, uttCount];
}

function findUniqueMeeting(items: HistoryMeetingItem[], meetingId: string): HistoryMeetingItem {
  const matches = items.filter((item) => item.id === meetingId);
  if (matches.length !== 1) {
    throw new PrepareSourceError('STALE', '所选历史会议已移动或不存在，请刷新列表后重选');
  }
  return matches[0]!;
}

function sameMetaTuple(
  a: [string, string, string, string, string, string, number],
  b: [string, string, string, string, string, string, number],
): boolean {
  return a.every((val, idx) => val === b[idx]);
}

function buildRowsAndProjection(
  _meta: HistoryMeetingItem,
  metaTuple: [string, string, string, string, string, string, number],
  utterances: MeetingUtterance[],
  meetingId: string,
): {
  rows: PrepareUtteranceRow[];
  speeches: TranscriptSource[];
  projectionRows: Array<[string, string, string, string, string, number, number, string]>;
  utf16Units: number;
} {
  if (utterances.length !== metaTuple[6]) {
    throw new PrepareSourceError('STALE', '历史定稿句数已变化，请重新选择');
  }

  const seenIds = new Set<string>();
  const rows: PrepareUtteranceRow[] = [];
  const speeches: TranscriptSource[] = [];
  const projectionRows: Array<[string, string, string, string, string, number, number, string]> = [];
  let totalUnits = 0;

  for (let i = 0; i < utterances.length; i += 1) {
    const raw = utterances[i]!;
    if ((raw as { is_mock?: boolean }).is_mock === true) {
      throw new PrepareSourceError('STALE', '存在模拟转写记录，已拒绝');
    }
    const uid = assertCleanString(raw.utterance_id, false);
    if (!ID_RE.test(uid) || seenIds.has(uid)) {
      throw new PrepareSourceError('STALE', '转写标识重复或格式异常');
    }
    seenIds.add(uid);

    const rowMid = assertCleanString(raw.meeting_id, false);
    if (rowMid !== meetingId) {
      throw new PrepareSourceError('STALE', '转写归属会议不一致');
    }

    const speakerId = assertCleanString(raw.speaker_id, false);
    const speakerName = assertCleanString(raw.speaker_name, true);
    const channel = assertCleanString(raw.channel, false);
    if (!VALID_CHANNELS.has(channel)) {
      throw new PrepareSourceError('STALE', '转写通道无效');
    }
    const startMs = assertSafeInt(raw.start_ms, 0);
    const endMs = assertSafeInt(raw.end_ms, startMs);
    const text = assertCleanString(raw.text, true);

    totalUnits += utf16Length(text);
    if (totalUnits > PREPARE_MAX_UTF16_UNITS) {
      throw new PrepareSourceError('TOO_LARGE', '历史定稿超过 240,000 个 UTF-16 码元上限');
    }

    const sourceId = JSON.stringify(['speech', meetingId, uid]);
    rows.push({
      row: i,
      utterance_id: uid,
      meeting_id: rowMid,
      speaker_id: speakerId,
      speaker_name: speakerName,
      channel: channel as 'loopback' | 'mic',
      start_ms: startMs,
      end_ms: endMs,
      text,
      sourceId,
    });
    speeches.push({
      id: sourceId,
      utteranceId: uid,
      meetingId,
      meetingTitle: metaTuple[1],
      startedAt: metaTuple[4],
      startMs,
      speaker: speakerName || '未命名发言人',
      text,
    });
    projectionRows.push([uid, rowMid, speakerId, speakerName, channel, startMs, endMs, text]);
  }

  return { rows, speeches, projectionRows, utf16Units: totalUnits };
}

export async function readPrepareSource(
  api: PrepareScopeReader,
  scope: PrepareScopeInput,
  signal?: AbortSignal,
  nowMs: number = Date.now(),
): Promise<LoadedPrepareSource> {
  validatePrepareScope(scope);
  signal?.throwIfAborted();

  const page1 = await api.listMeetings({ limit: PREPARE_PAGE_LIMIT, offset: scope.offset }, signal);
  signal?.throwIfAborted();
  const metaBefore = findUniqueMeeting(page1.items, scope.meeting_id);
  const metaTuple1 = extractMetaTuple(metaBefore, scope.meeting_id, nowMs);

  const utterances = await api.getMeetingUtterances(scope.meeting_id, signal);
  signal?.throwIfAborted();

  const page2 = await api.listMeetings({ limit: PREPARE_PAGE_LIMIT, offset: scope.offset }, signal);
  signal?.throwIfAborted();
  const metaAfter = findUniqueMeeting(page2.items, scope.meeting_id);
  const metaTuple2 = extractMetaTuple(metaAfter, scope.meeting_id, nowMs);

  if (!sameMetaTuple(metaTuple1, metaTuple2)) {
    throw new PrepareSourceError('STALE', '读取期间历史资料发生变化，请重新选择');
  }

  const built = buildRowsAndProjection(metaBefore, metaTuple1, utterances, scope.meeting_id);
  const digest = await computeCanonicalSnapshotDigest([
    CANONICAL_VERSION,
    metaTuple1,
    built.projectionRows,
  ]);

  const snapshot: ReviewSnapshot = {
    scope: {
      current: { ...metaBefore, offset: scope.offset },
      prior: [],
      documents: [],
      topic: '',
    },
    speeches: built.speeches,
    baseline: [],
  };

  return {
    scope: { meeting_id: scope.meeting_id, offset: scope.offset },
    meeting: metaBefore,
    digest,
    utf16Units: built.utf16Units,
    rows: built.rows,
    snapshot,
  };
}

export async function recheckPrepareSource(
  api: PrepareScopeReader,
  expected: { scope: PrepareScopeInput; digest: string },
  signal?: AbortSignal,
  nowMs: number = Date.now(),
): Promise<LoadedPrepareSource> {
  const fresh = await readPrepareSource(api, expected.scope, signal, nowMs);
  if (fresh.digest !== expected.digest) {
    throw new PrepareSourceError('STALE', '历史资料摘要已变化，已撤销候选，请重新选择');
  }
  return fresh;
}
