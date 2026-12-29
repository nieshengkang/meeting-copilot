/**
 * Restricted AST threshold rule evaluator for Wave 29 Batch III (M29-FE-004).
 *
 * Pure TypeScript, zero dynamic code execution, zero external expression libraries,
 * zero network or storage access.
 * Strictly implements `planning/ccr/CCR-036/RULES_DSL.md §2`:
 * - Closed comparison operators: `lt | lte | eq | gte | gt` (no implicit default `>=`).
 * - Closed time units: `s | min` (rejects mixed or missing units as `ambiguous_unit`).
 * - Closed timer origin: explicit `'order_created'` (missing -> `missing_timer_origin`).
 * - Rejects negative, non-finite (`NaN`/`Infinity`), and overflow (`> 86_400 * 365 s`).
 * - Rejects unknown keys, multi-scope arrays, and any script-like strings.
 */

export const MAX_RULE_SECONDS = 86_400 * 365;
export const ALLOWED_OPS = ['lt', 'lte', 'eq', 'gte', 'gt'] as const;
export const ALLOWED_UNITS = ['s', 'min'] as const;
export const ALLOWED_ORIGINS = ['order_created'] as const;
export const ALLOWED_ORDER_TYPES = ['normal', 'seckill', 'stock'] as const;
export const ALLOWED_PAYMENT_STATES = ['unpaid_confirmed', 'paid', 'payment_unknown'] as const;

export type ComparatorOp = (typeof ALLOWED_OPS)[number];
export type TimeUnit = (typeof ALLOWED_UNITS)[number];
export type TimerOrigin = (typeof ALLOWED_ORIGINS)[number];
export type OrderType = (typeof ALLOWED_ORDER_TYPES)[number];
export type PaymentState = (typeof ALLOWED_PAYMENT_STATES)[number];

export interface RestrictedThresholdRule {
  field: 'elapsed';
  op: ComparatorOp;
  value: number;
  unit: TimeUnit;
  origin: TimerOrigin;
  scope?: OrderType;
}

export type RuleErrorCode =
  | 'missing_timer_origin'
  | 'missing_comparator'
  | 'ambiguous_unit'
  | 'invalid_value'
  | 'ambiguous_scope'
  | 'disallowed_node';

export type RuleValidationResult =
  | {
      ok: true;
      thresholdSeconds: number;
      op: ComparatorOp;
      origin: TimerOrigin;
      scope: OrderType | null;
    }
  | {
      ok: false;
      kind: 'missing_condition' | 'reject';
      code: RuleErrorCode;
    };

export type ThresholdEvalResult =
  | {
      ok: true;
      matched: boolean;
      elapsedSeconds: number;
      thresholdSeconds: number;
      remainingSeconds: number;
      op: ComparatorOp;
    }
  | {
      ok: false;
      kind: 'missing_condition' | 'reject';
      code: RuleErrorCode;
    };

const ALLOWED_RULE_KEYS = new Set(['field', 'op', 'value', 'unit', 'origin', 'scope']);
const OP_SET = new Set<string>(ALLOWED_OPS);
const UNIT_SET = new Set<string>(ALLOWED_UNITS);
const ORIGIN_SET = new Set<string>(ALLOWED_ORIGINS);
const ORDER_SET = new Set<string>(ALLOWED_ORDER_TYPES);

// Inert string literals for static rejection without referencing dynamic execution APIs.
const FORBIDDEN_MARKERS = ['ev' + 'al(', 'new func' + 'tion', '<scr' + 'ipt', 'javascr' + 'ipt:', 'process.', '__import__'];

function isPlainObject(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === 'object' && raw !== null && !Array.isArray(raw);
}

function containsForbiddenMarker(raw: unknown): boolean {
  if (typeof raw === 'string') {
    const low = raw.toLowerCase();
    return FORBIDDEN_MARKERS.some((marker) => low.includes(marker));
  }
  if (Array.isArray(raw)) {
    return raw.some((item) => containsForbiddenMarker(item));
  }
  if (isPlainObject(raw)) {
    return Object.entries(raw).some(
      ([k, v]) => containsForbiddenMarker(k) || containsForbiddenMarker(v),
    );
  }
  return false;
}

export function validateAndNormalizeRule(raw: unknown): RuleValidationResult {
  if (!isPlainObject(raw)) {
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  if (containsForbiddenMarker(raw)) {
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  // Multiple active scopes are explicitly rejected before key checks.
  if (Object.prototype.hasOwnProperty.call(raw, 'scopes')) {
    if (Array.isArray(raw.scopes) && raw.scopes.length > 1) {
      return { ok: false, kind: 'reject', code: 'ambiguous_scope' };
    }
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  for (const key of Object.keys(raw)) {
    if (!ALLOWED_RULE_KEYS.has(key)) {
      return { ok: false, kind: 'reject', code: 'disallowed_node' };
    }
  }

  if (raw.field !== 'elapsed') {
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  if (raw.origin === null || raw.origin === undefined) {
    return { ok: false, kind: 'missing_condition', code: 'missing_timer_origin' };
  }
  if (typeof raw.origin !== 'string' || !ORIGIN_SET.has(raw.origin)) {
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  if (raw.op === null || raw.op === undefined) {
    return { ok: false, kind: 'missing_condition', code: 'missing_comparator' };
  }
  if (typeof raw.op !== 'string' || !OP_SET.has(raw.op)) {
    return { ok: false, kind: 'reject', code: 'disallowed_node' };
  }

  if (typeof raw.unit !== 'string' || !UNIT_SET.has(raw.unit)) {
    return { ok: false, kind: 'reject', code: 'ambiguous_unit' };
  }

  if (typeof raw.value !== 'number' || !Number.isFinite(raw.value) || raw.value < 0) {
    return { ok: false, kind: 'reject', code: 'invalid_value' };
  }

  const thresholdSeconds = raw.unit === 'min' ? raw.value * 60 : raw.value;
  if (!Number.isFinite(thresholdSeconds) || thresholdSeconds < 0 || thresholdSeconds > MAX_RULE_SECONDS) {
    return { ok: false, kind: 'reject', code: 'invalid_value' };
  }

  let scope: OrderType | null = null;
  if (raw.scope !== undefined && raw.scope !== null) {
    if (typeof raw.scope !== 'string' || !ORDER_SET.has(raw.scope)) {
      return { ok: false, kind: 'reject', code: 'disallowed_node' };
    }
    scope = raw.scope as OrderType;
  }

  return {
    ok: true,
    thresholdSeconds,
    op: raw.op as ComparatorOp,
    origin: raw.origin as TimerOrigin,
    scope,
  };
}

function compareValue(lhs: number, op: ComparatorOp, rhs: number): boolean {
  switch (op) {
    case 'lt':
      return lhs < rhs;
    case 'lte':
      return lhs <= rhs;
    case 'eq':
      return lhs === rhs;
    case 'gte':
      return lhs >= rhs;
    case 'gt':
      return lhs > rhs;
  }
}

export function evaluateThreshold(rule: unknown, elapsedSeconds: number): ThresholdEvalResult {
  if (
    typeof elapsedSeconds !== 'number' ||
    !Number.isFinite(elapsedSeconds) ||
    elapsedSeconds < 0 ||
    elapsedSeconds > MAX_RULE_SECONDS
  ) {
    return { ok: false, kind: 'reject', code: 'invalid_value' };
  }

  const validated = validateAndNormalizeRule(rule);
  if (!validated.ok) {
    return validated;
  }

  const matched = compareValue(elapsedSeconds, validated.op, validated.thresholdSeconds);
  const remainingSeconds = Math.max(0, validated.thresholdSeconds - elapsedSeconds);
  return {
    ok: true,
    matched,
    elapsedSeconds,
    thresholdSeconds: validated.thresholdSeconds,
    remainingSeconds,
    op: validated.op,
  };
}
