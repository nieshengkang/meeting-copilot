import { AlertCircle, RefreshCw } from 'lucide-react';
import type {
  ProviderUsageRange,
  UsageByProviderResponse,
  UsageSummaryResponse,
} from '../../types/contract';
import { Badge, Switch } from '../ui';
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
      data-testid="usage-provider-breakdown-card"
      className="overflow-hidden rounded-[12px] border border-hairline bg-surface shadow-card"
    >
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-[20px] py-[11px]">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
            服务商与模型费用拆分
          </h3>
          <span className="text-[11.5px] text-ink-muted">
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
                      ? 'border border-hairline bg-surface font-medium text-ink-primary shadow-xs'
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
          <table className="min-w-full divide-y divide-hairline text-left text-[13px]">
            <thead className="bg-canvas/70 text-[12px] font-medium text-ink-secondary">
              <tr>
                <th className="px-[20px] py-[10px]">服务商与模型</th>
                <th className="px-[16px] py-[10px]">能力类型</th>
                <th className="px-[16px] py-[10px]">
                  {range === 'all' ? '累计用量（全部）' : `窗口用量（${rangeLabel}）`}
                </th>
                <th className="px-[16px] py-[10px]">单价参考与来源</th>
                <th className="px-[20px] py-[10px] text-right">预估费用</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline bg-surface">
              {loading && !data ? (
                <tr>
                  <td
                    colSpan={5}
                    className="px-[20px] py-6 text-center text-xs text-ink-muted"
                  >
                    正在聚合服务商调用记录...
                  </td>
                </tr>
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
                      className={cn('h-[46px]', item.is_mock && 'bg-canvas/55')}
                    >
                      <td className="px-[20px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={cn(
                              'font-medium',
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
                              className="rounded bg-subtle px-1.5 py-0.5 text-[10.5px] text-ink-muted"
                            >
                              历史切换
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-[16px] text-ink-secondary">
                        {formatKindLabel(item.kind)}
                      </td>
                      <td className="tabular-nums-strict px-[16px] font-medium text-ink-primary">
                        {usageMetric}
                      </td>
                      <td className="px-[16px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="tabular-nums-strict text-[12px] text-ink-muted">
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
                          'tabular-nums-strict px-[20px] text-right',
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
              <tr className="h-[44px]">
                <td
                  colSpan={4}
                  data-testid="usage-pricing-footer-note"
                  className="px-[20px] text-[12px] text-ink-secondary"
                >
                  参考单价更新于 {data?.pricing_updated_at ?? '2026-12-06'}
                  （仅作用于新记录，不回算历史）· 最终以各云厂商控制台账单为准
                </td>
                <td
                  data-testid="usage-total-cost"
                  className="tabular-nums-strict whitespace-nowrap px-[20px] text-right font-bold text-ink-primary"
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
