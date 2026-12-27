import { useState } from 'react';
import { AlertCircle, CircleHelp, PieChart, RefreshCw } from 'lucide-react';
import type {
  ProviderUsageRange,
  UsageByProviderResponse,
  UsageSummaryResponse,
} from '../../types/contract';
import { Badge, Button, Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter, Switch, UsageTableSkeleton } from '../ui';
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
  range: ProviderUsageRange;
  loading: boolean;
}


const COLORS = ['#347af5', '#15b5b6', '#8a71f4', '#F59E0B'];

export function ProviderCostShareGaugeCard({data,range,loading}: ProviderCostShareGaugeCardProps) {
  const amounts = new Map<string, {cost: number; models: number}>();
  for (const row of data?.items ?? []) {
    if (row.is_mock || row.estimated_cost_cny <= 0) continue;
    const name = formatProviderDisplayName(row.provider,'',row.kind,false).split(' · ')[0];
    const entry = amounts.get(name) ?? {cost:0, models:0};
    amounts.set(name,{cost:entry.cost + row.estimated_cost_cny, models:entry.models + 1});
  }
  const rows = Array.from(amounts, ([name, value]) => ({name,...value})).sort((a,b) => b.cost-a.cost);
  const total = rows.reduce((n,row) => n+row.cost,0);
  if (rows.length > COLORS.length) {
    const extra = rows.splice(COLORS.length - 1);
    rows.push({name:`其他 ${extra.length} 家`,cost:extra.reduce((n,s)=>n+s.cost,0),models:extra.reduce((n,s)=>n+s.models,0)});
  }
  return (
    <section className="ling-usage-panel ling-usage-share">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-base font-semibold">
          服务商费用构成
          <PieChart className="text-brand" size={16} />
        </h3>
        <span className="text-xs text-ink-muted">{formatProviderRangeLabel(range)} · 不含演示用量</span>
      </div>
      {loading && !data ? (
        <div className="m-auto h-36 w-36 animate-pulse rounded-full border-[18px] border-subtle" aria-label="正在汇总服务商占比" />
      ) : !total ? (
        <div className="my-auto py-8 text-center text-sm text-ink-muted">{data ? '暂无非演示云端费用占比记录' : '服务商费用暂不可用'}</div>
      ) : (
        <>
          <div className="ling-share-layout">
            <svg viewBox="0 0 166 166" className="ling-share-ring" role="img" aria-label="服务商费用构成">
              {rows.map(({name,cost},idx) => {
                const offset=rows.slice(0,idx).reduce((sum,row)=>sum+row.cost,0)/total*100;
                return <circle key={name} cx={83} cy={83} r={66} pathLength={100}
                  fill="none" stroke={COLORS[idx]} strokeWidth={18} transform="rotate(-90 83 83)"
                  strokeDasharray={`${100*cost/total} 100`} strokeDashoffset={-offset}/>;
              })}
              <text x={83} y={78} className="fill-ink-muted text-xs" textAnchor="middle">估算合计</text>
              <text x={83} y={103} className="fill-ink-primary font-semibold" fontSize={Math.min(22,162/formatCostDisplay(total).length)} textAnchor="middle">{formatCostDisplay(total)}</text>
            </svg>
            <ul className="min-w-0 flex-1 divide-y divide-hairline text-[13px]">
              {rows.map(({name,cost,models},idx) => (
                <li key={name} className="py-2 first:pt-0 last:pb-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{background:COLORS[idx]}}/>
                    <span className="truncate" title={name}>{name}</span>
                    <strong className="ml-auto whitespace-nowrap">{formatCostDisplay(cost)}</strong>
                  </div>
                  <div className="ml-[18px] text-xs text-ink-muted">{(100*cost/total).toFixed(1)}% · {models} 个模型</div>
                </li>
              ))}
            </ul>
          </div>
          <p className="text-xs text-ink-muted">按服务商汇总调用费用，含已切换的历史模型。</p>
        </>
      )}
    </section>
  );
}

export function ProviderUsageRangeControl({range,onRangeChange}: {
  range: ProviderUsageRange; onRangeChange: (next:ProviderUsageRange)=>void;
}) {
  return (
    <div role="group" aria-label="服务商拆分时间窗" className="inline-flex rounded-lg bg-subtle p-[3px] text-[13px]">
      {(['30d','month','all'] as const).map(key=>(
        <button key={key} type="button" aria-pressed={range===key} data-testid={`usage-provider-range-${key}`}
          className={cn('rounded-md px-3 py-1',range===key?'bg-surface font-medium shadow-sm':'text-ink-muted hover:text-ink-primary')}
          onClick={()=>onRangeChange(key)}>{formatProviderRangeLabel(key)}</button>
      ))}
    </div>
  );
}

export function ProviderCostBreakdownCard({
  data,
  summaryFallback,
  range,
  includeMock,
  onIncludeMockChange,
  showDevMockToggle,
  loading,
  error,
  onRetry,
  currentAsrProvider,
  omitTestId = false,
}: ProviderCostBreakdownCardProps) {
  const [showPricing,setShowPricing] = useState(false);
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
          {showDevMockToggle && (
            <label className="flex cursor-pointer items-center gap-2 text-xs text-ink-secondary">
              DEV · 包含演示用量
              <Switch data-testid="usage-include-mock-switch" aria-label="包含演示用量" checked={includeMock} onCheckedChange={onIncludeMockChange}/>
            </label>
          )}
          <button type="button" onClick={()=>setShowPricing(true)} className="flex items-center gap-1.5 text-[13px] text-brand">
            <CircleHelp size={15}/>参考单价与计费方式
          </button>
        </div>
      </div>
      <Dialog open={showPricing} onOpenChange={setShowPricing}>
        <DialogContent className="max-h-[90vh] max-w-[570px] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>参考单价与计费方式</DialogTitle>
            <DialogDescription>本机按参考价估算，仅对新记录生效。套餐、折扣等以服务商账单为准。</DialogDescription>
          </DialogHeader>
          <div className="max-h-[42vh] space-y-3 overflow-auto rounded-xl bg-canvas p-4 text-[13px]">
            {items.map(item=><div key={[item.kind,item.provider,item.model,item.is_mock].join(':')} className="flex flex-wrap justify-between gap-2">
              <span className="break-all text-ink-secondary">{formatProviderDisplayName(item.provider,item.model,item.kind,item.is_mock)}</span>
              <strong>{item.unit_price_ref.label}{item.kind === 'llm' && !item.is_mock && ' / 千 Token'}</strong>
            </div>)}
            {items.length===0 && <p>当前时间范围内暂无单价记录。</p>}
          </div>
          <p className="text-sm text-ink-secondary">系统声和麦克风分别计时。两路都连续识别 42 分钟，合计时长就是 84 分钟。更换服务商后仍保留原模型的用量记录。</p>
          <DialogFooter><Button onClick={()=>setShowPricing(false)}>知道了</Button></DialogFooter>
        </DialogContent>
      </Dialog>
      {/* Table Body */}
      {error ? (
        <div
          data-testid="usage-provider-error"
          className="flex items-center justify-between gap-3 bg-danger-soft px-[20px] py-4"
        >
          <div className="flex items-center gap-2 text-xs text-status-danger">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>加载服务商费用明细失败：{error}</span>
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
                            {item.unit_price_ref.label}{item.kind === 'llm' && !item.is_mock && ' / 千 Token'}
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
            <tfoot className="border-t border-hairline bg-surface">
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
