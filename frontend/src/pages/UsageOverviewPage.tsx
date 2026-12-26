import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, AudioLines, BarChart3, FlaskConical, Layers, RefreshCw, SlidersHorizontal, Sparkles, Wallet } from 'lucide-react';
import { Badge, Button, EmptyState, UsageKpiSkeletonRow, cn } from '../components/ui';
import { DailyUsageTrendCard } from '../components/usage/DailyUsageTrendCard';
import {
  ProviderCostBreakdownCard,
  ProviderUsageRangeControl,
  ProviderCostShareGaugeCard,
} from '../components/usage/ProviderCostBreakdownCard';
import {
  formatAsrDurationShort,
  formatCostLabel,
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
  DailyUsageRange,
  ProviderUsageRange,
  UsageByProviderResponse,
  UsageDailyResponse,
  UsageSummaryResponse,
} from '../types/contract';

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


  const hasMock = Boolean(usage?.total.has_mock_usage || usage?.meeting?.has_mock_usage || kpiHasMock);
  const meeting = usage?.meeting;
  const rowCount = new Set(providerData?.items.map(item => item.provider)).size;
  const timeLabel = kpiAsrDurationS >= 3600
    ? `${Math.floor(kpiAsrDurationS / 3600)} 小时 ${Math.floor(kpiAsrDurationS / 60) % 60} 分`
    : formatAsrDurationShort(kpiAsrDurationS);
  const kpis = [
    { id: 'usage-total-card', label: '预估总费用', icon: Wallet, color: 'text-brand',
      value: formatCostLabel(kpiCostCny, kpiHasMock),
      hint: [usage && `本机累计共 ${usage.total.meeting_count} 场会议`, providerData && `${rowCount} 家服务商`].filter(Boolean).join(' · ') },
    { id: 'usage-asr-card', label: '语音识别', icon: AudioLines, color: 'text-status-success',
      value: timeLabel, hint: '系统声与麦克风分开计时' },
    { id: meeting ? 'usage-llm-card' : 'usage-current-meeting-card', label: '大模型', icon: Sparkles, color: 'text-speaker-purple',
      value: kpiLlmTokens.toLocaleString(), hint: `输入 ${kpiLlmIn.toLocaleString()} · 输出 ${kpiLlmOut.toLocaleString()}` },
    { id: 'usage-embedding-card', label: '知识库向量化', icon: Layers, color: 'text-speaker-teal',
      value: kpiEmbTokens.toLocaleString(), hint: '本地检索与声纹处理免费' },
  ];

  return (
    <div data-testid="usage-overview-page" className="h-full w-full overflow-auto bg-surface text-ink-primary">
      <div data-testid="usage-content-container" className="w-full px-6 py-6 xl:px-10">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-4">
            <h1 className="text-[26px] font-semibold tracking-tight">用量概览</h1>
            <span className="text-[13px] text-ink-muted">
              本机自然日 · {tzLabel}　/　{effectiveIncludeMock ? '含演示数据' : '不含演示数据'}
            </span>
            {hasMock && <Badge variant="warning"><FlaskConical size={14} />含演示用量（¥0.00）</Badge>}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <ProviderUsageRangeControl range={providerRange} onRangeChange={setProviderRange} />
            {onNavigateToSettings && <Button variant="secondary" onClick={onNavigateToSettings}>
              <SlidersHorizontal size={16} />模型与计费
            </Button>}
            <Button data-testid="usage-overview-refresh-btn" variant="secondary" disabled={!apiClient || anyLoading}
              title="刷新用量统计" aria-label="刷新用量" onClick={refreshAll}>
              <RefreshCw size={16} className={cn(anyLoading && 'animate-spin')} />
            </Button>
          </div>
        </div>
        {summaryError && <div role="alert" className="my-3 flex items-center gap-2 rounded-lg bg-danger-soft p-3 text-sm text-status-danger">
          <AlertCircle size={16}/>
          <span data-testid="usage-overview-cumulative-placeholder">暂无法加载本机累计统计，请点击右上角刷新重试。</span>
          <span className="break-all">{summaryError}</span>
        </div>}
        {!apiClient ? (
          <EmptyState icon={<BarChart3 size={26} />} title="本地引擎尚未就绪"
            description="本地引擎就绪后即可查看语音识别与模型消耗统计。" />
        ) : (
          <>
            {showKpiSkeleton ? <UsageKpiSkeletonRow /> : (
              <div className="my-6 grid grid-cols-2 gap-y-5 xl:grid-cols-4">
                {kpis.map(({id,label,icon: Icon,color,value,hint},idx) => (
                  <section key={id} data-testid={id}
                    className="flex min-w-0 flex-col gap-1 px-4 first:pl-0 even:border-l even:border-hairline xl:border-l xl:border-hairline xl:px-7 xl:first:border-0">
                    <h2 className="flex items-center gap-2 text-[13px] font-medium text-ink-secondary">
                      <Icon className={color} size={17}/> {label}
                    </h2>
                    <div className="break-words text-[clamp(22px,2.2vw,32px)] font-semibold tracking-tight tabular-nums">
                      <span data-testid={idx===0?'usage-overview-total-cost':undefined}
                        className={cn(value.length > 11 && 'text-xl')}>{kpiSource ? value : '—'}</span>
                      {idx>1 && <span className="ml-2 text-sm font-medium text-ink-muted">Token</span>}
                    </div>
                    <p className="text-xs leading-5 text-ink-muted">{kpiSource ? hint : '等待本机用量数据'}</p>
                  </section>
                ))}
              </div>
            )}
            {meeting && (
              <div data-testid="usage-current-meeting-card" className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg bg-brand-soft px-4 py-2 text-[13px] text-ink-secondary">
                <strong className="truncate">{activeMeetingTitle || '当前会议'}</strong>
                <span data-testid="usage-meeting-cost">本场已记账 {formatCostLabel(meeting.estimated_cost_cny,meeting.has_mock_usage)}</span>
                <span>输入 {meeting.llm_input_tokens.toLocaleString()} · 输出 {meeting.llm_output_tokens.toLocaleString()} Token</span>
                <span>语音时长 {formatAsrDurationShort(meeting.asr_duration_s)} · 结束后结算</span>
                {onNavigateToMeeting && <button className="ml-auto text-brand" type="button" onClick={onNavigateToMeeting}>返回会议 →</button>}
              </div>
            )}
              <div data-testid="usage-provider-breakdown-card" className="w-full space-y-5">
                <div className="grid grid-cols-1 gap-5 min-[1150px]:grid-cols-[minmax(0,1.95fr)_minmax(346px,1fr)]">
                  <DailyUsageTrendCard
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
                    range={providerRange}
                    loading={showProviderSkeleton}
                  />
                </div>


                <ProviderCostBreakdownCard
                  omitTestId
                  data={providerData}
                  summaryFallback={usage}
                  range={providerRange}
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
