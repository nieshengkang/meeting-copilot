/**
 * Pure immutable ephemeral agenda draft helpers for Wave 29 Batch IV (M29-FE-005).
 *
 * Guarantees (`W29-08-04`):
 * - Zero network requests (`fetch` / WebSocket).
 * - Zero persistence (`localStorage` / `sessionStorage` / `indexedDB`).
 * - Zero `meetingStore` imports.
 * - Deduplicates by both normalized `key` AND normalized `question` text.
 */

import type { OrderType, PaymentState } from '../review/agent/evaluate';
import type { DraftVersion, ScenarioInput, ScenarioResult } from '../review/agent/scenarios';

export interface AgendaDraftItem {
  readonly key: string;
  readonly question: string;
  readonly draft: DraftVersion;
  readonly orderType: OrderType;
  readonly paymentState: PaymentState;
  readonly elapsedMinutes: number;
  readonly reason: string;
  readonly category: 'scope' | 'payment_check' | 'stock_transition' | 'retry_rule' | 'boundary' | 'hypothesis_conflict' | 'confirmation';
}

export interface AgendaDraftState {
  readonly snapshotKey: string;
  readonly items: readonly AgendaDraftItem[];
  readonly lastAction: 'idle' | 'added' | 'duplicate' | 'removed' | 'cleared';
  readonly lastDuplicateKey: string | null;
}

export interface AddAgendaResult {
  readonly state: AgendaDraftState;
  readonly added: boolean;
  readonly reason: 'added' | 'duplicate' | 'invalid';
}

export interface DistinguishingQuestion {
  readonly key: string;
  readonly question: string;
  readonly reason: string;
  readonly category: AgendaDraftItem['category'];
}

export function normalizeAgendaText(raw: string): string {
  return raw.trim().replace(/\s+/g, ' ').toLowerCase();
}

export function createAgendaDraftState(snapshotKey = ''): AgendaDraftState {
  return {
    snapshotKey,
    items: [],
    lastAction: 'idle',
    lastDuplicateKey: null,
  };
}

export function addAgendaQuestion(
  state: AgendaDraftState,
  item: AgendaDraftItem,
): AddAgendaResult {
  const normKey = normalizeAgendaText(item.key);
  const normQuestion = normalizeAgendaText(item.question);
  if (!normKey || !normQuestion) {
    return {
      state,
      added: false,
      reason: 'invalid',
    };
  }

  const existing = state.items.find(
    (entry) =>
      normalizeAgendaText(entry.key) === normKey ||
      normalizeAgendaText(entry.question) === normQuestion,
  );
  if (existing) {
    return {
      state: {
        ...state,
        lastAction: 'duplicate',
        lastDuplicateKey: existing.key,
      },
      added: false,
      reason: 'duplicate',
    };
  }

  const nextItem: AgendaDraftItem = {
    ...item,
    key: item.key.trim(),
    question: item.question.trim(),
    reason: item.reason.trim(),
  };

  return {
    state: {
      ...state,
      items: [...state.items, nextItem],
      lastAction: 'added',
      lastDuplicateKey: null,
    },
    added: true,
    reason: 'added',
  };
}

export function removeAgendaQuestion(
  state: AgendaDraftState,
  key: string,
): AgendaDraftState {
  const normKey = normalizeAgendaText(key);
  const nextItems = state.items.filter(
    (entry) => normalizeAgendaText(entry.key) !== normKey,
  );
  if (nextItems.length === state.items.length) {
    return state;
  }
  return {
    ...state,
    items: nextItems,
    lastAction: 'removed',
    lastDuplicateKey: null,
  };
}

export function clearAgendaDraft(
  state: AgendaDraftState,
  nextSnapshotKey?: string,
): AgendaDraftState {
  return {
    snapshotKey: nextSnapshotKey ?? state.snapshotKey,
    items: [],
    lastAction: 'cleared',
    lastDuplicateKey: null,
  };
}

const ORDER_LABELS: Record<OrderType, string> = {
  normal: '普通订单',
  seckill: '秒杀订单',
  stock: '存量订单',
};

const PAYMENT_LABELS: Record<PaymentState, string> = {
  unpaid_confirmed: '确认未付',
  paid: '已支付',
  payment_unknown: '支付态未知',
};

export function formatAgendaText(state: AgendaDraftState): string {
  if (state.items.length === 0) {
    return '临时追问提纲为空。';
  }
  return state.items
    .map(
      (item, index) =>
        `${index + 1}. ${item.question}（${item.draft} / ${ORDER_LABELS[item.orderType]} / ${PAYMENT_LABELS[item.paymentState]} / ${item.elapsedMinutes} 分钟）`,
    )
    .join('\n');
}

export function getDistinguishingQuestion(
  input: ScenarioInput,
  result: ScenarioResult,
): DistinguishingQuestion {
  if (result.stockTransition === '待确认' || input.orderType === 'stock') {
    return {
      key: 'stock-transition-rule',
      question: '上线前已创建的存量未付订单，是否沿用旧版时限过渡，还是按新稿统一切换？',
      reason: '当前订单类型为存量订单，材料未明确新旧规则切换时的存量过渡策略。',
      category: 'stock_transition',
    };
  }

  if (input.paymentState === 'payment_unknown') {
    return {
      key: 'payment-unknown-retry',
      question: '支付结果未知且达到超时阈值时，应等待几分钟后重试查单，重试耗尽后如何兜底？',
      reason: '支付态未知禁止直接关单，但现有材料缺少查单重试间隔与兜底策略。',
      category: 'retry_rule',
    };
  }

  if (result.assumed.enabled && result.assumed.comparison === '冲突') {
    return {
      key: 'v3-scope-hypothesis-conflict',
      question: 'v3 条款中的 15 分钟关单时限是否仅限秒杀订单？普通订单是否明确保留 30 分钟？',
      reason: '在显式假设 v3 适用全部新订单时，当前场景与会议口径（普通 30 分钟）产生冲突。',
      category: 'hypothesis_conflict',
    };
  }

  if (input.draft === 'v3' && input.paymentState === 'unpaid_confirmed') {
    return {
      key: 'v3-missing-scope-and-check',
      question: '请确认新稿是否补充「订单对象限定」以及「关单前先查支付结果」两项前提？',
      reason: 'v3 严格模式下缺少对象限定（missing_scope_subject）与查单步骤（missing_payment_check_step）。',
      category: 'scope',
    };
  }

  if (
    input.elapsedSeconds === 900 ||
    input.elapsedSeconds === 1800
  ) {
    const mins = Math.round(input.elapsedSeconds / 60);
    return {
      key: `boundary-exact-${mins}m`,
      question: `正好达到 ${mins} 分钟（${input.elapsedSeconds} 秒）整点时，应判定为「到期触发」还是「继续等待」？`,
      reason: '当前处于关键整点阈值边界，建议在需求稿中显式确认比较符（>= 或 >）。',
      category: 'boundary',
    };
  }

  if (input.paymentState === 'paid') {
    return {
      key: 'paid-priority-confirmation',
      question: '同秒并发到达「超时事件」与「支付成功回执」时，是否确认以保留订单为绝对优先？',
      reason: '当前场景按已付优先保护保留订单，建议固化并发竞态下的仲裁优先级。',
      category: 'confirmation',
    };
  }

  return {
    key: `confirm-${input.draft}-${input.orderType}-${input.paymentState}`,
    question: `${input.draft} 下${ORDER_LABELS[input.orderType]}（${PAYMENT_LABELS[input.paymentState]}）的计时起点是否确认为下单创建时间？`,
    reason: '当前严格结果一致，建议在评审收口前再确认一次计时起点与异常兜底。',
    category: 'confirmation',
  };
}
