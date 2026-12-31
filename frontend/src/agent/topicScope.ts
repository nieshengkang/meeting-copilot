/**
 * Wave 30 Batch II cross-meeting lineage scope validation, canonical digest,
 * single-read snapshot loader, and atomic generation controller (M30-FE-001).
 *
 * Strictly implements `planning/ccr/CCR-038/LINEAGE_HTTP.md §2`:
 * - Reuses read-only `eligibleMeeting`, `PAGE_SIZE`, `MAX_MEETINGS` from `../review/sources`.
 * - Enforces `1..8` meetings (`0..7` prior), unique IDs, `offset % 50 === 0` and
 *   `<= 2_147_483_600`, strict integer millisecond timestamp ordering
 *   (`started_at_ms <= ended_at_ms <= now_ms` and `prior.started_at_ms < current.started_at_ms`),
 *   and NFKC + trim Unicode code-point topic bounds (`1..60` if prior non-empty, `0..60` if empty).
 * - Checks `sum(utterance_count) <= 6,000` BEFORE fetching any meeting body (zero reads on overflow).
 * - Reads ONLY explicitly selected `[current, *prior]` meetings (never expands to full library).
 * - Computes exact cross-end `w30.1` SHA-256 canonical digest (6 prior permutations identical,
 *   excludes mutable `speaker_name`, normalizes timestamps to UTC ISO-8601 milliseconds).
 * - Zero `localStorage` access and zero J4 reads/writes.
 */

import type { LocalCoreApiClient } from '../services/apiClient';
import type { HistoryMeetingItem, MeetingUtterance } from '../types/contract';
import { eligibleMeeting, MAX_MEETINGS, PAGE_SIZE } from '../review/sources';

export const LINEAGE_CANONICAL_VERSION = 'w30.1';
export const LINEAGE_MAX_PRIOR = MAX_MEETINGS - 1;
export const LINEAGE_MAX_OFFSET = 2_147_483_600;
export const LINEAGE_MAX_UTTERANCES = 6_000;
export const LINEAGE_MAX_TRANSCRIPT_UTF16 = 240_000;
export const LINEAGE_MAX_TOPIC_CODE_POINTS = 60;
const LINEAGE_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const STRICT_ISO_RE = /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|([+-])(\d{2}):(\d{2}))$/;

export type LineageScopeReader = Pick<LocalCoreApiClient, 'listMeetings' | 'getMeetingUtterances'>;

export type LineageMeetingChoice = HistoryMeetingItem & { offset: number };

export interface LineageMeetingRef {
  meeting_id: string;
  offset: number;
}

export interface LineageScopeSelection {
  current: LineageMeetingChoice;
  prior: LineageMeetingChoice[];
  topic: string;
}

export type LineageExclusionCode =
  | 'invalid_id'
  | 'not_ended'
  | 'not_live'
  | 'mock'
  | 'no_utterances'
  | 'invalid_time'
  | 'future_time'
  | 'same_as_current'
  | 'not_earlier_than_current'
  | 'limit_exceeded';

export type LineageCandidateClassification =
  | { eligible: true }
  | { eligible: false; code: LineageExclusionCode; reason: string };

export interface LineageLoadedMeeting {
  meeting: LineageMeetingChoice;
  utterances: MeetingUtterance[];
  utf16: number;
}

export interface LoadedLineageSnapshot {
  generation: number;
  scope: {
    current: LineageMeetingRef;
    prior: LineageMeetingRef[];
    topic: string;
  };
  topicNormalized: string;
  snapshot: string;
  current: LineageLoadedMeeting;
  prior: LineageLoadedMeeting[];
  totalUtterances: number;
  totalUtf16: number;
}

export class LineageSnapshotError extends Error {
  readonly code: 'INVALID_SCOPE' | 'TOO_LARGE' | 'STALE' | 'UNAVAILABLE';

  constructor(code: 'INVALID_SCOPE' | 'TOO_LARGE' | 'STALE' | 'UNAVAILABLE', message: string) {
    super(message);
    this.name = 'LineageSnapshotError';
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
    throw new LineageSnapshotError('INVALID_SCOPE', '会议时间戳格式非法');
  }
  return new Date(ms).toISOString();
}

async function sha256HexUtf8(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const cryptoObj = globalThis.crypto;
  if (!cryptoObj?.subtle) {
    throw new LineageSnapshotError('UNAVAILABLE', '当前环境不支持 SHA-256 校验');
  }
  const hashBuf = await cryptoObj.subtle.digest('SHA-256', bytes);
  const arr = new Uint8Array(hashBuf);
  let hex = '';
  for (let i = 0; i < arr.length; i += 1) {
    hex += arr[i]!.toString(16).padStart(2, '0');
  }
  return hex;
}

function isMockMeeting(meeting: HistoryMeetingItem): boolean {
  return (meeting as { is_mock?: boolean }).is_mock === true;
}

function isValidOffset(offset: number): boolean {
  return (
    Number.isSafeInteger(offset) &&
    offset >= 0 &&
    offset <= LINEAGE_MAX_OFFSET &&
    offset % PAGE_SIZE === 0
  );
}

export function normalizeLineageTopic(topic: string): { normalized: string; codePoints: number } {
  if (typeof topic !== 'string' || hasLoneSurrogate(topic)) {
    throw new LineageSnapshotError('INVALID_SCOPE', '主题关键词包含非法字符');
  }
  const normalized = topic.normalize('NFKC').trim();
  const codePoints = [...normalized].length;
  return { normalized, codePoints };
}

export function classifyCandidateMeeting(
  meeting: HistoryMeetingItem,
  current: HistoryMeetingItem | null,
  selectedPriorIds: readonly string[],
  nowMs?: number,
): LineageCandidateClassification {
  const effectiveNow = nowMs ?? Date.now();
  if (!meeting?.id || !LINEAGE_ID_RE.test(meeting.id)) {
    return { eligible: false, code: 'invalid_id', reason: '会议标识非法，不可选' };
  }
  if (meeting.status !== 'ended') {
    return { eligible: false, code: 'not_ended', reason: '会议未结束，不可选' };
  }
  if (isMockMeeting(meeting) || meeting.source_mode === 'mock') {
    return { eligible: false, code: 'mock', reason: '模拟会议不可选' };
  }
  if (meeting.source_mode !== 'live') {
    return { eligible: false, code: 'not_live', reason: '仅支持实时（live）会议，回放或非实时会议不可选' };
  }
  if (!Number.isSafeInteger(meeting.utterance_count) || meeting.utterance_count <= 0) {
    return { eligible: false, code: 'no_utterances', reason: '无转写内容，不可选' };
  }
  const startMs = parseStrictIsoMs(meeting.started_at);
  const endMs = parseStrictIsoMs(meeting.ended_at);
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || startMs > endMs) {
    return { eligible: false, code: 'invalid_time', reason: '会议时间异常，不可选' };
  }
  if (endMs > effectiveNow) {
    return { eligible: false, code: 'future_time', reason: '会议时间晚于当前时间，不可选' };
  }
  if (current) {
    if (meeting.id === current.id) {
      return { eligible: false, code: 'same_as_current', reason: '与主会相同，不可重复选为前序会' };
    }
    const currentStartMs = parseStrictIsoMs(current.started_at);
    if (!Number.isFinite(currentStartMs) || startMs >= currentStartMs) {
      return {
        eligible: false,
        code: 'not_earlier_than_current',
        reason: '不早于主会开始时间，不可选为前序会',
      };
    }
    const isAlreadySelected = selectedPriorIds.includes(meeting.id);
    if (!isAlreadySelected && selectedPriorIds.length >= LINEAGE_MAX_PRIOR) {
      return {
        eligible: false,
        code: 'limit_exceeded',
        reason: `已达 ${MAX_MEETINGS} 场上限（1 场主会 + 最多 ${LINEAGE_MAX_PRIOR} 场前序会）`,
      };
    }
  }
  // Keep direct read-only alignment with `sources.ts#eligibleMeeting` when using wall-clock time.
  if (nowMs === undefined && !eligibleMeeting(meeting)) {
    return { eligible: false, code: 'invalid_time', reason: '会议不符合选用条件' };
  }
  return { eligible: true };
}

export function validateLineageSelection(
  selection: LineageScopeSelection,
  nowMs?: number,
): { topicNormalized: string; codePoints: number } {
  const effectiveNow = nowMs ?? Date.now();
  const useWallClock = nowMs === undefined;

  if (!selection?.current) {
    throw new LineageSnapshotError('INVALID_SCOPE', '请先选择 1 场主会');
  }
  if (!Array.isArray(selection.prior)) {
    throw new LineageSnapshotError('INVALID_SCOPE', '前序会议列表格式非法');
  }
  const allMeetings: LineageMeetingChoice[] = [selection.current, ...selection.prior];
  if (allMeetings.length > MAX_MEETINGS) {
    throw new LineageSnapshotError(
      'INVALID_SCOPE',
      `最多支持选择 ${MAX_MEETINGS} 场会议（1 场主会 + 最多 ${LINEAGE_MAX_PRIOR} 场前序会）`,
    );
  }
  const seenIds = new Set<string>();
  for (const m of allMeetings) {
    if (!m?.id || !LINEAGE_ID_RE.test(m.id)) {
      throw new LineageSnapshotError('INVALID_SCOPE', '会议标识非法');
    }
    if (seenIds.has(m.id)) {
      throw new LineageSnapshotError('INVALID_SCOPE', '所选会议存在重复 ID，请重新选择');
    }
    seenIds.add(m.id);
    if (!isValidOffset(m.offset)) {
      throw new LineageSnapshotError('INVALID_SCOPE', '会议分页偏移非法（须为 50 的非负整数倍）');
    }
    if (useWallClock && !eligibleMeeting(m)) {
      const check = classifyCandidateMeeting(m, null, [], effectiveNow);
      throw new LineageSnapshotError(
        'INVALID_SCOPE',
        check.eligible ? '所选会议不符合选用条件' : check.reason,
      );
    }
    const baseCheck = classifyCandidateMeeting(m, null, [], effectiveNow);
    if (!baseCheck.eligible) {
      throw new LineageSnapshotError('INVALID_SCOPE', baseCheck.reason);
    }
  }

  const currentStartMs = parseStrictIsoMs(selection.current.started_at);
  for (const p of selection.prior) {
    const priorStartMs = parseStrictIsoMs(p.started_at);
    if (!Number.isFinite(priorStartMs) || !Number.isFinite(currentStartMs) || priorStartMs >= currentStartMs) {
      throw new LineageSnapshotError('INVALID_SCOPE', '前序会议开始时间必须严格早于主会开始时间');
    }
  }

  const { normalized, codePoints } = normalizeLineageTopic(selection.topic);
  if (selection.prior.length > 0 && codePoints < 1) {
    throw new LineageSnapshotError('INVALID_SCOPE', '选择前序会议时必须填写主题关键词（1–60 字）');
  }
  if (codePoints > LINEAGE_MAX_TOPIC_CODE_POINTS) {
    throw new LineageSnapshotError(
      'INVALID_SCOPE',
      `主题关键词最多 ${LINEAGE_MAX_TOPIC_CODE_POINTS} 个字符（按 NFKC 归一化后的 Unicode 码点计）`,
    );
  }
  return { topicNormalized: normalized, codePoints };
}

type CanonicalRow = [number, string, string, number, number, string];
type CanonicalMeetingProjection = [string, number, string, string, string, number, CanonicalRow[]];

async function buildMeetingProjection(
  meeting: LineageMeetingChoice,
  utterances: MeetingUtterance[],
): Promise<{
  proj: CanonicalMeetingProjection;
  startedAtMs: number;
  utf16: number;
}> {
  if (!meeting?.id || !LINEAGE_ID_RE.test(meeting.id)) {
    throw new LineageSnapshotError('INVALID_SCOPE', '会议标识非法');
  }
  const title = typeof meeting.title === 'string' ? meeting.title : '';
  if (hasLoneSurrogate(title)) {
    throw new LineageSnapshotError('INVALID_SCOPE', '会议标题包含非法字符');
  }
  const startedAtMs = parseStrictIsoMs(meeting.started_at);
  const startedIso = toUtcIsoMs(meeting.started_at);
  const endedIso = toUtcIsoMs(meeting.ended_at);

  const seenUttIds = new Set<string>();
  const rows: CanonicalRow[] = [];
  let utf16 = 0;

  for (let i = 0; i < utterances.length; i += 1) {
    const u = utterances[i]!;
    if ((u as { is_mock?: boolean }).is_mock === true) {
      throw new LineageSnapshotError('STALE', '存在模拟转写记录，已拒绝');
    }
    if (!u.utterance_id || !LINEAGE_ID_RE.test(u.utterance_id) || seenUttIds.has(u.utterance_id)) {
      throw new LineageSnapshotError('STALE', '转写标识缺失、非法或重复');
    }
    seenUttIds.add(u.utterance_id);
    if (u.meeting_id !== meeting.id) {
      throw new LineageSnapshotError('STALE', '转写归属会议不一致');
    }
    if (
      typeof u.start_ms !== 'number' ||
      !Number.isSafeInteger(u.start_ms) ||
      u.start_ms < 0 ||
      typeof u.end_ms !== 'number' ||
      !Number.isSafeInteger(u.end_ms) ||
      u.end_ms < u.start_ms
    ) {
      throw new LineageSnapshotError('STALE', '转写时间戳异常');
    }
    if (u.text !== undefined && u.text !== null && typeof u.text !== 'string') {
      throw new LineageSnapshotError('STALE', '转写正文类型异常');
    }
    if (u.speaker_id !== undefined && u.speaker_id !== null && typeof u.speaker_id !== 'string') {
      throw new LineageSnapshotError('STALE', '发言人标识类型异常');
    }
    const text = u.text ?? '';
    const speakerId = u.speaker_id ?? '';
    if (hasLoneSurrogate(u.utterance_id) || hasLoneSurrogate(speakerId) || hasLoneSurrogate(text)) {
      throw new LineageSnapshotError('INVALID_SCOPE', '转写内容包含非法字符');
    }
    utf16 += text.length;
    // Intentionally excludes mutable `speaker_name` to match `w29.1`/`w30.1` contract.
    rows.push([i, u.utterance_id, speakerId, u.start_ms, u.end_ms, await sha256HexUtf8(text)]);
  }

  return {
    proj: [meeting.id, meeting.offset, title, startedIso, endedIso, rows.length, rows],
    startedAtMs,
    utf16,
  };
}

export async function computeLineageCanonicalDigest(params: {
  topic: string;
  current: { meeting: LineageMeetingChoice; utterances: MeetingUtterance[] };
  prior: Array<{ meeting: LineageMeetingChoice; utterances: MeetingUtterance[] }>;
}): Promise<{
  snapshot: string;
  topicNormalized: string;
  totalUtterances: number;
  totalUtf16: number;
}> {
  const { normalized: topicNormalized, codePoints } = normalizeLineageTopic(params.topic);
  if (params.prior.length > LINEAGE_MAX_PRIOR) {
    throw new LineageSnapshotError(
      'INVALID_SCOPE',
      `最多支持选择 ${LINEAGE_MAX_PRIOR} 场前序会议`,
    );
  }
  if (params.prior.length > 0 && codePoints < 1) {
    throw new LineageSnapshotError('INVALID_SCOPE', '选择前序会议时必须填写主题关键词（1–60 字）');
  }
  if (codePoints > LINEAGE_MAX_TOPIC_CODE_POINTS) {
    throw new LineageSnapshotError(
      'INVALID_SCOPE',
      `主题关键词最多 ${LINEAGE_MAX_TOPIC_CODE_POINTS} 个字符`,
    );
  }

  const allIds = [params.current.meeting.id, ...params.prior.map((p) => p.meeting.id)];
  if (new Set(allIds).size !== allIds.length) {
    throw new LineageSnapshotError('INVALID_SCOPE', '所选会议存在重复 ID');
  }

  const currentBuilt = await buildMeetingProjection(
    params.current.meeting,
    params.current.utterances,
  );
  const priorBuilt: Array<{
    proj: CanonicalMeetingProjection;
    startedAtMs: number;
    meetingId: string;
    utf16: number;
  }> = [];

  for (const p of params.prior) {
    const built = await buildMeetingProjection(p.meeting, p.utterances);
    if (built.startedAtMs >= currentBuilt.startedAtMs) {
      throw new LineageSnapshotError('INVALID_SCOPE', '前序会议开始时间必须严格早于主会开始时间');
    }
    priorBuilt.push({
      proj: built.proj,
      startedAtMs: built.startedAtMs,
      meetingId: p.meeting.id,
      utf16: built.utf16,
    });
  }

  priorBuilt.sort((a, b) => {
    if (a.startedAtMs !== b.startedAtMs) return a.startedAtMs - b.startedAtMs;
    if (a.meetingId === b.meetingId) return 0;
    return a.meetingId < b.meetingId ? -1 : 1;
  });

  const totalUtterances =
    params.current.utterances.length +
    params.prior.reduce((sum, p) => sum + p.utterances.length, 0);
  const totalUtf16 =
    currentBuilt.utf16 + priorBuilt.reduce((sum, p) => sum + p.utf16, 0);

  const payload = [
    LINEAGE_CANONICAL_VERSION,
    topicNormalized,
    currentBuilt.proj,
    priorBuilt.map((p) => p.proj),
  ];
  const snapshot = await sha256HexUtf8(JSON.stringify(payload));
  return { snapshot, topicNormalized, totalUtterances, totalUtf16 };
}

async function readCatalogMatches(
  api: LineageScopeReader,
  meetings: LineageMeetingChoice[],
  signal?: AbortSignal,
): Promise<Map<string, HistoryMeetingItem>> {
  const uniqueOffsets = Array.from(new Set(meetings.map((m) => m.offset)));
  const found = new Map<string, HistoryMeetingItem>();
  for (const offset of uniqueOffsets) {
    signal?.throwIfAborted();
    const page = await api.listMeetings({ limit: PAGE_SIZE, offset }, signal);
    signal?.throwIfAborted();
    const items = page.items ?? [];
    for (const m of meetings.filter((row) => row.offset === offset)) {
      const matches = items.filter((item) => item.id === m.id);
      if (matches.length !== 1) {
        throw new LineageSnapshotError('STALE', '所选会议已移动或不存在，请刷新重选');
      }
      found.set(m.id, matches[0]!);
    }
  }
  return found;
}

export function sameMeetingMeta(a: HistoryMeetingItem, b: HistoryMeetingItem): boolean {
  return (
    a.id === b.id &&
    a.status === b.status &&
    a.source_mode === b.source_mode &&
    isMockMeeting(a) === isMockMeeting(b) &&
    (a.title ?? '') === (b.title ?? '') &&
    a.started_at === b.started_at &&
    a.ended_at === b.ended_at &&
    a.utterance_count === b.utterance_count
  );
}

export async function loadLineageSnapshot(
  api: LineageScopeReader,
  selection: LineageScopeSelection,
  generation: number,
  signal?: AbortSignal,
  nowMs?: number,
): Promise<LoadedLineageSnapshot> {
  signal?.throwIfAborted();
  const { topicNormalized } = validateLineageSelection(selection, nowMs);
  const effectiveNow = nowMs ?? Date.now();
  const useWallClock = nowMs === undefined;

  const selectedMeetings: LineageMeetingChoice[] = [selection.current, ...selection.prior];

  // 1. Validate catalog metadata & pre-read utterance budget BEFORE fetching any bodies.
  const metaBeforeMap = await readCatalogMatches(api, selectedMeetings, signal);
  for (const m of selectedMeetings) {
    const meta = metaBeforeMap.get(m.id)!;
    if (useWallClock && !eligibleMeeting(meta)) {
      throw new LineageSnapshotError('INVALID_SCOPE', '所选会议已不符合选用条件，请刷新重选');
    }
    const baseCheck = classifyCandidateMeeting(meta, null, [], effectiveNow);
    if (!baseCheck.eligible) {
      throw new LineageSnapshotError('INVALID_SCOPE', baseCheck.reason);
    }
    if (!sameMeetingMeta(meta, m)) {
      throw new LineageSnapshotError('STALE', '所选会议元数据已变更，请刷新重选');
    }
  }

  const currentMeta = metaBeforeMap.get(selection.current.id)!;
  const currentStartMs = parseStrictIsoMs(currentMeta.started_at);
  for (const p of selection.prior) {
    const priorMeta = metaBeforeMap.get(p.id)!;
    const priorStartMs = parseStrictIsoMs(priorMeta.started_at);
    if (!Number.isFinite(priorStartMs) || priorStartMs >= currentStartMs) {
      throw new LineageSnapshotError('INVALID_SCOPE', '前序会议开始时间必须严格早于主会开始时间');
    }
  }

  const estimatedUtterances = selectedMeetings.reduce(
    (sum, m) => sum + metaBeforeMap.get(m.id)!.utterance_count,
    0,
  );
  if (estimatedUtterances > LINEAGE_MAX_UTTERANCES) {
    throw new LineageSnapshotError(
      'TOO_LARGE',
      `已选会议合计超过 ${LINEAGE_MAX_UTTERANCES.toLocaleString()} 句上限，未读取正文`,
    );
  }

  // 2. Read bodies ONLY for explicitly selected `[current, *prior]`.
  //    When `prior` is empty, prior meetings are NEVER fetched.
  const bodyById = new Map<string, MeetingUtterance[]>();
  for (const m of selectedMeetings) {
    signal?.throwIfAborted();
    const rows = await api.getMeetingUtterances(m.id, signal);
    signal?.throwIfAborted();
    bodyById.set(m.id, rows);
  }

  // 3. Re-read catalog metadata after body reads to catch concurrent drift / deletion.
  const metaAfterMap = await readCatalogMatches(api, selectedMeetings, signal);
  for (const m of selectedMeetings) {
    const before = metaBeforeMap.get(m.id)!;
    const after = metaAfterMap.get(m.id)!;
    if (!sameMeetingMeta(before, after)) {
      throw new LineageSnapshotError('STALE', '读取期间会议元数据发生变化，已取消本次加载');
    }
    const rows = bodyById.get(m.id)!;
    if (rows.length !== before.utterance_count) {
      throw new LineageSnapshotError('STALE', '会议句数与目录不一致，请刷新重选');
    }
  }

  const currentUtterances = bodyById.get(selection.current.id)!;
  const currentChoice: LineageMeetingChoice = {
    ...currentMeta,
    offset: selection.current.offset,
  };
  const priorItems = selection.prior.map((p) => ({
    meeting: { ...metaBeforeMap.get(p.id)!, offset: p.offset },
    utterances: bodyById.get(p.id)!,
  }));

  // Check UTF-16 budget before hashing all rows (mirrors backend early exit, L-2).
  let preHashUtf16 = 0;
  for (const rows of bodyById.values()) {
    for (const u of rows) {
      if (u.text !== undefined && u.text !== null && typeof u.text !== 'string') {
        throw new LineageSnapshotError('STALE', '转写正文类型异常');
      }
      preHashUtf16 += (u.text ?? '').length;
      if (preHashUtf16 > LINEAGE_MAX_TRANSCRIPT_UTF16) {
        throw new LineageSnapshotError(
          'TOO_LARGE',
          `已选会议转写合计超过 ${LINEAGE_MAX_TRANSCRIPT_UTF16.toLocaleString()} 字符上限`,
        );
      }
    }
  }

  const digested = await computeLineageCanonicalDigest({
    topic: topicNormalized,
    current: { meeting: currentChoice, utterances: currentUtterances },
    prior: priorItems,
  });

  if (digested.totalUtterances > LINEAGE_MAX_UTTERANCES) {
    throw new LineageSnapshotError(
      'TOO_LARGE',
      `已选会议合计超过 ${LINEAGE_MAX_UTTERANCES.toLocaleString()} 句上限`,
    );
  }
  if (digested.totalUtf16 > LINEAGE_MAX_TRANSCRIPT_UTF16) {
    throw new LineageSnapshotError(
      'TOO_LARGE',
      `已选会议转写合计超过 ${LINEAGE_MAX_TRANSCRIPT_UTF16.toLocaleString()} 字符上限`,
    );
  }

  const calcUtf16 = (rows: MeetingUtterance[]) =>
    rows.reduce((sum, u) => sum + (typeof u.text === 'string' ? u.text.length : 0), 0);

  return {
    generation,
    scope: {
      current: { meeting_id: currentChoice.id, offset: currentChoice.offset },
      prior: priorItems.map((p) => ({ meeting_id: p.meeting.id, offset: p.meeting.offset })),
      topic: digested.topicNormalized,
    },
    topicNormalized: digested.topicNormalized,
    snapshot: digested.snapshot,
    current: {
      meeting: currentChoice,
      utterances: currentUtterances,
      utf16: calcUtf16(currentUtterances),
    },
    prior: priorItems.map((p) => ({
      meeting: p.meeting,
      utterances: p.utterances,
      utf16: calcUtf16(p.utterances),
    })),
    totalUtterances: digested.totalUtterances,
    totalUtf16: digested.totalUtf16,
  };
}

/**
 * Atomic generation + AbortController manager ensuring any change to current meeting,
 * prior meetings, or topic immediately aborts in-flight loads and wipes prior state.
 */
export class LineageSelectionController {
  private generation = 0;
  private activeAbort: AbortController | null = null;
  private verifyAbort: AbortController | null = null;
  private current: LoadedLineageSnapshot | null = null;
  private readonly onInvalidate: (newGeneration: number) => void;

  constructor(onInvalidate: (newGeneration: number) => void) {
    this.onInvalidate = onInvalidate;
  }

  get currentGeneration(): number {
    return this.generation;
  }

  get activeSnapshot(): LoadedLineageSnapshot | null {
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

  async selectAndLoad(
    api: LineageScopeReader,
    selection: LineageScopeSelection,
    nowMs?: number,
  ): Promise<LoadedLineageSnapshot | null> {
    const gen = this.invalidate();
    const controller = new AbortController();
    this.activeAbort = controller;
    try {
      const loaded = await loadLineageSnapshot(api, selection, gen, controller.signal, nowMs);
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

  async verifyUnchanged(
    api: LineageScopeReader,
    selection: LineageScopeSelection,
    nowMs?: number,
  ): Promise<LoadedLineageSnapshot | null> {
    const expected = this.current;
    if (!expected) {
      throw new LineageSnapshotError('STALE', '尚未加载有效的跨会快照');
    }
    const gen = expected.generation;
    if (this.verifyAbort) {
      this.verifyAbort.abort();
    }
    const controller = new AbortController();
    this.verifyAbort = controller;
    let fresh: LoadedLineageSnapshot;
    try {
      fresh = await loadLineageSnapshot(api, selection, gen, controller.signal, nowMs);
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
      throw new LineageSnapshotError('STALE', '已选会议内容或元数据已变更，已自动清空旧结果');
    }
    return fresh;
  }
}
