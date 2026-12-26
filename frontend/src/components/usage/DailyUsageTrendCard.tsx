import { useId, useMemo, useState } from 'react';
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
  { value: 'cost', label: '预估费用' },
  { value: 'asr', label: '语音时长' },
  { value: 'llm', label: '大模型' },
  { value: 'embedding', label: '向量' },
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

  const gradientId = useId();
  const days = useMemo(() => data?.days ?? [], [data]);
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

  const hoveredDay =
    hoveredIndex !== null && hoveredIndex >= 0 && hoveredIndex < days.length
      ? days[hoveredIndex]
      : null;

  const isDense = days.length > 10;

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


  const axisStep = 10 ** Math.floor(Math.log10((maxValue || 1) / 3));
  const upper = Math.ceil((maxValue || 1) / (3 * axisStep)) * axisStep * 3;
  const y = (value: number) => (1 - value / upper) * 100;
  const x = (idx: number) => days.length < 2 ? 50 : 100 * idx / (days.length - 1);
  const line = values.map((v, idx) => `${idx ? 'L' : 'M'} ${x(idx)} ${y(v)}`).join(' ');
  const ticks = isDense ? denseTicks : days.map((d,index)=>({index,date:d.date}));
  const optClass = (active: boolean) => cn('rounded-md px-2.5 py-1 text-[13px] whitespace-nowrap',
    active ? 'bg-surface font-medium shadow-sm' : 'text-ink-muted hover:text-ink-primary');
  return (
    <section data-testid="usage-daily-trend-card" className="flex min-h-[280px] min-w-0 flex-col gap-3 overflow-hidden rounded-[14px] border border-hairline px-5 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">按日趋势</h3>
        <span className="sr-only" data-testid="usage-daily-tz-badge">本机自然日 · {tzLabel}</span>
        <div role="group" aria-label="趋势统计指标" className="inline-flex rounded-lg bg-subtle p-[3px]">
          {METRIC_OPTIONS.map(opt=><button key={opt.value} type="button" aria-pressed={metric===opt.value}
            data-testid={`usage-daily-metric-${opt.value}`} onClick={()=>{setHoveredIndex(null);setMetric(opt.value);}}
            className={optClass(metric===opt.value)}>{opt.label}</button>)}
        </div>
        <div role="group" aria-label="趋势时间窗" className="ml-auto inline-flex rounded-lg bg-subtle p-[3px]">
          {RANGE_OPTIONS.map(opt=><button key={opt.value} type="button" aria-pressed={range===opt.value}
            data-testid={`usage-daily-range-${opt.value}`} onClick={()=>{setHoveredIndex(null);onRangeChange(opt.value);}}
            className={optClass(range===opt.value)}>{opt.label}</button>)}
        </div>
      </div>
      {error ? (
        <div
          data-testid="usage-daily-error"
          className="flex items-center justify-between gap-3 rounded-[10px] border border-status-danger/25 bg-danger-soft px-4 py-4"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
            <div className="space-y-0.5">
              <p className="text-[12.5px] font-semibold text-status-danger">
                未能加载按日趋势
              </p>
              <p className="text-[11.5px] text-ink-secondary">
                {error}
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
            开始会议或导入知识库文档后，这里会显示本机记录的模型用量与预估费用。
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

        <div data-testid="usage-daily-chart" onMouseLeave={() => setHoveredIndex(null)}
          className="relative flex-1 pb-8 pl-[62px] pr-6 pt-6 text-xs text-ink-muted">
          {metric==='llm' && <div className="absolute right-0 top-0 flex gap-4">
            <span className="text-speaker-purple">■ 输入</span><span className="text-brand">■ 输出</span>
          </div>}
          <div className="relative h-full min-h-[142px]">
            {[0,1,2,3].map(step => (
              <div key={step} className="absolute w-full border-t border-dashed border-hairline" style={{bottom:`${step*100/3}%`}}>
                <span className="absolute right-full mr-4 -translate-y-1/2 whitespace-nowrap">{formatAxisTick(upper*step/3,metric)}</span>
              </div>
            ))}
            {metric === 'cost' && (
              <svg data-testid="usage-cost-area" className="absolute inset-0 h-full w-full overflow-visible" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                <defs>
                  <linearGradient id={gradientId} x1="0" x2="0" y1="0" y2="1" className="text-brand">
                    <stop offset="0%" stopColor="currentColor" stopOpacity=".2"/>
                    <stop offset="100%" stopColor="currentColor" stopOpacity=".015"/>
                  </linearGradient>
                </defs>
                <path d={`${line} V100 H${x(0)} Z`} fill={`url(#${gradientId})`}/>
                <path d={line} className="stroke-brand" fill="none" strokeWidth="2.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
              </svg>
            )}
            {days.map((day,idx)=>{
              const v=values[idx], active=idx===hoveredIndex;
              return (
                <button key={day.date} type="button" data-testid={`usage-daily-bar-${day.date}`}
                  data-zero={v === 0} aria-label={`${day.date} ${formatMetricBarLabel(v,metric)}`}
                  onMouseEnter={()=>setHoveredIndex(idx)} onFocus={()=>setHoveredIndex(idx)}
                  onBlur={()=>setHoveredIndex(null)} onKeyDown={e=>{if(e.key==='Escape')setHoveredIndex(null);}}
                  className="absolute bottom-0 flex h-full max-w-[72px] -translate-x-1/2 items-end justify-center rounded-md focus-visible:outline-brand"
                  style={{left:`${x(idx)}%`,width:`${100/days.length}%`}}>
                  {metric==='cost'||!v ? <span className={cn('absolute h-2 w-2 translate-y-1/2 rounded-full border-2 border-brand bg-surface',
                    !v && metric!=='cost' && 'border-ink-muted',active && 'scale-150',idx===days.length-1 && metric==='cost' && 'bg-brand ring-2 ring-surface')}
                    style={{bottom:`${100-y(v)}%`}}/> :
                  <span className={cn('relative w-[60%] max-w-[34px] overflow-hidden rounded-t-md',
                    metric==='asr'?'bg-status-success':metric==='embedding'?'bg-speaker-teal':'bg-speaker-purple',!active&&'opacity-80')}
                    style={{height:`${100-y(v)}%`}}>
                    {metric==='llm' && <span className="absolute inset-x-0 top-0 bg-brand" style={{height:`${100*day.llm_output_tokens/v}%`}}/>}
                  </span>}
                </button>
              );
            })}
            {metric==='cost' && days.length>0 && <strong className="pointer-events-none absolute -translate-x-1/2 -translate-y-full whitespace-nowrap pb-2 text-brand"
              style={{left:`${x(days.length-1)}%`,top:`${y(values[days.length-1])}%`}}>{formatCompactBarCost(values[days.length-1])}</strong>}
            <div data-testid="usage-daily-xaxis" className="absolute top-full mt-3 w-full">
              {ticks.map(({index,date})=><span key={date} className="absolute -translate-x-1/2 whitespace-nowrap" style={{left:`${x(index)}%`}}>{formatShortDate(date)}</span>)}
            </div>
            {hoveredDay && hoveredIndex!==null && (
              <div role="tooltip" data-testid="usage-daily-hover-tooltip" className="pointer-events-none absolute top-0 z-10 space-y-2 rounded-xl border border-hairline bg-surface px-4 py-3 shadow-popover"
                style={x(hoveredIndex)>50?{right:`calc(${100-x(hoveredIndex)}% + 22px)`}:{left:`calc(${x(hoveredIndex)}% + 22px)`}}>
                <div className="font-semibold text-ink-primary">{hoveredDay.date}{hoveredIndex===peakIndex?'（峰值）':''}</div>
                <div className="font-semibold text-brand">{formatCostDisplay(hoveredDay.estimated_cost_cny)}</div>
                <div>ASR {formatAsrDurationShort(hoveredDay.asr_audio_s)} · LLM {formatTokenCompact(hoveredDay.llm_input_tokens + hoveredDay.llm_output_tokens)}</div>
                <div>向量 {formatTokenCompact(hoveredDay.embedding_tokens)} · {hoveredDay.has_mock_usage?'含演示用量':'不含 Mock'}</div>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
