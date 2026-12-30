/**
 * Read-only bidirectional link helpers between acceptance checks (`Checks.tsx`),
 * counterfactual simulation (`CounterExample.tsx`), and ephemeral agenda drafts (`AgendaDraft.ts`).
 *
 * Wave 31 Batch III (`M31-FE-002`):
 * - Pure in-memory immutable helpers: zero persistence, zero network calls, zero DOM access.
 * - Keeps `CounterExample.tsx` and `AgendaDraft.ts` completely untouched and read-only.
 * - Never emits execution-claim labels.
 */

import type { OrderType, PaymentState } from '../review/agent/evaluate';
import type { DraftVersion } from '../review/agent/scenarios';
import type { AcceptanceTestCase } from '../review/agent/testCases';
import {
  addAgendaQuestion,
  clearAgendaDraft,
  createAgendaDraftState,
  formatAgendaText,
  removeAgendaQuestion,
  type AddAgendaResult,
  type AgendaDraftItem,
  type AgendaDraftState,
} from './AgendaDraft';

export type { AddAgendaResult, AgendaDraftItem, AgendaDraftState };

export interface TrialJumpHandle {
  readonly handleId: string;
  readonly caseId: string;
  readonly snapshotKey: string;
  readonly draftVersion: DraftVersion;
  readonly sourceRevision?: string | number;
  readonly orderType: OrderType;
  readonly paymentState: PaymentState;
  readonly elapsedMinutes: number;
  readonly active: boolean;
  readonly invalidatedReason: string | null;
  readonly createdAtSeq: number;
}

export interface TrialLinkContext {
  readonly snapshotKey: string;
  readonly draftVersion: DraftVersion;
  readonly sourceRevision?: string | number;
  readonly sourcesWithdrawn?: boolean;
}

export interface CreateTrialJumpHandleInput {
  readonly testCase: AcceptanceTestCase;
  readonly snapshotKey: string;
  readonly draftVersion?: DraftVersion;
  readonly sourceRevision?: string | number;
  readonly orderType?: OrderType;
  readonly paymentState?: PaymentState;
  readonly elapsedMinutes?: number;
  readonly createdAtSeq?: number;
}

export interface CounterExampleInitialProps {
  readonly snapshotKey: string;
  readonly initialDraft: DraftVersion;
  readonly initialOrderType: OrderType;
  readonly initialPaymentState: PaymentState;
  readonly initialMinutes: number;
}

export interface EphemeralAgendaAddOutcome {
  readonly state: AgendaDraftState;
  readonly item: AgendaDraftItem;
  readonly addResult: AddAgendaResult;
}

let nextHandleSeq = 1;

function normalizeSnapshotKey(raw: string): string {
  const trimmed = raw.trim();
  return trimmed.length > 0 ? trimmed : 'default';
}

function normalizeElapsedMinutes(raw: number): number {
  if (!Number.isFinite(raw)) return 0;
  return Math.max(0, Math.round(raw));
}

/**
 * Creates an immutable, read-only `TrialJumpHandle` anchored to the active
 * snapshot, draft version, and order scenario coordinates.
 */
export function createTrialJumpHandle(
  input: CreateTrialJumpHandleInput,
): TrialJumpHandle {
  const seq =
    typeof input.createdAtSeq === 'number' &&
    Number.isSafeInteger(input.createdAtSeq) &&
    input.createdAtSeq > 0
      ? input.createdAtSeq
      : nextHandleSeq++;

  const snapshotKey = normalizeSnapshotKey(input.snapshotKey);
  const draftVersion = input.draftVersion ?? input.testCase.trialContext.draftVersion;
  const orderType = input.orderType ?? input.testCase.trialContext.orderType;
  const paymentState = input.paymentState ?? input.testCase.trialContext.paymentState;
  const elapsedMinutes = normalizeElapsedMinutes(
    input.elapsedMinutes ?? input.testCase.trialContext.elapsedMinutes,
  );
  const handleId = `trial-${snapshotKey}-${draftVersion}-${input.testCase.id}-${seq}`;

  return Object.freeze({
    handleId,
    caseId: input.testCase.id,
    snapshotKey,
    draftVersion,
    ...(input.sourceRevision !== undefined ? { sourceRevision: input.sourceRevision } : {}),
    orderType,
    paymentState,
    elapsedMinutes,
    active: true,
    invalidatedReason: null,
    createdAtSeq: seq,
  });
}

/**
 * Returns an invalidated immutable copy of a `TrialJumpHandle` without mutating the input.
 */
export function invalidateTrialJumpHandle(
  handle: TrialJumpHandle,
  reason: string,
): TrialJumpHandle {
  const normalizedReason = reason.trim() || 'context_invalidated';
  if (!handle.active && handle.invalidatedReason) {
    return handle;
  }
  return Object.freeze({
    ...handle,
    active: false,
    invalidatedReason: normalizedReason,
  });
}

/**
 * Returns an explicit human-readable invalidation reason when context shifts
 * (e.g. `v3 -> v4` switch, `snapshotKey` change, `sourceRevision` change, or source withdrawal),
 * or `null` when links remain valid.
 */
export function describeTrialLinkInvalidationReason(
  prevContext: TrialLinkContext,
  nextContext: TrialLinkContext,
): string | null {
  const prevWithdrawn = Boolean(prevContext.sourcesWithdrawn);
  const nextWithdrawn = Boolean(nextContext.sourcesWithdrawn);

  if (nextWithdrawn && !prevWithdrawn) {
    return '来源材料已撤回，旧下钻已关闭且反例回跳句柄已废止。';
  }
  if (prevWithdrawn && !nextWithdrawn) {
    return '来源材料状态已变更，旧下钻已关闭并重置联动句柄。';
  }
  if (prevContext.draftVersion !== nextContext.draftVersion) {
    return `需求稿版本已切换（${prevContext.draftVersion} -> ${nextContext.draftVersion}），旧下钻已关闭且旧句柄已废止。`;
  }
  if (
    normalizeSnapshotKey(prevContext.snapshotKey) !==
    normalizeSnapshotKey(nextContext.snapshotKey)
  ) {
    return '快照标识已变更，旧下钻已关闭且旧句柄已废止。';
  }
  if (prevContext.sourceRevision !== nextContext.sourceRevision) {
    return '来源版本修订已更新，旧下钻已关闭且旧句柄已废止。';
  }
  return null;
}

/**
 * Detects whether active drilldowns and `TrialJumpHandle` links must immediately invalidate.
 */
export function shouldInvalidateTrialLinks(
  prevContext: TrialLinkContext,
  nextContext: TrialLinkContext,
): boolean {
  return describeTrialLinkInvalidationReason(prevContext, nextContext) !== null;
}

/**
 * Verifies whether a `TrialJumpHandle` is currently active and matches the given context.
 */
export function isTrialJumpHandleUsable(
  handle: TrialJumpHandle | null | undefined,
  context?: TrialLinkContext,
): handle is TrialJumpHandle {
  if (!handle || !handle.active || handle.invalidatedReason !== null) {
    return false;
  }
  if (!context) {
    return true;
  }
  if (context.sourcesWithdrawn === true) {
    return false;
  }
  if (handle.snapshotKey !== normalizeSnapshotKey(context.snapshotKey)) {
    return false;
  }
  if (handle.draftVersion !== context.draftVersion) {
    return false;
  }
  if (
    (handle.sourceRevision !== undefined || context.sourceRevision !== undefined) &&
    handle.sourceRevision !== context.sourceRevision
  ) {
    return false;
  }
  return true;
}

/**
 * Projects an active `TrialJumpHandle` into read-only initial props for `<CounterExample />`.
 * Returns `null` if the handle has already been invalidated.
 */
export function toCounterExampleInitialProps(
  handle: TrialJumpHandle | null | undefined,
): CounterExampleInitialProps | null {
  if (!isTrialJumpHandleUsable(handle)) {
    return null;
  }
  return Object.freeze({
    snapshotKey: handle.snapshotKey,
    initialDraft: handle.draftVersion,
    initialOrderType: handle.orderType,
    initialPaymentState: handle.paymentState,
    initialMinutes: handle.elapsedMinutes,
  });
}

function resolveAgendaCategory(
  testCase: AcceptanceTestCase,
  orderType: OrderType,
  paymentState: PaymentState,
): AgendaDraftItem['category'] {
  const gaps = new Set(testCase.gapCodes);
  if (gaps.has('missing_stock_transition') || orderType === 'stock') {
    return 'stock_transition';
  }
  if (gaps.has('missing_retry_rule') || paymentState === 'payment_unknown') {
    return 'retry_rule';
  }
  if (gaps.has('missing_payment_check_step')) {
    return 'payment_check';
  }
  if (gaps.has('missing_scope_subject') || gaps.has('ambiguous_scope')) {
    return 'scope';
  }
  if (gaps.has('opposite_polarity_conflict')) {
    return 'hypothesis_conflict';
  }
  if (
    testCase.category === 'boundary' ||
    gaps.has('missing_comparator') ||
    gaps.has('missing_timer_origin')
  ) {
    return 'boundary';
  }
  return 'confirmation';
}

/**
 * Builds an immutable `AgendaDraftItem` from an `AcceptanceTestCase` and optional `TrialJumpHandle`.
 */
export function buildAgendaItemFromCheckCase(
  testCase: AcceptanceTestCase,
  handle?: TrialJumpHandle,
): AgendaDraftItem {
  const draft = handle?.draftVersion ?? testCase.trialContext.draftVersion;
  const orderType = handle?.orderType ?? testCase.trialContext.orderType;
  const paymentState = handle?.paymentState ?? testCase.trialContext.paymentState;
  const elapsedMinutes = normalizeElapsedMinutes(
    handle?.elapsedMinutes ?? testCase.trialContext.elapsedMinutes,
  );
  const category = resolveAgendaCategory(testCase, orderType, paymentState);

  let question: string;
  if (testCase.determinability === 'pending_supplement' && testCase.missingConditions.length > 0) {
    const missingSummary = testCase.missingConditions
      .map((cond) =>
        cond.requiredItems.length > 0
          ? `${cond.label}（${cond.requiredItems.join('、')}）`
          : cond.label,
      )
      .join('；');
    question = `请确认「${testCase.title}」的待补条件：${missingSummary}`;
  } else {
    question = `请核实「${testCase.title}」：${testCase.action} -> 预期「${testCase.expected}」`;
  }

  const reason =
    testCase.determinability === 'pending_supplement'
      ? `核查状态：待补（${testCase.executionStatusLabel}）；缺口：${
          testCase.gapCodes.join(', ') || 'pending_supplement'
        }`
      : `核查状态：可判定（${testCase.executionStatusLabel}）；直接出处 ${testCase.mergedEvidenceRefs.length} 条`;

  return Object.freeze({
    key: `check-${testCase.id}-${draft}-${orderType}-${paymentState}-${elapsedMinutes}m`,
    question,
    draft,
    orderType,
    paymentState,
    elapsedMinutes,
    reason,
    category,
  });
}

export function createEphemeralAgendaDraft(snapshotKey = ''): AgendaDraftState {
  return createAgendaDraftState(normalizeSnapshotKey(snapshotKey));
}

export function addCheckCaseToAgendaDraft(
  state: AgendaDraftState,
  testCase: AcceptanceTestCase,
  handle?: TrialJumpHandle,
): EphemeralAgendaAddOutcome {
  const item = buildAgendaItemFromCheckCase(testCase, handle);
  const addResult = addAgendaQuestion(state, item);
  return {
    state: addResult.state,
    item,
    addResult,
  };
}

export function removeCheckCaseFromAgendaDraft(
  state: AgendaDraftState,
  key: string,
): AgendaDraftState {
  return removeAgendaQuestion(state, key);
}

export function resetEphemeralAgendaDraft(
  state: AgendaDraftState,
  nextSnapshotKey?: string,
): AgendaDraftState {
  return clearAgendaDraft(
    state,
    nextSnapshotKey !== undefined ? normalizeSnapshotKey(nextSnapshotKey) : undefined,
  );
}

export function formatEphemeralAgendaDraft(state: AgendaDraftState): string {
  return formatAgendaText(state);
}
