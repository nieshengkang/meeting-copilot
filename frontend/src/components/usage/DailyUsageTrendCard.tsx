import { useMemo, useState } from 'react';
import { AlertCircle, BarChart3, RefreshCw } from 'lucide-react';
import type { DailyUsageItem, DailyUsageRange, UsageDailyResponse } from '../../types/contract';
import { UsageChartSkeleton } from '../ui/Skeleton';
import { cn } from '../ui/cn';
import {
  formatAsrDurationShort,
  formatCompactBarCost,
  formatCostDisplay,
  formatShortDate,
  formatTokenCompact,
} from './usageFormatters';

export type DailyTrendMetric = 'cost' | 'asr' | 'llm' | 'embedding';

export interface DailyUsageTrendCardProps {
  data: UsageDailyResponse | null;
  range: DailyUsageRange;
  onRangeChange: (next: DailyUsageRange) => void;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  tzLabel: string;
  onNavigateToSettings?: () => void;
  onNavigateToMeeting?: () => void;
}

const RANGE_OPTIONS: Array<{ value: DailyUsageRange; label: string }> = [
  { value: '7d', label: '近 7 日' },
  { value: '30d', label: '近 30 日' },
  { value: 'month', label: '本月' },
];

const METRIC_OPTIONS: Array<{ value: DailyTrendMetric; label: string }> = [
  { value: 'cost', label: '预估费用 (¥)' },
  { value: 'asr', label: 'ASR 时长' },
  { value: 'llm', label: 'LLM Token' },
  { value: 'embedding', label: '向量 Token' },
];

function getMetricValue(day: DailyUsageItem, metric: DailyTrendMetric): number {
  if (metric === 'asr') {
    return day.asr_audio_s / 60;
  }
  if (metric === 'llm') {
    return day.llm_input_tokens + day.llm_output_tokens;
  }
  if (metric === 'embedding') {
    return day.embedding_tokens;
  }
  return day.estimated_cost_cny;
}

function formatMetricBarLabel(value: number, metric: DailyTrendMetric): string {
  if (value <= 0) {
    return metric === 'cost' ? '¥0' : '0';
  }
  if (metric === 'cost') {
    return formatCompactBarCost(value);
  }
  if (metric === 'asr') {
    return value >= 1 ? `${Math.round(value)}m` : `${Math.round(value * 60)}s`;
  }
  return formatTokenCompact(Math.round(value));
}

function formatAxisTick(value: number, metric: DailyTrendMetric): string {
  if (value <= 0) {
    if (metric === 'cost') return '¥0.0';
    if (metric === 'asr') return '0m';
    return '0';
  }
  if (metric === 'cost') {
    return value >= 0.1 ? `¥${value.toFixed(1)}` : `¥${value.toFixed(3)}`;
  }
  if (metric === 'asr') {
    return `${Math.round(value)}m`;
  }
  return formatTokenCompact(Math.round(value));
}

export function DailyUsageTrendCard({
  data,
  range,
  onRangeChange,
  loading,
  error,
  onRetry,
  tzLabel,
  onNavigateToSettings,
  onNavigateToMeeting,
}: DailyUsageTrendCardProps) {
  const [metric, setMetric] = useState<DailyTrendMetric>('cost');
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);

  const days = data?.days ?? [];
  const hasAnyRecord = useMemo(
    () =>
      days.some(
        (d) =>
          d.estimated_cost_cny > 0 ||
          d.asr_audio_s > 0 ||
          d.llm_input_tokens > 0 ||
          d.llm_output_tokens > 0 ||
          d.embedding_tokens > 0,
      ),
    [days],
  );

  const values = useMemo(
    () => days.map((d) => getMetricValue(d, metric)),
    [days, metric],
  );

  const maxValue = useMemo(() => {
    const peak = values.reduce((acc, v) => (v > acc ? v : acc), 0);
    return peak > 0 ? peak : 0;
  }, [values]);

  const peakIndex = useMemo(() => {
    if (days.length === 0 || maxValue <= 0) {
      return -1;
    }
    let idx = 0;
    for (let i = 1; i < values.length; i += 1) {
      if (values[i] > values[idx]) {
        idx = i;
      }
    }
    return idx;
  }, [days.length, maxValue, values]);

  const activeIndex =
    hoveredIndex !== null && hoveredIndex >= 0 && hoveredIndex < days.length
      ? hoveredIndex
      : peakIndex;

  const hoveredDay =
    hoveredIndex !== null && hoveredIndex >= 0 && hoveredIndex < days.length
      ? days[hoveredIndex]
      : null;

  const isDense = days.length > 10;
  const plotHeightPx = 116;
  const maxBarPx = isDense ? 100 : 92;

  const denseTicks = useMemo(() => {
    if (!isDense || days.length === 0) {
      return [];
    }
    const lastIdx = days.length - 1;
    const indices = new Set<number>([0, lastIdx]);
    const step = Math.max(1, Math.round(lastIdx / 5));
    for (let i = step; i < lastIdx; i += step) {
      if (lastIdx - i >= Math.ceil(step / 2)) {
        indices.add(i);
      }
    }
    return [...indices]
      .sort((a, b) => a - b)
      .map((i) => ({ index: i, date: days[i].date }));
  }, [days, isDense]);

  return (
    <section
      data-testid="usage-daily-trend-card"
      className="flex min-w-0 flex-col justify-between gap-[12px] overflow-hidden rounded-[16px] border border-white/90 bg-white/90 px-[20px] py-[16px] shadow-[0_2px_12px_rgba(37,99,235,0.04)] backdrop-blur-md dark:border-hairline dark:bg-surface"
    >
      {/* Header: Title + Timezone badge + Range Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h3 className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
            按日用量趋势
          </h3>
          <span
            data-testid="usage-daily-tz-badge"
            className="rounded-full bg-[#EFF6FF] px-[8px] py-[2px] text-[11px] font-medium leading-[15px] text-brand dark:bg-subtle dark:text-ink-muted"
          >
            本机自然日 · {tzLabel}
          </span>
        </div>

        <div
          role="tablist"
          aria-label="趋势时间窗"
          className="inline-flex items-center gap-[2px] rounded-full bg-subtle p-[3px]"
        >
          {RANGE_OPTIONS.map((opt) => {
            const active = range === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`usage-daily-range-${opt.value}`}
                onClick={() => {
                  setHoveredIndex(null);
                  onRangeChange(opt.value);
                }}
                className={cn(
                  'rounded-full px-[10px] py-[3px] text-[11.5px] leading-[16px] transition-all',
                  active
                    ? 'bg-white font-semibold text-brand shadow-xs dark:bg-surface dark:text-brand-hover'
                    : 'font-normal text-ink-secondary hover:text-ink-primary',
                )}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Metric Tabs + Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="tablist"
          aria-label="趋势统计指标"
          className="flex flex-wrap items-center gap-[6px]"
        >
          {METRIC_OPTIONS.map((opt) => {
            const active = metric === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`usage-daily-metric-${opt.value}`}
                onClick={() => setMetric(opt.value)}
                className={cn(
                  'rounded-full px-[10px] py-[3px] text-[11.5px] leading-[16px] transition-colors',
                  active
                    ? 'bg-[#2563EB] font-semibold text-white shadow-[0_2px_6px_rgba(37,99,235,0.22)]'
                    : 'bg-subtle font-normal text-ink-secondary hover:text-ink-primary',
                )}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-3 text-[11px] text-ink-muted">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-[7px] w-[7px] rounded-full bg-brand" />
            <span>真实云端估算</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-[7px] w-[7px] rounded-full bg-border-soft" />
            <span>零用量补零日</span>
          </span>
        </div>
      </div>

      {/* Body: Error / Loading / Honest Empty / Real Bar Chart */}
      {error ? (
        <div
          data-testid="usage-daily-error"
          className="flex items-center justify-between gap-3 rounded-[10px] border border-status-danger/25 bg-danger-soft px-4 py-4"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
            <div className="space-y-0.5">
              <p className="text-[12.5px] font-semibold text-status-danger">
                本地用量聚合接口加载失败（/api/v1/usage/daily）
              </p>
              <p className="text-[11.5px] text-ink-secondary">
                未回退为模拟图表：{error}
              </p>
            </div>
          </div>
          <button
            type="button"
            data-testid="usage-daily-retry-btn"
            onClick={onRetry}
            className="inline-flex shrink-0 items-center gap-1 rounded-[8px] border border-border-soft bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-subtle"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>重试加载</span>
          </button>
        </div>
      ) : loading && days.length === 0 ? (
        <UsageChartSkeleton label="正在聚合本地按日用量统计…" />
      ) : !data || !hasAnyRecord ? (
        <div
          data-testid="usage-daily-empty"
          className="flex min-h-[184px] flex-col items-center justify-center gap-2 rounded-[10px] border border-hairline bg-canvas px-6 py-5 text-center"
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-full border border-hairline bg-surface text-ink-secondary">
            <BarChart3 className="h-5 w-5" />
          </div>
          <p className="text-[13.5px] font-bold text-ink-primary">
            所选时间窗内暂无云端计费记录
          </p>
          <p className="max-w-[440px] text-[11.5px] leading-[17px] text-ink-secondary">
            开始一次真实会议或导入知识库文档后，将自动按本机自然日与服务商聚合统计；不展示任何示例柱图或估算假数。
          </p>
          {onNavigateToMeeting || onNavigateToSettings ? (
            <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
              {onNavigateToMeeting ? (
                <button
                  type="button"
                  onClick={onNavigateToMeeting}
                  className="rounded-[8px] border border-border-soft bg-surface px-3 py-1 text-[12px] font-medium text-ink-primary hover:bg-subtle"
                >
                  去开始会议
                </button>
              ) : null}
              {onNavigateToSettings ? (
                <button
                  type="button"
                  onClick={onNavigateToSettings}
                  className="rounded-[8px] border border-border-soft bg-surface px-3 py-1 text-[12px] font-medium text-ink-primary hover:bg-subtle"
                >
                  检查模型配置
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : (
        <div
          data-testid="usage-daily-chart"
          onMouseLeave={() => setHoveredIndex(null)}
          className="flex min-w-0 items-stretch gap-2 pt-2"
        >
          {/* Y-Axis */}
          <div className="tabular-nums-strict flex w-[42px] shrink-0 flex-col justify-between pb-[24px] text-right text-[10.5px] leading-[14px] text-ink-muted">
            <span>{formatAxisTick(maxValue, metric)}</span>
            <span>{formatAxisTick(maxValue / 2, metric)}</span>
            <span>{formatAxisTick(0, metric)}</span>
          </div>

          {/* Plot Columns + Floating Hover Popover + Separate X-Axis */}
          <div className="relative flex min-w-0 flex-1 flex-col">
            <div
              className="relative w-full"
              style={{ height: `${plotHeightPx}px` }}
            >
              {/* Background gridlines */}
              <div className="pointer-events-none absolute inset-0 flex flex-col justify-between">
                <div className="border-t border-hairline" />
                <div className="border-t border-hairline" />
                <div className="border-t border-border-soft" />
              </div>

              {/* Floating Hover Tooltip Popover (1:1 Figma Screen L) */}
              {hoveredDay && hoveredIndex !== null ? (() => {
                const centerPct = ((hoveredIndex + 0.5) / Math.max(1, days.length)) * 100;
                const placeLeft = centerPct >= 50;
                const offsetPx = isDense ? 14 : 26;
                const posStyle = placeLeft
                  ? { right: `calc(${(100 - centerPct).toFixed(2)}% + ${offsetPx}px)`, top: '4px' }
                  : { left: `calc(${centerPct.toFixed(2)}% + ${offsetPx}px)`, top: '4px' };
                const totalLlm = hoveredDay.llm_input_tokens + hoveredDay.llm_output_tokens;
                return (
                  <div
                    data-testid="usage-daily-hover-tooltip"
                    role="tooltip"
                    style={posStyle}
                    className="pointer-events-none absolute z-20 w-max max-w-[232px] rounded-[8px] border border-border-soft bg-surface/95 px-[11px] py-[7px] shadow-card backdrop-blur-sm"
                  >
                    <div className="flex items-center justify-between gap-2.5">
                      <span className="tabular-nums-strict text-[11.5px] font-bold leading-[16px] text-ink-primary">
                        {hoveredDay.date}
                        {peakIndex === hoveredIndex ? '（峰值）' : ''}
                      </span>
                      <span className="tabular-nums-strict text-[12px] font-bold leading-[16px] text-brand dark:text-brand-hover">
                        {formatCostDisplay(hoveredDay.estimated_cost_cny)}
                      </span>
                    </div>
                    <p className="tabular-nums-strict mt-[2px] text-[10.5px] leading-[15px] text-ink-secondary">
                      ASR {formatAsrDurationShort(hoveredDay.asr_audio_s)} · LLM{' '}
                      {formatTokenCompact(totalLlm)}
                    </p>
                    <p className="tabular-nums-strict text-[10.5px] leading-[15px] text-ink-muted">
                      向量 {formatTokenCompact(hoveredDay.embedding_tokens)} ·{' '}
                      {hoveredDay.has_mock_usage ? '含演示用量' : '不含 Mock'}
                    </p>
                  </div>
                );
              })() : null}

              <div
                className={cn(
                  'relative z-10 flex h-full w-full min-w-0 items-end',
                  isDense ? 'gap-[3px] px-0.5' : 'justify-around gap-2 px-1',
                )}
              >
                {days.map((day, idx) => {
                  const val = values[idx] ?? 0;
                  const isZero = val <= 0;
                  const isActive = activeIndex === idx;
                  const barHeightPx =
                    !isZero && maxValue > 0
                      ? Math.max(8, Math.round((val / maxValue) * maxBarPx))
                      : 3;

                  return (
                    <button
                      key={day.date}
                      type="button"
                      data-testid={`usage-daily-bar-${day.date}`}
                      data-zero={isZero ? 'true' : 'false'}
                      aria-label={`${day.date} ${formatMetricBarLabel(val, metric)}`}
                      onMouseEnter={() => setHoveredIndex(idx)}
                      onFocus={() => setHoveredIndex(idx)}
                      onClick={() => setHoveredIndex(idx)}
                      className={cn(
                        'group flex h-full min-w-0 flex-1 flex-col items-center justify-end focus:outline-none',
                        !isDense && 'max-w-[64px]',
                      )}
                    >
                      {!isDense ? (
                        <span
                          className={cn(
                            'tabular-nums-strict mb-1 max-w-full truncate text-[10.5px] leading-[14px]',
                            isActive
                              ? 'font-bold text-brand dark:text-brand-hover'
                              : isZero
                                ? 'text-ink-muted'
                                : 'font-medium text-ink-secondary',
                          )}
                        >
                          {formatMetricBarLabel(val, metric)}
                        </span>
                      ) : null}
                      <div
                        className={cn(
                          'bar-rect shrink-0 transition-all',
                          isDense
                            ? 'w-full max-w-[12px] rounded-t-[4px]'
                            : 'w-[34px] max-w-full rounded-t-[8px]',
                          isZero
                            ? 'rounded-[2px] bg-[#E2E8F0] dark:bg-border-soft'
                            : isActive
                              ? 'bg-gradient-to-b from-[#2563EB] to-[#60A5FA] shadow-[0_4px_12px_rgba(37,99,235,0.24)]'
                              : 'bg-[#DCE6F3] group-hover:bg-[#93C5FD] dark:bg-brand/35',
                        )}
                        style={{ height: `${barHeightPx}px` }}
                      />
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Dedicated X-Axis Label Row */}
            {isDense ? (
              <div
                data-testid="usage-daily-xaxis"
                className="tabular-nums-strict mt-[6px] flex h-[18px] w-full min-w-0 items-center justify-between text-[10.5px] leading-[16px] text-ink-muted"
              >
                {denseTicks.map((tick) => {
                  const isActive = activeIndex === tick.index;
                  return (
                    <span
                      key={tick.date}
                      className={cn(
                        'shrink-0',
                        isActive && 'font-bold text-brand dark:text-brand-hover',
                      )}
                    >
                      {formatShortDate(tick.date)}
                    </span>
                  );
                })}
              </div>
            ) : (
              <div
                data-testid="usage-daily-xaxis"
                className="tabular-nums-strict mt-[6px] flex h-[18px] w-full min-w-0 justify-around gap-2 px-1 text-[10.5px] leading-[16px]"
              >
                {days.map((day, idx) => {
                  const isActive = activeIndex === idx;
                  const isToday = idx === days.length - 1;
                  return (
                    <span
                      key={day.date}
                      className={cn(
                        'min-w-0 flex-1 max-w-[64px] truncate text-center',
                        isActive
                          ? 'font-bold text-brand dark:text-brand-hover'
                          : 'text-ink-muted',
                      )}
                    >
                      {formatShortDate(day.date)}
                      {isToday ? ' 今日' : ''}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
