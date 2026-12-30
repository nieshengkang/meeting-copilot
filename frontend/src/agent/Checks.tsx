/**
 * Acceptance criteria & four-tuple check panel for Wave 31 Batch III (`M31-FE-002`).
 *
 * Guarantees (`W31-05-01` .. `W31-05-04`):
 * - Displays determinability & category counts asserting filter sums equal `totalDedupCount`.
 * - Separately reports `determinableRate` (可判定率) and `fourTupleCompleteRate` (可判定四要素齐全率),
 *   raising an explicit alert when `suite?.audit.ok === false` (e.g. zero denominator / empty set).
 * - Interactive determinability & category filtering powered by `filterTestCases`.
 * - Fixed `未执行` (`TEST_EXECUTION_STATUS_LABEL`) badge on every item; never renders execution-pass wording.
 * - Expandable four-tuple drilldown (`precondition`, `action`, `expected`, `mergedEvidenceRefs`)
 *   with structured `missingConditions` / `gapCodes` for `pending_supplement` cases.
 * - Bidirectional counterfactual jump (`TrialJumpHandle`) & in-memory ephemeral agenda transfer
 *   delegating to `AgendaDraft.ts` without modifying `CounterExample.tsx` or `AgendaDraft.ts`.
 * - Immediate drilldown collapse, handle invalidation, and ephemeral draft reset on
 *   `draftVersion` switch (`v3 -> v4`), `snapshotKey` change, `sourceRevision` change, or `sourcesWithdrawn`.
 * - Zero persistence, zero network calls, zero Node/Electron imports.
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { OrderType, PaymentState } from '../review/agent/evaluate';
import type { DraftVersion } from '../review/agent/scenarios';
import {
  filterTestCases,
  TEST_EXECUTION_STATUS,
  TEST_EXECUTION_STATUS_LABEL,
  type AcceptanceTestCase,
  type AuditGateFailureReason,
  type DeterminabilityState,
  type TestCaseCategory,
  type TestCaseSuiteResult,
} from '../review/agent/testCases';
import type { DirectEvidenceRef, DirectEvidenceRole } from '../review/agent/testEvidence';
import {
  addCheckCaseToAgendaDraft,
  createEphemeralAgendaDraft,
  createTrialJumpHandle,
  describeTrialLinkInvalidationReason,
  formatEphemeralAgendaDraft,
  invalidateTrialJumpHandle,
  isTrialJumpHandleUsable,
  removeCheckCaseFromAgendaDraft,
  resetEphemeralAgendaDraft,
  type AgendaDraftItem,
  type AgendaDraftState,
  type TrialJumpHandle,
  type TrialLinkContext,
} from './trialLink';

export interface ChecksProps {
  suite: TestCaseSuiteResult | null;
  snapshotKey: string;
  draftVersion: DraftVersion;
  sourceRevision?: string | number;
  sourcesWithdrawn?: boolean;
  focusedCaseId?: string | null;
  focusNonce?: number;
  darkMode?: boolean;
  agendaDraft?: AgendaDraftState;
  onJumpToCounterExample?: (handle: TrialJumpHandle) => void;
  onAddAgendaItem?: (item: AgendaDraftItem, handle: TrialJumpHandle) => void;
  onRemoveAgendaItem?: (key: string) => void;
  onClearAgendaDraft?: () => void;
  onHandleInvalidated?: (reason: string) => void;
}

type DeterminabilityFilter = 'all' | DeterminabilityState;
type CategoryFilter = 'all' | TestCaseCategory;

// Keep a non-global RegExp for `.test()` so `lastIndex` never leaks across repeated checks / StrictMode.
const FORBIDDEN_EXECUTION_TEST_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;
const FORBIDDEN_EXECUTION_REPLACE_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/g;

function sanitizeDisplayText(raw: string): string {
  return raw.replace(FORBIDDEN_EXECUTION_REPLACE_RE, '[已拦截非法状态词]');
}

const CATEGORY_META: Record<TestCaseCategory, { label: string; badgeClassLight: string; badgeClassDark: string }> = {
  positive: {
    label: '正向',
    badgeClassLight: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-200',
    badgeClassDark: 'border-emerald-700 bg-emerald-950/60 text-emerald-200',
  },
  boundary: {
    label: '边界',
    badgeClassLight: 'border-sky-300 bg-sky-50 text-sky-800 dark:border-sky-700 dark:bg-sky-950/60 dark:text-sky-200',
    badgeClassDark: 'border-sky-700 bg-sky-950/60 text-sky-200',
  },
  exception: {
    label: '异常',
    badgeClassLight: 'border-violet-300 bg-violet-50 text-violet-800 dark:border-violet-700 dark:bg-violet-950/60 dark:text-violet-200',
    badgeClassDark: 'border-violet-700 bg-violet-950/60 text-violet-200',
  },
  pending: {
    label: '待补',
    badgeClassLight: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200',
    badgeClassDark: 'border-amber-700 bg-amber-950/60 text-amber-200',
  },
};

const ROLE_LABEL: Record<DirectEvidenceRole, string> = {
  old_doc: '旧稿',
  meeting: '主会',
  new_doc: '新稿',
};

const ORDER_TYPE_LABEL: Record<OrderType, string> = {
  normal: '普通订单',
  seckill: '本次秒杀订单',
  stock: '存量订单',
};

const PAYMENT_STATE_LABEL: Record<PaymentState, string> = {
  unpaid_confirmed: '确认未付',
  paid: '已支付',
  payment_unknown: '支付态未知',
};

const AUDIT_REASON_LABEL: Record<AuditGateFailureReason, string> = {
  empty_case_set: '空用例集合（empty_case_set）',
  all_blank_cases: '全部用例留白（all_blank_cases）',
  zero_total_denominator: '去重总分母为 0（zero_total_denominator）',
  zero_determinable_denominator: '可判定用例分母为 0（zero_determinable_denominator）',
  incomplete_four_tuple_on_determinable: '可判定用例四要素不完整（incomplete_four_tuple_on_determinable）',
  non_direct_evidence_in_determinable: '可判定用例含非直接证据（non_direct_evidence_in_determinable）',
  pending_category_marked_determinable: '待补分类被标为可判定（pending_category_marked_determinable）',
  determinable_with_missing_conditions: '可判定用例仍存在缺失条件（determinable_with_missing_conditions）',
  forbidden_execution_status: '包含禁止的执行态文本（forbidden_execution_status）',
  filter_sum_mismatch: '筛选合计与去重总数不一致（filter_sum_mismatch）',
};

function formatPercent(rate: number | null): string {
  if (rate === null || !Number.isFinite(rate)) {
    return '—（分母为 0）';
  }
  return `${(rate * 100).toFixed(1)}%`;
}

function formatEvidenceLocation(ref: DirectEvidenceRef): string {
  if (ref.role === 'meeting') {
    const rowLabel = typeof ref.row === 'number' ? `行 ${ref.row + 1}` : '会议行';
    return `${ref.timeLabel ? `${ref.timeLabel} · ` : ''}${rowLabel} · ${ref.id}`;
  }
  return `${ref.docId ?? 'doc'} · ${ref.headingPath ?? ref.id} · ${ref.id}`;
}

export const Checks: React.FC<ChecksProps> = ({
  suite,
  snapshotKey,
  draftVersion,
  sourceRevision,
  sourcesWithdrawn = false,
  focusedCaseId = null,
  focusNonce,
  darkMode = false,
  agendaDraft,
  onJumpToCounterExample,
  onAddAgendaItem,
  onRemoveAgendaItem,
  onClearAgendaDraft,
  onHandleInvalidated,
}) => {
  const [detFilter, setDetFilter] = useState<DeterminabilityFilter>('all');
  const [catFilter, setCatFilter] = useState<CategoryFilter>('all');
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(() =>
    !sourcesWithdrawn && focusedCaseId ? focusedCaseId : null,
  );
  const [latestHandle, setLatestHandle] = useState<TrialJumpHandle | null>(null);
  const [invalidationBanner, setInvalidationBanner] = useState<string | null>(() =>
    sourcesWithdrawn ? '来源材料已撤回，旧下钻已关闭且反例回跳句柄已废止。' : null,
  );
  const [internalAgendaDraft, setInternalAgendaDraft] = useState<AgendaDraftState>(() =>
    createEphemeralAgendaDraft(snapshotKey),
  );
  const [agendaNotice, setAgendaNotice] = useState<string | null>(null);

  const currentContext: TrialLinkContext = useMemo(
    () => ({
      snapshotKey,
      draftVersion,
      sourceRevision,
      sourcesWithdrawn,
    }),
    [snapshotKey, draftVersion, sourceRevision, sourcesWithdrawn],
  );

  const prevContextRef = useRef<TrialLinkContext>(currentContext);
  const prevFocusedCaseIdRef = useRef<string | null>(focusedCaseId);
  const prevFocusNonceRef = useRef<number | undefined>(focusNonce);
  const onHandleInvalidatedRef = useRef(onHandleInvalidated);

  useEffect(() => {
    onHandleInvalidatedRef.current = onHandleInvalidated;
  }, [onHandleInvalidated]);

  // Immediate invalidation on draftVersion switch (e.g. v3 -> v4), snapshotKey change,
  // sourceRevision change, or source withdrawal transitions.
  useEffect(() => {
    const prev = prevContextRef.current;
    const reason = describeTrialLinkInvalidationReason(prev, currentContext);
    let invalidatedNow = false;

    if (reason !== null) {
      invalidatedNow = true;
      prevContextRef.current = currentContext;
      setExpandedCaseId(null);
      setInvalidationBanner(reason);
      setLatestHandle((existing) =>
        existing ? invalidateTrialJumpHandle(existing, reason) : null,
      );
      setInternalAgendaDraft(createEphemeralAgendaDraft(snapshotKey));
      setAgendaNotice(null);
      onHandleInvalidatedRef.current?.(reason);
    } else if (sourcesWithdrawn) {
      setExpandedCaseId(null);
    }

    const focusChanged =
      prevFocusedCaseIdRef.current !== focusedCaseId ||
      prevFocusNonceRef.current !== focusNonce;
    if (focusChanged) {
      prevFocusedCaseIdRef.current = focusedCaseId;
      prevFocusNonceRef.current = focusNonce;
      if (!invalidatedNow && !sourcesWithdrawn && focusedCaseId) {
        setDetFilter('all');
        setCatFilter('all');
        setExpandedCaseId(focusedCaseId);
      } else if (!focusedCaseId && !invalidatedNow) {
        setExpandedCaseId(null);
      }
    }
  }, [currentContext, focusedCaseId, focusNonce, snapshotKey, sourcesWithdrawn]);

  const metrics = suite?.metrics ?? null;
  const allCases = suite?.cases ?? [];

  const liveCounts = useMemo(() => {
    const determinable = filterTestCases(allCases, { determinability: 'determinable' }).length;
    const pendingSupplement = filterTestCases(allCases, {
      determinability: 'pending_supplement',
    }).length;
    const positive = filterTestCases(allCases, { category: 'positive' }).length;
    const boundary = filterTestCases(allCases, { category: 'boundary' }).length;
    const exception = filterTestCases(allCases, { category: 'exception' }).length;
    const pending = filterTestCases(allCases, { category: 'pending' }).length;
    const detSum = determinable + pendingSupplement;
    const catSum = positive + boundary + exception + pending;
    const totalDedup = metrics?.totalDedupCount ?? allCases.length;
    const sumsMatch =
      (metrics?.filterTotalsMatch ?? true) &&
      detSum === totalDedup &&
      catSum === totalDedup &&
      (!metrics ||
        (metrics.byDeterminability.determinable === determinable &&
          metrics.byDeterminability.pending_supplement === pendingSupplement &&
          metrics.byCategory.positive === positive &&
          metrics.byCategory.boundary === boundary &&
          metrics.byCategory.exception === exception &&
          metrics.byCategory.pending === pending));

    return {
      determinable,
      pendingSupplement,
      positive,
      boundary,
      exception,
      pending,
      detSum,
      catSum,
      totalDedup,
      sumsMatch,
    };
  }, [allCases, metrics]);

  const filteredCases = useMemo(
    () =>
      filterTestCases(allCases, {
        determinability: detFilter,
        category: catFilter,
      }),
    [allCases, detFilter, catFilter],
  );

  const pendingInvalidationReason = describeTrialLinkInvalidationReason(
    prevContextRef.current,
    currentContext,
  );
  const effectiveExpandedCaseId =
    sourcesWithdrawn || pendingInvalidationReason !== null ? null : expandedCaseId;
  const effectiveInvalidationBanner = pendingInvalidationReason ?? invalidationBanner;
  const effectiveAgendaDraft = agendaDraft ?? internalAgendaDraft;
  const canRemoveAgenda = !agendaDraft || onRemoveAgendaItem !== undefined;
  const canClearAgenda = !agendaDraft || onClearAgendaDraft !== undefined;
  const handleUsable =
    !sourcesWithdrawn &&
    pendingInvalidationReason === null &&
    isTrialJumpHandleUsable(latestHandle, currentContext);

  const hasForbiddenStatusInCases = useMemo(
    () =>
      allCases.some(
        (tc) =>
          tc.executionStatus !== TEST_EXECUTION_STATUS ||
          tc.executionStatusLabel !== TEST_EXECUTION_STATUS_LABEL ||
          FORBIDDEN_EXECUTION_TEST_RE.test(tc.title) ||
          FORBIDDEN_EXECUTION_TEST_RE.test(tc.precondition) ||
          FORBIDDEN_EXECUTION_TEST_RE.test(tc.action) ||
          FORBIDDEN_EXECUTION_TEST_RE.test(tc.expected),
      ),
    [allCases],
  );

  const auditFailed =
    suite !== null && (!suite.audit.ok || !liveCounts.sumsMatch || hasForbiddenStatusInCases);

  const auditFailureReasons = useMemo(() => {
    const reasons = new Set<AuditGateFailureReason>(suite?.audit.reasons ?? []);
    if (!liveCounts.sumsMatch) {
      reasons.add('filter_sum_mismatch');
    }
    if (hasForbiddenStatusInCases) {
      reasons.add('forbidden_execution_status');
    }
    return Array.from(reasons);
  }, [suite, liveCounts.sumsMatch, hasForbiddenStatusInCases]);

  const handleToggleDrilldown = (caseId: string) => {
    if (sourcesWithdrawn) return;
    setExpandedCaseId((prev) => (prev === caseId ? null : caseId));
  };

  const handleJumpForCase = (tc: AcceptanceTestCase) => {
    if (sourcesWithdrawn || pendingInvalidationReason !== null) return;
    const handle = createTrialJumpHandle({
      testCase: tc,
      snapshotKey,
      draftVersion,
      sourceRevision,
    });
    if (!isTrialJumpHandleUsable(handle, currentContext)) {
      return;
    }
    setLatestHandle(handle);
    setInvalidationBanner(null);
    onJumpToCounterExample?.(handle);
  };

  const handleReuseCurrentHandle = () => {
    if (pendingInvalidationReason !== null || !isTrialJumpHandleUsable(latestHandle, currentContext)) {
      return;
    }
    onJumpToCounterExample?.(latestHandle);
  };

  const handleAddToAgenda = (tc: AcceptanceTestCase) => {
    if (sourcesWithdrawn || pendingInvalidationReason !== null) return;
    const handle = createTrialJumpHandle({
      testCase: tc,
      snapshotKey,
      draftVersion,
      sourceRevision,
    });
    const outcome = addCheckCaseToAgendaDraft(effectiveAgendaDraft, tc, handle);
    if (!agendaDraft) {
      setInternalAgendaDraft(outcome.state);
    }
    if (outcome.addResult.reason === 'duplicate') {
      setAgendaNotice('该核查追问已在临时提纲中，已自动去重。');
    } else if (outcome.addResult.added) {
      setAgendaNotice(`已转入临时追问提纲：${sanitizeDisplayText(tc.title)}`);
      onAddAgendaItem?.(outcome.item, handle);
    }
  };

  const handleRemoveAgenda = (key: string) => {
    if (!agendaDraft) {
      setInternalAgendaDraft((prev) => removeCheckCaseFromAgendaDraft(prev, key));
    }
    onRemoveAgendaItem?.(key);
    setAgendaNotice(null);
  };

  const handleClearAgenda = () => {
    if (!agendaDraft) {
      setInternalAgendaDraft((prev) => resetEphemeralAgendaDraft(prev, snapshotKey));
    }
    onClearAgendaDraft?.();
    setAgendaNotice(null);
  };

  const rootCls = darkMode
    ? 'bg-slate-950 text-slate-100 border-slate-700'
    : 'bg-white text-slate-900 border-slate-200 dark:bg-slate-950 dark:text-slate-100 dark:border-slate-700';

  const cardCls = darkMode
    ? 'bg-slate-900 border-slate-700 text-slate-100'
    : 'bg-slate-50 border-slate-200 text-slate-900 dark:bg-slate-900 dark:border-slate-700 dark:text-slate-100';

  const itemCardCls = darkMode
    ? 'bg-slate-900/90 border-slate-700 text-slate-100'
    : 'bg-white border-slate-200 text-slate-900 dark:bg-slate-900/90 dark:border-slate-700 dark:text-slate-100';

  const mutedCls = darkMode ? 'text-slate-400' : 'text-slate-600 dark:text-slate-400';

  const activeBtnCls = darkMode
    ? 'bg-indigo-600 text-white border-indigo-500'
    : 'bg-indigo-600 text-white border-indigo-600 dark:bg-indigo-600 dark:border-indigo-500';

  const inactiveBtnCls = darkMode
    ? 'bg-slate-800 text-slate-200 border-slate-600 hover:bg-slate-700'
    : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-100 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-600 dark:hover:bg-slate-700';

  const btnBaseCls =
    'rounded border px-2.5 py-1 text-xs font-medium transition focus:outline-none focus:ring-2 focus:ring-indigo-500 disabled:cursor-not-allowed disabled:opacity-50';

  return (
    <section
      aria-label="验收条件核查与反例联动"
      data-testid="w31-checks-panel"
      data-dark-mode={darkMode ? 'true' : 'false'}
      data-snapshot-key={snapshotKey}
      data-draft-version={draftVersion}
      data-sources-withdrawn={sourcesWithdrawn ? 'true' : 'false'}
      className={`rounded-lg border p-4 space-y-4 ${rootCls}`}
    >
      {/* Header */}
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-700">
        <div>
          <h2 className="text-sm font-semibold">验收核查用例与反例联动（只读内存计算）</h2>
          <p className={`text-xs ${mutedCls}`}>
            版本：<code>{draftVersion}</code> · 快照：<code>{snapshotKey}</code> · 所有用例固定标「
            {TEST_EXECUTION_STATUS_LABEL}」 · 零持久化与零网络调用
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            data-testid="checks-fixed-status-note"
            className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${
              darkMode
                ? 'border-slate-600 bg-slate-800 text-slate-200'
                : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
            }`}
          >
            统一状态：{TEST_EXECUTION_STATUS_LABEL}
          </span>
          {sourcesWithdrawn && (
            <span
              data-testid="checks-withdrawn-badge"
              className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-semibold ${
                darkMode
                  ? 'border-rose-700 bg-rose-950/70 text-rose-200'
                  : 'border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-700 dark:bg-rose-950/70 dark:text-rose-200'
              }`}
            >
              来源已撤回
            </span>
          )}
        </div>
      </header>

      {/* Explicit invalidation / withdrawal status banner (W31-05-03) */}
      {effectiveInvalidationBanner && (
        <div
          role="status"
          data-testid="checks-invalidation-banner"
          className={`rounded-md border px-3 py-2 text-xs font-medium ${
            darkMode
              ? 'border-amber-700 bg-amber-950/60 text-amber-200'
              : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200'
          }`}
        >
          {effectiveInvalidationBanner}
        </div>
      )}

      {/* Audit fail gate alert (W31-05-01 / zero-denominator / contradiction) */}
      {auditFailed && (
        <div
          role="alert"
          data-testid="checks-audit-fail-alert"
          className={`rounded-md border p-3 text-xs space-y-1.5 ${
            darkMode
              ? 'border-rose-700 bg-rose-950/60 text-rose-200'
              : 'border-rose-300 bg-rose-50 text-rose-900 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-200'
          }`}
        >
          <p className="font-semibold">
            审计门禁未通过（{suite?.audit.status ?? 'gate_failed'}）：当前用例集合不满足可判定或分母要求
          </p>
          <ul className="list-disc pl-4 space-y-0.5">
            {auditFailureReasons.map((reason) => (
              <li key={reason} data-audit-reason={reason}>
                {AUDIT_REASON_LABEL[reason] ?? reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Empty suite state */}
      {!suite ? (
        <div
          data-testid="checks-empty-state"
          className={`rounded-md border p-4 text-xs ${cardCls}`}
        >
          暂无验收用例套件，请先生成或载入三方证据对比结果。
        </div>
      ) : (
        <>
          {/* Summary metrics & dual rates (W31-05-01) */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            {/* Total & Determinability sum check */}
            <div className={`rounded-md border p-3 space-y-1 ${cardCls}`}>
              <div className={`text-[11px] font-medium ${mutedCls}`}>去重总数与可判定性统计</div>
              <div className="text-sm font-semibold">
                去重总数：<span data-testid="checks-total-dedup">{liveCounts.totalDedup}</span>
              </div>
              <div className="text-xs space-y-0.5">
                <div>
                  可判定：<strong data-testid="checks-count-determinable">{liveCounts.determinable}</strong> ·
                  待补：<strong data-testid="checks-count-pending_supplement">{liveCounts.pendingSupplement}</strong>
                </div>
                <div
                  data-testid="checks-sum-determinability"
                  className={liveCounts.sumsMatch ? mutedCls : 'font-semibold text-rose-600 dark:text-rose-300'}
                >
                  可判定性合计：{liveCounts.detSum} / {liveCounts.totalDedup}（
                  {liveCounts.detSum === liveCounts.totalDedup ? '与去重总数一致' : '合计异常'}）
                </div>
              </div>
            </div>

            {/* Category distribution & sum check */}
            <div className={`rounded-md border p-3 space-y-1 ${cardCls}`}>
              <div className={`text-[11px] font-medium ${mutedCls}`}>分类计数校验</div>
              <div className="text-xs grid grid-cols-2 gap-x-2 gap-y-0.5">
                <span>
                  正向：<strong data-testid="checks-count-positive">{liveCounts.positive}</strong>
                </span>
                <span>
                  边界：<strong data-testid="checks-count-boundary">{liveCounts.boundary}</strong>
                </span>
                <span>
                  异常：<strong data-testid="checks-count-exception">{liveCounts.exception}</strong>
                </span>
                <span>
                  待补：<strong data-testid="checks-count-pending">{liveCounts.pending}</strong>
                </span>
              </div>
              <div
                data-testid="checks-sum-category"
                className={`text-xs ${liveCounts.sumsMatch ? mutedCls : 'font-semibold text-rose-600 dark:text-rose-300'}`}
              >
                分类合计：{liveCounts.catSum} / {liveCounts.totalDedup}（
                {liveCounts.catSum === liveCounts.totalDedup ? '与去重总数一致' : '合计异常'}）
              </div>
            </div>

            {/* Rate 1: determinableRate */}
            <div
              data-testid="checks-metric-determinable-rate"
              className={`rounded-md border p-3 space-y-1 ${cardCls}`}
            >
              <div className="text-xs font-semibold">可判定率</div>
              <div className="text-base font-bold" data-testid="checks-determinable-rate-value">
                {formatPercent(metrics?.determinableRate ?? null)}
              </div>
              <div className={`text-[11px] ${mutedCls}`}>
                分子/分母：{metrics?.determinableCount ?? 0} / {liveCounts.totalDedup}（占去重总数）
              </div>
            </div>

            {/* Rate 2: fourTupleCompleteRate (strictly separate!) */}
            <div
              data-testid="checks-metric-four-tuple-rate"
              className={`rounded-md border p-3 space-y-1 ${cardCls}`}
            >
              <div className="text-xs font-semibold">可判定四要素齐全率</div>
              <div className="text-base font-bold" data-testid="checks-four-tuple-rate-value">
                {formatPercent(metrics?.fourTupleCompleteRate ?? null)}
              </div>
              <div className={`text-[11px] ${mutedCls}`}>
                分子/分母：{metrics?.completeFourTupleDeterminableCount ?? 0} /{' '}
                {metrics?.determinableCount ?? 0}（占可判定用例）
              </div>
            </div>
          </div>

          {/* Interactive Filters (W31-05-01) */}
          <div className={`rounded-md border p-3 space-y-2.5 ${cardCls}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold">筛选器（由 filterTestCases 实时计算）</span>
              <span data-testid="checks-filtered-count" className={`text-xs ${mutedCls}`}>
                当前显示 {filteredCases.length} / {liveCounts.totalDedup} 条
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-xs ${mutedCls}`}>可判定性：</span>
              <div role="group" aria-label="按可判定性筛选" className="flex flex-wrap gap-1.5">
                {(
                  [
                    { value: 'all', label: `全部 (${liveCounts.totalDedup})` },
                    { value: 'determinable', label: `可判定 (${liveCounts.determinable})` },
                    { value: 'pending_supplement', label: `待补 (${liveCounts.pendingSupplement})` },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    data-testid={`checks-filter-det-${opt.value}`}
                    aria-pressed={detFilter === opt.value}
                    onClick={() => setDetFilter(opt.value)}
                    className={`${btnBaseCls} ${
                      detFilter === opt.value ? activeBtnCls : inactiveBtnCls
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-xs ${mutedCls}`}>用例分类：</span>
              <div role="group" aria-label="按用例分类筛选" className="flex flex-wrap gap-1.5">
                {(
                  [
                    { value: 'all', label: `全部分类 (${liveCounts.totalDedup})` },
                    { value: 'positive', label: `正向 (${liveCounts.positive})` },
                    { value: 'boundary', label: `边界 (${liveCounts.boundary})` },
                    { value: 'exception', label: `异常 (${liveCounts.exception})` },
                    { value: 'pending', label: `待补 (${liveCounts.pending})` },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    data-testid={`checks-filter-cat-${opt.value}`}
                    aria-pressed={catFilter === opt.value}
                    onClick={() => setCatFilter(opt.value)}
                    className={`${btnBaseCls} ${
                      catFilter === opt.value ? activeBtnCls : inactiveBtnCls
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Active / Invalidated TrialJumpHandle status strip (W31-05-02 & W31-05-03) */}
          {latestHandle && (
            <div
              data-testid="checks-trial-link-status"
              data-handle-active={latestHandle.active && handleUsable ? 'true' : 'false'}
              data-handle-id={latestHandle.handleId}
              className={`rounded-md border p-3 text-xs flex flex-wrap items-center justify-between gap-2 ${cardCls}`}
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">反例联动句柄</span>
                  <code data-testid="checks-trial-handle-id">{latestHandle.handleId}</code>
                  <span
                    data-testid="checks-trial-handle-status"
                    className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold ${
                      latestHandle.active && handleUsable
                        ? darkMode
                          ? 'border-emerald-700 bg-emerald-950/60 text-emerald-200'
                          : 'border-emerald-300 bg-emerald-50 text-emerald-800'
                        : darkMode
                          ? 'border-rose-700 bg-rose-950/60 text-rose-200'
                          : 'border-rose-300 bg-rose-50 text-rose-800'
                    }`}
                  >
                    {latestHandle.active && handleUsable ? '有效句柄' : '已废止'}
                  </span>
                </div>
                <div data-testid="checks-trial-handle-payload" className={mutedCls}>
                  快照：{latestHandle.snapshotKey} · 版本：{latestHandle.draftVersion} · 订单：
                  {ORDER_TYPE_LABEL[latestHandle.orderType]} · 支付：
                  {PAYMENT_STATE_LABEL[latestHandle.paymentState]} · 时长：
                  {latestHandle.elapsedMinutes} 分钟
                </div>
                {(latestHandle.invalidatedReason ?? pendingInvalidationReason) && (
                  <div
                    data-testid="checks-trial-handle-reason"
                    className="text-amber-700 dark:text-amber-300 font-medium"
                  >
                    废止原因：{latestHandle.invalidatedReason ?? pendingInvalidationReason}
                  </div>
                )}
              </div>
              <button
                type="button"
                data-testid="checks-reuse-trial-handle"
                disabled={!handleUsable}
                onClick={handleReuseCurrentHandle}
                className={`${btnBaseCls} ${inactiveBtnCls}`}
              >
                复用当前句柄重跳
              </button>
            </div>
          )}

          {/* Case List */}
          {filteredCases.length === 0 ? (
            <div
              data-testid="checks-filtered-empty"
              className={`rounded-md border p-4 text-xs flex items-center justify-between gap-2 ${cardCls}`}
            >
              <span>当前筛选组合下暂无匹配用例。</span>
              <button
                type="button"
                data-testid="checks-reset-filters"
                onClick={() => {
                  setDetFilter('all');
                  setCatFilter('all');
                }}
                className={`${btnBaseCls} ${inactiveBtnCls}`}
              >
                重置筛选
              </button>
            </div>
          ) : (
            <ul className="space-y-2.5" aria-label="验收核查用例列表" data-testid="checks-case-list">
              {filteredCases.map((tc) => {
                const catMeta = CATEGORY_META[tc.category];
                const isDeterminable = tc.determinability === 'determinable';
                const isExpanded = effectiveExpandedCaseId === tc.id;
                const isFocused = focusedCaseId === tc.id;
                const safeTitle = sanitizeDisplayText(tc.title);
                const safePrecondition = sanitizeDisplayText(tc.precondition);
                const safeAction = sanitizeDisplayText(tc.action);
                const safeExpected = sanitizeDisplayText(tc.expected);

                return (
                  <li
                    key={tc.id}
                    data-testid={`checks-case-${tc.id}`}
                    data-category={tc.category}
                    data-determinability={tc.determinability}
                    data-execution-status={TEST_EXECUTION_STATUS}
                    className={`rounded-md border p-3 space-y-2 ${itemCardCls} ${
                      isFocused ? 'ring-2 ring-indigo-500' : ''
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {/* Category badge */}
                          <span
                            data-testid={`checks-category-badge-${tc.id}`}
                            className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                              darkMode ? catMeta.badgeClassDark : catMeta.badgeClassLight
                            }`}
                          >
                            {catMeta.label}
                          </span>
                          {/* Determinability badge */}
                          <span
                            data-testid={`checks-det-badge-${tc.id}`}
                            className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-semibold ${
                              isDeterminable
                                ? darkMode
                                  ? 'border-emerald-700 bg-emerald-950/60 text-emerald-200'
                                  : 'border-emerald-300 bg-emerald-50 text-emerald-800'
                                : darkMode
                                  ? 'border-amber-700 bg-amber-950/60 text-amber-200'
                                  : 'border-amber-300 bg-amber-50 text-amber-800'
                            }`}
                          >
                            {isDeterminable ? '✓ 可判定' : '! 待补条件'}
                          </span>
                          {/* Fixed NOT_EXECUTED badge (W31-05-01 / W31-05-04) */}
                          <span
                            data-testid={`checks-exec-badge-${tc.id}`}
                            className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-semibold ${
                              darkMode
                                ? 'border-slate-600 bg-slate-800 text-slate-200'
                                : 'border-slate-300 bg-slate-100 text-slate-800'
                            }`}
                          >
                            {TEST_EXECUTION_STATUS_LABEL}
                          </span>
                          <span className={`text-[11px] ${mutedCls}`}>
                            {tc.fourTupleComplete ? '四要素 4/4 齐全' : `四要素缺失（${tc.missingFourTupleFields.join(', ') || '不完整'}）`}
                          </span>
                        </div>
                        <h3 className="text-xs font-semibold">{safeTitle}</h3>
                        <p className={`text-[11px] ${mutedCls}`}>
                          场景参数：{tc.trialContext.draftVersion} ·{' '}
                          {ORDER_TYPE_LABEL[tc.trialContext.orderType]} ·{' '}
                          {PAYMENT_STATE_LABEL[tc.trialContext.paymentState]} ·{' '}
                          {tc.trialContext.elapsedMinutes} 分钟 · 出处 {tc.mergedEvidenceRefs.length} 条
                        </p>
                      </div>

                      {/* List-level actions */}
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          data-testid={`checks-jump-btn-${tc.id}`}
                          disabled={sourcesWithdrawn}
                          onClick={() => handleJumpForCase(tc)}
                          className={`${btnBaseCls} ${activeBtnCls}`}
                        >
                          回跳反例试算
                        </button>
                        <button
                          type="button"
                          data-testid={`checks-agenda-btn-${tc.id}`}
                          disabled={sourcesWithdrawn}
                          onClick={() => handleAddToAgenda(tc)}
                          className={`${btnBaseCls} ${inactiveBtnCls}`}
                        >
                          转入临时追问提纲
                        </button>
                        <button
                          type="button"
                          data-testid={`checks-toggle-drilldown-${tc.id}`}
                          aria-expanded={isExpanded}
                          disabled={sourcesWithdrawn}
                          onClick={() => handleToggleDrilldown(tc.id)}
                          className={`${btnBaseCls} ${inactiveBtnCls}`}
                        >
                          {isExpanded ? '收起四要素' : '展开四要素'}
                        </button>
                      </div>
                    </div>

                    {/* Expandable four-tuple drilldown */}
                    {isExpanded && (
                      <div
                        data-testid={`checks-drilldown-${tc.id}`}
                        className={`rounded-md border p-3 space-y-3 text-xs ${cardCls}`}
                      >
                        <dl className="grid grid-cols-1 gap-2">
                          <div>
                            <dt className={`text-[11px] font-medium ${mutedCls}`}>前提（precondition）</dt>
                            <dd data-testid={`checks-tuple-precondition-${tc.id}`} className="mt-0.5">
                              {safePrecondition || '（空）'}
                            </dd>
                          </div>
                          <div>
                            <dt className={`text-[11px] font-medium ${mutedCls}`}>动作（action）</dt>
                            <dd data-testid={`checks-tuple-action-${tc.id}`} className="mt-0.5">
                              {safeAction || '（空）'}
                            </dd>
                          </div>
                          <div>
                            <dt className={`text-[11px] font-medium ${mutedCls}`}>可观察预期（expected）</dt>
                            <dd data-testid={`checks-tuple-expected-${tc.id}`} className="mt-0.5 font-medium">
                              {safeExpected || '（空）'}
                            </dd>
                          </div>
                        </dl>

                        {/* Merged direct three-way evidence refs */}
                        <div data-testid={`checks-tuple-refs-${tc.id}`} className="space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className={`text-[11px] font-medium ${mutedCls}`}>
                              合并直接出处（mergedEvidenceRefs，共 {tc.mergedEvidenceRefs.length} 条；旧稿{' '}
                              {tc.directOldRefs.length} · 主会 {tc.directMeetingRefs.length} · 新稿{' '}
                              {tc.directNewRefs.length}）
                            </span>
                            {tc.mergedSourceIds.length > 1 && (
                              <span className={`text-[11px] ${mutedCls}`}>
                                同目的已合并：{tc.mergedSourceIds.join(', ')}
                              </span>
                            )}
                          </div>
                          {tc.mergedEvidenceRefs.length === 0 ? (
                            <p className={`text-[11px] ${mutedCls}`}>
                              暂无三方直接出处（弱线索与显式假设不作为直接证据）。
                            </p>
                          ) : (
                            <ul className="space-y-1">
                              {tc.mergedEvidenceRefs.map((ref) => (
                                <li
                                  key={`${ref.role}-${ref.docId ?? ''}-${ref.id}-${ref.row ?? -1}`}
                                  className={`rounded border px-2 py-1 text-[11px] ${itemCardCls}`}
                                >
                                  <span className="font-semibold">[{ROLE_LABEL[ref.role]}]</span>{' '}
                                  <span className={mutedCls}>{formatEvidenceLocation(ref)}：</span>
                                  <span>{sanitizeDisplayText(ref.quote)}</span>
                                </li>
                              ))}
                            </ul>
                          )}
                          {tc.isolatedWeakClues.length > 0 && (
                            <p className={`text-[11px] ${mutedCls}`}>
                              已隔离弱线索 {tc.isolatedWeakClues.length} 条（不计入可判定直接证据）。
                            </p>
                          )}
                        </div>

                        {/* Missing conditions & gap codes when pending_supplement */}
                        {(tc.determinability === 'pending_supplement' ||
                          tc.missingConditions.length > 0 ||
                          tc.gapCodes.length > 0) && (
                          <div
                            data-testid={`checks-missing-conditions-${tc.id}`}
                            className={`rounded border p-2.5 space-y-1.5 ${
                              darkMode
                                ? 'border-amber-700 bg-amber-950/50 text-amber-200'
                                : 'border-amber-300 bg-amber-50 text-amber-900'
                            }`}
                          >
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold">待补条件与缺口码</span>
                              {tc.gapCodes.map((code) => (
                                <code
                                  key={code}
                                  className={`rounded border px-1.5 py-0.5 text-[10px] ${
                                    darkMode
                                      ? 'border-amber-600 bg-amber-900/60'
                                      : 'border-amber-400 bg-white'
                                  }`}
                                >
                                  {code}
                                </code>
                              ))}
                            </div>
                            {tc.missingConditions.length > 0 && (
                              <ul className="list-disc pl-4 space-y-1 text-[11px]">
                                {tc.missingConditions.map((cond) => (
                                  <li key={cond.code}>
                                    <strong>{cond.label}</strong>：{cond.detail}
                                    {cond.requiredItems.length > 0 && (
                                      <span>（待补项：{cond.requiredItems.join('、')}）</span>
                                    )}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}

                        {/* Drilldown-level actions (W31-05-02) */}
                        <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-200 dark:border-slate-700">
                          <button
                            type="button"
                            data-testid={`checks-drilldown-jump-btn-${tc.id}`}
                            disabled={sourcesWithdrawn}
                            onClick={() => handleJumpForCase(tc)}
                            className={`${btnBaseCls} ${activeBtnCls}`}
                          >
                            回跳反例试算
                          </button>
                          <button
                            type="button"
                            data-testid={`checks-drilldown-agenda-btn-${tc.id}`}
                            disabled={sourcesWithdrawn}
                            onClick={() => handleAddToAgenda(tc)}
                            className={`${btnBaseCls} ${inactiveBtnCls}`}
                          >
                            转入临时追问提纲
                          </button>
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          {/* Ephemeral in-memory AgendaDraft panel */}
          <div
            data-testid="checks-agenda-panel"
            className={`rounded-md border p-3 space-y-2 ${cardCls}`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold">
                临时追问提纲（仅内存，共{' '}
                <span data-testid="checks-agenda-count">{effectiveAgendaDraft.items.length}</span> 条）
              </span>
              {canClearAgenda && (
                <button
                  type="button"
                  data-testid="checks-agenda-clear"
                  disabled={effectiveAgendaDraft.items.length === 0}
                  onClick={handleClearAgenda}
                  className={`${btnBaseCls} ${inactiveBtnCls}`}
                >
                  清空提纲
                </button>
              )}
            </div>

            {agendaNotice && (
              <p
                role="status"
                data-testid="checks-agenda-dedup-notice"
                className="text-xs font-medium text-amber-700 dark:text-amber-300"
              >
                {agendaNotice}
              </p>
            )}

            {effectiveAgendaDraft.items.length === 0 ? (
              <p data-testid="checks-agenda-empty" className={`text-xs ${mutedCls}`}>
                暂无临时追问提纲，可从上方核查用例点击「转入临时追问提纲」。
              </p>
            ) : (
              <>
                <ul className="space-y-1.5" data-testid="checks-agenda-list">
                  {effectiveAgendaDraft.items.map((item) => (
                    <li
                      key={item.key}
                      data-testid={`checks-agenda-item-${item.key}`}
                      className={`flex items-start justify-between gap-2 rounded border px-2.5 py-1.5 text-xs ${itemCardCls}`}
                    >
                      <span>
                        <strong>{sanitizeDisplayText(item.question)}</strong>
                        <span className={`ml-1.5 ${mutedCls}`}>
                          （{item.draft} / {ORDER_TYPE_LABEL[item.orderType]} /{' '}
                          {PAYMENT_STATE_LABEL[item.paymentState]} / {item.elapsedMinutes}m）
                        </span>
                      </span>
                      {canRemoveAgenda && (
                        <button
                          type="button"
                          data-testid={`checks-agenda-remove-${item.key}`}
                          onClick={() => handleRemoveAgenda(item.key)}
                          className="shrink-0 underline text-rose-700 dark:text-rose-300 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        >
                          移除
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
                <pre
                  data-testid="checks-agenda-preview"
                  className={`whitespace-pre-wrap rounded border p-2 text-[11px] ${itemCardCls}`}
                >
                  {sanitizeDisplayText(formatEphemeralAgendaDraft(effectiveAgendaDraft))}
                </pre>
              </>
            )}
          </div>
        </>
      )}
    </section>
  );
};

export default Checks;
