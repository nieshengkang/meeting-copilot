/**
 * Interactive counterfactual simulator & ephemeral agenda draft panel for Wave 29 Batch IV (M29-FE-005).
 *
 * Guarantees (`W29-08-01..04`):
 * - Pure local computation via `evaluateScenario` and `AgendaDraft`.
 * - Strictly separates `严格结果`, `显式假设试算` (tagged `假设试算 · 不作为直接证据`), and `缺失条件`.
 * - Dual text + color indicators for comparison status (`一致` / `冲突` / `缺条件` / `不适用`).
 * - Complete light/dark mode contrast styling (`dark:*` classes + `darkMode` prop).
 * - Atomic reset of hypothesis toggle and ephemeral agenda draft on `snapshotKey` change
 *   (local simulator controls remain preserved; callers wanting full control reset on snapshot
 *   switch should pass `key={snapshotKey}`).
 * - Zero network requests, zero persistence (`localStorage` / `sessionStorage` / `indexedDB`), zero `meetingStore`.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import type { OrderType, PaymentState } from '../review/agent/evaluate';
import {
  evaluateScenario,
  type ComparisonLabel,
  type DraftVersion,
} from '../review/agent/scenarios';
import {
  addAgendaQuestion,
  clearAgendaDraft,
  createAgendaDraftState,
  formatAgendaText,
  getDistinguishingQuestion,
  removeAgendaQuestion,
  type AgendaDraftState,
} from './AgendaDraft';

export interface CounterExampleProps {
  snapshotKey?: string;
  initialDraft?: DraftVersion;
  initialOrderType?: OrderType;
  initialPaymentState?: PaymentState;
  initialMinutes?: number;
  darkMode?: boolean;
  onDraftChange?: (state: AgendaDraftState) => void;
}

const PRESET_MINUTES = [0, 15, 18, 30, 35] as const;

const ORDER_OPTIONS: Array<{ value: OrderType; label: string }> = [
  { value: 'normal', label: '普通订单' },
  { value: 'seckill', label: '秒杀订单' },
  { value: 'stock', label: '存量订单' },
];

const PAYMENT_OPTIONS: Array<{ value: PaymentState; label: string }> = [
  { value: 'unpaid_confirmed', label: '确认未付' },
  { value: 'paid', label: '已支付' },
  { value: 'payment_unknown', label: '支付态未知' },
];

const MISSING_CONDITION_LABEL: Record<string, string> = {
  missing_scope_subject: '缺少订单对象限定（missing_scope_subject）',
  missing_payment_check_step: '缺少关单前查支付步骤（missing_payment_check_step）',
  missing_stock_transition: '缺少存量订单过渡策略（missing_stock_transition）',
  missing_retry_rule: '缺少支付态未知重试与兜底规则（missing_retry_rule）',
};

function fmtSeconds(seconds: number | null): string {
  if (seconds === null) return '—';
  const mins = seconds / 60;
  if (Number.isInteger(mins)) {
    return `${mins} 分钟（${seconds}s）`;
  }
  return `${seconds}s`;
}

function comparisonBadgeMeta(
  label: ComparisonLabel,
  darkMode: boolean,
): { symbol: string; text: string; className: string } {
  switch (label) {
    case '一致':
      return {
        symbol: '✓',
        text: '一致',
        className: darkMode
          ? 'bg-emerald-900/60 text-emerald-200 border-emerald-700'
          : 'bg-emerald-50 text-emerald-800 border-emerald-300 dark:bg-emerald-900/60 dark:text-emerald-200 dark:border-emerald-700',
      };
    case '冲突':
      return {
        symbol: '✕',
        text: '冲突',
        className: darkMode
          ? 'bg-rose-900/60 text-rose-200 border-rose-700'
          : 'bg-rose-50 text-rose-800 border-rose-300 dark:bg-rose-900/60 dark:text-rose-200 dark:border-rose-700',
      };
    case '缺条件':
      return {
        symbol: '!',
        text: '缺条件',
        className: darkMode
          ? 'bg-amber-900/60 text-amber-200 border-amber-700'
          : 'bg-amber-50 text-amber-800 border-amber-300 dark:bg-amber-900/60 dark:text-amber-200 dark:border-amber-700',
      };
    default:
      return {
        symbol: '–',
        text: '不适用',
        className: darkMode
          ? 'bg-slate-800 text-slate-300 border-slate-600'
          : 'bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-600',
      };
  }
}

export function CounterExample({
  snapshotKey = 'default',
  initialDraft = 'v3',
  initialOrderType = 'normal',
  initialPaymentState = 'unpaid_confirmed',
  initialMinutes = 18,
  darkMode = false,
  onDraftChange,
}: CounterExampleProps) {
  const [draft, setDraft] = useState<DraftVersion>(initialDraft);
  const [orderType, setOrderType] = useState<OrderType>(initialOrderType);
  const [paymentState, setPaymentState] = useState<PaymentState>(initialPaymentState);
  const [minutes, setMinutes] = useState<number>(Math.max(0, Math.min(35, Math.round(initialMinutes))));
  const [assumeV3AllNewOrders, setAssumeV3AllNewOrders] = useState(false);
  const [agendaState, setAgendaState] = useState<AgendaDraftState>(() =>
    createAgendaDraftState(snapshotKey),
  );

  const hypothesisAllowed = draft === 'v3' && orderType !== 'stock';
  const onDraftChangeRef = useRef(onDraftChange);
  const prevSnapshotKeyRef = useRef(snapshotKey);

  useEffect(() => {
    onDraftChangeRef.current = onDraftChange;
  }, [onDraftChange]);

  // Reset hypothesis toggle and ephemeral agenda draft ONLY when snapshotKey actually changes.
  useEffect(() => {
    if (prevSnapshotKeyRef.current === snapshotKey) {
      return;
    }
    prevSnapshotKeyRef.current = snapshotKey;
    setAssumeV3AllNewOrders(false);
    const reset = createAgendaDraftState(snapshotKey);
    setAgendaState(reset);
    onDraftChangeRef.current?.(reset);
  }, [snapshotKey]);

  // Clear hypothesis automatically when switching away from applicable state.
  useEffect(() => {
    if (!hypothesisAllowed && assumeV3AllNewOrders) {
      setAssumeV3AllNewOrders(false);
    }
  }, [hypothesisAllowed, assumeV3AllNewOrders]);

  const effectiveAssume = hypothesisAllowed && assumeV3AllNewOrders;
  const elapsedSeconds = minutes * 60;

  const scenarioInput = useMemo(
    () => ({
      draft,
      orderType,
      paymentState,
      elapsedSeconds,
      assumeV3AllNewOrders: effectiveAssume,
    }),
    [draft, orderType, paymentState, elapsedSeconds, effectiveAssume],
  );

  const result = useMemo(() => evaluateScenario(scenarioInput), [scenarioInput]);

  const distinguishing = useMemo(
    () => getDistinguishingQuestion(scenarioInput, result),
    [scenarioInput, result],
  );

  const strictBadge = comparisonBadgeMeta(result.strict.comparison, darkMode);
  const assumedBadge = comparisonBadgeMeta(result.assumed.comparison, darkMode);

  const rootCls = darkMode
    ? 'bg-slate-950 text-slate-100 border-slate-700'
    : 'bg-white text-slate-900 border-slate-200 dark:bg-slate-950 dark:text-slate-100 dark:border-slate-700';

  const cardCls = darkMode
    ? 'bg-slate-900 border-slate-700 text-slate-100'
    : 'bg-slate-50 border-slate-200 text-slate-900 dark:bg-slate-900 dark:border-slate-700 dark:text-slate-100';

  const mutedCls = darkMode
    ? 'text-slate-400'
    : 'text-slate-600 dark:text-slate-400';

  const controlBaseCls =
    'rounded border px-2.5 py-1 text-xs font-medium transition focus:outline-none focus:ring-2 focus:ring-blue-500';

  const handleAddAgenda = () => {
    const { state: next } = addAgendaQuestion(agendaState, {
      key: distinguishing.key,
      question: distinguishing.question,
      draft,
      orderType,
      paymentState,
      elapsedMinutes: minutes,
      reason: distinguishing.reason,
      category: distinguishing.category,
    });
    setAgendaState(next);
    onDraftChange?.(next);
  };

  const handleRemoveAgenda = (key: string) => {
    const next = removeAgendaQuestion(agendaState, key);
    setAgendaState(next);
    onDraftChange?.(next);
  };

  const handleClearAgenda = () => {
    const next = clearAgendaDraft(agendaState, snapshotKey);
    setAgendaState(next);
    onDraftChange?.(next);
  };

  const activeButtonCls = darkMode
    ? 'bg-blue-600 text-white border-blue-500'
    : 'bg-blue-600 text-white border-blue-600 dark:bg-blue-600 dark:border-blue-500';

  const inactiveButtonCls = darkMode
    ? 'bg-slate-800 text-slate-200 border-slate-600 hover:bg-slate-700'
    : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-100 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-600 dark:hover:bg-slate-700';

  return (
    <section
      aria-label="反例推演与临时追问提纲"
      data-testid="counter-example-panel"
      data-dark-mode={darkMode ? 'true' : 'false'}
      data-snapshot-key={snapshotKey}
      className={`rounded-lg border p-4 space-y-4 ${rootCls}`}
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">交互反例推演器（纯本地计算）</h3>
          <p className={`text-xs ${mutedCls}`}>
            快照标识：<code>{snapshotKey}</code> · 零网络请求 · 零本地持久化 · 三列严格分离
          </p>
        </div>
        <span
          className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${
            darkMode
              ? 'border-slate-600 bg-slate-800 text-slate-200'
              : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200'
          }`}
        >
          当前时刻：{minutes} 分钟（{elapsedSeconds}s）
        </span>
      </header>

      {/* Controls */}
      <div className={`rounded-md border p-3 space-y-3 ${cardCls}`}>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {/* Draft version */}
          <fieldset className="space-y-1.5">
            <legend className={`text-xs font-medium ${mutedCls}`}>需求稿版本</legend>
            <div className="flex gap-1.5">
              {(['v3', 'v4'] as const).map((ver) => (
                <button
                  key={ver}
                  type="button"
                  data-testid={`ce-draft-${ver}`}
                  aria-pressed={draft === ver}
                  onClick={() => setDraft(ver)}
                  className={`${controlBaseCls} ${draft === ver ? activeButtonCls : inactiveButtonCls}`}
                >
                  {ver}
                </button>
              ))}
            </div>
          </fieldset>

          {/* Order type */}
          <fieldset className="space-y-1.5">
            <legend className={`text-xs font-medium ${mutedCls}`}>订单类型</legend>
            <div className="flex flex-wrap gap-1.5">
              {ORDER_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  data-testid={`ce-order-${opt.value}`}
                  aria-pressed={orderType === opt.value}
                  onClick={() => setOrderType(opt.value)}
                  className={`${controlBaseCls} ${
                    orderType === opt.value ? activeButtonCls : inactiveButtonCls
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </fieldset>

          {/* Payment state */}
          <fieldset className="space-y-1.5">
            <legend className={`text-xs font-medium ${mutedCls}`}>支付状态</legend>
            <div className="flex flex-wrap gap-1.5">
              {PAYMENT_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  data-testid={`ce-payment-${opt.value}`}
                  aria-pressed={paymentState === opt.value}
                  onClick={() => setPaymentState(opt.value)}
                  className={`${controlBaseCls} ${
                    paymentState === opt.value ? activeButtonCls : inactiveButtonCls
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </fieldset>
        </div>

        {/* Time slider + presets */}
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="ce-minutes-slider" className="text-xs font-medium">
              经过时间滑杆（0–35 分钟）：<strong data-testid="ce-elapsed-display">{minutes} 分钟</strong>
            </label>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="快捷时间节点">
              {PRESET_MINUTES.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  data-testid={`ce-preset-${preset}`}
                  aria-pressed={minutes === preset}
                  onClick={() => setMinutes(preset)}
                  className={`${controlBaseCls} ${
                    minutes === preset ? activeButtonCls : inactiveButtonCls
                  }`}
                >
                  {preset}m
                </button>
              ))}
            </div>
          </div>
          <input
            id="ce-minutes-slider"
            data-testid="ce-minutes-slider"
            type="range"
            min={0}
            max={35}
            step={1}
            value={minutes}
            aria-label="经过时间（分钟）"
            onChange={(e) => setMinutes(Number(e.target.value))}
            className="w-full accent-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        {/* Explicit hypothesis toggle */}
        <div className="flex items-center gap-2 pt-1">
          <input
            id="ce-assume-toggle"
            data-testid="ce-assume-toggle"
            type="checkbox"
            checked={effectiveAssume}
            disabled={!hypothesisAllowed}
            onChange={(e) => setAssumeV3AllNewOrders(e.target.checked)}
            className="h-4 w-4 rounded border-slate-400 accent-amber-600 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
          />
          <label
            htmlFor="ce-assume-toggle"
            className={`text-xs ${!hypothesisAllowed ? 'opacity-60' : ''}`}
          >
            显式假设试算：假定 v3 未限定条款适用于全部新订单（仅限 v3 且非存量订单）
          </label>
        </div>
      </div>

      {/* Strictly separated three readouts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        {/* Column 1: Strict result */}
        <div
          data-testid="ce-strict-column"
          aria-label="严格结果"
          className={`rounded-md border p-3 space-y-2 ${cardCls}`}
        >
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-xs font-semibold">严格结果</h4>
            <span
              data-testid="ce-strict-comparison"
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-semibold ${strictBadge.className}`}
            >
              <span aria-hidden="true">{strictBadge.symbol}</span>
              <span>{strictBadge.text}</span>
            </span>
          </div>
          <dl className="space-y-1 text-xs">
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>会议口径动作</dt>
              <dd data-testid="ce-strict-meeting-action" className="font-medium">
                {result.strict.meetingAction}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>会议阈值</dt>
              <dd data-testid="ce-meeting-threshold">
                {fmtSeconds(result.rulesEvaluated.meetingThresholdSeconds)}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>会议剩余时间</dt>
              <dd data-testid="ce-meeting-remaining">
                {fmtSeconds(result.rulesEvaluated.meetingRemainingSeconds)}
              </dd>
            </div>
            <hr className={darkMode ? 'border-slate-700 my-1' : 'border-slate-200 dark:border-slate-700 my-1'} />
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>新稿严格动作</dt>
              <dd data-testid="ce-strict-draft-action" className="font-medium">
                {result.strict.draftAction}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>新稿阈值</dt>
              <dd data-testid="ce-draft-threshold">
                {fmtSeconds(result.rulesEvaluated.draftThresholdSeconds)}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className={mutedCls}>新稿剩余时间</dt>
              <dd data-testid="ce-draft-remaining">
                {fmtSeconds(result.rulesEvaluated.draftRemainingSeconds)}
              </dd>
            </div>
          </dl>
        </div>

        {/* Column 2: Explicit assumed hypothesis */}
        <div
          data-testid="ce-assumed-column"
          aria-label="显式假设试算"
          className={`rounded-md border p-3 space-y-2 ${cardCls}`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-semibold">显式假设试算</h4>
            <span
              data-testid="ce-assumed-comparison"
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-semibold ${assumedBadge.className}`}
            >
              <span aria-hidden="true">{assumedBadge.symbol}</span>
              <span>{assumedBadge.text}</span>
            </span>
          </div>
          <p
            data-testid="ce-assumed-tag"
            className={`inline-block rounded border px-1.5 py-0.5 text-[11px] font-medium ${
              darkMode
                ? 'border-amber-700 bg-amber-950/60 text-amber-200'
                : 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200'
            }`}
          >
            假设试算 · 不作为直接证据
          </p>
          {result.assumed.enabled ? (
            <dl className="space-y-1 text-xs">
              <div className="flex justify-between gap-2">
                <dt className={mutedCls}>假设新稿动作</dt>
                <dd data-testid="ce-assumed-draft-action" className="font-medium">
                  {result.assumed.draftAction}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className={mutedCls}>假设阈值</dt>
                <dd data-testid="ce-assumed-threshold">
                  {fmtSeconds(result.assumed.thresholdSeconds)}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className={mutedCls}>假设剩余时间</dt>
                <dd data-testid="ce-assumed-remaining">
                  {fmtSeconds(result.assumed.remainingSeconds)}
                </dd>
              </div>
            </dl>
          ) : (
            <p className={`text-xs ${mutedCls}`} data-testid="ce-assumed-inactive">
              未启用假设试算（仅当 v3 且非存量订单并勾选上方显式开关时启用）。
            </p>
          )}
        </div>

        {/* Column 3: Missing conditions */}
        <div
          data-testid="ce-missing-column"
          aria-label="缺失条件"
          className={`rounded-md border p-3 space-y-2 ${cardCls}`}
        >
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-xs font-semibold">缺失条件</h4>
            <span
              data-testid="ce-stock-transition"
              className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${
                result.stockTransition === '待确认'
                  ? darkMode
                    ? 'border-amber-700 bg-amber-900/60 text-amber-200'
                    : 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-700 dark:bg-amber-900/60 dark:text-amber-200'
                  : darkMode
                    ? 'border-slate-600 bg-slate-800 text-slate-300'
                    : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300'
              }`}
            >
              存量过渡：{result.stockTransition}
            </span>
          </div>
          {result.missingConditions.length === 0 ? (
            <p className={`text-xs ${mutedCls}`} data-testid="ce-missing-empty">
              无缺失条件
            </p>
          ) : (
            <ul className="list-disc pl-4 space-y-1 text-xs" data-testid="ce-missing-list">
              {result.missingConditions.map((code) => (
                <li key={code} data-missing-code={code}>
                  {MISSING_CONDITION_LABEL[code] ?? code}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Distinguishing question & ephemeral agenda draft */}
      <div className={`rounded-md border p-3 space-y-3 ${cardCls}`}>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1 max-w-2xl">
            <h4 className="text-xs font-semibold">最优区分追问</h4>
            <p className="text-xs font-medium" data-testid="ce-distinguishing-question">
              {distinguishing.question}
            </p>
            <p className={`text-[11px] ${mutedCls}`}>{distinguishing.reason}</p>
          </div>
          <button
            type="button"
            data-testid="ce-add-agenda"
            onClick={handleAddAgenda}
            className={`${controlBaseCls} ${activeButtonCls}`}
          >
            加入临时提纲
          </button>
        </div>

        {agendaState.lastAction === 'duplicate' && (
          <p
            role="status"
            data-testid="ce-agenda-dedup-notice"
            className={`text-xs font-medium ${
              darkMode ? 'text-amber-300' : 'text-amber-700 dark:text-amber-300'
            }`}
          >
            该追问已在临时提纲中，已自动去重。
          </p>
        )}

        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold">
              临时追问提纲（仅内存，共{' '}
              <span data-testid="ce-agenda-count">{agendaState.items.length}</span> 条）
            </span>
            <button
              type="button"
              data-testid="ce-clear-agenda"
              disabled={agendaState.items.length === 0}
              onClick={handleClearAgenda}
              className={`${controlBaseCls} ${inactiveButtonCls} disabled:opacity-50`}
            >
              清空提纲
            </button>
          </div>

          {agendaState.items.length === 0 ? (
            <p className={`text-xs ${mutedCls}`} data-testid="ce-agenda-empty">
              暂无临时提纲，点击「加入临时提纲」手动添加。
            </p>
          ) : (
            <>
              <ul className="space-y-1.5" data-testid="ce-agenda-list">
                {agendaState.items.map((item) => (
                  <li
                    key={item.key}
                    data-testid={`ce-agenda-item-${item.key}`}
                    className={`flex items-start justify-between gap-2 rounded border px-2.5 py-1.5 text-xs ${
                      darkMode
                        ? 'border-slate-700 bg-slate-950'
                        : 'border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-950'
                    }`}
                  >
                    <span>
                      <strong>{item.question}</strong>
                      <span className={`ml-1.5 ${mutedCls}`}>
                        （{item.draft} / {item.elapsedMinutes}m）
                      </span>
                    </span>
                    <button
                      type="button"
                      data-testid={`ce-remove-agenda-${item.key}`}
                      onClick={() => handleRemoveAgenda(item.key)}
                      className={`shrink-0 underline focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                        darkMode ? 'text-rose-300' : 'text-rose-700 dark:text-rose-300'
                      }`}
                    >
                      移除
                    </button>
                  </li>
                ))}
              </ul>
              <pre
                data-testid="ce-agenda-preview"
                className={`whitespace-pre-wrap rounded border p-2 text-[11px] ${
                  darkMode
                    ? 'border-slate-700 bg-slate-950 text-slate-300'
                    : 'border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300'
                }`}
              >
                {formatAgendaText(agendaState)}
              </pre>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
