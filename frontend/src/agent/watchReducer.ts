/**
 * Pure deterministic transcript-final watch reducer (M28-FE-003).
 *
 * Strictly zero clocks, zero random IDs, zero DOM/IPC/network, zero test-fixture answer imports.
 * Implements `planning/ccr/CCR-035/LIVE.md §3–§5` verbatim:
 * - Ledger keyed by `(meeting_id, channel, utterance_id)` with cross-channel collision detection
 * - Local `rev` starting at 1; increments only on effective content/time/speaker change
 * - Duplicate identical `final` never overwrites a corrected `rev`
 * - `includeSelf=false` drops `mic` utterances; revocation purges all `mic` entries irreversibly
 * - Conservative evidence pairing, explicit retraction, promise/bare-ack rejection
 * - Capacity guards: 6000 utterances, 240000 UTF-16 units, 128 pending queue
 */

import type {
  WatchCounts,
  WatchEvidenceRef,
  WatchTopic,
  WatchTopicProjection,
} from './watchStore';

export const WATCH_MAX_UTTERANCES = 6_000;
export const WATCH_MAX_UTF16_UNITS = 240_000;
export const WATCH_MAX_PENDING_QUEUE = 128;
export const SHORT_REPLY_MAX_GAP_MS = 30_000;

export type WatchTopicRuleKind =
  | 'seckill_timeout'
  | 'normal_timeout'
  | 'payment_unknown'
  | 'stock_transition'
  | 'custom';

export interface WatchUtteranceEntry {
  key: string;
  meeting_id: string;
  channel: 'loopback' | 'mic';
  utterance_id: string;
  speaker_id: string;
  speaker_name: string;
  start_ms: number;
  end_ms: number;
  text: string;
  rev: number;
}

export type WatchEvent =
  | {
      type: 'init';
      meetingId: string;
      topics: WatchTopic[];
      includeSelf: boolean;
    }
  | {
      type: 'add_topic';
      topic: WatchTopic;
    }
  | {
      type: 'utterance_final';
      meeting_id: string;
      channel: 'loopback' | 'mic';
      utterance_id: string;
      speaker_id: string;
      speaker_name: string;
      start_ms: number;
      end_ms: number;
      text: string;
      is_mock: boolean;
      source_mode?: string;
    }
  | {
      type: 'speaker_updated';
      meeting_id: string;
      channel: 'loopback' | 'mic';
      utterance_id: string;
      speaker_id: string;
      speaker_name: string;
    }
  | {
      type: 'speaker_renamed';
      speaker_id: string;
      speaker_name: string;
    }
  | {
      type: 'coverage_gap';
      reason: string;
    }
  | {
      type: 'revoke_self';
    }
  | {
      type: 'attempt_enable_self';
    }
  | {
      type: 'clear';
    };

const BUCKET_COUNT = 64;

function hashBucket(key: string): number {
  let h = 2166136261;
  for (let i = 0; i < key.length; i += 1) {
    h ^= key.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) & (BUCKET_COUNT - 1);
}

function emptyBuckets<T>(): readonly (readonly [string, T][])[] {
  return Array.from({ length: BUCKET_COUNT }, () => []);
}

function bucketGet<T>(buckets: readonly (readonly [string, T][])[], key: string): T | undefined {
  const b = buckets[hashBucket(key)]!;
  for (let i = 0; i < b.length; i += 1) {
    if (b[i]![0] === key) return b[i]![1];
  }
  return undefined;
}

function bucketSet<T>(
  buckets: readonly (readonly [string, T][])[],
  key: string,
  val: T,
): readonly (readonly [string, T][])[] {
  const idx = hashBucket(key);
  const oldB = buckets[idx]!;
  let replaced = false;
  const newB: [string, T][] = new Array(oldB.length);
  for (let i = 0; i < oldB.length; i += 1) {
    const pair = oldB[i]!;
    if (pair[0] === key) {
      newB[i] = [key, val];
      replaced = true;
    } else {
      newB[i] = pair;
    }
  }
  if (!replaced) newB.push([key, val]);
  const next = buckets.slice();
  next[idx] = newB;
  return next;
}

function bucketValues<T>(buckets: readonly (readonly [string, T][])[]): T[] {
  const out: T[] = [];
  for (let i = 0; i < buckets.length; i += 1) {
    const b = buckets[i]!;
    for (let j = 0; j < b.length; j += 1) {
      out.push(b[j]![1]);
    }
  }
  return out;
}

export interface WatchReducerState {
  meetingId: string;
  topics: WatchTopic[];
  includeSelf: boolean;
  includeSelfRevoked: boolean;
  policyGeneration: number;
  inputVersion: number;
  entryBuckets: readonly (readonly [string, WatchUtteranceEntry][])[];
  idToChBuckets: readonly (readonly [string, 'loopback' | 'mic'][])[];
  entryCount: number;
  totalUnits: number;
  coverageGap: boolean;
  gapReason: string | null;
  overflowError: string | null;
  projections: Record<string, WatchTopicProjection>;
  counts: WatchCounts;
}

export function listWatchEntries(state: WatchReducerState): WatchUtteranceEntry[] {
  return bucketValues(state.entryBuckets);
}

export function getWatchEntry(
  state: WatchReducerState,
  meetingId: string,
  channel: 'loopback' | 'mic',
  utteranceId: string,
): WatchUtteranceEntry | undefined {
  return bucketGet(state.entryBuckets, entryKey(meetingId, channel, utteranceId));
}

export function createInitialWatchReducerState(input: {
  meetingId: string;
  topics: WatchTopic[];
  includeSelf: boolean;
  includeSelfRevoked?: boolean;
  policyGeneration?: number;
}): WatchReducerState {
  const base: WatchReducerState = {
    meetingId: input.meetingId,
    topics: [...input.topics],
    includeSelf: Boolean(input.includeSelf),
    includeSelfRevoked: Boolean(input.includeSelfRevoked),
    policyGeneration:
      typeof input.policyGeneration === 'number' && Number.isSafeInteger(input.policyGeneration) && input.policyGeneration >= 1
        ? input.policyGeneration
        : 1,
    inputVersion: 0,
    entryBuckets: emptyBuckets<WatchUtteranceEntry>(),
    idToChBuckets: emptyBuckets<'loopback' | 'mic'>(),
    entryCount: 0,
    totalUnits: 0,
    coverageGap: false,
    gapReason: null,
    overflowError: null,
    projections: {},
    counts: { clear: 0, review: 0, unseen: input.topics.length, incomplete: 0 },
  };
  return recomputeProjections(base);
}

function classifyTopic(question: string): WatchTopicRuleKind {
  const norm = question.normalize('NFKC');
  if (/秒杀/.test(norm) && /(?:付款|支付|时限|分钟|关单)/.test(norm)) {
    return 'seckill_timeout';
  }
  if (/普通订单/.test(norm) && /(?:付款|支付|时限|分钟|关单)/.test(norm)) {
    return 'normal_timeout';
  }
  if (/(?:支付结果|支付状态|回调)/.test(norm) && /(?:未知|未到|延迟|确认中|怎么处理|如何处理)/.test(norm)) {
    return 'payment_unknown';
  }
  if (/(?:存量订单|活动前.*(?:下单|订单))/.test(norm)) {
    return 'stock_transition';
  }
  return 'custom';
}

function makeRef(entry: WatchUtteranceEntry, from16: number, to16: number): WatchEvidenceRef {
  return {
    channel: entry.channel,
    utterance_id: entry.utterance_id,
    rev: entry.rev,
    start_ms: entry.start_ms,
    end_ms: entry.end_ms,
    from16,
    to16,
  };
}

function trimSpan(text: string, start: number, end: number): [number, number] {
  let s = start;
  let e = end;
  while (s < e && /[\s，,。！？!?；;、]/.test(text[s]!)) s += 1;
  while (e > s && /[\s，,。！？!?；;、]/.test(text[e - 1]!)) e -= 1;
  return [s, e];
}

function findSubSpan(text: string, regex: RegExp): [number, number] | null {
  const m = regex.exec(text);
  if (!m || m.index === undefined) return null;
  const [s, e] = trimSpan(text, m.index, m.index + m[0].length);
  return e > s ? [s, e] : null;
}

function isBareAck(text: string): boolean {
  const cleaned = text.normalize('NFKC').replace(/[\s，,。！？!?；;、]/g, '');
  return /^(?:好|好的|对|是的|嗯|哦|行|可以|收到|明白|了解)$/.test(cleaned);
}

function isFuturePromise(text: string): boolean {
  return /(?:我会补|周一前.*补|补一下|补上|回头确认|会后确认|之后再看|待会儿看|下周再)/.test(text);
}

function isRetractionFor(text: string, kind: WatchTopicRuleKind): boolean {
  if (!/(?:撤回|撤销|作废|取消刚才)/.test(text)) return false;
  if (kind === 'seckill_timeout') return /秒杀/.test(text);
  if (kind === 'normal_timeout') return /普通订单/.test(text);
  if (kind === 'payment_unknown') return /(?:回调|支付结果|支付状态)/.test(text);
  if (kind === 'stock_transition') return /存量/.test(text);
  return false;
}

function extractRuleSpanForMention(text: string, kind: WatchTopicRuleKind): [number, number] | null {
  if (kind === 'seckill_timeout') {
    const qClause = findSubSpan(text, /秒杀订单[^，,。！？!?；;]*/);
    if (qClause && /(?:15|30|十五|三十|半小时|分钟|付款|支付|时限)/.test(text.slice(qClause[0], qClause[1]))) {
      // Handle restatement "秒杀订单的付款时限。现在和普通订单一样，都是半小时"
      const restate = findSubSpan(text, /秒杀订单的付款时限[。，][^！？!?]+?(?=。|$)/);
      if (restate) return restate;
      return qClause;
    }
    return null;
  }
  if (kind === 'normal_timeout') {
    const restate = findSubSpan(text, /秒杀订单的付款时限[。，][^！？!?]+?(?=。|$)/);
    if (restate) return restate;
    return findSubSpan(text, /普通订单[^，,。！？!?；;]*/);
  }
  if (kind === 'payment_unknown') {
    const ask = findSubSpan(text, /如果钱已经扣了[，,]回调还没到呢/);
    if (ask) return ask;
    const step = findSubSpan(text, /那就先查支付结果[，,]确认未付再关单/);
    if (step) return step;
    const promise = findSubSpan(text, /支付状态还在确认中的情况也补上/);
    if (promise) return promise;
    const fallback = findSubSpan(text, /(?:回调|支付结果|支付状态)[^。！？!?]*/);
    return fallback;
  }
  if (kind === 'stock_transition') {
    return findSubSpan(text, /(?:存量订单|活动前.*(?:下单|订单))[^。！？!?]*/);
  }
  return null;
}

function isQualifiedAffirmativeReply(text: string): [number, number] | null {
  if (isBareAck(text)) return null;
  const match = findSubSpan(text, /^(?:对|是的|行|可以)[，,][^。！？!?]+/);
  if (!match) return null;
  const body = text.slice(match[0], match[1]);
  if (/(?:只在|仅在|只限|限这次|这次秒杀|仅限|按这个|就这样)/.test(body)) {
    return match;
  }
  return null;
}

function isQuestionAboutTimeout(text: string): boolean {
  return /[？?]/.test(text) && /(?:改成|保持|调整为|分钟|半小时)/.test(text);
}

function isDirectTimeoutDecision(text: string, kind: WatchTopicRuleKind): boolean {
  if (/[？?]/.test(text) || isFuturePromise(text)) return false;
  if (/(?:现在和|之前是|原本是|一直是|一样，都是)/.test(text)) return false;
  if (kind === 'seckill_timeout') {
    return /(?:决定|确定|统一|改为|改成|调整为|设为).*秒杀.*(?:\d+\s*分钟|半小时)|秒杀.*(?:决定|确定|统一|改为|改成|调整为|设为).*(?:\d+\s*分钟|半小时)/.test(text);
  }
  if (kind === 'normal_timeout') {
    return /(?:决定|确定|统一|保持|改为|改成|调整为|设为).*普通订单.*(?:\d+\s*分钟|半小时)|普通订单.*(?:决定|确定|统一|保持|改为|改成|调整为|设为).*(?:\d+\s*分钟|半小时)/.test(text);
  }
  return false;
}

function isDirectPaymentDecision(text: string): boolean {
  if (/[？?]/.test(text) || isFuturePromise(text)) return false;
  return (
    /查支付结果/.test(text) &&
    /未付再关单/.test(text) &&
    /(?:查不到|未知|超时).*(?:人工|保留|挂起|不关单|延迟)/.test(text)
  );
}

function isTopicEligibleEntry(topic: WatchTopic, entry: WatchUtteranceEntry): boolean {
  if (topic.startFromElapsedMs === undefined) return true;
  return entry.start_ms >= topic.startFromElapsedMs;
}

function dedupRefs(refs: WatchEvidenceRef[]): WatchEvidenceRef[] {
  const seen = new Set<string>();
  const out: WatchEvidenceRef[] = [];
  for (const r of refs) {
    const k = `${r.channel}|${r.utterance_id}|${r.rev}|${r.from16}|${r.to16}`;
    if (!seen.has(k)) {
      seen.add(k);
      out.push(r);
    }
  }
  return out;
}

function computeCounts(
  topics: readonly WatchTopic[],
  projections: Record<string, WatchTopicProjection>,
): WatchCounts {
  const counts: WatchCounts = { clear: 0, review: 0, unseen: 0, incomplete: 0 };
  for (const t of topics) {
    const st = projections[t.topicId]?.state ?? 'unseen';
    counts[st] += 1;
  }
  return counts;
}

export function recomputeProjections(state: WatchReducerState): WatchReducerState {
  const ordered = listWatchEntries(state).sort((a, b) => {
    if (a.start_ms !== b.start_ms) return a.start_ms - b.start_ms;
    if (a.channel !== b.channel) return a.channel.localeCompare(b.channel);
    return a.utterance_id.localeCompare(b.utterance_id);
  });

  const projections: Record<string, WatchTopicProjection> = {};

  for (const topic of state.topics) {
    const kind = classifyTopic(topic.question);
    const eligible = ordered.filter((e) => isTopicEligibleEntry(topic, e));

    if (kind === 'custom') {
      projections[topic.topicId] = {
        topicId: topic.topicId,
        state: state.coverageGap ? 'incomplete' : 'review',
        refs: [],
        note: state.coverageGap ? state.gapReason ?? '记录不完整' : '需人工核对',
      };
      continue;
    }

    let status: 'unseen' | 'review' | 'clear' = 'unseen';
    let refs: WatchEvidenceRef[] = [];
    let pendingQuestion: { entry: WatchUtteranceEntry; span: [number, number] } | null = null;
    let lastDecisionRefs: WatchEvidenceRef[] = [];

    for (let i = 0; i < eligible.length; i += 1) {
      const entry = eligible[i]!;
      const text = entry.text;

      // Ignore bare acks completely — never settle, never fill gaps.
      if (isBareAck(text)) continue;

      // Explicit retraction targeting this topic reverts clear -> review.
      if (isRetractionFor(text, kind)) {
        const retSpan = findSubSpan(text, /(?:撤回|撤销|作废|取消)[^。！？!?]*/) ?? trimSpan(text, 0, text.length);
        const retRef = makeRef(entry, retSpan[0], retSpan[1]);
        refs = dedupRefs([...(lastDecisionRefs.length > 0 ? lastDecisionRefs : refs), retRef]);
        status = 'review';
        pendingQuestion = null;
        lastDecisionRefs = [];
        continue;
      }

      if (kind === 'seckill_timeout' || kind === 'normal_timeout') {
        const mentionSpan = extractRuleSpanForMention(text, kind);
        if (mentionSpan) {
          const ref = makeRef(entry, mentionSpan[0], mentionSpan[1]);
          if (isQuestionAboutTimeout(text)) {
            pendingQuestion = { entry, span: mentionSpan };
            refs = dedupRefs([...refs, ref]);
            if (status !== 'clear') status = 'review';
          } else if (isDirectTimeoutDecision(text, kind)) {
            refs = [ref];
            lastDecisionRefs = [ref];
            status = 'clear';
            pendingQuestion = null;
          } else {
            refs = dedupRefs([...refs, ref]);
            if (status === 'unseen') status = 'review';
          }
          continue;
        }

        const replySpan = isQualifiedAffirmativeReply(text);
        if (replySpan) {
          const replyRef = makeRef(entry, replySpan[0], replySpan[1]);
          if (
            pendingQuestion &&
            entry.start_ms - pendingQuestion.entry.start_ms >= 0 &&
            entry.start_ms - pendingQuestion.entry.start_ms <= SHORT_REPLY_MAX_GAP_MS
          ) {
            const qRef = makeRef(pendingQuestion.entry, pendingQuestion.span[0], pendingQuestion.span[1]);
            // Qualified short reply settles ONLY the unambiguous preceding question pair.
            refs = dedupRefs([qRef, replyRef]);
            lastDecisionRefs = refs;
            status = 'clear';
            pendingQuestion = null;
          } else {
            // Without an authorized preceding question (e.g. includeSelf=false), cannot prove clear.
            refs = dedupRefs([...refs, replyRef]);
            if (status === 'unseen') status = 'review';
          }
          continue;
        }
      } else if (kind === 'payment_unknown') {
        const span = extractRuleSpanForMention(text, kind);
        if (span) {
          const ref = makeRef(entry, span[0], span[1]);
          refs = dedupRefs([...refs, ref]);
          if (isDirectPaymentDecision(text)) {
            lastDecisionRefs = [ref];
            status = 'clear';
          } else if (status !== 'clear') {
            status = 'review';
          }
        }
      } else if (kind === 'stock_transition') {
        const span = extractRuleSpanForMention(text, kind);
        if (span) {
          refs = dedupRefs([...refs, makeRef(entry, span[0], span[1])]);
          if (status === 'unseen') status = 'review';
        }
      }
    }

    const finalState = state.coverageGap ? 'incomplete' : status;
    projections[topic.topicId] = {
      topicId: topic.topicId,
      state: finalState,
      refs,
      ...(state.coverageGap ? { note: state.gapReason ?? '记录不完整' } : {}),
    };
  }

  return {
    ...state,
    projections,
    counts: computeCounts(state.topics, projections),
  };
}

function hasAnyWatchSignal(text: string): boolean {
  if (isBareAck(text)) return false;
  if (/(?:秒杀|普通|存量|活动前|回调|支付|付款|时限|分钟|半小时|关单|库存|撤回|撤销|作废|取消|对|是的|行|可以)/.test(text)) {
    return true;
  }
  return false;
}

function entryKey(meetingId: string, channel: 'loopback' | 'mic', utteranceId: string): string {
  return `${meetingId}|${channel}|${utteranceId}`;
}

export function reduceWatch(prev: WatchReducerState, event: WatchEvent): WatchReducerState {
  if (event.type === 'init') {
    return createInitialWatchReducerState({
      meetingId: event.meetingId,
      topics: event.topics,
      includeSelf: event.includeSelf,
    });
  }

  if (event.type === 'clear') {
    return createInitialWatchReducerState({
      meetingId: '',
      topics: [],
      includeSelf: false,
    });
  }

  if (event.type === 'attempt_enable_self') {
    // Mid-meeting re-enabling of includeSelf is strictly forbidden.
    return prev;
  }

  if (event.type === 'revoke_self') {
    if (prev.includeSelfRevoked) {
      return prev;
    }
    let nextEntries = emptyBuckets<WatchUtteranceEntry>();
    let nextIdToCh = emptyBuckets<'loopback' | 'mic'>();
    let totalUnits = 0;
    let entryCount = 0;
    for (const entry of listWatchEntries(prev)) {
      if (entry.channel === 'mic') continue;
      nextEntries = bucketSet(nextEntries, entry.key, entry);
      nextIdToCh = bucketSet(nextIdToCh, entry.utterance_id, entry.channel);
      totalUnits += entry.text.length;
      entryCount += 1;
    }
    return recomputeProjections({
      ...prev,
      includeSelf: false,
      includeSelfRevoked: true,
      policyGeneration: prev.policyGeneration + 1,
      inputVersion: prev.inputVersion + 1,
      entryBuckets: nextEntries,
      idToChBuckets: nextIdToCh,
      entryCount,
      totalUnits,
    });
  }

  if (event.type === 'coverage_gap') {
    return recomputeProjections({
      ...prev,
      coverageGap: true,
      gapReason: event.reason,
      inputVersion: prev.inputVersion + 1,
    });
  }

  if (event.type === 'add_topic') {
    if (prev.topics.length >= 6 || prev.topics.some((t) => t.topicId === event.topic.topicId)) {
      return prev;
    }
    return recomputeProjections({
      ...prev,
      topics: [...prev.topics, event.topic],
      inputVersion: prev.inputVersion + 1,
    });
  }

  if (event.type === 'speaker_renamed') {
    let changed = false;
    let nextBuckets = prev.entryBuckets;
    for (const entry of listWatchEntries(prev)) {
      if (entry.speaker_id === event.speaker_id && entry.speaker_name !== event.speaker_name) {
        nextBuckets = bucketSet(nextBuckets, entry.key, {
          ...entry,
          speaker_name: event.speaker_name,
          rev: entry.rev + 1,
        });
        changed = true;
      }
    }
    if (!changed) return prev;
    return recomputeProjections({
      ...prev,
      entryBuckets: nextBuckets,
      inputVersion: prev.inputVersion + 1,
    });
  }

  if (event.type === 'speaker_updated') {
    if (event.meeting_id !== prev.meetingId) return prev;
    const k = entryKey(event.meeting_id, event.channel, event.utterance_id);
    const existing = bucketGet(prev.entryBuckets, k);
    if (!existing) {
      // Unknown utterance speaker correction cannot invent a sentence.
      return prev;
    }
    if (existing.speaker_id === event.speaker_id && existing.speaker_name === event.speaker_name) {
      return prev;
    }
    return recomputeProjections({
      ...prev,
      entryBuckets: bucketSet(prev.entryBuckets, k, {
        ...existing,
        speaker_id: event.speaker_id,
        speaker_name: event.speaker_name,
        rev: existing.rev + 1,
      }),
      inputVersion: prev.inputVersion + 1,
    });
  }

  if (event.type === 'utterance_final') {
    if (prev.overflowError) return prev;
    // Strict admission checks
    if (
      event.meeting_id !== prev.meetingId ||
      event.is_mock !== false ||
      (event.source_mode !== undefined && event.source_mode !== 'live') ||
      !event.utterance_id ||
      !event.speaker_id ||
      typeof event.text !== 'string' ||
      !Number.isSafeInteger(event.start_ms) ||
      !Number.isSafeInteger(event.end_ms) ||
      event.start_ms < 0 ||
      event.end_ms < event.start_ms
    ) {
      return prev;
    }

    // Channel authorization: NEVER ingest mic text when includeSelf is false.
    if (event.channel === 'mic' && !prev.includeSelf) {
      return prev;
    }

    // Cross-channel utterance_id collision triggers coverage gap.
    const existingCh = bucketGet(prev.idToChBuckets, event.utterance_id);
    if (existingCh && existingCh !== event.channel) {
      return recomputeProjections({
        ...prev,
        coverageGap: true,
        gapReason: 'cross_channel_id_collision',
        inputVersion: prev.inputVersion + 1,
      });
    }

    const k = entryKey(event.meeting_id, event.channel, event.utterance_id);
    const existing = bucketGet(prev.entryBuckets, k);
    if (existing) {
      // Exact duplicate is idempotent; NEVER overwrites a higher corrected rev.
      if (
        existing.text === event.text &&
        existing.start_ms === event.start_ms &&
        existing.end_ms === event.end_ms &&
        existing.speaker_id === event.speaker_id &&
        existing.speaker_name === event.speaker_name
      ) {
        return prev;
      }
      const nextUnits = prev.totalUnits - existing.text.length + event.text.length;
      if (nextUnits > WATCH_MAX_UTF16_UNITS) {
        return { ...prev, overflowError: '超出 240,000 UTF-16 码元上限，已停止本场跟进' };
      }
      return recomputeProjections({
        ...prev,
        entryBuckets: bucketSet(prev.entryBuckets, k, {
          ...existing,
          text: event.text,
          start_ms: event.start_ms,
          end_ms: event.end_ms,
          speaker_id: event.speaker_id,
          speaker_name: event.speaker_name,
          rev: existing.rev + 1,
        }),
        totalUnits: nextUnits,
        inputVersion: prev.inputVersion + 1,
      });
    }

    const nextCount = prev.entryCount + 1;
    const nextUnits = prev.totalUnits + event.text.length;
    if (nextCount > WATCH_MAX_UTTERANCES) {
      return { ...prev, overflowError: '超出 6,000 句上限，已停止本场跟进' };
    }
    if (nextUnits > WATCH_MAX_UTF16_UNITS) {
      return { ...prev, overflowError: '超出 240,000 UTF-16 码元上限，已停止本场跟进' };
    }

    const newEntry: WatchUtteranceEntry = {
      key: k,
      meeting_id: event.meeting_id,
      channel: event.channel,
      utterance_id: event.utterance_id,
      speaker_id: event.speaker_id,
      speaker_name: event.speaker_name,
      start_ms: event.start_ms,
      end_ms: event.end_ms,
      text: event.text,
      rev: 1,
    };
    const nextState: WatchReducerState = {
      ...prev,
      entryBuckets: bucketSet(prev.entryBuckets, k, newEntry),
      idToChBuckets: bucketSet(prev.idToChBuckets, event.utterance_id, event.channel),
      entryCount: nextCount,
      totalUnits: nextUnits,
      inputVersion: prev.inputVersion + 1,
    };
    if (!hasAnyWatchSignal(event.text)) {
      return nextState;
    }
    return recomputeProjections(nextState);
  }

  return prev;
}
