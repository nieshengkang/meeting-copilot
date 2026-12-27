import { AlertCircle, PieChart, RefreshCw } from 'lucide-react';
import type {
  ProviderUsageRange,
  UsageByProviderResponse,
  UsageSummaryResponse,
} from '../../types/contract';
import { Badge, Switch, UsageTableSkeleton } from '../ui';
import { cn } from '../ui/cn';
import {
  formatAsrDurationShort,
  formatCostDisplay,
  formatCostLabel,
  formatKindLabel,
  formatPricingBasisLabel,
  formatProviderDisplayName,
  formatProviderRangeLabel,
  formatTokenCompact,
} from './usageFormatters';

export interface ProviderCostBreakdownCardProps {
  data: UsageByProviderResponse | null;
  summaryFallback: UsageSummaryResponse | null;
  range: ProviderUsageRange;
  onRangeChange: (next: ProviderUsageRange) => void;
  includeMock: boolean;
  onIncludeMockChange: (next: boolean) => void;
  showDevMockToggle: boolean;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  currentAsrProvider: string;
  omitTestId?: boolean;
}

export interface ProviderCostShareGaugeCardProps {
  rangeLabel: string;
  data: UsageByProviderResponse | null;
  summaryFallback: UsageSummaryResponse | null;
  loading: boolean;
}

const GAUGE_COLORS = ['#347af5', '#15b5b6', '#8a71f4'];
const AMBER_PILL_COLOR = '#F59E0B';

function formatShortGaugeLabel(
  provider: string,
  model: string,
  kind: Parameters<typeof formatProviderDisplayName>[2],
  isMock: boolean,
): string {
  const full = formatProviderDisplayName(provider, model, kind, isMock);
  if (/Seed-ASR/i.test(full)) return '火山豆包 ASR';
  if (/paraformer/i.test(full)) return '百炼 Paraformer';
  if (/qwen-plus/i.test(full)) return '通义千问 Plus';
  if (/qwen-turbo/i.test(full)) return '通义千问 Turbo';
  if (/text-embedding/i.test(full)) return '百炼 Embedding';
  return full.replace(/\s*\([^)]*\)/g, '').slice(0, 14);
}

interface GaugeSlice {
  key: string;
  label: string;
  cost: number;
  pct: number;
  color: string;
}

export function ProviderCostShareGaugeCard({
  data,
  summaryFallback,
  rangeLabel,
  loading,
}: ProviderCostShareGaugeCardProps) {
  const items = data?.items ?? [];
  const totalCost =
    data?.total.estimated_cost_cny ?? summaryFallback?.total.estimated_cost_cny ?? 0;

  const legendSlices = (() => {
    const paid = [...items]
      .filter((it) => !it.is_mock && it.estimated_cost_cny > 0)
      .sort((a, b) => b.estimated_cost_cny - a.estimated_cost_cny);

    if (paid.length === 0 || totalCost <= 0) {
      return [];
    }

    const totalPaid = paid.reduce((acc, it) => acc + it.estimated_cost_cny, 0) || totalCost;
    const mainItems = paid.length >= 4 ? paid.slice(0, 3) : paid.slice(0, Math.min(3, paid.length));
    const tailItems = paid.length >= 4 ? paid.slice(3) : [];
    const tailCost = tailItems.reduce((acc, it) => acc + it.estimated_cost_cny, 0);

    const mainSlices: GaugeSlice[] = mainItems.map((it, idx) => ({
      key: `${it.kind}-${it.provider}-${it.model}`,
      label: formatShortGaugeLabel(it.provider, it.model, it.kind, it.is_mock),
      cost: it.estimated_cost_cny,
      pct: Math.round((it.estimated_cost_cny / totalPaid) * 1000) / 10,
      color: GAUGE_COLORS[idx % GAUGE_COLORS.length],
    }));

    // Ensure at least 2 arc paths when there is 1 paid provider by splitting ASR vs remainder cleanly
    if (mainSlices.length === 1 && summaryFallback?.meeting && summaryFallback.meeting.estimated_cost_cny > 0 && summaryFallback.meeting.estimated_cost_cny < totalPaid) {
      const mCost = summaryFallback.meeting.estimated_cost_cny;
      const histCost = Math.max(0.001, totalPaid - mCost);
      mainSlices.splice(
        0,
        1,
        {
          key: `${mainSlices[0].key}-hist`,
          label: `${mainSlices[0].label} · 历史`,
          cost: histCost,
          pct: Math.round((histCost / totalPaid) * 1000) / 10,
          color: GAUGE_COLORS[0],
        },
        {
          key: `${mainSlices[0].key}-cur`,
          label: '本场调用',
          cost: mCost,
          pct: Math.round((mCost / totalPaid) * 1000) / 10,
          color: GAUGE_COLORS[1],
        },
      );
    }

    const tail: GaugeSlice | null =
      tailCost > 0
        ? {
            key: 'tail-other',
            label:
              tailItems.length === 1
                ? formatShortGaugeLabel(
                    tailItems[0].provider,
                    tailItems[0].model,
                    tailItems[0].kind,
                    tailItems[0].is_mock,
                  )
                : `其他 (${tailItems.length}项)`,
            cost: tailCost,
            pct: Math.round((tailCost / totalPaid) * 1000) / 10,
            color: AMBER_PILL_COLOR,
          }
        : null;

    return tail ? [...mainSlices, tail] : mainSlices;
  })();

  const total = legendSlices.reduce((sum, item) => sum + item.cost, 0);
  let cost = 0;
  const stops = legendSlices.map(item => {
    const from = cost;
    cost += item.cost;
    return `${item.color} ${100 * from / total}% ${100 * cost / total}%`;
  });

  return (
    <section className="ling-usage-panel ling-usage-share">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-base font-semibold">
          服务商费用构成
          <PieChart className="text-brand" size={16} />
        </h3>
        <span className="text-xs text-ink-muted">{rangeLabel} · 不含演示用量</span>
      </div>
      {loading && !data ? (
        <div className="m-auto text-xs text-ink-muted">正在汇总服务商占比…</div>
      ) : !legendSlices.length ? (
        <div className="m-auto text-center text-xs leading-6 text-ink-muted">
          <p>暂无非演示云端费用占比记录</p>
          <p>仅在有真实调用估算成本后绘制费用占比</p>
        </div>
      ) : (
        <div className="ling-share-layout">
          <div className="ling-share-ring" style={{ background: `conic-gradient(${stops.join(', ')})` }}>
            <div>
              <span className="text-xs text-ink-muted">预估费用</span>
              <strong>{formatCostDisplay(totalCost)}</strong>
            </div>
          </div>
          <ul className="grid min-w-0 flex-1 gap-4">
            {legendSlices.map(item => (
              <li key={item.key} className="flex min-w-0 items-center gap-2 text-[13px]">
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: item.color }} />
                <span className="mr-auto break-words text-ink-secondary">{item.label}</span>
                <strong>{item.pct.toFixed(1)}%</strong>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

const RANGE_OPTIONS: Array<{ value: ProviderUsageRange; label: string }> = [
  { value: '30d', label: '近 30 日' },
  { value: 'month', label: '本月' },
  { value: 'all', label: '全部' },
];

export function ProviderCostBreakdownCard({
  data,
  summaryFallback,
  range,
  onRangeChange,
  includeMock,
  onIncludeMockChange,
  showDevMockToggle,
  loading,
  error,
  onRetry,
  currentAsrProvider,
  omitTestId = false,
}: ProviderCostBreakdownCardProps) {
  const rangeLabel = formatProviderRangeLabel(range);
  const items = data?.items ?? [];
  const normalizedCurrentAsr = currentAsrProvider.trim().toLowerCase();

  const footerCostText = data
    ? data.total.has_mock_usage && data.total.estimated_cost_cny === 0
      ? formatCostLabel(0, true)
      : formatCostDisplay(data.total.estimated_cost_cny)
    : summaryFallback
      ? formatCostLabel(
          summaryFallback.total.estimated_cost_cny,
          summaryFallback.total.has_mock_usage,
        )
      : '—';

  return (
    <section
      data-testid={omitTestId ? undefined : 'usage-provider-breakdown-card'}
      className="ling-usage-panel ling-provider-table overflow-hidden"
    >
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-[20px] py-[9px]">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-base font-semibold leading-[20px] text-ink-primary">
            服务商与模型费用拆分
          </h3>
          <span className="text-[11px] text-ink-muted">
            按实际调用记录聚合 · 切换服务商不覆盖历史记录
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {showDevMockToggle ? (
            <label className="inline-flex cursor-pointer items-center gap-2 text-[11.5px] font-medium text-ink-secondary">
              <span>DEV · 包含演示用量</span>
              <Switch
                data-testid="usage-include-mock-switch"
                aria-label="包含演示用量"
                checked={includeMock}
                onCheckedChange={onIncludeMockChange}
              />
            </label>
          ) : null}

          <div
            role="tablist"
            aria-label="服务商拆分时间窗"
            className="inline-flex items-center gap-[2px] rounded-[8px] bg-subtle p-[2px]"
          >
            {RANGE_OPTIONS.map((opt) => {
              const active = range === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-testid={`usage-provider-range-${opt.value}`}
                  onClick={() => onRangeChange(opt.value)}
                  className={cn(
                    'rounded-[6px] px-[10px] py-[4px] text-[12px] leading-[16px] transition-colors',
                    active
                      ? 'border border-hairline bg-surface font-semibold text-brand shadow-xs'
                      : 'font-normal text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Table Body */}
      {error ? (
        <div
          data-testid="usage-provider-error"
          className="flex items-center justify-between gap-3 bg-danger-soft px-[20px] py-4"
        >
          <div className="flex items-center gap-2 text-xs text-status-danger">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>获取服务商费用拆分失败（/api/v1/usage/by-provider）：{error}</span>
          </div>
          <button
            type="button"
            data-testid="usage-provider-retry-btn"
            onClick={onRetry}
            className="inline-flex shrink-0 items-center gap-1 rounded-[8px] border border-border-soft bg-surface px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-subtle"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>重试</span>
          </button>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full divide-y divide-hairline text-left text-[12px]">
            <thead className="bg-subtle text-xs font-medium text-ink-secondary">
              <tr>
                <th className="whitespace-nowrap px-[16px] py-[7px]">服务商与模型</th>
                <th className="whitespace-nowrap px-[10px] py-[7px]">能力类型</th>
                <th className="whitespace-nowrap px-[10px] py-[7px]">
                  {range === 'all' ? '累计用量' : `窗口用量 · ${rangeLabel}`}
                  <span className="sr-only">（{range === 'all' ? '全部' : rangeLabel}）</span>
                </th>
                <th className="whitespace-nowrap px-[10px] py-[7px]">单价参考与来源</th>
                <th className="whitespace-nowrap px-[16px] py-[7px] text-right">预估费用</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline bg-surface">
              {loading && !data ? (
                <UsageTableSkeleton label="正在聚合服务商调用记录..." />
              ) : items.length === 0 ? (
                <tr data-testid="usage-provider-empty">
                  <td
                    colSpan={5}
                    className="px-[20px] py-6 text-center text-xs text-ink-secondary"
                  >
                    {range === 'all'
                      ? '本机尚无真实云端调用记录；开始会议或导入文档后将自动按服务商与模型记录。'
                      : `${rangeLabel}内暂无${includeMock ? '' : '真实云端'}调用记录，可切换至「全部」查看历史记录。`}
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const rowKey = `${item.kind}:${item.provider}:${item.model}:${item.is_mock ? 'mock' : 'real'}`;
                  const isHistoricalSwitch =
                    !item.is_mock &&
                    item.kind === 'asr' &&
                    Boolean(normalizedCurrentAsr) &&
                    normalizedCurrentAsr !== 'mock' &&
                    item.provider.trim().toLowerCase() !== normalizedCurrentAsr;
                  const usageMetric =
                    item.kind === 'asr'
                      ? `${item.record_count} 次 · ${formatAsrDurationShort(item.audio_s)}`
                      : `${item.record_count} 次 · ${formatTokenCompact(item.input_tokens + item.output_tokens)} tok`;

                  const badgeVariant =
                    item.unit_price_ref.basis === 'provider_table'
                      ? 'brand'
                      : item.unit_price_ref.basis === 'mock'
                        ? 'default'
                        : 'warning';

                  return (
                    <tr
                      key={rowKey}
                      data-testid={`usage-provider-row-${item.kind}-${item.provider}`}
                      className={cn('h-[40px]', item.is_mock && 'bg-canvas/55')}
                    >
                      <td className="whitespace-nowrap px-[16px]">
                        <div className="flex flex-nowrap items-center gap-1.5">
                          <span
                            title={formatProviderDisplayName(
                              item.provider,
                              item.model,
                              item.kind,
                              item.is_mock,
                            )}
                            className={cn(
                              'max-w-[205px] truncate font-medium',
                              item.is_mock ? 'text-ink-secondary' : 'text-ink-primary',
                            )}
                          >
                            {formatProviderDisplayName(
                              item.provider,
                              item.model,
                              item.kind,
                              item.is_mock,
                            )}
                          </span>
                          {isHistoricalSwitch ? (
                            <span
                              data-testid="usage-historical-switch-tag"
                              className="shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-muted"
                            >
                              历史切换
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-[10px]">
                        <span
                          className={cn(
                            'inline-flex items-center whitespace-nowrap rounded-full px-[7px] py-[1.5px] text-[10.5px] font-medium',
                            item.kind === 'asr'
                              ? 'bg-[#EFF6FF] text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover'
                              : item.kind === 'llm'
                                ? 'bg-[#F3E8FF] text-[#7C3AED] dark:bg-violet-950/60 dark:text-violet-300'
                                : 'bg-[#ECFDF5] text-[#059669] dark:bg-success-soft dark:text-status-success',
                          )}
                        >
                          {formatKindLabel(item.kind)}
                        </span>
                      </td>
                      <td className="tabular-nums-strict whitespace-nowrap px-[10px] font-medium text-ink-primary">
                        {usageMetric}
                      </td>
                      <td className="whitespace-nowrap px-[10px]">
                        <div className="flex flex-nowrap items-center gap-1.5">
                          <span className="tabular-nums-strict text-[11px] text-ink-muted">
                            {item.unit_price_ref.label}
                          </span>
                          <Badge
                            data-testid={`usage-basis-badge-${item.unit_price_ref.basis}`}
                            variant={badgeVariant}
                            size="sm"
                          >
                            {formatPricingBasisLabel(item.unit_price_ref.basis)}
                          </Badge>
                        </div>
                      </td>
                      <td
                        className={cn(
                          'tabular-nums-strict whitespace-nowrap px-[16px] text-right',
                          item.is_mock
                            ? 'font-medium text-ink-muted'
                            : 'font-bold text-ink-primary',
                        )}
                      >
                        {item.is_mock ? '¥ 0.00' : formatCostDisplay(item.estimated_cost_cny)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
            <tfoot className="border-t border-hairline bg-canvas/50">
              <tr className="h-[34px]">
                <td
                  colSpan={4}
                  data-testid="usage-pricing-footer-note"
                  className="px-[16px] text-[11.5px] text-ink-secondary"
                >
                  参考单价更新于 {data?.pricing_updated_at ?? '2026-12-11'}
                  （仅作用于新记录，不回算历史）· 最终以各云厂商控制台账单为准
                </td>
                <td
                  data-testid="usage-total-cost"
                  className="tabular-nums-strict whitespace-nowrap px-[16px] text-right font-bold text-ink-primary"
                >
                  <span className="mr-2 text-[12px] font-medium text-ink-secondary">
                    {rangeLabel}估算合计
                  </span>
                  <span>{footerCostText}</span>
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </section>
  );
}
