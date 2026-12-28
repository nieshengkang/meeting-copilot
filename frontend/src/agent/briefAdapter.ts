/**
 * Safe candidate extraction & topic question validation (M28-FE-002).
 *
 * Strictly implements `HTTP.md §4` & `LIVE.md §1`:
 * - Uses `traceDecisionsStructured` (never guesses category from display title strings).
 * - Maps unique Finding.sourceIds to exact `(row, utterance_id)` pairs; >32 refs rejected.
 * - Synthesizes candidate questions ONLY from a finite local business allowlist;
 *   never copies title/detail/before/after or raw utterance text.
 * - Validates topic strings: rejects C0/C1/DEL/newlines/lone surrogates, trims,
 *   checks 1..160 UTF-16 code units, exact dedup, hard cap 6.
 */

import {
  traceDecisionsStructured,
  type StructuredBriefCategory,
} from '../review/decisions';
import type { ReviewSnapshot } from '../review/sources';
import { hasLoneSurrogate, type PrepareUtteranceRow } from './prepareSources';

export const MAX_WATCH_TOPICS = 6;
export const MAX_TOPIC_UTF16_LEN = 160;
export const MAX_CANDIDATE_REFS = 32;

export interface SafeCandidateRef {
  row: number;
  utterance_id: string;
}

export interface SafePrepareCandidate {
  slot: number;
  category: StructuredBriefCategory;
  question: string;
  objectKey: string;
  refs: SafeCandidateRef[];
}

export interface SkippedPrepareCandidate {
  category: StructuredBriefCategory;
  reason: 'bad_refs' | 'ambiguous_object' | 'sensitive_sentinel' | 'matches_raw_text' | 'object_collision';
}

export interface CandidateExtractionResult {
  candidates: SafePrepareCandidate[];
  skipped: SkippedPrepareCandidate[];
  skippedCount: number;
}

interface BusinessObjectEntry {
  objectKey: string;
  label: string;
  pattern: RegExp;
  templates: Record<StructuredBriefCategory, string>;
}

const BUSINESS_OBJECTS: readonly BusinessObjectEntry[] = [
  {
    objectKey: 'seckill_payment_timeout',
    label: '秒杀订单付款时限',
    pattern: /秒杀.*(?:付款|支付|超时|时限|分钟|关单)|(?:付款|支付|超时|时限).*秒杀/,
    templates: {
      disagreement: '秒杀订单的付款时限以哪一条为准？',
      pending: '秒杀订单的付款时限是否需要调整？',
      revisit: '秒杀订单付款时限撤回或变更后如何安排？',
      recap: '秒杀订单的付款时限是否维持原安排？',
    },
  },
  {
    objectKey: 'normal_payment_timeout',
    label: '普通订单付款时限',
    pattern: /普通订单.*(?:付款|支付|超时|时限|分钟|关单)|(?:付款|支付|超时|时限).*普通订单/,
    templates: {
      disagreement: '普通订单的付款时限以哪一条为准？',
      pending: '普通订单的付款时限是否调整？',
      revisit: '普通订单付款时限变更后如何安排？',
      recap: '普通订单的付款时限是否维持原安排？',
    },
  },
  {
    objectKey: 'stock_order_transition',
    label: '存量订单过渡',
    pattern: /存量订单|活动前.*(?:下单|订单)/,
    templates: {
      disagreement: '活动前存量订单的过渡规则以哪一条为准？',
      pending: '活动前已下单的存量订单如何过渡？',
      revisit: '存量订单过渡规则变更后如何安排？',
      recap: '存量订单的过渡方式是否维持原安排？',
    },
  },
  {
    objectKey: 'payment_callback_unknown',
    label: '支付结果与回调',
    pattern: /回调.*(?:未到|延迟|超时)|支付(?:结果|状态).*(?:未知|确认中|扣款)|已扣款.*回调/,
    templates: {
      disagreement: '支付结果未知或回调延迟的处理以哪一条为准？',
      pending: '支付结果未知或回调未到时如何处理？',
      revisit: '回调延迟处理方案变更后如何安排？',
      recap: '支付结果未知时的核对规则是否维持原安排？',
    },
  },
  {
    objectKey: 'inventory_release',
    label: '库存释放',
    pattern: /库存.*(?:释放|放回|回收)|关单.*库存/,
    templates: {
      disagreement: '关单后的库存释放规则以哪一条为准？',
      pending: '超时关单后库存释放时机如何确定？',
      revisit: '库存释放规则变更后如何安排？',
      recap: '关单后的库存释放规则是否维持原安排？',
    },
  },
];

// Sensitive sentinels that block auto-fill from ever emitting a question.
const SENTINEL_RE = /(?:sk-[A-Za-z0-9]{6,}|Bearer\s+[A-Za-z0-9._-]+|api[_-]?key|password|secret|token|身份证|手机号|银行卡|1[3-9]\d{9}|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})/i;
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F-\u009F\r\n\u2028\u2029]/;

export function extractPrepareCandidates(
  snapshot: ReviewSnapshot,
  utteranceRows: readonly PrepareUtteranceRow[],
): CandidateExtractionResult {
  const { briefItems } = traceDecisionsStructured(snapshot.speeches, '');
  const bySourceId = new Map<string, PrepareUtteranceRow>();
  const rawTexts = new Set<string>();
  for (const row of utteranceRows) {
    bySourceId.set(row.sourceId, row);
    rawTexts.add(row.text.trim());
  }

  const candidates: SafePrepareCandidate[] = [];
  const skipped: SkippedPrepareCandidate[] = [];
  const questionToObject = new Map<string, string>();

  for (const item of briefItems) {
    const dedupSourceIds = [...new Set(item.finding.sourceIds)];
    if (dedupSourceIds.length === 0 || dedupSourceIds.length > MAX_CANDIDATE_REFS) {
      skipped.push({ category: item.category, reason: 'bad_refs' });
      continue;
    }

    const refs: SafeCandidateRef[] = [];
    let invalidRef = false;
    for (const sid of dedupSourceIds) {
      const matched = bySourceId.get(sid);
      if (!matched) {
        invalidRef = true;
        break;
      }
      refs.push({ row: matched.row, utterance_id: matched.utterance_id });
    }
    if (invalidRef || refs.length === 0 || refs.length > MAX_CANDIDATE_REFS) {
      skipped.push({ category: item.category, reason: 'bad_refs' });
      continue;
    }

    // Check for sensitive sentinels in source metadata or referenced utterance texts.
    const refTexts = refs.map((ref) => utteranceRows[ref.row]?.text ?? '').join(' ');
    const inspectText = `${item.rawSubject} ${refTexts}`;
    if (SENTINEL_RE.test(inspectText)) {
      skipped.push({ category: item.category, reason: 'sensitive_sentinel' });
      continue;
    }

    // Match strictly one business object from the finite local allowlist.
    const matchedObjects = BUSINESS_OBJECTS.filter((entry) => entry.pattern.test(item.rawSubject));
    if (matchedObjects.length !== 1) {
      skipped.push({ category: item.category, reason: 'ambiguous_object' });
      continue;
    }

    const obj = matchedObjects[0]!;
    const question = obj.templates[item.category];
    if (rawTexts.has(question.trim())) {
      skipped.push({ category: item.category, reason: 'matches_raw_text' });
      continue;
    }

    const existingOwner = questionToObject.get(question);
    if (existingOwner && existingOwner !== obj.objectKey) {
      skipped.push({ category: item.category, reason: 'object_collision' });
      continue;
    }
    if (existingOwner === obj.objectKey) {
      continue;
    }

    questionToObject.set(question, obj.objectKey);
    candidates.push({
      slot: candidates.length + 1,
      category: item.category,
      question,
      objectKey: obj.objectKey,
      refs,
    });
    if (candidates.length >= MAX_WATCH_TOPICS) {
      break;
    }
  }

  return { candidates, skipped, skippedCount: skipped.length };
}

export type ValidateQuestionResult =
  | { ok: true; value: string }
  | { ok: false; reason: 'control_char' | 'lone_surrogate' | 'empty' | 'too_long'; message: string };

export function validateTopicQuestion(raw: string): ValidateQuestionResult {
  if (typeof raw !== 'string') {
    return { ok: false, reason: 'empty', message: '请输入有效问题' };
  }
  if (hasLoneSurrogate(raw)) {
    return { ok: false, reason: 'lone_surrogate', message: '问题包含非法 Unicode 字符' };
  }
  if (CONTROL_CHAR_RE.test(raw)) {
    return { ok: false, reason: 'control_char', message: '问题不能包含换行或控制字符' };
  }
  const trimmed = raw.trim();
  if (trimmed.length === 0) {
    return { ok: false, reason: 'empty', message: '问题不能为空' };
  }
  if (trimmed.length > MAX_TOPIC_UTF16_LEN) {
    return {
      ok: false,
      reason: 'too_long',
      message: `问题不能超过 ${MAX_TOPIC_UTF16_LEN} 个字符（当前 ${trimmed.length}）`,
    };
  }
  return { ok: true, value: trimmed };
}

export interface MergedTopicsResult<T extends { question: string }> {
  ok: boolean;
  items: T[];
  rejectedCount: number;
  limitReached: boolean;
  message?: string;
}

export function mergeTopicList<T extends { question: string }>(
  existing: readonly T[],
  incoming: readonly T[],
): MergedTopicsResult<T> {
  const seen = new Set<string>();
  const out: T[] = [];
  let rejectedCount = 0;
  let limitReached = false;

  for (const item of [...existing, ...incoming]) {
    const key = item.question.trim();
    if (!key || seen.has(key)) {
      if (seen.has(key)) {
        // Dedup never expands the list.
      } else {
        rejectedCount += 1;
      }
      continue;
    }
    if (out.length >= MAX_WATCH_TOPICS) {
      limitReached = true;
      rejectedCount += 1;
      continue;
    }
    seen.add(key);
    out.push({ ...item, question: key });
  }

  return {
    ok: !limitReached,
    items: out,
    rejectedCount,
    limitReached,
    message: limitReached ? `最多关注 ${MAX_WATCH_TOPICS} 项，超出部分未加入` : undefined,
  };
}
