/**
 * Direct-evidence admissibility & missing-condition engine for Wave 31 Batch II (M31-FE-001).
 *
 * Pure TypeScript — zero network requests, zero LLM calls, zero DOM/storage access.
 * Strictly preserves Wave 29 modules (`clauses.ts`, `compare.ts`, `evaluate.ts`, `scenarios.ts`)
 * as 100% read-only upstream dependencies.
 *
 * Iron laws (`CCR-039 DESKTOP_MATERIAL_AND_CHECKS.md §2`):
 * - Only direct three-way evidence (`directOldRefs`, `directMeetingRefs`, `directNewRefs`)
 *   may ground `determinable` cases; `weakClues` and `assumed` hypotheses are strictly barred.
 * - Opposite polarity conflicts, threshold divergences, `payment_unknown`, `stock` orders,
 *   missing comparators/timer origins/scopes, or weak-clue-only inputs MUST downgrade to
 *   `pending_supplement` with structured `missingConditions`.
 * - Handles `clauses.ts:141-142` precedence safely for both "callback delay + explicit paid"
 *   (`paid`) and "callback delay without payment confirmation" (`payment_unknown`).
 */

import {
  extractDocumentClauses,
  extractMeetingClauses,
  type ClauseAction,
  type ClauseCondition,
  type ClauseRole,
  type ClauseSourceRef,
  type DocInput,
  type MeetingUtteranceInput,
  type SixDimClause,
  type WeakClue,
} from './clauses';
import { compareThreeWay, type ThreeWayCompareInput, type ThreeWayCompareResult } from './compare';
import {
  evaluateThreshold,
  validateAndNormalizeRule,
  type ComparatorOp,
  type OrderType,
  type PaymentState,
  type TimeUnit,
  type TimerOrigin,
} from './evaluate';
import { evaluateScenario, type DraftVersion, type ScenarioResult } from './scenarios';

export type DirectEvidenceRole = ClauseRole;
export type DirectEvidenceSourceKind =
  | 'direct_doc'
  | 'direct_meeting_paired'
  | 'direct_meeting_statement';

export interface DirectEvidenceRef {
  readonly role: DirectEvidenceRole;
  readonly id: string;
  readonly docId?: string;
  readonly headingPath?: string;
  readonly row?: number;
  readonly timeLabel?: string;
  readonly quote: string;
  readonly sourceKind: DirectEvidenceSourceKind;
  readonly isDirect: true;
}

export type MissingConditionCode =
  | 'missing_scope_subject'
  | 'missing_payment_check_step'
  | 'missing_stock_transition'
  | 'missing_retry_rule'
  | 'missing_timer_origin'
  | 'missing_comparator'
  | 'ambiguous_unit'
  | 'invalid_value'
  | 'ambiguous_scope'
  | 'disallowed_node'
  | 'opposite_polarity_conflict'
  | 'missing_paired_meeting_evidence'
  | 'missing_paid_protection'
  | 'missing_normal_order_duration'
  | 'weak_clues_only'
  | 'assumed_hypothesis_forbidden'
  | 'missing_old_doc_evidence'
  | 'missing_meeting_evidence'
  | 'missing_new_doc_evidence'
  | 'missing_four_tuple_field';

export interface MissingCondition {
  readonly code: MissingConditionCode;
  readonly label: string;
  readonly detail: string;
  readonly requiredItems: readonly string[];
  readonly blockedFromDeterminable: true;
}

export interface PolarityConflict {
  readonly role: DirectEvidenceRole;
  readonly subject: string | null;
  readonly action: ClauseAction;
  readonly condition: ClauseCondition;
  readonly refs: readonly ClauseSourceRef[];
}

export interface ThreeWayEvidenceContext {
  readonly oldDoc: DocInput;
  readonly meetingUtterances: readonly MeetingUtteranceInput[];
  readonly newDoc: DocInput;
  readonly oldClauses: readonly SixDimClause[];
  readonly meetingClauses: readonly SixDimClause[];
  readonly newClauses: readonly SixDimClause[];
  readonly weakClues: readonly WeakClue[];
  readonly weakClueIds: ReadonlySet<string>;
  readonly compareResult: ThreeWayCompareResult;
  readonly oldConflicts: readonly PolarityConflict[];
  readonly meetingConflicts: readonly PolarityConflict[];
  readonly newConflicts: readonly PolarityConflict[];
}

export interface ScenarioEvidenceQuery {
  readonly orderType: OrderType;
  readonly paymentState?: PaymentState;
  readonly paymentObservation?: string;
  readonly elapsedMinutes: number;
  readonly draftVersion?: DraftVersion;
  readonly thresholdRule?: unknown;
  readonly requireThreeWayDirectRefs?: boolean;
  readonly assumedOnly?: boolean;
  readonly weakCluesOnly?: boolean;
  readonly customDirectRefs?: readonly DirectEvidenceRef[];
  readonly customWeakClues?: readonly WeakClue[];
}

export interface EvidenceAssessment {
  readonly determinable: boolean;
  readonly determinability: 'determinable' | 'pending_supplement';
  readonly resolvedDraftVersion: DraftVersion;
  readonly resolvedPaymentState: PaymentState;
  readonly directOldRefs: readonly DirectEvidenceRef[];
  readonly directMeetingRefs: readonly DirectEvidenceRef[];
  readonly directNewRefs: readonly DirectEvidenceRef[];
  readonly evidenceRefs: readonly DirectEvidenceRef[];
  readonly isolatedWeakClues: readonly WeakClue[];
  readonly missingConditions: readonly MissingCondition[];
  readonly gapCodes: readonly MissingConditionCode[];
  readonly hasPolarityConflict: boolean;
  readonly thresholdSeconds: number | null;
  readonly remainingSeconds: number | null;
  readonly thresholdMatched: boolean | null;
  readonly op: ComparatorOp | null;
  readonly origin: TimerOrigin | null;
  readonly scenarioResult: ScenarioResult;
}

const MISSING_CONDITION_CATALOG: Record<
  MissingConditionCode,
  { label: string; detail: string; requiredItems: readonly string[] }
> = {
  missing_scope_subject: {
    label: '待补适用订单范围',
    detail: '需求稿未明确限定适用订单类型（如仅本次秒杀 vs 普通订单），禁止外推覆盖。',
    requiredItems: ['适用对象（normal / seckill / stock）'],
  },
  missing_payment_check_step: {
    label: '待补关单前查支付步骤',
    detail: '缺少「关单前先查询支付结果」的会议成文与需求稿一致依据。',
    requiredItems: ['关单前查支付步骤（check_payment）'],
  },
  missing_stock_transition: {
    label: '待补存量订单切换时点与沿用规则',
    detail: '活动前创建的存量未付订单缺少规则切换时点与沿用策略，禁止沿用当前活动规则。',
    requiredItems: ['切换时点', '存量订单沿用规则'],
  },
  missing_retry_rule: {
    label: '待补支付结果未知重试与兜底规则',
    detail: '查询仍为处理中或仅回调延迟未见支付成功，禁止直接写「自动关闭」。',
    requiredItems: ['重试次数', '重试间隔', '最长等待时间'],
  },
  missing_timer_origin: {
    label: '待补计时起点',
    detail: '条款缺少明确计时起点（如自下单创建起 order_created），无法判定到期时刻。',
    requiredItems: ['计时起点（order_created）'],
  },
  missing_comparator: {
    label: '待补边界比较符（含等号依据）',
    detail: '条款缺少明确比较符（< / <= / == / >= / >），禁止默认补成 >=。',
    requiredItems: ['比较符（如 >= 或 >）', '整点边界动作定义'],
  },
  ambiguous_unit: {
    label: '待补明确时间单位',
    detail: '时间单位缺失或混用，禁止按猜测换算。',
    requiredItems: ['单一时间单位（s 或 min）'],
  },
  invalid_value: {
    label: '阈值参数非法',
    detail: '阈值数值为空、负数、非有限数或超限，无法用于可判定预期。',
    requiredItems: ['非负有限阈值数值'],
  },
  ambiguous_scope: {
    label: '适用范围冲突或不明确',
    detail: '规则包含多范围或与目标订单对象不一致。',
    requiredItems: ['单一明确订单范围'],
  },
  disallowed_node: {
    label: '受限规则结构不合法',
    detail: '规则节点存在未授权字段或非法表达式，已按安全基线拒绝。',
    requiredItems: ['合规受限 DSL 规则'],
  },
  opposite_polarity_conflict: {
    label: '存在相反极性或口径冲突',
    detail: '直接证据内部存在允许/禁止相反陈述或会议与需求稿阈值冲突，禁止确立唯一预期。',
    requiredItems: ['人工裁决冲突条款并确立唯一有效口径'],
  },
  missing_paired_meeting_evidence: {
    label: '缺少会议成对确认依据',
    detail: '会议中缺少「提案问句 + 明确肯定答复」成对确认，未配对提问仅作弱线索隔离。',
    requiredItems: ['会议成对确认记录（问句 + 肯定范围答复）'],
  },
  missing_paid_protection: {
    label: '缺少已付款优先保护依据',
    detail: '三方直接证据中缺少「已付款订单优先保留、禁止超时关闭」完整条款。',
    requiredItems: ['已付款优先保留条款（keep_order）'],
  },
  missing_normal_order_duration: {
    label: '缺少普通订单保持时限条款',
    detail: '新稿未明确普通订单保持 30 分钟条款，禁止推断沿用。',
    requiredItems: ['普通订单时限条款'],
  },
  weak_clues_only: {
    label: '仅存在弱线索（非直接证据）',
    detail: '当前仅有会议背景线索或未配对提问，严禁将弱线索作为可判定直接依据。',
    requiredItems: ['三方直接证据（old_doc / meeting / new_doc）'],
  },
  assumed_hypothesis_forbidden: {
    label: '假设试算不可作为直接证据',
    detail: '显式假设（assumed）仅用于反例试算对照，严禁升格为可判定验收条件。',
    requiredItems: ['明确直接条款依据（替代假设条件）'],
  },
  missing_old_doc_evidence: {
    label: '缺少旧稿直接出处',
    detail: '旧稿未提供可定位的直接条款依据。',
    requiredItems: ['旧稿直接条款出处（directOldRefs）'],
  },
  missing_meeting_evidence: {
    label: '缺少主会直接出处',
    detail: '主会记录未提供可定位的直接确认出处。',
    requiredItems: ['主会直接确认出处（directMeetingRefs）'],
  },
  missing_new_doc_evidence: {
    label: '缺少新稿直接出处',
    detail: '新稿未提供可定位的直接条款依据。',
    requiredItems: ['新稿直接条款出处（directNewRefs）'],
  },
  missing_four_tuple_field: {
    label: '可判定用例四要素不完整',
    detail: '前提、动作、可观察预期或真实可达出处存在留白。',
    requiredItems: ['precondition', 'action', 'expected', 'evidenceRefs'],
  },
};

const NEGATED_PAID_RE =
  /(?:无|未|没|尚未|暂未)(?:查到|收到|确认|完成|取得)?(?:支付成功|付款成功|已付款|已支付|付款|支付|扣款|扣)/;
const EXPLICIT_PAID_RE = /已付款|已支付|钱已经扣|支付成功|付款成功/;
const CALLBACK_OR_UNKNOWN_RE = /回调延迟|回调没到|支付结果未知|状态还在确认中|处理中|未知重试|未知/;
const UNPAID_RE = /确认未付|未付款|未支付|还没付|未付/;

export function buildMissingCondition(
  code: MissingConditionCode,
  overrideDetail?: string,
): MissingCondition {
  const entry = MISSING_CONDITION_CATALOG[code];
  return {
    code,
    label: entry.label,
    detail: overrideDetail?.trim() ? overrideDetail.trim() : entry.detail,
    requiredItems: entry.requiredItems,
    blockedFromDeterminable: true,
  };
}

export function dedupeMissingConditions(
  conditions: readonly MissingCondition[],
): MissingCondition[] {
  const seen = new Set<MissingConditionCode>();
  const out: MissingCondition[] = [];
  for (const item of conditions) {
    if (seen.has(item.code)) continue;
    seen.add(item.code);
    out.push(item);
  }
  return out;
}

export function makeEvidenceRefKey(ref: Pick<DirectEvidenceRef, 'role' | 'docId' | 'id' | 'row'>): string {
  return `${ref.role}\0${ref.docId ?? ''}\0${ref.id}\0${typeof ref.row === 'number' ? ref.row : -1}`;
}

export function normalizeDirectEvidenceRef(
  ref: ClauseSourceRef,
  sourceKind: DirectEvidenceSourceKind,
): DirectEvidenceRef | null {
  const id = typeof ref.id === 'string' ? ref.id.trim() : '';
  const quote = typeof ref.quote === 'string' ? ref.quote.trim() : '';
  if (!id || !quote) return null;

  if (ref.role === 'old_doc' || ref.role === 'new_doc') {
    const docId = typeof ref.docId === 'string' ? ref.docId.trim() : '';
    if (!docId) return null;
    return {
      role: ref.role,
      id,
      docId,
      ...(ref.headingPath ? { headingPath: ref.headingPath } : {}),
      quote,
      sourceKind,
      isDirect: true,
    };
  }

  if (ref.role === 'meeting') {
    if (typeof ref.row !== 'number' || !Number.isInteger(ref.row) || ref.row < 0) {
      return null;
    }
    return {
      role: 'meeting',
      id,
      row: ref.row,
      ...(ref.timeLabel ? { timeLabel: ref.timeLabel } : {}),
      quote,
      sourceKind,
      isDirect: true,
    };
  }

  return null;
}

export function dedupeDirectEvidenceRefs(
  refs: readonly DirectEvidenceRef[],
): DirectEvidenceRef[] {
  const seen = new Set<string>();
  const out: DirectEvidenceRef[] = [];
  for (const ref of refs) {
    const key = makeEvidenceRefKey(ref);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(ref);
  }
  return out;
}

export function isDirectEvidenceRefValid(
  ref: unknown,
  weakClueIds?: ReadonlySet<string>,
): ref is DirectEvidenceRef {
  if (typeof ref !== 'object' || ref === null) return false;
  const candidate = ref as Partial<DirectEvidenceRef> & {
    assumed?: unknown;
    isWeakClue?: unknown;
  };

  if (candidate.isDirect !== true) return false;
  if (candidate.assumed === true || candidate.isWeakClue === true) return false;

  const id = typeof candidate.id === 'string' ? candidate.id.trim() : '';
  const quote = typeof candidate.quote === 'string' ? candidate.quote.trim() : '';
  if (!id || !quote) return false;
  if (weakClueIds?.has(id)) return false;

  if (candidate.role === 'old_doc' || candidate.role === 'new_doc') {
    return typeof candidate.docId === 'string' && candidate.docId.trim().length > 0;
  }
  if (candidate.role === 'meeting') {
    return (
      typeof candidate.row === 'number' &&
      Number.isInteger(candidate.row) &&
      candidate.row >= 0
    );
  }
  return false;
}

export function isEvidenceRefReachable(
  ref: DirectEvidenceRef,
  materials: {
    oldDoc: DocInput;
    meetingUtterances: readonly MeetingUtteranceInput[];
    newDoc: DocInput;
  },
): boolean {
  if (ref.role === 'old_doc' || ref.role === 'new_doc') {
    const targetDoc = ref.role === 'old_doc' ? materials.oldDoc : materials.newDoc;
    if (ref.docId && ref.docId !== targetDoc.doc_id) {
      return false;
    }
    const chunk = targetDoc.chunks.find((c) => c.chunk_id === ref.id);
    if (!chunk) return false;
    return chunk.content.includes(ref.quote);
  }

  if (ref.role === 'meeting') {
    const matched = materials.meetingUtterances.find((u, idx) => {
      if (u.utterance_id !== ref.id) return false;
      const actualRow =
        typeof u.row === 'number'
          ? u.row
          : typeof u.row_index === 'number'
            ? u.row_index
            : idx;
      return actualRow === ref.row;
    });
    if (!matched) return false;
    return matched.text.includes(ref.quote);
  }

  return false;
}

/**
 * Directly exercises read-only `clauses.ts:141-142` precedence for condition extraction.
 */
export function parseObservationConditionViaClauses(observationText: string): ClauseCondition {
  const trimmed = observationText.trim();
  if (!trimmed) return null;
  const clauses = extractDocumentClauses(
    {
      doc_id: 'observation_probe',
      version: 'probe',
      chunks: [
        {
          chunk_id: 'probe_chunk_1',
          heading_path: 'probe',
          content: `${trimmed}，不允许直接关闭订单。`,
        },
      ],
    },
    'new_doc',
  );
  return clauses[0]?.condition ?? null;
}

/**
 * Resolves payment state from either structured state or observation text.
 * Guards against negated phrases such as "仅回调延迟无支付成功" so `clauses.ts:141`
 * positive substring matching never falsely promotes missing confirmation to `paid`.
 */
export function resolveObservationPaymentState(params: {
  paymentState?: PaymentState;
  paymentObservation?: string;
}): PaymentState {
  const obs = params.paymentObservation?.trim();
  if (obs) {
    if (NEGATED_PAID_RE.test(obs)) {
      if (CALLBACK_OR_UNKNOWN_RE.test(obs)) {
        return 'payment_unknown';
      }
      if (UNPAID_RE.test(obs)) {
        return 'unpaid_confirmed';
      }
      return 'payment_unknown';
    }
    if (EXPLICIT_PAID_RE.test(obs)) {
      return 'paid';
    }
    const viaClauses = parseObservationConditionViaClauses(obs);
    if (viaClauses !== null) {
      return viaClauses;
    }
    if (CALLBACK_OR_UNKNOWN_RE.test(obs)) {
      return 'payment_unknown';
    }
  }
  return params.paymentState ?? 'unpaid_confirmed';
}

function collectRolePolarityConflicts(
  clauses: readonly SixDimClause[],
  role: DirectEvidenceRole,
): PolarityConflict[] {
  const buckets = new Map<string, SixDimClause[]>();
  for (const c of clauses) {
    if (c.polarity !== 'allow' && c.polarity !== 'forbid') continue;
    const key = `${c.subject ?? 'any'}\0${c.action}\0${c.condition ?? 'any'}`;
    const list = buckets.get(key) ?? [];
    list.push(c);
    buckets.set(key, list);
  }

  const out: PolarityConflict[] = [];
  for (const group of buckets.values()) {
    const hasAllow = group.some((c) => c.polarity === 'allow');
    const hasForbid = group.some((c) => c.polarity === 'forbid');
    if (hasAllow && hasForbid) {
      const sample = group[0]!;
      out.push({
        role,
        subject: sample.subject,
        action: sample.action,
        condition: sample.condition,
        refs: group.flatMap((c) => c.sourceRefs),
      });
    }
  }

  // Also detect cross-scope conflicts on the same (action, condition), e.g.,
  // unscoped `forbid close_order (unpaid_confirmed)` vs scoped `allow close_order (unpaid_confirmed)`.
  const actionCondBuckets = new Map<string, SixDimClause[]>();
  for (const c of clauses) {
    if (c.polarity !== 'allow' && c.polarity !== 'forbid') continue;
    const key = `${c.action}\0${c.condition ?? 'any'}`;
    const list = actionCondBuckets.get(key) ?? [];
    list.push(c);
    actionCondBuckets.set(key, list);
  }
  for (const group of actionCondBuckets.values()) {
    const unscopedForbids = group.filter((c) => c.subject === null && c.polarity === 'forbid');
    const unscopedAllows = group.filter((c) => c.subject === null && c.polarity === 'allow');
    for (const c of group) {
      if (c.subject === null) continue;
      const opposingUnscoped = c.polarity === 'allow' ? unscopedForbids : unscopedAllows;
      if (opposingUnscoped.length > 0) {
        out.push({
          role,
          subject: c.subject,
          action: c.action,
          condition: c.condition,
          refs: [...c.sourceRefs, ...opposingUnscoped.flatMap((u) => u.sourceRefs)],
        });
      }
    }
  }

  return out;
}

export function prepareThreeWayEvidence(input: ThreeWayCompareInput): ThreeWayEvidenceContext {
  const compareResult = compareThreeWay(input);
  const { weakClues: mtgWeak } = extractMeetingClauses(input.meetingUtterances);
  const allWeak = [...mtgWeak, ...(input.extraWeakClues ?? [])];
  const weakClueIds = new Set<string>(allWeak.map((w) => w.refId));

  return {
    oldDoc: input.oldDoc,
    meetingUtterances: input.meetingUtterances,
    newDoc: input.newDoc,
    oldClauses: compareResult.oldClauses,
    meetingClauses: compareResult.meetingClauses,
    newClauses: compareResult.newClauses,
    weakClues: compareResult.allWeakClues,
    weakClueIds,
    compareResult,
    oldConflicts: collectRolePolarityConflicts(compareResult.oldClauses, 'old_doc'),
    meetingConflicts: collectRolePolarityConflicts(compareResult.meetingClauses, 'meeting'),
    newConflicts: collectRolePolarityConflicts(compareResult.newClauses, 'new_doc'),
  };
}

function toMetricSeconds(value: number, unit: TimeUnit): number {
  return unit === 'min' ? value * 60 : value;
}

function clauseToDirectRefs(
  clauses: readonly SixDimClause[],
  sourceKind: DirectEvidenceSourceKind,
): DirectEvidenceRef[] {
  const out: DirectEvidenceRef[] = [];
  for (const clause of clauses) {
    for (const rawRef of clause.sourceRefs) {
      const normalized = normalizeDirectEvidenceRef(rawRef, sourceKind);
      if (normalized) {
        out.push(normalized);
      }
    }
  }
  return out;
}

function hasConflictForTarget(
  conflicts: readonly PolarityConflict[],
  orderType: OrderType,
  actions: readonly ClauseAction[],
  condition?: ClauseCondition,
): boolean {
  return conflicts.some((cf) => {
    if (!actions.includes(cf.action)) return false;
    if (cf.subject !== null && cf.subject !== orderType) return false;
    if (condition !== undefined && cf.condition !== null && cf.condition !== condition) {
      return false;
    }
    return true;
  });
}

function inferDraftVersion(ctx: ThreeWayEvidenceContext, override?: DraftVersion): DraftVersion {
  if (override) return override;
  return /^v?3\b/i.test(ctx.newDoc.version.trim()) ? 'v3' : 'v4';
}

export function assessScenarioEvidence(
  ctx: ThreeWayEvidenceContext,
  query: ScenarioEvidenceQuery,
): EvidenceAssessment {
  const resolvedDraftVersion = inferDraftVersion(ctx, query.draftVersion);
  const resolvedPaymentState = resolveObservationPaymentState({
    paymentState: query.paymentState,
    paymentObservation: query.paymentObservation,
  });
  const elapsedSeconds = Math.max(0, Math.round(query.elapsedMinutes * 60));

  const scenarioResult = evaluateScenario({
    draft: resolvedDraftVersion,
    orderType: query.orderType,
    paymentState: resolvedPaymentState,
    elapsedSeconds,
    // Strictly never let assumed hypothesis drive determinable evidence.
    assumeV3AllNewOrders: false,
  });

  const missing: MissingCondition[] = [];
  const rawOldRefs: DirectEvidenceRef[] = [];
  const rawMeetingRefs: DirectEvidenceRef[] = [];
  const rawNewRefs: DirectEvidenceRef[] = [];
  const isolatedWeakClues: WeakClue[] = [...ctx.weakClues, ...(query.customWeakClues ?? [])];
  const weakClueIds = new Set<string>(ctx.weakClueIds);
  for (const w of query.customWeakClues ?? []) {
    weakClueIds.add(w.refId);
  }

  let hasPolarityConflict = false;
  let thresholdSeconds: number | null = null;
  let remainingSeconds: number | null = null;
  let thresholdMatched: boolean | null = null;
  let effectiveOp: ComparatorOp | null = null;
  let effectiveOrigin: TimerOrigin | null = null;

  if (query.assumedOnly) {
    missing.push(buildMissingCondition('assumed_hypothesis_forbidden'));
  }
  if (query.weakCluesOnly) {
    missing.push(buildMissingCondition('weak_clues_only'));
  }

  // Optional explicit threshold rule check via read-only `evaluate.ts`.
  if (query.thresholdRule !== undefined) {
    const ruleCheck = validateAndNormalizeRule(query.thresholdRule);
    if (!ruleCheck.ok) {
      missing.push(buildMissingCondition(ruleCheck.code));
    } else if (ruleCheck.scope !== null && ruleCheck.scope !== query.orderType) {
      missing.push(buildMissingCondition('ambiguous_scope'));
    } else {
      const ev = evaluateThreshold(query.thresholdRule, elapsedSeconds);
      if (!ev.ok) {
        missing.push(buildMissingCondition(ev.code));
      } else {
        thresholdSeconds = ev.thresholdSeconds;
        remainingSeconds = ev.remainingSeconds;
        thresholdMatched = ev.matched;
        effectiveOp = ev.op;
        effectiveOrigin = ruleCheck.origin;
      }
    }
  }

  const allConflicts = [...ctx.oldConflicts, ...ctx.meetingConflicts, ...ctx.newConflicts];
  const newUnscopedTimeout = ctx.newClauses.find(
    (c) => c.action === 'close_order' && c.polarity === 'allow' && c.subject === null && c.metric !== null,
  );
  const newCheckPay = ctx.newClauses.filter(
    (c) => c.action === 'check_payment' && c.polarity === 'allow',
  );
  const mtgCheckPay = ctx.meetingClauses.filter(
    (c) => c.action === 'check_payment' && c.polarity === 'allow',
  );

  if (query.orderType === 'stock') {
    missing.push(buildMissingCondition('missing_stock_transition'));
    if (resolvedPaymentState === 'payment_unknown') {
      missing.push(buildMissingCondition('missing_retry_rule'));
    }
    if (newUnscopedTimeout) {
      missing.push(buildMissingCondition('missing_scope_subject'));
    }
    if (newCheckPay.length === 0) {
      missing.push(buildMissingCondition('missing_payment_check_step'));
    }

    const oldStock = ctx.oldClauses.filter((c) => c.subject === 'stock');
    const mtgStock = ctx.meetingClauses.filter((c) => c.subject === 'stock');
    const newStock = ctx.newClauses.filter((c) => c.subject === 'stock');
    rawOldRefs.push(...clauseToDirectRefs(oldStock, 'direct_doc'));
    rawMeetingRefs.push(...clauseToDirectRefs(mtgStock, 'direct_meeting_statement'));
    rawNewRefs.push(...clauseToDirectRefs(newStock, 'direct_doc'));
  } else if (resolvedPaymentState === 'payment_unknown') {
    missing.push(buildMissingCondition('missing_retry_rule'));
    if (newUnscopedTimeout && ctx.newClauses.filter((c) => c.subject === query.orderType).length === 0) {
      missing.push(buildMissingCondition('missing_scope_subject'));
    }
    if (newCheckPay.length === 0) {
      missing.push(buildMissingCondition('missing_payment_check_step'));
    }
    const mtgPendingRetry = ctx.meetingClauses.filter(
      (c) => c.polarity === 'pending' && c.condition === 'payment_unknown',
    );
    const newPendingRetry = ctx.newClauses.filter(
      (c) => c.polarity === 'pending' && c.condition === 'payment_unknown',
    );
    rawMeetingRefs.push(
      ...clauseToDirectRefs(mtgPendingRetry, 'direct_meeting_statement'),
      ...clauseToDirectRefs(mtgCheckPay, 'direct_meeting_statement'),
    );
    rawNewRefs.push(
      ...clauseToDirectRefs(newPendingRetry, 'direct_doc'),
      ...clauseToDirectRefs(newCheckPay, 'direct_doc'),
    );
  } else if (resolvedPaymentState === 'paid') {
    // Paid priority protection path (including callback delay + confirmed payment success).
    if (
      hasConflictForTarget(allConflicts, query.orderType, ['keep_order', 'close_order'], 'paid') ||
      hasConflictForTarget(allConflicts, query.orderType, ['close_order'], 'unpaid_confirmed')
    ) {
      hasPolarityConflict = true;
      missing.push(buildMissingCondition('opposite_polarity_conflict'));
    }

    const oldPaid = ctx.oldClauses.filter(
      (c) =>
        c.condition === 'paid' &&
        (c.subject === null || c.subject === query.orderType) &&
        ((c.action === 'keep_order' && c.polarity === 'allow') ||
          (c.action === 'close_order' && c.polarity === 'forbid')),
    );
    const newPaid = ctx.newClauses.filter(
      (c) =>
        c.condition === 'paid' &&
        (c.subject === null || c.subject === query.orderType) &&
        ((c.action === 'keep_order' && c.polarity === 'allow') ||
          (c.action === 'close_order' && c.polarity === 'forbid')),
    );

    if (oldPaid.length === 0) {
      missing.push(buildMissingCondition('missing_paid_protection'));
      missing.push(buildMissingCondition('missing_old_doc_evidence'));
    } else {
      rawOldRefs.push(...clauseToDirectRefs(oldPaid, 'direct_doc'));
    }

    if (mtgCheckPay.length === 0) {
      missing.push(buildMissingCondition('missing_payment_check_step'));
      missing.push(buildMissingCondition('missing_meeting_evidence'));
    } else {
      rawMeetingRefs.push(...clauseToDirectRefs(mtgCheckPay, 'direct_meeting_statement'));
    }

    if (newUnscopedTimeout) {
      missing.push(buildMissingCondition('missing_scope_subject'));
    }
    if (newPaid.length === 0) {
      missing.push(buildMissingCondition('missing_paid_protection'));
    }
    if (newCheckPay.length === 0) {
      missing.push(buildMissingCondition('missing_payment_check_step'));
    }
    if (newPaid.length === 0 && newCheckPay.length === 0) {
      missing.push(buildMissingCondition('missing_new_doc_evidence'));
    }
    rawNewRefs.push(
      ...clauseToDirectRefs(newPaid, 'direct_doc'),
      ...clauseToDirectRefs(newCheckPay, 'direct_doc'),
    );
  } else {
    // Confirmed unpaid timeout path (`normal` or `seckill`).
    if (hasConflictForTarget(allConflicts, query.orderType, ['close_order'], 'unpaid_confirmed')) {
      hasPolarityConflict = true;
      missing.push(buildMissingCondition('opposite_polarity_conflict'));
    }

    const oldMatches = ctx.oldClauses.filter(
      (c) =>
        c.action === 'close_order' &&
        c.polarity === 'allow' &&
        c.condition !== 'paid' &&
        c.metric !== null &&
        c.subject === query.orderType,
    );
    const mtgMatches = ctx.meetingClauses.filter(
      (c) =>
        c.action === 'close_order' &&
        c.polarity === 'allow' &&
        c.condition !== 'paid' &&
        c.metric !== null &&
        c.subject === query.orderType &&
        Array.isArray(c.pairedWith) &&
        c.pairedWith.length >= 2,
    );
    const newMatches = ctx.newClauses.filter(
      (c) =>
        c.action === 'close_order' &&
        c.polarity === 'allow' &&
        c.condition !== 'paid' &&
        c.metric !== null &&
        c.subject === query.orderType,
    );

    if (oldMatches.length === 0) {
      missing.push(buildMissingCondition('missing_old_doc_evidence'));
    } else {
      rawOldRefs.push(...clauseToDirectRefs(oldMatches, 'direct_doc'));
    }

    if (mtgMatches.length === 0) {
      missing.push(buildMissingCondition('missing_paired_meeting_evidence'));
      missing.push(buildMissingCondition('missing_meeting_evidence'));
    } else {
      rawMeetingRefs.push(...clauseToDirectRefs(mtgMatches, 'direct_meeting_paired'));
    }

    if (newMatches.length === 0) {
      if (newUnscopedTimeout) {
        missing.push(buildMissingCondition('missing_scope_subject'));
      }
      if (query.orderType === 'normal' && mtgMatches.length > 0) {
        missing.push(buildMissingCondition('missing_normal_order_duration'));
      }
      missing.push(buildMissingCondition('missing_new_doc_evidence'));
    } else {
      rawNewRefs.push(...clauseToDirectRefs(newMatches, 'direct_doc'));
    }

    const oldPrimary = oldMatches[0];
    const mtgPrimary = mtgMatches[0];
    const newPrimary = newMatches[0];

    if (mtgPrimary?.metric && newPrimary?.metric) {
      const mtgSec = toMetricSeconds(mtgPrimary.metric.value, mtgPrimary.metric.unit);
      const newSec = toMetricSeconds(newPrimary.metric.value, newPrimary.metric.unit);
      if (mtgSec !== newSec) {
        hasPolarityConflict = true;
        missing.push(
          buildMissingCondition(
            'opposite_polarity_conflict',
            '会议成对确认时限与新稿限定时限不一致，禁止确立唯一预期。',
          ),
        );
      }
    }

    if (newPrimary?.metric && query.thresholdRule === undefined) {
      const newSec = toMetricSeconds(newPrimary.metric.value, newPrimary.metric.unit);
      const oldSec = oldPrimary?.metric
        ? toMetricSeconds(oldPrimary.metric.value, oldPrimary.metric.unit)
        : null;
      const mtgSec = mtgPrimary?.metric
        ? toMetricSeconds(mtgPrimary.metric.value, mtgPrimary.metric.unit)
        : null;

      const newQuote = newPrimary.sourceRefs[0]?.quote ?? '';
      const inheritsFromOld =
        /保持|沿用/.test(newQuote) && oldSec !== null && oldSec === newSec;
      const matchesMtg = mtgSec !== null && mtgSec === newSec;

      effectiveOrigin =
        newPrimary.metric.origin ??
        (matchesMtg ? mtgPrimary?.metric?.origin ?? null : null) ??
        (inheritsFromOld ? oldPrimary?.metric?.origin ?? null : null);

      effectiveOp =
        newPrimary.metric.op ??
        (matchesMtg ? mtgPrimary?.metric?.op ?? null : null) ??
        (inheritsFromOld ? oldPrimary?.metric?.op ?? null : null);

      if (effectiveOrigin === null) {
        missing.push(buildMissingCondition('missing_timer_origin'));
      }
      if (effectiveOp === null) {
        missing.push(buildMissingCondition('missing_comparator'));
      }

      if (effectiveOrigin !== null && effectiveOp !== null) {
        const ev = evaluateThreshold(
          {
            field: 'elapsed',
            op: effectiveOp,
            value: newPrimary.metric.value,
            unit: newPrimary.metric.unit,
            origin: effectiveOrigin,
            scope: query.orderType,
          },
          elapsedSeconds,
        );
        if (!ev.ok) {
          missing.push(buildMissingCondition(ev.code));
        } else {
          thresholdSeconds = ev.thresholdSeconds;
          remainingSeconds = ev.remainingSeconds;
          thresholdMatched = ev.matched;
        }
      }
    }

    // Any order that triggers close (`thresholdMatched === true`) or belongs to the seckill flow
    // requires confirmed pre-close `check_payment` in both meeting and newDoc.
    const requiresPaymentCheck = query.orderType === 'seckill' || thresholdMatched === true;
    if (requiresPaymentCheck) {
      if (mtgCheckPay.length === 0) {
        missing.push(buildMissingCondition('missing_payment_check_step'));
      } else {
        rawMeetingRefs.push(...clauseToDirectRefs(mtgCheckPay, 'direct_meeting_statement'));
      }
      if (newCheckPay.length === 0) {
        missing.push(buildMissingCondition('missing_payment_check_step'));
      } else {
        rawNewRefs.push(...clauseToDirectRefs(newCheckPay, 'direct_doc'));
      }
    }
  }

  // Merge any caller-provided custom direct refs ONLY if valid, direct, and reachable.
  for (const customRef of query.customDirectRefs ?? []) {
    if (!isDirectEvidenceRefValid(customRef, weakClueIds)) continue;
    if (!isEvidenceRefReachable(customRef, ctx)) continue;
    if (customRef.role === 'old_doc') rawOldRefs.push(customRef);
    else if (customRef.role === 'meeting') rawMeetingRefs.push(customRef);
    else rawNewRefs.push(customRef);
  }

  const filterReachable = (refs: readonly DirectEvidenceRef[]) =>
    dedupeDirectEvidenceRefs(
      refs.filter(
        (r) =>
          isDirectEvidenceRefValid(r, weakClueIds) &&
          isEvidenceRefReachable(r, ctx),
      ),
    );

  const directOldRefs = filterReachable(rawOldRefs);
  const directMeetingRefs = filterReachable(rawMeetingRefs);
  const directNewRefs = filterReachable(rawNewRefs);

  if (query.requireThreeWayDirectRefs !== false) {
    if (directOldRefs.length === 0 && query.orderType !== 'stock' && resolvedPaymentState !== 'payment_unknown') {
      missing.push(buildMissingCondition('missing_old_doc_evidence'));
    }
    if (directMeetingRefs.length === 0 && query.orderType !== 'stock') {
      missing.push(buildMissingCondition('missing_meeting_evidence'));
    }
    if (directNewRefs.length === 0 && query.orderType !== 'stock') {
      missing.push(buildMissingCondition('missing_new_doc_evidence'));
    }
  }

  const missingConditions = dedupeMissingConditions(missing);
  const gapCodes = missingConditions.map((m) => m.code);
  const evidenceRefs = dedupeDirectEvidenceRefs([
    ...directOldRefs,
    ...directMeetingRefs,
    ...directNewRefs,
  ]);

  const determinable =
    missingConditions.length === 0 &&
    !hasPolarityConflict &&
    !query.assumedOnly &&
    !query.weakCluesOnly &&
    directOldRefs.length > 0 &&
    directMeetingRefs.length > 0 &&
    directNewRefs.length > 0;

  return {
    determinable,
    determinability: determinable ? 'determinable' : 'pending_supplement',
    resolvedDraftVersion,
    resolvedPaymentState,
    directOldRefs,
    directMeetingRefs,
    directNewRefs,
    evidenceRefs,
    isolatedWeakClues,
    missingConditions,
    gapCodes,
    hasPolarityConflict,
    thresholdSeconds,
    remainingSeconds,
    thresholdMatched,
    op: effectiveOp,
    origin: effectiveOrigin,
    scenarioResult,
  };
}
