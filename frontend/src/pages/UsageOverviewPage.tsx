import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertCircle, BarChart3, FlaskConical, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { Badge, EmptyState, UsageKpiSkeletonRow, cn } from '../components/ui';
import { DailyUsageTrendCard } from '../components/usage/DailyUsageTrendCard';
import {
  ProviderCostBreakdownCard,
  ProviderCostShareGaugeCard,
} from '../components/usage/ProviderCostBreakdownCard';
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

const WAVE_PROFILE_A = [
  0.28, 0.42, 0.36, 0.58, 0.72, 0.48, 0.84, 0.65, 0.52, 0.9, 0.74, 0.6, 0.96, 0.82,
  0.66, 0.88, 0.7, 0.54, 0.78, 0.92, 0.64, 0.48, 0.76, 0.85, 0.58, 0.42, 0.62, 0.46, 0.34,
];
const WAVE_PROFILE_B = [
  0.22, 0.34, 0.52, 0.4, 0.68, 0.8, 0.54, 0.44, 0.76, 0.62, 0.88, 0.72, 0.5, 0.68,
  0.94, 0.78, 0.6, 0.84, 0.66, 0.48, 0.72, 0.86, 0.62, 0.54, 0.74, 0.46, 0.38, 0.52, 0.3,
];

function splitCostDisplay(label: string): { head: string; tail: string } {
  const dotIdx = label.indexOf('.');
  if (dotIdx === -1) {
    return { head: label, tail: '' };
  }
  return {
    head: label.slice(0, dotIdx),
    tail: label.slice(dotIdx),
  };
}

function splitUnitSuffix(label: string, suffix: string): { main: string; unit: string } {
  if (label.endsWith(suffix)) {
    return {
      main: label.slice(0, -suffix.length).trimEnd(),
      unit: suffix.trim(),
    };
  }
  return { main: label, unit: '' };
}

function Waveform29Svg({
  gradientId,
  profile,
  active,
  topColor,
  bottomColor,
  peakHighlightColor,
}: {
  gradientId: string;
  profile: number[];
  active: boolean;
  topColor: string;
  bottomColor: string;
  peakHighlightColor?: string;
}) {
  return (
    <svg
      viewBox="0 0 262 30"
      preserveAspectRatio="none"
      className="block h-[28px] w-full"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradientId} x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor={topColor} />
          <stop offset="100%" stopColor={bottomColor} />
        </linearGradient>
      </defs>
      {profile.map((ratio, idx) => {
        const h = active ? Math.max(5, Math.round(ratio * 26)) : 5;
        const x = Number((idx * 9.2 + 0.5).toFixed(2));
        const y = 28 - h;
        const isPeakAccent = Boolean(peakHighlightColor && active && ratio >= 0.84);
        return (
          <rect
            key={idx}
            x={x}
            y={y}
            width="3.2"
            height={h}
            rx="1.6"
            fill={
              !active
                ? '#CBD5E1'
                : isPeakAccent
                  ? peakHighlightColor
                  : `url(#${gradientId})`
            }
          />
        );
      })}
    </svg>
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

  const totalCostFormatted = kpiSource ? formatCostLabel(kpiCostCny, kpiHasMock) : '—';
  const totalCostParts = splitCostDisplay(totalCostFormatted);
  const dotActiveCount = useMemo(() => {
    if (!kpiSource || kpiEmbTokens <= 0) {
      return 0;
    }
    const share = Math.min(
      96,
      Math.max(18, Math.round((kpiEmbTokens / Math.max(1, kpiLlmTokens + kpiEmbTokens)) * 220)),
    );
    return share;
  }, [kpiEmbTokens, kpiLlmTokens, kpiSource]);

  return (
    <div
      data-testid="usage-overview-page"
      className="relative z-[2] flex h-full min-h-0 w-full flex-col overflow-hidden bg-transparent"
    >
      {/* Xiaoqi Screen 03: Transparent Ribbon Top Header (pr-[152px] clears floating Win11 controls) */}
      <header className="app-drag-region relative z-[2] flex h-[56px] shrink-0 items-center justify-between gap-3 pl-[24px] pr-[152px] pt-[4px]">
        <div className="flex min-w-0 items-center gap-[10px]">
          <h2 className="truncate text-[19px] font-bold leading-[26px] tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
            用量统计
            <span className="sr-only">与费用统计</span>
          </h2>
          <span className="shrink-0 whitespace-nowrap rounded-full border border-white/85 bg-white/80 px-[10px] py-[2.5px] text-[11px] font-medium leading-[16px] text-[#475569] shadow-[0_1px_4px_rgba(15,23,42,0.04)] backdrop-blur-sm dark:border-border-soft dark:bg-surface/80 dark:text-ink-secondary">
            {rangeLabel} · {tzLabel}
            <span className="sr-only">
              本机参考估算 · {tzLabel} · {effectiveIncludeMock ? '含演示数据' : '不含演示数据'}
            </span>
          </span>
          {hasMock ? (
            <Badge variant="warning" shape="pill" size="sm">
              <FlaskConical className="h-3 w-3" />
              <span>含演示用量（¥0.00）</span>
            </Badge>
          ) : null}
        </div>

        <div className="app-no-drag flex shrink-0 items-center gap-[8px]">
          {onNavigateToSettings ? (
            <button
              type="button"
              onClick={onNavigateToSettings}
              className="inline-flex h-[32px] items-center gap-1.5 whitespace-nowrap rounded-full border border-white/90 bg-white/90 px-[12px] text-[12px] font-medium text-[#334155] shadow-[0_2px_8px_rgba(15,23,42,0.05)] backdrop-blur-sm transition-colors hover:bg-white hover:text-[#0F172A] dark:border-border-soft dark:bg-surface dark:text-ink-primary"
            >
              <SlidersHorizontal className="h-[13px] w-[13px] text-[#64748B]" />
              <span>模型与计费</span>
              <span className="sr-only">调整</span>
            </button>
          ) : null}
          <button
            type="button"
            data-testid="usage-overview-refresh-btn"
            aria-label="刷新用量"
            title="刷新用量统计"
            disabled={!apiClient || anyLoading}
            onClick={refreshAll}
            className="inline-flex h-[32px] w-[32px] items-center justify-center rounded-[9px] border border-white/90 bg-white/90 text-[#475569] shadow-[0_2px_8px_rgba(15,23,42,0.05)] backdrop-blur-sm transition-colors hover:bg-white hover:text-[#2563EB] disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft dark:bg-surface dark:text-ink-primary"
          >
            <RefreshCw className={cn('h-[14px] w-[14px]', anyLoading && 'animate-spin')} />
            <span className="sr-only">刷新用量</span>
          </button>
        </div>
      </header>

      {/* Scrollable Full-Width Body (Xiaoqi Screen 03 Usage Bento) */}
      <div className="relative z-[2] flex-1 overflow-y-auto bg-transparent px-[24px] pb-[18px] pt-[6px]">
        <div data-testid="usage-content-container" className="w-full space-y-[12px]">
          {summaryError ? (
            <div className="flex items-center gap-2 rounded-[12px] border border-status-danger/25 bg-danger-soft px-4 py-3 text-xs text-status-danger">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>获取用量统计失败：{summaryError}</span>
            </div>
          ) : null}

          {!apiClient ? (
            <EmptyState
              icon={<BarChart3 className="h-5 w-5" />}
              title="本地引擎尚未就绪"
              description="请等待底部状态栏显示「本地引擎就绪」后查看本机语音识别与模型消耗统计。"
              className="rounded-[16px] border border-white/90 bg-white/90 shadow-card backdrop-blur-md dark:border-hairline dark:bg-surface"
            />
          ) : (
            <>
              {/* Xiaoqi Screen 03: 4 Frosted KPI Cards Row */}
              {showKpiSkeleton ? (
                <UsageKpiSkeletonRow />
              ) : (
                <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-2 lg:grid-cols-4">
                  {/* KPI 1: Total Cost + Meeting Count + 29-Bar Slate/Coral Needle Waveform */}
                  <div
                    data-testid="usage-total-card"
                    className="xiaoqi-glass-kpi flex min-h-[144px] flex-col justify-between gap-[6px] rounded-[16px] px-[18px] py-[13px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="whitespace-nowrap text-[12px] font-semibold leading-[17px] text-[#475569] dark:text-ink-secondary">
                        {providerData ? `${rangeLabel}预估总费用` : '本机预估总费用'}
                      </p>
                      <span className="tabular-nums-strict shrink-0 whitespace-nowrap rounded-full bg-[#EFF6FF] px-[8px] py-[2px] text-[10.5px] font-semibold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover">
                        {usage ? `共 ${usage.total.meeting_count} 场会议` : '—'}
                      </span>
                    </div>
                    <div>
                      <p
                        data-testid="usage-overview-total-cost"
                        className="tabular-nums-strict tracking-[-0.03em] text-[#0F172A] dark:text-ink-primary"
                      >
                        <span className="text-[28px] font-extrabold leading-[32px]">
                          {totalCostParts.head}
                        </span>
                        {totalCostParts.tail ? (
                          <span className="text-[16px] font-medium leading-[24px] text-[#64748B] dark:text-ink-secondary">
                            {totalCostParts.tail}
                          </span>
                        ) : null}
                      </p>
                      <span className="mt-0.5 block truncate text-[11px] font-medium text-[#64748B] dark:text-ink-muted">
                        {providerData
                          ? `${providerGroupCount} 组服务商 · 按参考价估算`
                          : '按参考单价本机估算'}
                      </span>
                    </div>
                    <div className="w-full pt-0.5">
                      <Waveform29Svg
                        gradientId="usage-wave-grad-1"
                        profile={WAVE_PROFILE_A}
                        active={Boolean(kpiSource && kpiCostCny >= 0)}
                        topColor="#CBD5E1"
                        bottomColor="#DCE5F0"
                        peakHighlightColor="#EF6C57"
                      />
                    </div>
                  </div>

                  {/* KPI 2: ASR Duration + 29-Bar Emerald Needle Waveform */}
                  {(() => {
                    const asrDisplay = kpiSource ? formatAsrDurationShort(kpiAsrDurationS) : '—';
                    const { main, unit } = splitUnitSuffix(asrDisplay, '小时');
                    return (
                      <div className="xiaoqi-glass-kpi flex min-h-[144px] flex-col justify-between gap-[6px] rounded-[16px] px-[18px] py-[13px]">
                        <div className="flex items-center justify-between gap-2">
                          <p className="whitespace-nowrap text-[12px] font-semibold leading-[17px] text-[#475569] dark:text-ink-secondary">
                            实时语音识别（ASR）
                          </p>
                          <span className="tabular-nums-strict shrink-0 whitespace-nowrap rounded-full bg-[#F1F5F9] px-[8px] py-[2px] text-[10.5px] font-medium text-[#475569] dark:bg-subtle dark:text-ink-secondary">
                            {providerData ? `${asrRecordCount} 次通道` : '双路记账'}
                          </span>
                        </div>
                        <div>
                          <p className="tabular-nums-strict tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                            <span className="text-[26px] font-extrabold leading-[32px]">{main}</span>
                            {unit ? (
                              <span className="ml-1 text-[13.5px] font-semibold text-[#64748B] dark:text-ink-secondary">
                                {unit}
                              </span>
                            ) : null}
                          </p>
                          <span className="tabular-nums-strict mt-0.5 block truncate text-[11px] font-medium text-[#64748B] dark:text-ink-muted">
                            系统音 + 麦克风双通道实时识别
                          </span>
                        </div>
                        <div className="pt-0.5">
                          <Waveform29Svg
                            gradientId="usage-wave-grad-2"
                            profile={WAVE_PROFILE_B}
                            active={Boolean(kpiSource && kpiAsrDurationS > 0)}
                            topColor="#059669"
                            bottomColor="#6EE7B7"
                          />
                        </div>
                      </div>
                    );
                  })()}

                  {/* KPI 3: LLM Tokens + Current Meeting Share + Bezier Sparkline */}
                  {(() => {
                    const llmDisplay = kpiSource ? formatTokenCompact(kpiLlmTokens) : '—';
                    return (
                      <div
                        data-testid="usage-current-meeting-card"
                        className="xiaoqi-glass-kpi flex min-h-[144px] flex-col justify-between gap-[6px] rounded-[16px] px-[18px] py-[13px]"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <p className="whitespace-nowrap text-[12px] font-semibold leading-[17px] text-[#475569] dark:text-ink-secondary">
                            大模型解释与消耗
                            <span className="sr-only">本场</span>
                          </p>
                          {usage?.meeting ? (
                            <span
                              data-testid="usage-meeting-cost"
                              className="tabular-nums-strict shrink-0 whitespace-nowrap rounded-full bg-[#EFF6FF] px-[8px] py-[2px] text-[10.5px] font-bold text-[#2563EB] dark:bg-brand-soft dark:text-brand-hover"
                            >
                              {formatCostLabel(
                                usage.meeting.estimated_cost_cny,
                                usage.meeting.has_mock_usage,
                              )}
                            </span>
                          ) : null}
                        </div>

                        <div>
                          <p className="tabular-nums-strict tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                            <span className="text-[26px] font-extrabold leading-[32px]">
                              {llmDisplay}
                            </span>
                            {kpiSource ? (
                              <span className="ml-1 text-[13px] font-semibold text-[#64748B] dark:text-ink-secondary">
                                tok
                              </span>
                            ) : null}
                          </p>
                          {usage?.meeting ? (
                            <p className="tabular-nums-strict mt-0.5 truncate text-[11px] font-medium text-[#64748B] dark:text-ink-secondary">
                              输入 {formatTokenCompact(usage.meeting.llm_input_tokens)} · 输出{' '}
                              {formatTokenCompact(usage.meeting.llm_output_tokens)} · 本场{' '}
                              {meetingTokenSharePct}%
                              <span className="sr-only">
                                {activeMeetingTitle || '当前会议'} (
                                {formatDurationMs(usage.meeting.asr_duration_s * 1000)}) · 输入{' '}
                                {usage.meeting.llm_input_tokens.toLocaleString()} · 输出{' '}
                                {usage.meeting.llm_output_tokens.toLocaleString()} ({meetingTokenSharePct}%)
                              </span>
                            </p>
                          ) : !usage ? (
                            <p
                              data-testid="usage-overview-cumulative-placeholder"
                              className="mt-0.5 text-[11px] text-ink-muted"
                            >
                              {!summaryLoading && summaryError
                                ? '暂无法加载本机累计统计，请点击右上角刷新重试。'
                                : '正在加载本机累计统计...'}
                            </p>
                          ) : (
                            <p className="tabular-nums-strict mt-0.5 truncate text-[11px] font-medium text-[#64748B] dark:text-ink-muted">
                              {kpiSource
                                ? `输入 ${formatTokenCompact(kpiLlmIn)} · 输出 ${formatTokenCompact(kpiLlmOut)}`
                                : '暂无进行中会议'}
                            </p>
                          )}
                        </div>

                        <svg
                          viewBox="0 0 262 28"
                          preserveAspectRatio="none"
                          className="block h-[28px] w-full"
                          aria-hidden="true"
                        >
                          <defs>
                            <linearGradient id="usage-llm-spark" x1="0%" y1="0%" x2="0%" y2="100%">
                              <stop offset="0%" stopColor="#3B82F6" stopOpacity="0.28" />
                              <stop offset="100%" stopColor="#3B82F6" stopOpacity="0.02" />
                            </linearGradient>
                          </defs>
                          <path
                            d="M0 24 C32 22, 52 12, 84 15 C116 18, 140 6, 174 10 C206 13, 232 4, 262 7 L262 28 L0 28 Z"
                            fill="url(#usage-llm-spark)"
                          />
                          <path
                            d="M0 24 C32 22, 52 12, 84 15 C116 18, 140 6, 174 10 C206 13, 232 4, 262 7"
                            fill="none"
                            stroke="#2563EB"
                            strokeWidth="2"
                            strokeLinecap="round"
                            vectorEffect="non-scaling-stroke"
                          />
                        </svg>
                      </div>
                    );
                  })()}

                  {/* KPI 4: Embedding Tokens + Full-Width Multi-color 5x20 (100) Dot Matrix */}
                  <div className="xiaoqi-glass-kpi flex min-h-[144px] flex-col justify-between gap-[6px] rounded-[16px] px-[18px] py-[13px]">
                    <div className="flex items-center justify-between gap-2">
                      <p className="whitespace-nowrap text-[12px] font-semibold leading-[17px] text-[#475569] dark:text-ink-secondary">
                        知识库向量化
                        <span className="sr-only">（Embedding）</span>
                      </p>
                      <span className="shrink-0 whitespace-nowrap rounded-full bg-success-soft px-[8px] py-[2px] text-[10.5px] font-semibold text-status-success">
                        本地免费
                      </span>
                    </div>
                    <div>
                      <p className="tabular-nums-strict tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                        <span className="text-[26px] font-extrabold leading-[32px]">
                          {kpiSource ? formatTokenCompact(kpiEmbTokens) : '—'}
                        </span>
                        {kpiSource ? (
                          <span className="ml-1 text-[13px] font-semibold text-[#64748B] dark:text-ink-secondary">
                            tok
                          </span>
                        ) : null}
                      </p>
                      <span className="mt-0.5 block truncate text-[11px] font-medium text-[#64748B] dark:text-ink-muted">
                        本地混合检索与 CAM++ 声纹 ¥0.00
                      </span>
                    </div>
                    {/* Full-width 5x20 = 100 multi-color dot matrix (no other 3..7px dots in this card!) */}
                    <div
                      className="grid w-full grid-cols-[repeat(20,minmax(0,1fr))] justify-items-center gap-y-[3.5px] pt-0.5"
                      aria-hidden="true"
                    >
                      {Array.from({ length: 100 }).map((_, idx) => {
                        const active = idx < dotActiveCount;
                        const col = idx % 20;
                        const activeColor =
                          col < 7
                            ? 'bg-[#2563EB]'
                            : col < 12
                              ? 'bg-[#6366F1]'
                              : col < 16
                                ? 'bg-[#10B981]'
                                : 'bg-[#F59E0B]';
                        return (
                          <span
                            key={idx}
                            className={cn(
                              'h-[5px] w-[5px] rounded-full',
                              active ? activeColor : 'bg-[#CBD5E1]/65 dark:bg-border-soft',
                            )}
                          />
                        );
                      })}
                    </div>
                  </div>
                </div>
              )}

              {/* Middle Row (Daily Trend + Polar Gauge) & Provider Breakdown Table */}
              <div data-testid="usage-provider-breakdown-card" className="w-full space-y-[12px]">
                <div className="grid grid-cols-1 gap-[12px] lg:grid-cols-[1.52fr_1fr]">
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
                    data={providerData}
                    summaryFallback={usage}
                    loading={showProviderSkeleton}
                  />
                </div>

                {/* Xiaoqi Screen 03: Real Provider Cost Breakdown Table */}
                <ProviderCostBreakdownCard
                  omitTestId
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
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
