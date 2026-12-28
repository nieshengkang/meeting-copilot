import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, AudioLines, CalendarDays, FlaskConical, Layers, RefreshCw, SlidersHorizontal, Sparkles, Wallet } from 'lucide-react';
import { Badge, EmptyState, UsageKpiSkeletonRow, cn } from '../components/ui';
import { Ling } from '../components/Ling';
import '../components/usage/usage.css';
import { DailyUsageTrendCard, getMetricValue, type DailyTrendMetric } from '../components/usage/DailyUsageTrendCard';
import {
  ProviderCostBreakdownCard,
  ProviderUsageRangeControl,
  ProviderCostShareGaugeCard,
} from '../components/usage/ProviderCostBreakdownCard';
import {
  formatAsrDurationShort,
  formatTokenCompact,
  formatUsageWindow,
  formatCostLabel,
  formatDailyRangeLabel,
  formatProviderRangeLabel,
  formatProviderDisplayName,
  formatTzOffsetLabel,
  getLocalTzOffsetMinutes,
} from '../components/usage/usageFormatters';
import { useDeferredLoading } from '../hooks/useDeferredLoading';
import { ApiClientError } from '../services/apiClient';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import { useMeetingStore } from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';
import type {
  DailyUsageItem,
  DailyUsageRange,
  ProviderUsageRange,
  UsageByProviderResponse,
  UsageDailyResponse,
  UsageSummaryResponse,
} from '../types/contract';

const metrics = [
  { id: 'cost', label: '预估总费用', Icon: Wallet, testId: 'usage-total-card' },
  { id: 'asr', label: '语音识别时长', Icon: AudioLines, testId: 'usage-asr-card' },
  { id: 'llm', label: '大模型 Token', Icon: Sparkles, testId: 'usage-llm-card' },
  { id: 'embedding', label: '向量 Token', Icon: Layers, testId: 'usage-embedding-card' },
] as const;

// The miniatures mirror the daily trend. The large figures retain the independent provider window.
function Sparkline({ days, metric }: { days: DailyUsageItem[]; metric: DailyTrendMetric }) {
  const values = days.map(day => getMetricValue(day, metric));
  const peak = Math.max(0, ...values);
  if (!peak || days.length < 2) return null;
  const points = values.map((value, i) => `${i * 84 / (days.length - 1)},${29 - 25 * value / peak}`).join(' ');
  const gradient = 'usage-fill-' + metric;
  return (
    <span className="ling-spark-window" aria-hidden="true">
      <svg className="ling-spark" aria-hidden="true" viewBox="0 0 84 32" preserveAspectRatio="none">
        <defs>
          <linearGradient id={gradient} x2="0%" y2="100%">
            <stop stopColor="currentColor" stopOpacity=".27" />
            <stop offset="1" stopColor="currentColor" stopOpacity="0" />
          </linearGradient>
        </defs>
        <polygon points={`0,32 ${points} 84,32`} fill={`url(#${gradient})`} />
        <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
      </svg>
    </span>
  );
}

export interface UsageOverviewPageProps {
  onNavigateToSettings?: () => void;
  onNavigateToMeeting?: () => void;
}

function isValidUsageSummary(val: unknown): val is UsageSummaryResponse {
  return Boolean(
    val &&
      typeof val === 'object' &&
      'total' in val &&
      (val as UsageSummaryResponse).total &&
      typeof (val as UsageSummaryResponse).total === 'object',
  );
}

function isValidUsageByProvider(val: unknown): val is UsageByProviderResponse {
  return Boolean(
    val &&
      typeof val === 'object' &&
      Array.isArray((val as UsageByProviderResponse).items) &&
      (val as UsageByProviderResponse).total &&
      typeof (val as UsageByProviderResponse).total === 'object',
  );
}

function isValidUsageDaily(val: unknown): val is UsageDailyResponse {
  return Boolean(
    val &&
      typeof val === 'object' &&
      Array.isArray((val as UsageDailyResponse).days),
  );
}

export function UsageOverviewPage({
  onNavigateToSettings,
  onNavigateToMeeting,
}: UsageOverviewPageProps) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const connection = useConnectionStore((s) => s.connection);
  const activeMeetingId = useMeetingStore((s) => s.meetingId);
  const activeMeetingTitle = useMeetingStore((s) => s.meetingTitle);
  const settings = useSettingsStore((s) => s.settings);

  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const isProduction = runtimeProfile === 'production';

  const [metric, setMetric] = useState<DailyTrendMetric>('cost');
  const [dailyRange, setDailyRange] = useState<DailyUsageRange>('7d');
  const [providerRange, setProviderRange] = useState<ProviderUsageRange>('30d');
  const [includeMock, setIncludeMock] = useState(false);

  const effectiveIncludeMock = isProduction ? false : includeMock;
  const tzOffsetMinutes = useMemo(() => getLocalTzOffsetMinutes(), []);
  const tzLabel = useMemo(
    () => formatTzOffsetLabel(tzOffsetMinutes),
    [tzOffsetMinutes],
  );

  const [usage, setUsage] = useState<UsageSummaryResponse | null>(null);
  const [providerData, setProviderData] =
    useState<UsageByProviderResponse | null>(null);
  const [dailyData, setDailyData] = useState<UsageDailyResponse | null>(null);

  const [summaryLoading, setSummaryLoading] = useState(false);
  const [providerLoading, setProviderLoading] = useState(false);
  const [dailyLoading, setDailyLoading] = useState(false);

  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [providerError, setProviderError] = useState<string | null>(null);
  const [dailyError, setDailyError] = useState<string | null>(null);

  const fetchSummary = useCallback(async () => {
    if (!apiClient || typeof apiClient.getUsageSummary !== 'function') {
      return;
    }
    setSummaryLoading(true);
    setSummaryError(null);
    try {
      const res = await apiClient.getUsageSummary(activeMeetingId ?? undefined);
      if (isValidUsageSummary(res)) {
        setUsage(res);
      }
    } catch (err) {
      if (
        activeMeetingId &&
        err instanceof ApiClientError &&
        (err.status === 404 || err.code === 'MEETING_NOT_FOUND')
      ) {
        try {
          const fallbackRes = await apiClient.getUsageSummary();
          if (isValidUsageSummary(fallbackRes)) {
            setUsage(fallbackRes);
          }
          return;
        } catch (fallbackErr) {
          setSummaryError(
            fallbackErr instanceof Error
              ? fallbackErr.message
              : String(fallbackErr),
          );
          return;
        }
      }
      setSummaryError(err instanceof Error ? err.message : String(err));
    } finally {
      setSummaryLoading(false);
    }
  }, [apiClient, activeMeetingId]);

  const fetchByProvider = useCallback(async () => {
    if (!apiClient || typeof apiClient.getUsageByProvider !== 'function') {
      return;
    }
    setProviderLoading(true);
    setProviderError(null);
    try {
      const res = await apiClient.getUsageByProvider({
        range: providerRange,
        tzOffsetMinutes,
        includeMock: effectiveIncludeMock,
      });
      if (isValidUsageByProvider(res)) {
        setProviderData(res);
      }
    } catch (err) {
      setProviderError(err instanceof Error ? err.message : String(err));
    } finally {
      setProviderLoading(false);
    }
  }, [apiClient, providerRange, tzOffsetMinutes, effectiveIncludeMock]);

  const fetchDaily = useCallback(async () => {
    if (!apiClient || typeof apiClient.getUsageDaily !== 'function') {
      return;
    }
    setDailyLoading(true);
    setDailyError(null);
    try {
      const res = await apiClient.getUsageDaily({
        range: dailyRange,
        tzOffsetMinutes,
        includeMock: effectiveIncludeMock,
      });
      if (isValidUsageDaily(res)) {
        setDailyData(res);
      }
    } catch (err) {
      setDailyError(err instanceof Error ? err.message : String(err));
    } finally {
      setDailyLoading(false);
    }
  }, [apiClient, dailyRange, tzOffsetMinutes, effectiveIncludeMock]);

  useEffect(() => {
    void fetchSummary();
  }, [fetchSummary]);

  useEffect(() => {
    void fetchByProvider();
  }, [fetchByProvider]);

  useEffect(() => {
    void fetchDaily();
  }, [fetchDaily]);

  const refreshAll = useCallback(() => {
    void Promise.all([fetchSummary(), fetchByProvider(), fetchDaily()]);
  }, [fetchSummary, fetchByProvider, fetchDaily]);

  const anyLoading = summaryLoading || providerLoading || dailyLoading;

  // Prefer real window-scoped KPI totals when /by-provider is available; fall back to /summary
  // so legacy summary-only environments remain intact without losing metrics.
  const kpiSource = providerData ? providerData.total : usage?.total ?? null;
  // Screen P · Tier 1 (< 300ms silent anti-flicker): bypass delay on cold empty load,
  // defer warm refreshes & range switches by 240ms so fast local queries never flash skeletons.
  const showKpiSkeleton = useDeferredLoading((summaryLoading || providerLoading) && !kpiSource, {
    delayMs: 240,
    immediate: !kpiSource,
  });
  const showDailySkeleton = useDeferredLoading(dailyLoading, {
    delayMs: 240,
    immediate: !dailyData,
  });
  const showProviderSkeleton = useDeferredLoading(providerLoading, {
    delayMs: 240,
    immediate: !providerData,
  });
  const kpiAsrDurationS = kpiSource ? kpiSource.asr_duration_s : 0;
  const kpiLlmIn = kpiSource ? kpiSource.llm_input_tokens : 0;
  const kpiLlmOut = kpiSource ? kpiSource.llm_output_tokens : 0;
  const kpiLlmTokens = kpiLlmIn + kpiLlmOut;
  const kpiEmbTokens = kpiSource ? kpiSource.embedding_tokens : 0;
  const kpiCostCny = kpiSource ? kpiSource.estimated_cost_cny : 0;
  const kpiHasMock = kpiSource ? kpiSource.has_mock_usage : false;

  const summaryTotalTokens = usage
    ? usage.total.llm_input_tokens +
      usage.total.llm_output_tokens +
      usage.total.embedding_tokens
    : 0;

  const meetingTokens = usage?.meeting
    ? usage.meeting.llm_input_tokens +
      usage.meeting.llm_output_tokens +
      usage.meeting.embedding_tokens
    : 0;

  const meetingTokenSharePct =
    summaryTotalTokens > 0 && meetingTokens > 0
      ? Math.min(100, Math.round((meetingTokens / summaryTotalTokens) * 100))
      : 0;

  const hasMock = Boolean(
    usage?.total.has_mock_usage ||
      usage?.meeting?.has_mock_usage ||
      providerData?.total.has_mock_usage,
  );

  const meeting = usage?.meeting;
  const window = providerData?.window;
  // Keep labels tied to returned data while a new range is loading.
  const displayedProviderRange = window?.range === 'all' || window?.range === 'month' || window?.range === '30d'
    ? window.range : providerRange;
  const rangeLabel = window?.from && window.to && displayedProviderRange !== 'all'
    ? formatUsageWindow(window.from,window.to,window.tz_offset_minutes) ?? formatProviderRangeLabel(displayedProviderRange)
    : formatProviderRangeLabel(displayedProviderRange);
  const providerGroupCount = new Set(providerData?.items.map(item =>
    formatProviderDisplayName(item.provider, '', item.kind, item.is_mock).split(' · ')[0],
  )).size;
  const asrRecordCount =
    providerData?.items
      .filter((i) => i.kind === 'asr')
      .reduce((acc, i) => acc + i.record_count, 0) ?? 0;

  const totalCostFormatted = kpiSource ? formatCostLabel(kpiCostCny, kpiHasMock) : '—';
  const figures = {
    cost: totalCostFormatted,
    asr: kpiSource ? formatAsrDurationShort(kpiAsrDurationS) : '—',
    llm: kpiSource ? formatTokenCompact(kpiLlmTokens) : '—',
    embedding: kpiSource ? formatTokenCompact(kpiEmbTokens) : '—',
  };

  return (
    <div data-testid="usage-overview-page" className="ling-usage w-full min-h-0 flex-1 overflow-y-auto">
      <div data-testid="usage-content-container" className="ling-usage-content w-full">
        <header className="flex flex-wrap items-center gap-3 text-[13px] text-ink-muted">
          <h2 className="sr-only">用量统计与费用统计</h2>
          <CalendarDays size={17} />
          <strong className="text-ink-primary">{providerData ? rangeLabel : '本机累计'}</strong>
          <span className="text-xs">汇总与占比 · 本机自然日 · {effectiveIncludeMock ? '含演示数据' : '不含演示数据'}</span>
          {hasMock && <Badge variant="warning" size="sm"><FlaskConical size={13} />含演示用量（¥0.00）</Badge>}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <ProviderUsageRangeControl range={providerRange} onRangeChange={setProviderRange} />
            {onNavigateToSettings && (
              <button type="button" className="ling-usage-command" onClick={onNavigateToSettings}>
                <SlidersHorizontal size={15} />模型与计费<span className="sr-only">调整</span>
              </button>
            )}
            <button type="button" className="ling-usage-command" data-testid="usage-overview-refresh-btn"
              aria-label="刷新用量" title="刷新用量统计" disabled={!apiClient || anyLoading} onClick={refreshAll}>
              <RefreshCw size={16} className={cn(anyLoading && 'animate-spin')} />
            </button>
          </div>
        </header>
        {summaryError && <div role="alert" className="my-3 flex items-center gap-2 rounded-lg bg-danger-soft p-3 text-sm text-status-danger">
          <AlertCircle size={16}/>
          <span data-testid="usage-overview-cumulative-placeholder">暂无法加载本机累计统计，请点击右上角刷新重试。</span>
          <span className="break-all">{summaryError}</span>
        </div>}
          {!apiClient ? (
            <EmptyState
              icon={<Ling pose="listen" size={80} className="max-w-none shrink-0" />}
              title="本地引擎尚未就绪"
              description="本地引擎就绪后即可查看语音识别与模型消耗统计。"
              className="ling-usage-panel"
            />
          ) : (
            <>
              {showKpiSkeleton ? <UsageKpiSkeletonRow /> : (
                <div className="ling-usage-kpis" role="group" aria-label="切换按日趋势指标">
                  {metrics.map(({ id, label, Icon, testId }) => (
                    <button key={id} type="button" data-testid={id === 'llm' && !meeting ? 'usage-current-meeting-card' : testId} data-metric={id}
                      aria-pressed={metric === id} onClick={() => setMetric(id)}
                      title={`切换按日用量趋势 · ${formatDailyRangeLabel(dailyRange)}`}
                      className="ling-usage-panel ling-usage-kpi">
                      <span className="flex items-center gap-2 text-ink-secondary">
                        <span className="ling-usage-symbol"><Icon size={17} /></span>{label}
                      </span>
                      <span className="flex min-w-0 items-center justify-between gap-1.5">
                        <strong data-testid={id === 'cost' ? 'usage-overview-total-cost' : undefined}>
                          {figures[id].split('（')[0]}
                          {figures[id].includes('（') && <small>（{figures[id].split('（')[1]}</small>}
                        </strong>
                        {dailyData && !dailyError && <Sparkline days={dailyData.days} metric={id} />}
                      </span>
                      <span className="ling-kpi-detail">
                        {id === 'cost' && <>
                          {usage && `本机累计共 ${usage.total.meeting_count} 场会议 · `}
                          {providerData ? `${providerGroupCount} 家服务商` : '按参考单价本机估算'}
                        </>}
                        {id === 'asr' && <>系统声与麦克风分开计时{providerData && ` · ${asrRecordCount} 次`}</>}
                        {id === 'embedding' && '文档分块与查询 · 本地检索与声纹处理免费'}
                        {id === 'llm' && (kpiSource
                          ? `输入 ${kpiLlmIn.toLocaleString()} · 输出 ${kpiLlmOut.toLocaleString()}`
                          : '等待本机用量数据')}
                      </span>
                    </button>
                  ))}
                </div>
              )}
              {meeting && (
                <div data-testid="usage-current-meeting-card" className="ling-usage-meeting flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-secondary">
                  <strong className="max-w-[20%] truncate" title={activeMeetingTitle || undefined}>{activeMeetingTitle || '当前会议'}</strong>
                  <span data-testid="usage-meeting-cost">本场已记账 {formatCostLabel(meeting.estimated_cost_cny,meeting.has_mock_usage)}</span>
                  <span>输入 {meeting.llm_input_tokens.toLocaleString()} · 输出 {meeting.llm_output_tokens.toLocaleString()} Token</span>
                  <span>语音时长 {formatAsrDurationShort(meeting.asr_duration_s)} · 结束后结算</span>
                  {meetingTokenSharePct > 0 && <span>占本机累计 Token 的 {meetingTokenSharePct}%</span>}
                  {onNavigateToMeeting && <button className="ml-auto text-brand" type="button" onClick={onNavigateToMeeting}>返回会议 →</button>}
                </div>
              )}
              <div data-testid="usage-provider-breakdown-card" className="ling-usage-panels">
                <div className="ling-usage-charts">
                  <DailyUsageTrendCard
                    metric={metric}
                    onMetricChange={setMetric}
                    data={dailyData}
                    range={dailyRange}
                    onRangeChange={setDailyRange}
                    loading={showDailySkeleton}
                    error={dailyError}
                    onRetry={() => void fetchDaily()}
                    tzLabel={tzLabel}
                    onNavigateToSettings={onNavigateToSettings}
                    onNavigateToMeeting={onNavigateToMeeting}
                  />

                  <ProviderCostShareGaugeCard
                    data={providerError ? null : providerData}
                    range={displayedProviderRange}
                    loading={showProviderSkeleton}
                  />
                </div>

                <ProviderCostBreakdownCard
                  omitTestId
                  data={providerData}
                  summaryFallback={usage}
                  range={displayedProviderRange}
                  includeMock={effectiveIncludeMock}
                  onIncludeMockChange={setIncludeMock}
                  showDevMockToggle={!isProduction}
                  loading={showProviderSkeleton}
                  error={providerError}
                  onRetry={() => void fetchByProvider()}
                  currentAsrProvider={settings.asr.provider}
                />
              </div>
            </>
          )}
      </div>
    </div>
  );
}
