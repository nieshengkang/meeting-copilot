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
  data: UsageByProviderResponse | null;
  summaryFallback: UsageSummaryResponse | null;
  loading: boolean;
}

const GAUGE_COLORS = ['#1D62F0', '#29B6D8', '#686DF2'];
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

function polarPoint(cx: number, cy: number, radius: number, deg: number): [number, number] {
  const rad = (deg * Math.PI) / 180;
  return [cx + radius * Math.cos(rad), cy + radius * Math.sin(rad)];
}

function buildAnnularSectorPath(
  cx: number,
  cy: number,
  rInner: number,
  rOuter: number,
  startDeg: number,
  endDeg: number,
  cornerR = 5,
): string {
  const span = Math.max(4, endDeg - startDeg);
  const cr = Math.max(
    0.5,
    Math.min(
      cornerR,
      ((span - 2) * (Math.PI / 180) * rInner) / 2.2,
      (rOuter - rInner) / 2.2,
    ),
  );
  const dOut = (cr / rOuter) * (180 / Math.PI);
  const dIn = (cr / rInner) * (180 / Math.PI);
  const largeOuter = endDeg - dOut - (startDeg + dOut) > 180 ? 1 : 0;
  const largeInner = endDeg - dIn - (startDeg + dIn) > 180 ? 1 : 0;

  const [inStartX, inStartY] = polarPoint(cx, cy, rInner + cr, startDeg);
  const [outStartX, outStartY] = polarPoint(cx, cy, rOuter - cr, startDeg);
  const [cOutStartX, cOutStartY] = polarPoint(cx, cy, rOuter, startDeg);
  const [outArc0X, outArc0Y] = polarPoint(cx, cy, rOuter, startDeg + dOut);
  const [outArc1X, outArc1Y] = polarPoint(cx, cy, rOuter, endDeg - dOut);
  const [cOutEndX, cOutEndY] = polarPoint(cx, cy, rOuter, endDeg);
  const [outEndX, outEndY] = polarPoint(cx, cy, rOuter - cr, endDeg);
  const [inEndX, inEndY] = polarPoint(cx, cy, rInner + cr, endDeg);
  const [cInEndX, cInEndY] = polarPoint(cx, cy, rInner, endDeg);
  const [inArc1X, inArc1Y] = polarPoint(cx, cy, rInner, endDeg - dIn);
  const [inArc0X, inArc0Y] = polarPoint(cx, cy, rInner, startDeg + dIn);
  const [cInStartX, cInStartY] = polarPoint(cx, cy, rInner, startDeg);

  return [
    `M ${inStartX.toFixed(2)} ${inStartY.toFixed(2)}`,
    `L ${outStartX.toFixed(2)} ${outStartY.toFixed(2)}`,
    `Q ${cOutStartX.toFixed(2)} ${cOutStartY.toFixed(2)} ${outArc0X.toFixed(2)} ${outArc0Y.toFixed(2)}`,
    `A ${rOuter} ${rOuter} 0 ${largeOuter} 1 ${outArc1X.toFixed(2)} ${outArc1Y.toFixed(2)}`,
    `Q ${cOutEndX.toFixed(2)} ${cOutEndY.toFixed(2)} ${outEndX.toFixed(2)} ${outEndY.toFixed(2)}`,
    `L ${inEndX.toFixed(2)} ${inEndY.toFixed(2)}`,
    `Q ${cInEndX.toFixed(2)} ${cInEndY.toFixed(2)} ${inArc1X.toFixed(2)} ${inArc1Y.toFixed(2)}`,
    `A ${rInner} ${rInner} 0 ${largeInner} 0 ${inArc0X.toFixed(2)} ${inArc0Y.toFixed(2)}`,
    `Q ${cInStartX.toFixed(2)} ${cInStartY.toFixed(2)} ${inStartX.toFixed(2)} ${inStartY.toFixed(2)}`,
    'Z',
  ].join(' ');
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
  loading,
}: ProviderCostShareGaugeCardProps) {
  const items = data?.items ?? [];
  const totalCost =
    data?.total.estimated_cost_cny ?? summaryFallback?.total.estimated_cost_cny ?? 0;

  const { arcs, tailSlice, legendSlices } = (() => {
    const paid = [...items]
      .filter((it) => !it.is_mock && it.estimated_cost_cny > 0)
      .sort((a, b) => b.estimated_cost_cny - a.estimated_cost_cny);

    if (paid.length === 0 || totalCost <= 0) {
      return {
        arcs: [] as Array<GaugeSlice & { path: string }>,
        tailSlice: null as GaugeSlice | null,
        legendSlices: [] as GaugeSlice[],
      };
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

    // Allocate angular spans across [180, 344] with 5deg gaps so amber pill at y=93 stays cleanly isolated
    const startAngle = 180;
    const endAngle = 344;
    const gapDeg = 5;
    const totalAvailable = endAngle - startAngle - gapDeg * Math.max(0, mainSlices.length - 1);
    const minArc = Math.min(18, totalAvailable / Math.max(1, mainSlices.length));
    const mainSum = mainSlices.reduce((acc, s) => acc + s.cost, 0) || 1;
    const rawSpans = mainSlices.map((s) =>
      Math.max(minArc, (s.cost / mainSum) * totalAvailable),
    );
    const spanSum = rawSpans.reduce((a, b) => a + b, 0);
    const normSpans = rawSpans.map((sp) => (sp / spanSum) * totalAvailable);

    let cursor = startAngle;
    const arcList = mainSlices.map((s, idx) => {
      const a0 = cursor;
      const a1 = idx === mainSlices.length - 1 ? endAngle : a0 + normSpans[idx];
      cursor = a1 + gapDeg;
      return {
        ...s,
        path: buildAnnularSectorPath(110, 100, 66, 84, a0, a1, 3.5),
      };
    });

    return {
      arcs: arcList,
      tailSlice: tail,
      legendSlices: tail ? [...mainSlices, tail] : mainSlices,
    };
  })();

  const formattedTotal = formatCostDisplay(totalCost);

  return (
    <section className="flex min-w-0 flex-col justify-between gap-[10px] overflow-hidden rounded-[16px] border border-white/90 bg-white/90 px-[18px] py-[16px] shadow-[0_2px_12px_rgba(37,99,235,0.04)] backdrop-blur-md dark:border-hairline dark:bg-surface">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
            服务商费用构成
          </h3>
          <p className="text-[11px] text-ink-muted">按非演示云端账单占比分布</p>
        </div>
        <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-[#EFF6FF] text-brand dark:bg-subtle dark:text-brand-hover">
          <PieChart className="h-3.5 w-3.5" />
        </span>
      </div>

      {loading && !data ? (
        <div className="flex min-h-[160px] items-center justify-center text-xs text-ink-muted">
          正在汇总服务商占比…
        </div>
      ) : arcs.length === 0 ? (
        <div className="flex min-h-[160px] flex-col items-center justify-center gap-1 rounded-[12px] bg-canvas/80 px-4 py-5 text-center text-xs text-ink-muted">
          <span>暂无非演示云端费用占比记录</span>
          <span className="text-[11px]">仅在有真实调用估算成本后绘制仪表占比</span>
        </div>
      ) : (
        <>
          <div className="relative mx-auto flex w-full max-w-[232px] flex-col items-center pt-0.5">
            <svg
              viewBox="0 0 220 112"
              className="h-[112px] w-[220px] overflow-visible"
              role="img"
              aria-label="服务商费用构成半圆仪"
            >
              {arcs.map((arc) => (
                <path key={arc.key} d={arc.path} fill={arc.color} stroke="none" />
              ))}
              {tailSlice ? (
                <rect
                  x="176"
                  y="93"
                  width="18"
                  height="7"
                  rx="3.5"
                  fill={AMBER_PILL_COLOR}
                />
              ) : null}
            </svg>
            <div className="pointer-events-none absolute inset-x-0 bottom-[10px] flex flex-col items-center text-center">
              <span className="text-[10.5px] font-medium text-[#64748B] dark:text-ink-muted">
                估算总支出
              </span>
              <span className="tabular-nums-strict text-[19px] font-extrabold leading-[23px] tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                {formattedTotal}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-[6px] border-t border-hairline/70 pt-2 sm:grid-cols-2">
            {legendSlices.map((item) => (
              <div
                key={item.key}
                className="flex min-w-0 items-center justify-between gap-2 overflow-hidden rounded-[8px] bg-[#F8FAFC]/85 px-2.5 py-1.5 text-[11px] dark:bg-canvas/70"
              >
                <span className="flex min-w-0 flex-1 items-center gap-1.5">
                  <span
                    className="h-[7px] w-[7px] shrink-0 rounded-full"
                    style={{ backgroundColor: item.color }}
                    aria-hidden="true"
                  />
                  <span className="min-w-0 truncate font-medium text-[#334155] dark:text-ink-primary">
                    {item.label}
                  </span>
                </span>
                <span className="tabular-nums-strict shrink-0 font-semibold text-[#0F172A] dark:text-ink-secondary">
                  {item.pct.toFixed(1)}%
                </span>
              </div>
            ))}
          </div>
        </>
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
      className="overflow-hidden rounded-[16px] border border-white/90 bg-white/90 shadow-[0_2px_12px_rgba(37,99,235,0.04)] backdrop-blur-md dark:border-hairline dark:bg-surface"
    >
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-[20px] py-[9px]">
        <div className="flex flex-wrap items-center gap-2.5">
          <h3 className="text-[14px] font-bold leading-[20px] text-ink-primary">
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
          <table className="w-full divide-y divide-hairline text-left text-[12px]">
            <thead className="bg-canvas/70 text-[11px] font-medium text-ink-secondary">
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
                      className={cn('h-[32px]', item.is_mock && 'bg-canvas/55')}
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
                  参考单价更新于 {data?.pricing_updated_at ?? '2026-12-06'}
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
