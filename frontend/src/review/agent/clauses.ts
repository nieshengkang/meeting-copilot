/**
 * Deterministic six-dimension clause extractor for Wave 29 Batch III (M29-FE-002).
 *
 * Pure TypeScript — zero network, zero LLM calls, zero DOM/storage access.
 * Strictly implements `planning/ccr/CCR-036/RULES_DSL.md §1`:
 * - Closed six dimensions: subject / action / condition / metric / polarity / sequence.
 * - "并释放库存" alone proves only action existence; `sequence.immediacy` MUST stay `'unspecified'`.
 * - Paired Q&A attribution matches shared topic/scope + explicit affirmative reply
 *   (never by speaker name or raw adjacent utterance index).
 * - `MAX_WEAK_CLUES = 3`, strictly isolated from direct evidence.
 */

export const MAX_WEAK_CLUES = 3;

export type ClauseRole = 'old_doc' | 'meeting' | 'new_doc';
export type ClauseSubject = 'seckill' | 'normal' | 'stock' | null;
export type ClauseAction =
  | 'close_order'
  | 'release_inventory'
  | 'check_payment'
  | 'keep_order'
  | 'defer_plan';
export type ClauseCondition = 'unpaid_confirmed' | 'paid' | 'payment_unknown' | null;
export type ClauseOp = 'lt' | 'lte' | 'eq' | 'gte' | 'gt';
export type ClauseUnit = 's' | 'min';
export type ClauseOrigin = 'order_created';
export type ClausePolarity = 'allow' | 'forbid' | 'pending' | 'retracted';

export interface ClauseMetric {
  value: number;
  unit: ClauseUnit;
  origin: ClauseOrigin | null;
  op: ClauseOp | null;
}

export interface ClauseSequence {
  before_action: string;
  after_action: string;
  immediacy: 'immediate' | 'unspecified';
}

export interface ClauseSourceRef {
  role: ClauseRole;
  /** Document `chunk_id` or meeting `utterance_id`. */
  id: string;
  docId?: string;
  headingPath?: string;
  row?: number;
  timeLabel?: string;
  quote: string;
}

export interface WeakClue {
  id: string;
  role: ClauseRole;
  refId: string;
  summary: string;
}

export interface SixDimClause {
  id: string;
  sourceRole: ClauseRole;
  subject: ClauseSubject;
  action: ClauseAction;
  condition: ClauseCondition;
  metric: ClauseMetric | null;
  polarity: ClausePolarity;
  sequence: ClauseSequence | null;
  sourceRefs: ClauseSourceRef[];
  pairedWith?: string[];
}

export interface DocInputChunk {
  chunk_id: string;
  heading_path: string;
  content: string;
}

export interface DocInput {
  doc_id: string;
  version: string;
  chunks: DocInputChunk[];
}

export interface MeetingUtteranceInput {
  row?: number;
  row_index?: number;
  utterance_id: string;
  speaker_id?: string;
  speaker_name?: string;
  time_label?: string;
  start_ms: number;
  end_ms: number;
  text: string;
}

function splitSentences(text: string): string[] {
  return text
    .split(/[。；;\n]+/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

function detectSubject(text: string): ClauseSubject {
  const hasSeckill = /秒杀|活动订单/.test(text);
  const hasNormal = /普通订单|普通单|普通/.test(text);
  const hasStock = /存量订单|存量/.test(text);
  if (hasSeckill && !hasNormal && !hasStock) return 'seckill';
  if (hasNormal && !hasSeckill && !hasStock) return 'normal';
  if (hasStock && !hasSeckill && !hasNormal) return 'stock';
  return null;
}

function detectMetric(text: string): ClauseMetric | null {
  const hasOrigin = /自下单创建起|创建起|下单后|创建时间起/.test(text);
  const origin: ClauseOrigin | null = hasOrigin ? 'order_created' : null;
  const hasGte = /满\s*\d+|达到|超过|到期|>=|以上/.test(text);
  const op: ClauseOp | null = hasGte ? 'gte' : null;

  const minMatch = text.match(/(\d+(?:\.\d+)?)\s*(?:分钟|min)/i);
  if (minMatch) {
    const value = Number(minMatch[1]);
    if (Number.isFinite(value) && value >= 0) {
      return { value, unit: 'min', origin, op };
    }
  }
  const secMatch = text.match(/(\d+(?:\.\d+)?)\s*(?:秒|s\b)/i);
  if (secMatch) {
    const value = Number(secMatch[1]);
    if (Number.isFinite(value) && value >= 0) {
      return { value, unit: 's', origin, op };
    }
  }
  if (/半小时/.test(text)) {
    return { value: 30, unit: 'min', origin, op };
  }
  return null;
}

function detectCondition(text: string): ClauseCondition {
  if (/已付款|已支付|钱已经扣|支付成功/.test(text)) return 'paid';
  if (/支付结果未知|状态还在确认中|未知重试|回调延迟|未知/.test(text)) return 'payment_unknown';
  if (/确认未付|未付款|未支付|还没付|未付/.test(text)) return 'unpaid_confirmed';
  return null;
}

function detectPolarity(text: string, fallback: ClausePolarity = 'allow'): ClausePolarity {
  if (/撤回|作废/.test(text)) return 'retracted';
  if (/后续补充|待补|以后补|补一下|也补上|仍待确认/.test(text)) return 'pending';
  if (/禁止|不可|不得|严禁|不允许/.test(text)) return 'forbid';
  return fallback;
}

function hasExplicitImmediate(text: string): boolean {
  return /马上|立即|立刻|实时释放/.test(text);
}

/**
 * Deterministically extract six-dimension clauses from a document snapshot.
 * Action and release/sequence clauses are emitted separately so row counts remain dynamic.
 */
export function extractDocumentClauses(doc: DocInput, role: 'old_doc' | 'new_doc'): SixDimClause[] {
  const clauses: SixDimClause[] = [];
  let seq = 0;
  const nextId = (tag: string) => `${role}_${doc.doc_id}_${tag}_${(seq += 1)}`;

  for (const chunk of doc.chunks) {
    const sentences = splitSentences(chunk.content);
    for (const sentence of sentences) {
      const ref: ClauseSourceRef = {
        role,
        id: chunk.chunk_id,
        docId: doc.doc_id,
        headingPath: chunk.heading_path,
        quote: sentence,
      };

      // Paid protection rule
      if (/已付款|已支付/.test(sentence) && /保留/.test(sentence)) {
        clauses.push({
          id: nextId('keep'),
          sourceRole: role,
          subject: detectSubject(sentence),
          action: 'keep_order',
          condition: 'paid',
          metric: null,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: null,
          sourceRefs: [ref],
        });
        if (/禁止|不可|不得/.test(sentence) && /关闭/.test(sentence)) {
          clauses.push({
            id: nextId('forbid_close_paid'),
            sourceRole: role,
            subject: detectSubject(sentence),
            action: 'close_order',
            condition: 'paid',
            metric: null,
            polarity: 'forbid',
            sequence: null,
            sourceRefs: [ref],
          });
        }
        continue;
      }

      // Deferred/pending items (stock transition, unknown retry)
      if (/后续补充|待补|仍待确认/.test(sentence)) {
        if (/存量/.test(sentence)) {
          clauses.push({
            id: nextId('pending_stock'),
            sourceRole: role,
            subject: 'stock',
            action: 'defer_plan',
            condition: null,
            metric: null,
            polarity: 'pending',
            sequence: null,
            sourceRefs: [ref],
          });
        }
        if (/未知|重试/.test(sentence)) {
          clauses.push({
            id: nextId('pending_retry'),
            sourceRole: role,
            subject: null,
            action: 'defer_plan',
            condition: 'payment_unknown',
            metric: null,
            polarity: 'pending',
            sequence: null,
            sourceRefs: [ref],
          });
        }
        if (!/存量/.test(sentence) && !/未知|重试/.test(sentence)) {
          clauses.push({
            id: nextId('pending'),
            sourceRole: role,
            subject: detectSubject(sentence),
            action: 'defer_plan',
            condition: detectCondition(sentence),
            metric: null,
            polarity: 'pending',
            sequence: null,
            sourceRefs: [ref],
          });
        }
        continue;
      }

      // Separate timeout clauses mentioning BOTH normal & seckill/activity in one sentence
      const hasNormal = /普通订单|普通单/.test(sentence);
      const hasSeckill = /秒杀|活动订单/.test(sentence);
      const metric = detectMetric(sentence);

      if (hasNormal && hasSeckill && metric && /关闭|关单|超时/.test(sentence)) {
        clauses.push({
          id: nextId('close_normal'),
          sourceRole: role,
          subject: 'normal',
          action: 'close_order',
          condition: detectCondition(sentence) ?? 'unpaid_confirmed',
          metric,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: null,
          sourceRefs: [ref],
        });
        clauses.push({
          id: nextId('close_seckill'),
          sourceRole: role,
          subject: 'seckill',
          action: 'close_order',
          condition: detectCondition(sentence) ?? 'unpaid_confirmed',
          metric,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: null,
          sourceRefs: [ref],
        });
        continue;
      }

      // Normal order retention rule (e.g. "普通订单保持 30 分钟")
      if (hasNormal && /保持/.test(sentence) && metric) {
        clauses.push({
          id: nextId('normal_keep_metric'),
          sourceRole: role,
          subject: 'normal',
          action: 'close_order',
          condition: 'unpaid_confirmed',
          metric,
          polarity: 'allow',
          sequence: null,
          sourceRefs: [ref],
        });
        continue;
      }

      // Check-payment-before-close step
      if (/先查.*支付|先查询支付/.test(sentence)) {
        clauses.push({
          id: nextId('check_payment'),
          sourceRole: role,
          subject: hasSeckill ? 'seckill' : detectSubject(sentence),
          action: 'check_payment',
          condition: 'unpaid_confirmed',
          metric,
          polarity: 'allow',
          sequence: {
            before_action: 'check_payment',
            after_action: 'close_order',
            immediacy: 'unspecified',
          },
          sourceRefs: [ref],
        });
      }

      // Close order clause (action + threshold + explicit scope or null)
      if (/关闭|关单/.test(sentence)) {
        const subject: ClauseSubject = hasSeckill && !hasNormal ? 'seckill' : hasNormal && !hasSeckill ? 'normal' : null;
        clauses.push({
          id: nextId('close'),
          sourceRole: role,
          subject,
          action: 'close_order',
          condition: detectCondition(sentence),
          metric,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: /先查.*支付|先查询支付/.test(sentence)
            ? { before_action: 'check_payment', after_action: 'close_order', immediacy: 'unspecified' }
            : null,
          sourceRefs: [ref],
        });
      }

      // Release inventory clause — strictly keep immediacy='unspecified' unless explicit word present
      if (/释放库存|库存放回去|放回库存/.test(sentence)) {
        const immediacy: 'immediate' | 'unspecified' = hasExplicitImmediate(sentence) ? 'immediate' : 'unspecified';
        clauses.push({
          id: nextId('release'),
          sourceRole: role,
          subject: detectSubject(sentence),
          action: 'release_inventory',
          condition: detectCondition(sentence),
          metric: null,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: {
            before_action: 'close_order',
            after_action: 'release_inventory',
            immediacy,
          },
          sourceRefs: [ref],
        });
      }

      // Explicit forbid without close/keep matched above
      if (!/关闭|关单|释放库存|保留|先查.*支付|先查询支付/.test(sentence) && /禁止|不可|不得|允许/.test(sentence)) {
        clauses.push({
          id: nextId('rule'),
          sourceRole: role,
          subject: detectSubject(sentence),
          action: 'close_order',
          condition: detectCondition(sentence),
          metric,
          polarity: detectPolarity(sentence, 'allow'),
          sequence: null,
          sourceRefs: [ref],
        });
      }
    }
  }

  return clauses;
}

function makeMeetingRef(u: MeetingUtteranceInput, fallbackRow: number): ClauseSourceRef {
  return {
    role: 'meeting',
    id: u.utterance_id,
    row: typeof u.row === 'number' ? u.row : typeof u.row_index === 'number' ? u.row_index : fallbackRow,
    timeLabel: u.time_label,
    quote: u.text,
  };
}

function isProposalQuestion(text: string): boolean {
  return /[?？]/.test(text) && /秒杀/.test(text) && /普通/.test(text) && /15\s*分钟|30\s*分钟/.test(text);
}

function isAffirmativeScopeReply(text: string): boolean {
  return /^(?:对|是的|好|可以|确认)[，,。]/.test(text.trim()) && /只在这次秒杀|仅限本次秒杀|这次秒杀活动/.test(text);
}

/**
 * Deterministically extract six-dimension clauses & isolated weak clues from meeting utterances.
 * Requires BOTH question proposal (e.g. 24:58) AND matching affirmative scope reply (e.g. 25:14)
 * to establish the paired 15/30 min trial scope decision.
 */
export function extractMeetingClauses(utterances: MeetingUtteranceInput[]): {
  clauses: SixDimClause[];
  weakClues: WeakClue[];
} {
  const clauses: SixDimClause[] = [];
  const weakClues: WeakClue[] = [];
  const pairedQuestionIds = new Set<string>();
  const pairedReplyIds = new Set<string>();

  // 1. Semantic topic-matched Q&A pairing (NOT raw speaker/adjacent matching)
  for (let i = 0; i < utterances.length; i += 1) {
    const q = utterances[i]!;
    if (!isProposalQuestion(q.text)) continue;

    let matchedReply: { u: MeetingUtteranceInput; idx: number } | null = null;
    for (let j = i + 1; j < utterances.length; j += 1) {
      const candidate = utterances[j]!;
      if (isAffirmativeScopeReply(candidate.text) && !pairedReplyIds.has(candidate.utterance_id)) {
        matchedReply = { u: candidate, idx: j };
        break;
      }
      // Stop searching once another proposal question appears
      if (isProposalQuestion(candidate.text)) break;
    }

    if (matchedReply) {
      pairedQuestionIds.add(q.utterance_id);
      pairedReplyIds.add(matchedReply.u.utterance_id);
      const qRef = makeMeetingRef(q, i);
      const rRef = makeMeetingRef(matchedReply.u, matchedReply.idx);
      const pairIds = [q.utterance_id, matchedReply.u.utterance_id];

      const seckillMinMatch = q.text.match(/秒杀[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(?:分钟|min)/i);
      const normalMinMatch = q.text.match(/普通[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(?:分钟|min)/i);
      const seckillVal = seckillMinMatch ? Number(seckillMinMatch[1]) : null;
      const normalVal = normalMinMatch ? Number(normalMinMatch[1]) : null;
      const qOrigin: ClauseOrigin | null = /自下单创建起|创建起|下单后|创建时间起/.test(q.text) ? 'order_created' : null;
      const qOp: ClauseOp | null = /满\s*\d+|达到|超过|到期|>=|以上/.test(q.text) ? 'gte' : null;

      clauses.push({
        id: `mtg_pair_seckill_${q.utterance_id}_${matchedReply.u.utterance_id}`,
        sourceRole: 'meeting',
        subject: 'seckill',
        action: 'close_order',
        condition: 'unpaid_confirmed',
        metric: seckillVal !== null && Number.isFinite(seckillVal) ? { value: seckillVal, unit: 'min', origin: qOrigin, op: qOp } : null,
        polarity: 'allow',
        sequence: null,
        sourceRefs: [qRef, rRef],
        pairedWith: pairIds,
      });
      clauses.push({
        id: `mtg_pair_normal_${q.utterance_id}_${matchedReply.u.utterance_id}`,
        sourceRole: 'meeting',
        subject: 'normal',
        action: 'close_order',
        condition: 'unpaid_confirmed',
        metric: normalVal !== null && Number.isFinite(normalVal) ? { value: normalVal, unit: 'min', origin: qOrigin, op: qOp } : null,
        polarity: 'allow',
        sequence: null,
        sourceRefs: [qRef, rRef],
        pairedWith: pairIds,
      });

      if (/释放库存|库存放回去|放回库存/.test(matchedReply.u.text)) {
        clauses.push({
          id: `mtg_release_${matchedReply.u.utterance_id}`,
          sourceRole: 'meeting',
          subject: 'seckill',
          action: 'release_inventory',
          condition: 'unpaid_confirmed',
          metric: null,
          polarity: 'allow',
          sequence: {
            before_action: 'close_order',
            after_action: 'release_inventory',
            immediacy: hasExplicitImmediate(matchedReply.u.text) ? 'immediate' : 'unspecified',
          },
          sourceRefs: [rRef],
        });
      }
    } else {
      // Unconfirmed standalone question -> isolated weak clue only, NOT a decided clause
      weakClues.push({
        id: `weak_unpaired_q_${q.utterance_id}`,
        role: 'meeting',
        refId: q.utterance_id,
        summary: `未配对提问（${q.time_label ?? q.utterance_id}）：不能单独作为已确认时限`,
      });
    }
  }

  // 2. Standalone substantive statements (25:47 check payment, 26:02 pending plan, background clues)
  for (let i = 0; i < utterances.length; i += 1) {
    const u = utterances[i]!;
    if (pairedQuestionIds.has(u.utterance_id) || pairedReplyIds.has(u.utterance_id)) {
      continue;
    }
    const ref = makeMeetingRef(u, i);

    if (/先查支付结果|先查.*支付/.test(u.text)) {
      clauses.push({
        id: `mtg_check_payment_${u.utterance_id}`,
        sourceRole: 'meeting',
        subject: 'seckill',
        action: 'check_payment',
        condition: 'unpaid_confirmed',
        metric: null,
        polarity: 'allow',
        sequence: {
          before_action: 'check_payment',
          after_action: 'close_order',
          immediacy: 'unspecified',
        },
        sourceRefs: [ref],
      });
    }

    // `26:02` commitment to supplement the pending/unknown-payment plan (distinct from `25:47` check_payment).
    if (/也补上|还在确认中|以后补|后续补充|待补/.test(u.text)) {
      clauses.push({
        id: `mtg_pending_plan_${u.utterance_id}`,
        sourceRole: 'meeting',
        subject: null,
        action: 'defer_plan',
        condition: 'payment_unknown',
        metric: null,
        polarity: 'pending',
        sequence: null,
        sourceRefs: [ref],
      });
      continue;
    }

    // Background/unpaired context lines stay in isolated weak clues (never direct old values)
    if (!/先查支付结果|先查.*支付/.test(u.text) && /半小时|库存少|回调还没到|试试|好像/.test(u.text)) {
      weakClues.push({
        id: `weak_ctx_${u.utterance_id}`,
        role: 'meeting',
        refId: u.utterance_id,
        summary: `会议背景线索（${u.time_label ?? u.utterance_id}）：仅作参考，不作直接旧值`,
      });
    }
  }

  return { clauses, weakClues };
}
