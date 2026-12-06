import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, BarChart3, FlaskConical, RefreshCw } from 'lucide-react';
import { Badge, EmptyState, UsageKpiSkeletonRow } from '../components/ui';
import { DailyUsageTrendCard } from '../components/usage/DailyUsageTrendCard';
import { ProviderCostBreakdownCard } from '../components/usage/ProviderCostBreakdownCard';
import {
  formatAsrDurationShort,
  formatCostLabel,
  formatProviderRangeLabel,
  formatTokenCompact,
  formatTzOffsetLabel,
  getLocalTzOffsetMinutes,
} from '../components/usage/usageFormatters';
import { useDeferredLoading } from '../hooks/useDeferredLoading';
import { ApiClientError } from '../services/apiClient';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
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

  const rangeLabel = formatProviderRangeLabel(providerRange);
  const providerGroupCount = providerData?.items.length ?? 0;
  const asrRecordCount =
    providerData?.items
      .filter((i) => i.kind === 'asr')
      .reduce((acc, i) => acc + i.record_count, 0) ?? 0;

  return (
    <div
      data-testid="usage-overview-page"
      className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-surface"
    >
      {/* Screen L: 54px Flush Top Header */}
      <header className="flex h-[54px] shrink-0 flex-wrap items-center justify-between gap-3 border-b border-hairline bg-surface px-[28px]">
        <div className="flex min-w-0 items-center gap-[10px]">
          <h2 className="truncate text-[17px] font-bold leading-[24px] text-ink-primary">
            用量与费用统计
          </h2>
          <span className="shrink-0 rounded-[6px] bg-subtle px-[9px] py-[3px] text-[11.5px] font-normal leading-[16px] text-ink-secondary">
            本机参考估算 · {tzLabel} ·{' '}
            {effectiveIncludeMock ? '含演示数据' : '不含演示数据'}
          </span>
          {hasMock ? (
            <Badge variant="warning" shape="pill" size="sm">
              <FlaskConical className="h-3 w-3" />
              <span>含演示模式用量（费用 ¥0.00）</span>
            </Badge>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-[8px]">
          <button
            type="button"
            data-testid="usage-overview-refresh-btn"
            disabled={!apiClient || anyLoading}
            onClick={refreshAll}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
          >
            {anyLoading ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : null}
            <span>刷新用量</span>
          </button>
          {onNavigateToSettings ? (
            <button
              type="button"
              onClick={onNavigateToSettings}
              className="inline-flex items-center rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle"
            >
              调整模型与计费
            </button>
          ) : null}
        </div>
      </header>

      {/* Scrollable Full-Width Body (Figma Screen L UsageDashboardBody) */}
      <div className="flex-1 overflow-y-auto bg-canvas px-[28px] py-[18px]">
        <div data-testid="usage-content-container" className="w-full space-y-[16px]">
          {summaryError ? (
            <div className="flex items-center gap-2 rounded-[10px] border border-status-danger/25 bg-danger-soft px-4 py-3 text-xs text-status-danger">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>获取用量统计失败：{summaryError}</span>
            </div>
          ) : null}

          {!apiClient ? (
            <EmptyState
              icon={<BarChart3 className="h-5 w-5" />}
              title="本地引擎尚未就绪"
              description="请等待底部状态栏显示「本地引擎就绪」后查看本机语音识别与模型消耗统计。"
              className="rounded-[12px] border border-hairline bg-surface shadow-card"
            />
          ) : (
            <>
              {/* Screen L / Screen P5: 4 KPI Cards Row (Skeleton while initial load settles) */}
              {showKpiSkeleton ? (
                <UsageKpiSkeletonRow />
              ) : (
                <div className="grid grid-cols-1 gap-[16px] sm:grid-cols-2 lg:grid-cols-4">
                  <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[18px] py-[16px] shadow-card">
                    <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                      {providerData ? `${rangeLabel}预估总费用` : '本机预估总费用'}
                    </p>
                    <p
                      data-testid="usage-overview-total-cost"
                      className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary"
                    >
                      {kpiSource ? formatCostLabel(kpiCostCny, kpiHasMock) : '—'}
                    </p>
                    <span className="inline-flex rounded-[6px] bg-brand-soft px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-brand dark:text-brand-hover">
                      {providerData
                        ? `${providerGroupCount} 组服务商 · 按参考价估算`
                        : '按参考单价本机估算'}
                    </span>
                  </div>

                  <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[18px] py-[16px] shadow-card">
                    <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                      实时语音识别（ASR）
                    </p>
                    <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                      {kpiSource ? formatAsrDurationShort(kpiAsrDurationS) : '—'}
                    </p>
                    <span className="tabular-nums-strict inline-flex rounded-[6px] bg-subtle px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-ink-secondary">
                      {providerData
                        ? `双路独立记账 · ${asrRecordCount} 次通道`
                        : usage
                          ? `${usage.total.meeting_count} 场会议`
                          : '等待数据'}
                    </span>
                  </div>

                  <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[18px] py-[16px] shadow-card">
                    <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                      大模型解释与纪要（LLM）
                    </p>
                    <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                      {kpiSource ? formatTokenCompact(kpiLlmTokens) : '—'}
                    </p>
                    <span className="tabular-nums-strict inline-flex rounded-[6px] bg-subtle px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-ink-secondary">
                      {kpiSource
                        ? `输入 ${formatTokenCompact(kpiLlmIn)} · 输出 ${formatTokenCompact(kpiLlmOut)}`
                        : '输入 0 · 输出 0'}
                    </span>
                  </div>

                  <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[18px] py-[16px] shadow-card">
                    <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                      知识库向量化（Embedding）
                    </p>
                    <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                      {kpiSource ? formatTokenCompact(kpiEmbTokens) : '—'}
                    </p>
                    <span className="inline-flex rounded-[6px] bg-success-soft px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-status-success">
                      本地混合检索免费（¥0.00）
                    </span>
                  </div>
                </div>
              )}

              {/* Screen L: Middle Row (Daily Trend Bar Chart + Recent Meeting Share & Transparent Billing) */}
              <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-12">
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

                <section
                  data-testid="usage-current-meeting-card"
                  className="flex min-w-0 flex-col justify-between gap-[12px] overflow-hidden rounded-[12px] border border-hairline bg-surface px-[20px] py-[16px] shadow-card lg:col-span-5"
                >
                  <div className="space-y-[10px]">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
                        最近会议占比与计费透明披露
                      </h3>
                      <span
                        data-testid="usage-total-card"
                        className="tabular-nums-strict rounded-[6px] bg-subtle px-2 py-0.5 text-[11px] font-medium text-ink-secondary"
                      >
                        {usage ? `共 ${usage.total.meeting_count} 场会议` : '—'}
                      </span>
                    </div>

                    {usage?.meeting ? (
                      <div className="space-y-2 rounded-[10px] bg-canvas p-[12px]">
                        <div className="flex items-center justify-between gap-2 text-[13px]">
                          <span className="truncate font-semibold text-ink-primary">
                            {activeMeetingTitle || '当前进行中会议'} (
                            {formatDurationMs(usage.meeting.asr_duration_s * 1000)})
                          </span>
                          <span
                            data-testid="usage-meeting-cost"
                            className="tabular-nums-strict shrink-0 font-bold text-brand dark:text-brand-hover"
                          >
                            {formatCostLabel(
                              usage.meeting.estimated_cost_cny,
                              usage.meeting.has_mock_usage,
                            )}
                          </span>
                        </div>
                        <div className="h-[6px] w-full overflow-hidden rounded-full bg-hairline">
                          <div
                            className="h-full rounded-full bg-brand transition-all"
                            style={{ width: `${Math.max(4, meetingTokenSharePct)}%` }}
                          />
                        </div>
                        <p className="tabular-nums-strict text-[11.5px] text-ink-secondary">
                          本场消耗 {formatTokenCompact(meetingTokens)} tokens（占本机累计{' '}
                          {meetingTokenSharePct}%）· 输入{' '}
                          {usage.meeting.llm_input_tokens.toLocaleString()} · 输出{' '}
                          {usage.meeting.llm_output_tokens.toLocaleString()}
                        </p>
                      </div>
                    ) : !usage ? (
                      <div
                        data-testid="usage-overview-cumulative-placeholder"
                        className="rounded-[10px] bg-canvas px-4 py-5 text-center text-xs text-ink-muted"
                      >
                        {!summaryLoading && summaryError
                          ? '暂无法加载本机累计统计，请点击右上角刷新重试。'
                          : '正在加载本机累计统计...'}
                      </div>
                    ) : (
                      <div className="rounded-[10px] bg-canvas px-4 py-3.5 text-xs text-ink-secondary">
                        当前暂无进行中的会议，开会后将自动展示本场实时用量与占比。
                      </div>
                    )}
                  </div>

                  <ul className="space-y-[7px] text-[11.5px] leading-[17px] text-ink-secondary">
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-brand" />
                      <span>实时会议双路独立 ASR（系统音 + 麦克风）分别记账</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-status-success" />
                      <span>本地声纹分离（CAM++）与本地混合检索完全免费（¥0.00）</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-ink-muted" />
                      <span>删除会议会级联清除其用量记录，不计入历史统计</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-ink-muted" />
                      <span>演示模式（Mock）独立隔离标记，默认不混入真实云端账单</span>
                    </li>
                  </ul>
                </section>
              </div>

              {/* Screen L: Real Provider Cost Breakdown Table */}
              <ProviderCostBreakdownCard
                data={providerData}
                summaryFallback={usage}
                range={providerRange}
                onRangeChange={setProviderRange}
                includeMock={effectiveIncludeMock}
                onIncludeMockChange={setIncludeMock}
                showDevMockToggle={!isProduction}
                loading={showProviderSkeleton}
                error={providerError}
                onRetry={() => void fetchByProvider()}
                currentAsrProvider={settings.asr.provider}
              />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
