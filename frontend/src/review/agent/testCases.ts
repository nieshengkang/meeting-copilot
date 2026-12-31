/**
 * Deterministic four-tuple acceptance test case engine for Wave 31 Batch II (M31-FE-001).
 *
 * Pure TypeScript — zero network requests, zero LLM calls, zero DOM/storage access.
 * Strictly preserves Wave 29 modules (`clauses.ts`, `compare.ts`, `evaluate.ts`, `scenarios.ts`)
 * as 100% read-only upstream dependencies.
 *
 * Guarantees (`CCR-039 DESKTOP_MATERIAL_AND_CHECKS.md §2` & `VALIDATION_HTTP.md §4`):
 * - Closed category enum: `'positive' | 'boundary' | 'exception' | 'pending'`.
 * - Binary determinability enum: `'determinable' | 'pending_supplement'`.
 * - Fixed `executionStatus: 'not_executed'` (`'未执行'`).
 * - Same-purpose deduplication on normalized `(purposeKey, scopeSubject, expectedOutcome)`
 *   preserving complete `mergedEvidenceRefs`.
 * - Separate `determinableRate` and `fourTupleCompleteRate`; zero denominator fails audit gate.
 * - Opaque `toValidationCandidates()` projection matching `VALIDATION_HTTP.md §4` (zero raw text).
 */

import { type DocInput, type WeakClue } from './clauses';
import { type ThreeWayCompareInput } from './compare';
import { type OrderType, type PaymentState } from './evaluate';
import { type DraftVersion } from './scenarios';
import {
  assessScenarioEvidence,
  buildMissingCondition,
  dedupeDirectEvidenceRefs,
  dedupeMissingConditions,
  isDirectEvidenceRefValid,
  prepareThreeWayEvidence,
  type DirectEvidenceRef,
  type EvidenceAssessment,
  type MissingCondition,
  type MissingConditionCode,
  type ThreeWayEvidenceContext,
} from './testEvidence';

export const TEST_CASE_CATEGORIES = ['positive', 'boundary', 'exception', 'pending'] as const;
export type TestCaseCategory = (typeof TEST_CASE_CATEGORIES)[number];

export const DETERMINABILITY_STATES = ['determinable', 'pending_supplement'] as const;
export type DeterminabilityState = (typeof DETERMINABILITY_STATES)[number];

export const TEST_EXECUTION_STATUS = 'not_executed' as const;
export const TEST_EXECUTION_STATUS_LABEL = '未执行' as const;

export const MAX_VALIDATION_CASES = 64;
const MAX_CANDIDATE_REFS_PER_ROLE = 32;
const MAX_GAP_CODES_PER_CANDIDATE = 8;
const GAP_CODE_RE = /^[a-z][a-z0-9_]{1,63}$/;

// Escaped forbidden phrases so source/outputs never embed literal execution-claim labels.
const FORBIDDEN_EXECUTION_TEXT_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;

export type FourTupleField = 'precondition' | 'action' | 'expected' | 'evidenceRefs';

export interface BenchmarkScenarioSpec {
  readonly id: string;
  readonly title: string;
  readonly purposeKey: string;
  readonly scopeSubject: string;
  readonly category: TestCaseCategory;
  readonly orderType: OrderType;
  readonly paymentState: PaymentState;
  readonly paymentObservation?: string;
  readonly elapsedMinutes: number;
  readonly thresholdRule?: unknown;
  readonly assumedOnly?: boolean;
  readonly weakCluesOnly?: boolean;
}

export interface AcceptanceTestCase {
  readonly id: string;
  readonly title: string;
  readonly purposeKey: string;
  readonly scopeSubject: string;
  readonly expectedOutcome: string;
  readonly dedupKey: string;
  readonly category: TestCaseCategory;
  readonly determinability: DeterminabilityState;
  readonly executionStatus: typeof TEST_EXECUTION_STATUS;
  readonly executionStatusLabel: typeof TEST_EXECUTION_STATUS_LABEL;
  readonly precondition: string;
  readonly action: string;
  readonly expected: string;
  readonly evidenceRefs: readonly DirectEvidenceRef[];
  readonly mergedEvidenceRefs: readonly DirectEvidenceRef[];
  readonly directOldRefs: readonly DirectEvidenceRef[];
  readonly directMeetingRefs: readonly DirectEvidenceRef[];
  readonly directNewRefs: readonly DirectEvidenceRef[];
  readonly fourTupleComplete: boolean;
  readonly missingFourTupleFields: readonly FourTupleField[];
  readonly missingConditions: readonly MissingCondition[];
  readonly gapCodes: readonly MissingConditionCode[];
  readonly isolatedWeakClues: readonly WeakClue[];
  readonly mergedSourceIds: readonly string[];
  readonly trialContext: {
    readonly draftVersion: DraftVersion;
    readonly orderType: OrderType;
    readonly paymentState: PaymentState;
    readonly elapsedMinutes: number;
  };
}

export interface AcceptanceTestCaseInput {
  readonly id?: string;
  readonly title?: string;
  readonly purposeKey?: string;
  readonly scopeSubject?: string;
  readonly expectedOutcome?: string;
  readonly category?: TestCaseCategory;
  readonly determinability?: DeterminabilityState;
  readonly executionStatus?: string;
  readonly executionStatusLabel?: string;
  readonly precondition?: string;
  readonly action?: string;
  readonly expected?: string;
  readonly evidenceRefs?: readonly DirectEvidenceRef[];
  readonly mergedEvidenceRefs?: readonly DirectEvidenceRef[];
  readonly directOldRefs?: readonly DirectEvidenceRef[];
  readonly directMeetingRefs?: readonly DirectEvidenceRef[];
  readonly directNewRefs?: readonly DirectEvidenceRef[];
  readonly missingConditions?: readonly MissingCondition[];
  readonly gapCodes?: readonly MissingConditionCode[];
  readonly isolatedWeakClues?: readonly WeakClue[];
  readonly trialContext?: {
    readonly draftVersion: DraftVersion;
    readonly orderType: OrderType;
    readonly paymentState: PaymentState;
    readonly elapsedMinutes: number;
  };
}

export interface ValidationCandidateItem {
  slot: number;
  category: TestCaseCategory;
  determinable: boolean;
  four_tuple_complete: boolean;
  old_refs: Array<{ doc_id: string; chunk_id: string }>;
  meeting_refs: Array<{ row: number; utterance_id: string }>;
  new_refs: Array<{ doc_id: string; chunk_id: string }>;
  gap_codes: string[];
}

export interface TestCaseSummaryMetrics {
  readonly rawCount: number;
  readonly droppedBlankCount: number;
  readonly totalDedupCount: number;
  readonly determinableCount: number;
  readonly pendingSupplementCount: number;
  readonly completeFourTupleDeterminableCount: number;
  readonly determinableRate: number | null;
  readonly fourTupleCompleteRate: number | null;
  readonly byDeterminability: {
    readonly determinable: number;
    readonly pending_supplement: number;
  };
  readonly byCategory: {
    readonly positive: number;
    readonly boundary: number;
    readonly exception: number;
    readonly pending: number;
  };
  readonly filterTotalsMatch: boolean;
}

export type AuditGateFailureReason =
  | 'empty_case_set'
  | 'all_blank_cases'
  | 'zero_total_denominator'
  | 'zero_determinable_denominator'
  | 'incomplete_four_tuple_on_determinable'
  | 'non_direct_evidence_in_determinable'
  | 'pending_category_marked_determinable'
  | 'determinable_with_missing_conditions'
  | 'forbidden_execution_status'
  | 'filter_sum_mismatch';

export interface TestCaseAuditResult {
  readonly ok: boolean;
  readonly status: 'gate_ok' | 'gate_failed';
  readonly reasons: readonly AuditGateFailureReason[];
  readonly metrics: TestCaseSummaryMetrics;
}

export interface DeduplicatedTestCasesResult {
  readonly cases: readonly AcceptanceTestCase[];
  readonly metrics: TestCaseSummaryMetrics;
  readonly audit: TestCaseAuditResult;
}

export interface TestCaseSuiteResult {
  readonly cases: readonly AcceptanceTestCase[];
  readonly metrics: TestCaseSummaryMetrics;
  readonly audit: TestCaseAuditResult;
  readonly evidenceContext: ThreeWayEvidenceContext;
  readonly toCandidates: () => ValidationCandidateItem[];
}

export const BENCHMARK_SCENARIO_SPECS: readonly BenchmarkScenarioSpec[] = [
  {
    id: 'case-normal-18m-unpaid',
    title: '普通订单第 18 分钟未付仍等待',
    purposeKey: 'normal_order_unpaid_before_timeout',
    scopeSubject: 'normal',
    category: 'positive',
    orderType: 'normal',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 18,
  },
  {
    id: 'case-seckill-15m-expired-unpaid',
    title: '本次秒杀已到期且查询确认未付允许关单',
    purposeKey: 'seckill_order_expired_unpaid_close',
    scopeSubject: 'seckill',
    category: 'boundary',
    orderType: 'seckill',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 15,
  },
  {
    id: 'case-callback-delay-paid-query',
    title: '回调没到但已查到付款成功保留订单',
    purposeKey: 'callback_delay_paid_keep_order',
    scopeSubject: 'seckill',
    category: 'exception',
    orderType: 'seckill',
    paymentState: 'paid',
    paymentObservation: '回调没到，已查到付款成功',
    elapsedMinutes: 15,
  },
  {
    id: 'case-payment-unknown-processing',
    title: '查询仍为处理中待补重试与兜底规则',
    purposeKey: 'payment_unknown_retry_rule',
    scopeSubject: 'seckill',
    category: 'pending',
    orderType: 'seckill',
    paymentState: 'payment_unknown',
    paymentObservation: '查询仍为处理中，支付结果未知',
    elapsedMinutes: 15,
  },
  {
    id: 'case-stock-order-unpaid-transition',
    title: '活动前创建的存量未付订单待补过渡策略',
    purposeKey: 'stock_order_transition_rule',
    scopeSubject: 'stock',
    category: 'pending',
    orderType: 'stock',
    paymentState: 'unpaid_confirmed',
    elapsedMinutes: 18,
  },
] as const;

const ORDER_LABELS: Record<OrderType, string> = {
  normal: '普通订单',
  seckill: '本次秒杀订单',
  stock: '活动前存量订单',
};

const CATEGORY_PRECEDENCE: Record<TestCaseCategory, number> = {
  positive: 1,
  boundary: 2,
  exception: 3,
  pending: 4,
};

export function normalizeDedupField(value: string): string {
  return value.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
}

export function makeTestCaseDedupKey(
  purposeKey: string,
  scopeSubject: string,
  expectedOutcome: string,
): string {
  return [
    normalizeDedupField(purposeKey),
    normalizeDedupField(scopeSubject),
    normalizeDedupField(expectedOutcome),
  ].join('\0');
}

function trimNonEmpty(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

export function isTestCaseBlank(raw: AcceptanceTestCaseInput): boolean {
  const hasText =
    trimNonEmpty(raw.title).length > 0 ||
    trimNonEmpty(raw.purposeKey).length > 0 ||
    trimNonEmpty(raw.precondition).length > 0 ||
    trimNonEmpty(raw.action).length > 0 ||
    trimNonEmpty(raw.expected).length > 0;
  const hasRefs =
    (raw.evidenceRefs?.length ?? 0) > 0 ||
    (raw.mergedEvidenceRefs?.length ?? 0) > 0 ||
    (raw.directOldRefs?.length ?? 0) > 0 ||
    (raw.directMeetingRefs?.length ?? 0) > 0 ||
    (raw.directNewRefs?.length ?? 0) > 0;
  return !hasText && !hasRefs;
}

function formatOpText(op: string | null): string {
  switch (op) {
    case 'lt':
      return '<';
    case 'lte':
      return '<=';
    case 'eq':
      return '==';
    case 'gte':
      return '>=';
    case 'gt':
      return '>';
    default:
      return '未知比较符';
  }
}

function buildFourTupleForSpec(
  spec: BenchmarkScenarioSpec,
  assessment: EvidenceAssessment,
): {
  expectedOutcome: string;
  precondition: string;
  action: string;
  expected: string;
} {
  const orderLabel = ORDER_LABELS[spec.orderType];
  const mins = spec.elapsedMinutes;
  const duration = (seconds: number) =>
    seconds % 60 === 0 ? `${seconds / 60} 分钟` : `${seconds} 秒`;
  const threshold = assessment.thresholdSeconds === null ? '待核' : duration(assessment.thresholdSeconds);
  const remaining = assessment.remainingSeconds === null ? '待核' : duration(assessment.remainingSeconds);

  if (!assessment.determinable) {
    const gapSummary = assessment.missingConditions
      .map((m) =>
        m.requiredItems.length > 0 ? `${m.label}（待补：${m.requiredItems.join('、')}）` : m.label,
      )
      .join('；');

    const precondition =
      spec.orderType === 'stock'
        ? `${orderLabel}（stock），活动上线前创建且确认未付（经过 ${mins} 分钟）`
        : assessment.resolvedPaymentState === 'payment_unknown'
          ? `${orderLabel}，经过 ${mins} 分钟后查询支付结果仍为处理中/未知（${spec.paymentObservation ?? 'payment_unknown'}）`
          : `${orderLabel}，经过 ${mins} 分钟（状态：${assessment.resolvedPaymentState}），当前三方直接证据前提尚未齐备`;

    const action =
      spec.orderType === 'stock'
        ? '评估存量未付订单适用的超时规则与版本切换策略'
        : assessment.resolvedPaymentState === 'payment_unknown'
          ? '按待确认的查单重试策略处理支付态未知订单（禁止直接关单）'
          : '核查该场景所需三方直接前提与规则依据';

    const expected = `待补充：${gapSummary || '缺少必要直接前提'}，严禁在缺项下拼成确定预期`;

    return {
      expectedOutcome: 'pending_supplement',
      precondition,
      action,
      expected,
    };
  }

  if (assessment.resolvedPaymentState === 'paid') {
    return {
      expectedOutcome: 'keep_order',
      precondition: `${orderLabel}在 ${mins} 分钟节点回调尚未到达，但关单前先查支付确认已付款成功（paid），且已付款优先保护条款齐备`,
      action: '到达超时节点时执行关单前查支付步骤并获取支付成功回执',
      expected: '保留订单，禁止被超时任务关闭（不得将回调延迟当作未付）',
    };
  }

  if (assessment.thresholdMatched) {
    return {
      expectedOutcome: 'close_order',
      precondition: `${orderLabel}自下单创建起（${assessment.origin ?? 'order_created'}）经过 ${mins} 分钟（${formatOpText(assessment.op)} ${threshold}阈值），先查支付已确认未付（unpaid_confirmed）`,
      action: '在到期边界先查询支付结果，确认未付后执行超时关单',
      expected: `允许生成关闭订单预期（剩余等待时间 ${assessment.remainingSeconds ?? 0}s，不外推其他订单类型）`,
    };
  }

  return {
    expectedOutcome: 'keep_waiting',
    precondition: `${orderLabel}自下单创建起（${assessment.origin ?? 'order_created'}）经过 ${mins} 分钟（未达 ${formatOpText(assessment.op)} ${threshold}阈值），当前确认未付（unpaid_confirmed）`,
    action: `在创建后第 ${mins} 分钟触发超时核查`,
    expected: `继续等待，不关闭订单（可回到旧稿与会议 ${threshold}依据，距离阈值仍剩 ${remaining}）`,
  };
}

export function buildSingleAcceptanceCase(
  ctx: ThreeWayEvidenceContext,
  spec: BenchmarkScenarioSpec,
  draftOverride?: DraftVersion,
): AcceptanceTestCase {
  const assessment = assessScenarioEvidence(ctx, {
    orderType: spec.orderType,
    paymentState: spec.paymentState,
    paymentObservation: spec.paymentObservation,
    elapsedMinutes: spec.elapsedMinutes,
    draftVersion: draftOverride,
    thresholdRule: spec.thresholdRule,
    assumedOnly: spec.assumedOnly,
    weakCluesOnly: spec.weakCluesOnly,
  });

  const tuple = buildFourTupleForSpec(spec, assessment);
  const directRefs = dedupeDirectEvidenceRefs([
    ...assessment.directOldRefs,
    ...assessment.directMeetingRefs,
    ...assessment.directNewRefs,
  ]);
  const missingFourTupleFields = inspectMissingFourTupleFields({
    precondition: tuple.precondition,
    action: tuple.action,
    expected: tuple.expected,
    evidenceRefs: directRefs,
  });
  const fourTupleComplete = missingFourTupleFields.length === 0;

  return {
    id: spec.id,
    title: spec.title,
    purposeKey: spec.purposeKey,
    scopeSubject: spec.scopeSubject,
    expectedOutcome: tuple.expectedOutcome,
    dedupKey: makeTestCaseDedupKey(spec.purposeKey, spec.scopeSubject, tuple.expectedOutcome),
    category: spec.category,
    determinability: assessment.determinability,
    executionStatus: TEST_EXECUTION_STATUS,
    executionStatusLabel: TEST_EXECUTION_STATUS_LABEL,
    precondition: tuple.precondition,
    action: tuple.action,
    expected: tuple.expected,
    evidenceRefs: directRefs,
    mergedEvidenceRefs: directRefs,
    directOldRefs: assessment.directOldRefs,
    directMeetingRefs: assessment.directMeetingRefs,
    directNewRefs: assessment.directNewRefs,
    fourTupleComplete,
    missingFourTupleFields,
    missingConditions: assessment.missingConditions,
    gapCodes: assessment.gapCodes,
    isolatedWeakClues: assessment.isolatedWeakClues,
    mergedSourceIds: [spec.id],
    trialContext: {
      draftVersion: assessment.resolvedDraftVersion,
      orderType: spec.orderType,
      paymentState: assessment.resolvedPaymentState,
      elapsedMinutes: spec.elapsedMinutes,
    },
  };
}

function inspectMissingFourTupleFields(input: {
  precondition?: string;
  action?: string;
  expected?: string;
  evidenceRefs?: readonly unknown[];
  weakClueIds?: ReadonlySet<string>;
}): FourTupleField[] {
  const missing: FourTupleField[] = [];
  if (!trimNonEmpty(input.precondition)) missing.push('precondition');
  if (!trimNonEmpty(input.action)) missing.push('action');
  if (!trimNonEmpty(input.expected)) missing.push('expected');
  const validRefs = (input.evidenceRefs ?? []).filter((r) =>
    isDirectEvidenceRefValid(r, input.weakClueIds),
  );
  if (validRefs.length === 0) missing.push('evidenceRefs');
  return missing;
}

interface RawValidationFlags {
  forbiddenExecutionStatus: boolean;
  incompleteFourTupleOnDeterminable: boolean;
  nonDirectEvidenceOnDeterminable: boolean;
  pendingCategoryMarkedDeterminable: boolean;
  determinableWithMissingConditions: boolean;
}

function gatherInputRefs(raw: AcceptanceTestCaseInput): unknown[] {
  return [
    ...(raw.mergedEvidenceRefs ?? []),
    ...(raw.evidenceRefs ?? []),
    ...(raw.directOldRefs ?? []),
    ...(raw.directMeetingRefs ?? []),
    ...(raw.directNewRefs ?? []),
  ];
}

function inspectRawCaseViolations(
  raw: AcceptanceTestCaseInput,
  flags: RawValidationFlags,
  weakClueIds?: ReadonlySet<string>,
): void {
  if (raw.executionStatus !== undefined && raw.executionStatus !== TEST_EXECUTION_STATUS) {
    flags.forbiddenExecutionStatus = true;
  }
  if (
    raw.executionStatusLabel !== undefined &&
    raw.executionStatusLabel !== TEST_EXECUTION_STATUS_LABEL
  ) {
    flags.forbiddenExecutionStatus = true;
  }
  for (const txt of [
    raw.title,
    raw.precondition,
    raw.action,
    raw.expected,
    raw.expectedOutcome,
    raw.executionStatus,
    raw.executionStatusLabel,
  ]) {
    if (typeof txt === 'string' && FORBIDDEN_EXECUTION_TEXT_RE.test(txt)) {
      flags.forbiddenExecutionStatus = true;
    }
  }

  if (raw.determinability === 'determinable') {
    if (raw.category === 'pending') {
      flags.pendingCategoryMarkedDeterminable = true;
    }
    if ((raw.missingConditions?.length ?? 0) > 0 || (raw.gapCodes?.length ?? 0) > 0) {
      flags.determinableWithMissingConditions = true;
    }
    const allRefs = gatherInputRefs(raw);
    if (allRefs.some((r) => !isDirectEvidenceRefValid(r, weakClueIds))) {
      flags.nonDirectEvidenceOnDeterminable = true;
    }
    const missingTuple = inspectMissingFourTupleFields({
      precondition: raw.precondition,
      action: raw.action,
      expected: raw.expected,
      evidenceRefs: allRefs,
      weakClueIds,
    });
    if (missingTuple.length > 0) {
      flags.incompleteFourTupleOnDeterminable = true;
    }
  }
}

function normalizeRawCase(
  raw: AcceptanceTestCaseInput,
  index: number,
  weakClueIds?: ReadonlySet<string>,
): AcceptanceTestCase {
  const allCandidateRefs = gatherInputRefs(raw);
  const validDirectRefs = dedupeDirectEvidenceRefs(
    allCandidateRefs.filter((r): r is DirectEvidenceRef =>
      isDirectEvidenceRefValid(r, weakClueIds),
    ),
  );
  const directOldRefs = validDirectRefs.filter((r) => r.role === 'old_doc');
  const directMeetingRefs = validDirectRefs.filter((r) => r.role === 'meeting');
  const directNewRefs = validDirectRefs.filter((r) => r.role === 'new_doc');

  const id = trimNonEmpty(raw.id) || `case-${index + 1}`;
  const title = trimNonEmpty(raw.title) || trimNonEmpty(raw.purposeKey) || id;
  const purposeKey = trimNonEmpty(raw.purposeKey) || title;
  const scopeSubject = trimNonEmpty(raw.scopeSubject) || 'unspecified';
  const expectedOutcome =
    trimNonEmpty(raw.expectedOutcome) ||
    trimNonEmpty(raw.expected) ||
    'pending_supplement';

  const precondition = trimNonEmpty(raw.precondition);
  const action = trimNonEmpty(raw.action);
  const expected = trimNonEmpty(raw.expected);
  const missingFourTupleFields = inspectMissingFourTupleFields({
    precondition,
    action,
    expected,
    evidenceRefs: validDirectRefs,
    weakClueIds,
  });
  const fourTupleComplete = missingFourTupleFields.length === 0;

  const category: TestCaseCategory =
    raw.category && TEST_CASE_CATEGORIES.includes(raw.category) ? raw.category : 'pending';

  const missingConditionsList: MissingCondition[] = [...(raw.missingConditions ?? [])];
  for (const code of raw.gapCodes ?? []) {
    if (!missingConditionsList.some((m) => m.code === code)) {
      missingConditionsList.push(buildMissingCondition(code));
    }
  }
  const missingConditions = dedupeMissingConditions(missingConditionsList);
  const determinability: DeterminabilityState =
    raw.determinability === 'determinable' && category !== 'pending' && missingConditions.length === 0
      ? 'determinable'
      : 'pending_supplement';

  const gapCodes = missingConditions.map((m) => m.code);

  return {
    id,
    title,
    purposeKey,
    scopeSubject,
    expectedOutcome,
    dedupKey: makeTestCaseDedupKey(purposeKey, scopeSubject, expectedOutcome),
    category,
    determinability,
    executionStatus: TEST_EXECUTION_STATUS,
    executionStatusLabel: TEST_EXECUTION_STATUS_LABEL,
    precondition,
    action,
    expected,
    evidenceRefs: validDirectRefs,
    mergedEvidenceRefs: validDirectRefs,
    directOldRefs,
    directMeetingRefs,
    directNewRefs,
    fourTupleComplete,
    missingFourTupleFields,
    missingConditions,
    gapCodes,
    isolatedWeakClues: [...(raw.isolatedWeakClues ?? [])],
    mergedSourceIds: [id],
    trialContext: raw.trialContext ?? {
      draftVersion: 'v4',
      orderType:
        scopeSubject === 'seckill' || scopeSubject === 'stock' ? scopeSubject : 'normal',
      paymentState: determinability === 'pending_supplement' ? 'payment_unknown' : 'unpaid_confirmed',
      elapsedMinutes: 18,
    },
  };
}

function mergeTwoCases(
  existing: AcceptanceTestCase,
  incoming: AcceptanceTestCase,
): AcceptanceTestCase {
  const mergedEvidenceRefs = dedupeDirectEvidenceRefs([
    ...existing.mergedEvidenceRefs,
    ...incoming.mergedEvidenceRefs,
  ]);
  const directOldRefs = mergedEvidenceRefs.filter((r) => r.role === 'old_doc');
  const directMeetingRefs = mergedEvidenceRefs.filter((r) => r.role === 'meeting');
  const directNewRefs = mergedEvidenceRefs.filter((r) => r.role === 'new_doc');

  const missingConditions = dedupeMissingConditions([
    ...existing.missingConditions,
    ...incoming.missingConditions,
  ]);
  const category =
    CATEGORY_PRECEDENCE[incoming.category] > CATEGORY_PRECEDENCE[existing.category]
      ? incoming.category
      : existing.category;

  const determinability: DeterminabilityState =
    existing.determinability === 'determinable' &&
    incoming.determinability === 'determinable' &&
    category !== 'pending' &&
    missingConditions.length === 0
      ? 'determinable'
      : 'pending_supplement';

  const precondition = existing.precondition || incoming.precondition;
  const action = existing.action || incoming.action;
  const expected = existing.expected || incoming.expected;
  const missingFourTupleFields = inspectMissingFourTupleFields({
    precondition,
    action,
    expected,
    evidenceRefs: mergedEvidenceRefs,
  });

  const mergedWeak = new Map<string, WeakClue>();
  for (const w of [...existing.isolatedWeakClues, ...incoming.isolatedWeakClues]) {
    if (!mergedWeak.has(w.id)) mergedWeak.set(w.id, w);
  }

  const mergedIds = Array.from(
    new Set([...existing.mergedSourceIds, ...incoming.mergedSourceIds]),
  );

  return {
    ...existing,
    category,
    determinability,
    executionStatus: TEST_EXECUTION_STATUS,
    executionStatusLabel: TEST_EXECUTION_STATUS_LABEL,
    precondition,
    action,
    expected,
    evidenceRefs: mergedEvidenceRefs,
    mergedEvidenceRefs,
    directOldRefs,
    directMeetingRefs,
    directNewRefs,
    fourTupleComplete: missingFourTupleFields.length === 0,
    missingFourTupleFields,
    missingConditions,
    gapCodes: missingConditions.map((m) => m.code),
    isolatedWeakClues: Array.from(mergedWeak.values()),
    mergedSourceIds: mergedIds,
  };
}

export function summarizeTestCases(
  cases: readonly AcceptanceTestCase[],
  counts?: { rawCount?: number; droppedBlankCount?: number },
): TestCaseSummaryMetrics {
  const byDeterminability = {
    determinable: 0,
    pending_supplement: 0,
  };
  const byCategory = {
    positive: 0,
    boundary: 0,
    exception: 0,
    pending: 0,
  };
  let completeFourTupleDeterminableCount = 0;

  for (const c of cases) {
    byDeterminability[c.determinability] += 1;
    byCategory[c.category] += 1;
    if (c.determinability === 'determinable' && c.fourTupleComplete) {
      completeFourTupleDeterminableCount += 1;
    }
  }

  const totalDedupCount = cases.length;
  const determinableCount = byDeterminability.determinable;
  const pendingSupplementCount = byDeterminability.pending_supplement;

  const determinableRate =
    totalDedupCount > 0 ? determinableCount / totalDedupCount : null;
  const fourTupleCompleteRate =
    determinableCount > 0
      ? completeFourTupleDeterminableCount / determinableCount
      : null;

  const detSum = byDeterminability.determinable + byDeterminability.pending_supplement;
  const catSum =
    byCategory.positive + byCategory.boundary + byCategory.exception + byCategory.pending;

  return {
    rawCount: counts?.rawCount ?? totalDedupCount,
    droppedBlankCount: counts?.droppedBlankCount ?? 0,
    totalDedupCount,
    determinableCount,
    pendingSupplementCount,
    completeFourTupleDeterminableCount,
    determinableRate,
    fourTupleCompleteRate,
    byDeterminability,
    byCategory,
    filterTotalsMatch: detSum === totalDedupCount && catSum === totalDedupCount,
  };
}

function evaluateAuditGate(
  cases: readonly AcceptanceTestCase[],
  metrics: TestCaseSummaryMetrics,
  rawFlags: RawValidationFlags,
  weakClueIds?: ReadonlySet<string>,
): TestCaseAuditResult {
  const reasons = new Set<AuditGateFailureReason>();

  if (metrics.rawCount === 0) {
    reasons.add('empty_case_set');
  } else if (metrics.totalDedupCount === 0 && metrics.droppedBlankCount === metrics.rawCount) {
    reasons.add('all_blank_cases');
  }

  if (metrics.totalDedupCount === 0) {
    reasons.add('zero_total_denominator');
  }
  if (metrics.determinableCount === 0) {
    reasons.add('zero_determinable_denominator');
  }
  if (!metrics.filterTotalsMatch) {
    reasons.add('filter_sum_mismatch');
  }

  if (rawFlags.forbiddenExecutionStatus) {
    reasons.add('forbidden_execution_status');
  }
  if (rawFlags.incompleteFourTupleOnDeterminable) {
    reasons.add('incomplete_four_tuple_on_determinable');
  }
  if (rawFlags.nonDirectEvidenceOnDeterminable) {
    reasons.add('non_direct_evidence_in_determinable');
  }
  if (rawFlags.pendingCategoryMarkedDeterminable) {
    reasons.add('pending_category_marked_determinable');
  }
  if (rawFlags.determinableWithMissingConditions) {
    reasons.add('determinable_with_missing_conditions');
  }

  for (const item of cases) {
    if (
      item.executionStatus !== TEST_EXECUTION_STATUS ||
      item.executionStatusLabel !== TEST_EXECUTION_STATUS_LABEL ||
      FORBIDDEN_EXECUTION_TEXT_RE.test(item.expected) ||
      FORBIDDEN_EXECUTION_TEXT_RE.test(item.precondition) ||
      FORBIDDEN_EXECUTION_TEXT_RE.test(item.action)
    ) {
      reasons.add('forbidden_execution_status');
    }

    if (item.determinability === 'determinable') {
      if (item.category === 'pending') {
        reasons.add('pending_category_marked_determinable');
      }
      if (item.missingConditions.length > 0 || item.gapCodes.length > 0) {
        reasons.add('determinable_with_missing_conditions');
      }
      if (!item.fourTupleComplete) {
        reasons.add('incomplete_four_tuple_on_determinable');
      }
      if (
        item.mergedEvidenceRefs.length === 0 ||
        item.mergedEvidenceRefs.some((r) => !isDirectEvidenceRefValid(r, weakClueIds))
      ) {
        reasons.add('non_direct_evidence_in_determinable');
      }
    }
  }

  const reasonList = Array.from(reasons);
  const ok = reasonList.length === 0;
  return {
    ok,
    status: ok ? 'gate_ok' : 'gate_failed',
    reasons: reasonList,
    metrics,
  };
}

export function deduplicateTestCases(
  rawCases: readonly AcceptanceTestCaseInput[],
  options?: { weakClueIds?: ReadonlySet<string> },
): DeduplicatedTestCasesResult {
  const rawFlags: RawValidationFlags = {
    forbiddenExecutionStatus: false,
    incompleteFourTupleOnDeterminable: false,
    nonDirectEvidenceOnDeterminable: false,
    pendingCategoryMarkedDeterminable: false,
    determinableWithMissingConditions: false,
  };

  let droppedBlankCount = 0;
  const dedupMap = new Map<string, AcceptanceTestCase>();

  rawCases.forEach((raw, idx) => {
    inspectRawCaseViolations(raw, rawFlags, options?.weakClueIds);
    if (isTestCaseBlank(raw)) {
      droppedBlankCount += 1;
      return;
    }
    const normalized = normalizeRawCase(raw, idx, options?.weakClueIds);
    const prev = dedupMap.get(normalized.dedupKey);
    if (prev) {
      dedupMap.set(normalized.dedupKey, mergeTwoCases(prev, normalized));
    } else {
      dedupMap.set(normalized.dedupKey, normalized);
    }
  });

  const cases = Array.from(dedupMap.values());
  const metrics = summarizeTestCases(cases, {
    rawCount: rawCases.length,
    droppedBlankCount,
  });
  const audit = evaluateAuditGate(cases, metrics, rawFlags, options?.weakClueIds);

  return {
    cases,
    metrics,
    audit,
  };
}

export function auditTestCases(
  cases: readonly AcceptanceTestCaseInput[],
  options?: { weakClueIds?: ReadonlySet<string> },
): TestCaseAuditResult {
  return deduplicateTestCases(cases, options).audit;
}

export function filterTestCases(
  cases: readonly AcceptanceTestCase[],
  filters: {
    determinability?: DeterminabilityState | 'all';
    category?: TestCaseCategory | 'all';
  },
): AcceptanceTestCase[] {
  const detFilter = filters.determinability ?? 'all';
  const catFilter = filters.category ?? 'all';
  return cases.filter(
    (c) =>
      (detFilter === 'all' || c.determinability === detFilter) &&
      (catFilter === 'all' || c.category === catFilter),
  );
}

/**
 * Projects evaluated test cases into opaque `ValidationCandidateItem[]` for
 * `POST /api/v1/agent/tasks/{task_id}/candidates` (`VALIDATION_HTTP.md §4`).
 * Contains zero raw text, quotes, file names, or local paths.
 */
export function toValidationCandidates(
  cases: readonly AcceptanceTestCase[],
  materials?: { oldDoc?: DocInput; newDoc?: DocInput },
): ValidationCandidateItem[] {
  const fallbackNewChunk = materials?.newDoc?.chunks[0];
  const fallbackOldChunk = materials?.oldDoc?.chunks[0];
  const fallbackNewRef =
    materials?.newDoc && fallbackNewChunk
      ? [{ doc_id: materials.newDoc.doc_id, chunk_id: fallbackNewChunk.chunk_id }]
      : [];
  const fallbackOldRef =
    materials?.oldDoc && fallbackOldChunk
      ? [{ doc_id: materials.oldDoc.doc_id, chunk_id: fallbackOldChunk.chunk_id }]
      : [];

  return cases.slice(0, MAX_VALIDATION_CASES).map((item, idx) => {
    const oldSeen = new Set<string>();
    const oldRefs: Array<{ doc_id: string; chunk_id: string }> = [];
    for (const r of item.directOldRefs) {
      if (!r.docId) continue;
      const key = `${r.docId}\0${r.id}`;
      if (oldSeen.has(key)) continue;
      oldSeen.add(key);
      oldRefs.push({ doc_id: r.docId, chunk_id: r.id });
      if (oldRefs.length >= MAX_CANDIDATE_REFS_PER_ROLE) break;
    }

    const mtgSeen = new Set<string>();
    const mtgRefs: Array<{ row: number; utterance_id: string }> = [];
    for (const r of item.directMeetingRefs) {
      if (typeof r.row !== 'number') continue;
      const key = `${r.row}\0${r.id}`;
      if (mtgSeen.has(key)) continue;
      mtgSeen.add(key);
      mtgRefs.push({ row: r.row, utterance_id: r.id });
      if (mtgRefs.length >= MAX_CANDIDATE_REFS_PER_ROLE) break;
    }

    const newSeen = new Set<string>();
    const newRefs: Array<{ doc_id: string; chunk_id: string }> = [];
    for (const r of item.directNewRefs) {
      if (!r.docId) continue;
      const key = `${r.docId}\0${r.id}`;
      if (newSeen.has(key)) continue;
      newSeen.add(key);
      newRefs.push({ doc_id: r.docId, chunk_id: r.id });
      if (newRefs.length >= MAX_CANDIDATE_REFS_PER_ROLE) break;
    }

    if (oldRefs.length === 0 && mtgRefs.length === 0 && newRefs.length === 0) {
      if (fallbackNewRef.length > 0) {
        newRefs.push(...fallbackNewRef);
      } else if (fallbackOldRef.length > 0) {
        oldRefs.push(...fallbackOldRef);
      }
    }

    const gapCodes = Array.from(
      new Set(item.gapCodes.filter((code) => GAP_CODE_RE.test(code))),
    ).slice(0, MAX_GAP_CODES_PER_CANDIDATE);

    const determinable =
      item.determinability === 'determinable' &&
      item.fourTupleComplete &&
      item.category !== 'pending' &&
      gapCodes.length === 0;

    return {
      slot: idx + 1,
      category: item.category,
      determinable,
      four_tuple_complete: item.fourTupleComplete,
      old_refs: oldRefs,
      meeting_refs: mtgRefs,
      new_refs: newRefs,
      gap_codes: gapCodes,
    };
  });
}

export interface BuildBenchmarkTestCasesInput extends ThreeWayCompareInput {
  readonly scenarios?: readonly BenchmarkScenarioSpec[];
  readonly extraCases?: readonly AcceptanceTestCaseInput[];
  readonly draftVersion?: DraftVersion;
}

export function buildBenchmarkTestCases(
  input: BuildBenchmarkTestCasesInput,
): TestCaseSuiteResult {
  const evidenceContext = prepareThreeWayEvidence(input);
  const scenarios = input.scenarios ?? BENCHMARK_SCENARIO_SPECS;
  // Default examples describe the expiry check, not a fixed point before it.
  // Preserve caller-specified trial times and never infer a deadline from a gap.
  const deadline = !input.scenarios && assessScenarioEvidence(evidenceContext, {
    orderType: 'seckill', paymentState: 'unpaid_confirmed', elapsedMinutes: 0,
    draftVersion: input.draftVersion,
  });
  const expiryMinute = deadline && deadline.determinable && deadline.thresholdSeconds !== null &&
    (deadline.op === 'gte' || deadline.op === 'gt')
    ? Math.ceil((deadline.thresholdSeconds + (deadline.op === 'gt' ? 1 : 0)) / 60)
    : null;
  const builtCases = scenarios.map((spec) => {
    const trial = spec.orderType === 'seckill' && expiryMinute !== null
      ? { ...spec, elapsedMinutes: expiryMinute }
      : spec;
    return buildSingleAcceptanceCase(evidenceContext, trial, input.draftVersion);
  });
  const allRaw: AcceptanceTestCaseInput[] = [
    ...builtCases,
    ...(input.extraCases ?? []),
  ];

  const deduped = deduplicateTestCases(allRaw, {
    weakClueIds: evidenceContext.weakClueIds,
  });

  return {
    cases: deduped.cases,
    metrics: deduped.metrics,
    audit: deduped.audit,
    evidenceContext,
    toCandidates: () =>
      toValidationCandidates(deduped.cases, {
        oldDoc: input.oldDoc,
        newDoc: input.newDoc,
      }),
  };
}
