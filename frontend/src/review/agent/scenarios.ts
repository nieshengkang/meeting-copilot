/**
 * D06-A three-column counterfactual scenario engine for Wave 29 Batch III (M29-FE-004).
 *
 * Pure TypeScript — zero network, zero LLM calls, zero dynamic execution.
 * Strictly implements `planning/ccr/CCR-036/RULES_DSL.md §3–§4`:
 * - `paid` ALWAYS takes priority -> `保留订单`.
 * - `payment_unknown` at/after threshold -> `无法判定` (NEVER `关闭订单`).
 * - `stock` orders preserve `stockTransition = '待确认'`.
 * - `strict` and `assumed` columns are ALWAYS separated; `assumed` is explicitly tagged.
 */

import {
  evaluateThreshold,
  type OrderType,
  type PaymentState,
  type RestrictedThresholdRule,
} from './evaluate';

export type DraftVersion = 'v3' | 'v4';
export type ActionLabel = '继续等待' | '关闭订单' | '保留订单' | '无法判定' | '需确认' | '不适用';
export type ComparisonLabel = '一致' | '冲突' | '缺条件' | '不适用';
export type StockTransitionLabel = '不适用' | '待确认';

export interface ScenarioInput {
  draft: DraftVersion;
  orderType: OrderType;
  paymentState: PaymentState;
  elapsedSeconds: number;
  assumeV3AllNewOrders?: boolean;
}

export interface ScenarioResult {
  strict: {
    meetingAction: ActionLabel;
    draftAction: ActionLabel;
    comparison: Exclude<ComparisonLabel, '不适用'>;
  };
  assumed: {
    enabled: boolean;
    hypothesis: 'assume_v3_applies_to_all_new_orders' | null;
    draftAction: ActionLabel;
    comparison: ComparisonLabel;
    taggedAssumed: true;
    thresholdSeconds: number | null;
    remainingSeconds: number | null;
  };
  stockTransition: StockTransitionLabel;
  missingConditions: string[];
  rulesEvaluated: {
    meetingThresholdSeconds: number | null;
    draftThresholdSeconds: number | null;
    meetingRemainingSeconds: number | null;
    draftRemainingSeconds: number | null;
  };
}

const SECKILL_RULE: RestrictedThresholdRule = {
  field: 'elapsed',
  op: 'gte',
  value: 15,
  unit: 'min',
  origin: 'order_created',
  scope: 'seckill',
};

const NORMAL_RULE: RestrictedThresholdRule = {
  field: 'elapsed',
  op: 'gte',
  value: 30,
  unit: 'min',
  origin: 'order_created',
  scope: 'normal',
};

const V3_ASSUMED_RULE: RestrictedThresholdRule = {
  field: 'elapsed',
  op: 'gte',
  value: 15,
  unit: 'min',
  origin: 'order_created',
};

function resolveTimedAction(rule: RestrictedThresholdRule, paymentState: PaymentState, elapsedSeconds: number): {
  action: ActionLabel;
  thresholdSeconds: number;
  remainingSeconds: number;
} {
  if (paymentState === 'paid') {
    const ev = evaluateThreshold(rule, elapsedSeconds);
    if (!ev.ok) throw new Error(`Rule evaluation failed: ${ev.code}`);
    return {
      action: '保留订单',
      thresholdSeconds: ev.thresholdSeconds,
      remainingSeconds: ev.remainingSeconds,
    };
  }
  const ev = evaluateThreshold(rule, elapsedSeconds);
  if (!ev.ok) throw new Error(`Rule evaluation failed: ${ev.code}`);
  if (paymentState === 'unpaid_confirmed') {
    return {
      action: ev.matched ? '关闭订单' : '继续等待',
      thresholdSeconds: ev.thresholdSeconds,
      remainingSeconds: ev.remainingSeconds,
    };
  }
  // `payment_unknown`: NEVER close order!
  return {
    action: ev.matched ? '无法判定' : '继续等待',
    thresholdSeconds: ev.thresholdSeconds,
    remainingSeconds: ev.remainingSeconds,
  };
}

export function evaluateScenario(input: ScenarioInput): ScenarioResult {
  const { draft, orderType, paymentState, elapsedSeconds, assumeV3AllNewOrders = false } = input;

  const missingConditions: string[] = [];
  if (draft === 'v3') {
    missingConditions.push('missing_scope_subject', 'missing_payment_check_step');
  }
  if (orderType === 'stock') {
    missingConditions.push('missing_stock_transition');
  }
  if (paymentState === 'payment_unknown') {
    missingConditions.push('missing_retry_rule');
  }

  const stockTransition: StockTransitionLabel = orderType === 'stock' ? '待确认' : '不适用';

  // Meeting side (24:58 + 25:14 + 25:47 with explicit synthetic premises)
  let meetingAction: ActionLabel;
  let meetingThresholdSeconds: number | null = null;
  let meetingRemainingSeconds: number | null = null;
  if (orderType === 'stock') {
    meetingAction = paymentState === 'paid' ? '保留订单' : '需确认';
  } else {
    const mtgRule = orderType === 'seckill' ? SECKILL_RULE : NORMAL_RULE;
    const mtgEval = resolveTimedAction(mtgRule, paymentState, elapsedSeconds);
    meetingAction = mtgEval.action;
    meetingThresholdSeconds = mtgEval.thresholdSeconds;
    meetingRemainingSeconds = mtgEval.remainingSeconds;
  }

  // Strict draft side
  let strictDraftAction: ActionLabel;
  let draftThresholdSeconds: number | null = null;
  let draftRemainingSeconds: number | null = null;
  if (paymentState === 'paid') {
    strictDraftAction = '保留订单';
    if (draft === 'v4' && orderType !== 'stock') {
      const r = orderType === 'seckill' ? SECKILL_RULE : NORMAL_RULE;
      const ev = evaluateThreshold(r, elapsedSeconds);
      if (ev.ok) {
        draftThresholdSeconds = ev.thresholdSeconds;
        draftRemainingSeconds = ev.remainingSeconds;
      }
    }
  } else if (draft === 'v3') {
    // v3 lacks explicit scope subject -> strict column refuses to extrapolate
    strictDraftAction = '需确认';
  } else if (orderType === 'stock') {
    strictDraftAction = '需确认';
  } else {
    const v4Rule = orderType === 'seckill' ? SECKILL_RULE : NORMAL_RULE;
    const v4Eval = resolveTimedAction(v4Rule, paymentState, elapsedSeconds);
    strictDraftAction = v4Eval.action;
    draftThresholdSeconds = v4Eval.thresholdSeconds;
    draftRemainingSeconds = v4Eval.remainingSeconds;
  }

  let strictComparison: Exclude<ComparisonLabel, '不适用'>;
  if (
    strictDraftAction === '需确认' ||
    meetingAction === '需确认' ||
    strictDraftAction === '无法判定' ||
    meetingAction === '无法判定'
  ) {
    strictComparison = '缺条件';
  } else if (strictDraftAction === meetingAction) {
    strictComparison = '一致';
  } else {
    strictComparison = '冲突';
  }

  // Explicit hypothesis column (strictly separated, never overwrites strict column metrics)
  const hypothesisApplies = assumeV3AllNewOrders && draft === 'v3' && orderType !== 'stock';
  let assumedDraftAction: ActionLabel = '不适用';
  let assumedComparison: ComparisonLabel = '不适用';
  let assumedThresholdSeconds: number | null = null;
  let assumedRemainingSeconds: number | null = null;
  if (hypothesisApplies) {
    const assumedEval = resolveTimedAction(V3_ASSUMED_RULE, paymentState, elapsedSeconds);
    assumedDraftAction = assumedEval.action;
    assumedThresholdSeconds = assumedEval.thresholdSeconds;
    assumedRemainingSeconds = assumedEval.remainingSeconds;
    if (paymentState === 'paid') {
      assumedComparison = '一致';
    } else if (paymentState === 'unpaid_confirmed') {
      assumedComparison = assumedDraftAction === meetingAction ? '一致' : '冲突';
    } else {
      assumedComparison =
        assumedDraftAction === '无法判定' || meetingAction === '无法判定' ? '缺条件' : '一致';
    }
  }

  return {
    strict: {
      meetingAction,
      draftAction: strictDraftAction,
      comparison: strictComparison,
    },
    assumed: {
      enabled: hypothesisApplies,
      hypothesis: hypothesisApplies ? 'assume_v3_applies_to_all_new_orders' : null,
      draftAction: assumedDraftAction,
      comparison: assumedComparison,
      taggedAssumed: true,
      thresholdSeconds: assumedThresholdSeconds,
      remainingSeconds: assumedRemainingSeconds,
    },
    stockTransition,
    missingConditions,
    rulesEvaluated: {
      meetingThresholdSeconds,
      draftThresholdSeconds,
      meetingRemainingSeconds,
      draftRemainingSeconds,
    },
  };
}

export const MATRIX_DRAFTS: readonly DraftVersion[] = ['v3', 'v4'];
export const MATRIX_ORDER_TYPES: readonly OrderType[] = ['normal', 'seckill', 'stock'];
export const MATRIX_PAYMENT_STATES: readonly PaymentState[] = ['unpaid_confirmed', 'paid', 'payment_unknown'];
export const MATRIX_MINUTES: readonly number[] = [0, 14, 15, 18, 29, 30, 35];

export interface MatrixCellResult {
  cellId: string;
  input: ScenarioInput;
  result: ScenarioResult;
}

export function runMatrix126(): MatrixCellResult[] {
  const cells: MatrixCellResult[] = [];
  let seq = 0;
  for (const draft of MATRIX_DRAFTS) {
    for (const orderType of MATRIX_ORDER_TYPES) {
      for (const paymentState of MATRIX_PAYMENT_STATES) {
        for (const mins of MATRIX_MINUTES) {
          seq += 1;
          const cellId = `CF-${String(seq).padStart(3, '0')}`;
          const input: ScenarioInput = {
            draft,
            orderType,
            paymentState,
            elapsedSeconds: mins * 60,
            assumeV3AllNewOrders: draft === 'v3' && orderType !== 'stock',
          };
          cells.push({
            cellId,
            input,
            result: evaluateScenario(input),
          });
        }
      }
    }
  }
  return cells;
}
