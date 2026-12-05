import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  BarChart3,
  Clock,
  Coins,
  Cpu,
  FlaskConical,
  Layers,
  RefreshCw,
  Settings,
  ShieldCheck,
} from 'lucide-react';
import { Badge, Button, EmptyState, cn } from '../components/ui';
import { ApiClientError } from '../services/apiClient';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import type { UsageSummaryResponse } from '../types/contract';

export interface UsageOverviewPageProps {
  onNavigateToSettings?: () => void;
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

function formatCostLabel(costCny: number, hasMock: boolean): string {
  if (hasMock && costCny === 0) {
    return '¥0.00（演示模式）';
  }
  const formatted = costCny === 0 ? '¥0.00' : `¥${costCny.toFixed(4)}`;
  return hasMock ? `${formatted}（含演示用量）` : formatted;
}

export function UsageOverviewPage({
  onNavigateToSettings,
}: UsageOverviewPageProps) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const activeMeetingId = useMeetingStore((s) => s.meetingId);

  const [usage, setUsage] = useState<UsageSummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchUsage = useCallback(async () => {
    if (!apiClient || typeof apiClient.getUsageSummary !== 'function') {
      return;
    }
    setLoading(true);
    setError(null);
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
          setError(
            fallbackErr instanceof Error
              ? fallbackErr.message
              : String(fallbackErr),
          );
          return;
        }
      }
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [apiClient, activeMeetingId]);

  useEffect(() => {
    void fetchUsage();
  }, [fetchUsage]);

  const totalTokens = usage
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
    totalTokens > 0 && meetingTokens > 0
      ? Math.min(100, Math.round((meetingTokens / totalTokens) * 100))
      : 0;

  const hasMock = Boolean(
    usage?.total.has_mock_usage || usage?.meeting?.has_mock_usage,
  );

  return (
    <div
      data-testid="usage-overview-page"
      className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-canvas"
    >
      {/* Compact Edge-to-Edge Surface Header */}
      <header className="shrink-0 border-b border-hairline bg-surface px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[18px] font-semibold leading-6 text-ink-primary">
                本机用量概览
              </h2>
              {hasMock ? (
                <Badge variant="warning" shape="pill" size="sm">
                  <FlaskConical className="h-3 w-3" />
                  <span>含演示模式用量（费用 ¥0.00）</span>
                </Badge>
              ) : null}
            </div>
            <p className="mt-1 text-xs text-ink-secondary">
              所有语音识别时长与模型 Token 均仅在本机统计估算，不上报任何遥测数据。
            </p>
          </div>

          <div className="flex items-center gap-2">
            {onNavigateToSettings ? (
              <Button
                variant="secondary"
                size="sm"
                onClick={onNavigateToSettings}
              >
                <Settings className="h-3.5 w-3.5" />
                <span>模型配置</span>
              </Button>
            ) : null}
            <Button
              data-testid="usage-overview-refresh-btn"
              variant="primary"
              size="sm"
              disabled={!apiClient || loading}
              onClick={() => void fetchUsage()}
            >
              <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
              <span>刷新统计</span>
            </Button>
          </div>
        </div>
      </header>

      {/* Scrollable Full-Width Body */}
      <div className="flex-1 overflow-y-auto px-6 py-5">
        <div data-testid="usage-content-container" className="w-full space-y-5">

      {error ? (
        <div className="flex items-center gap-2 rounded-xl border border-status-danger/25 bg-status-danger/10 px-4 py-3 text-xs text-rose-700 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>获取用量统计失败：{error}</span>
        </div>
      ) : null}

      {!apiClient ? (
        <EmptyState
          icon={<BarChart3 className="h-5 w-5" />}
          title="本地引擎尚未就绪"
          description="请等待底部状态栏显示「本地引擎就绪」后查看本机语音识别与模型消耗统计。"
        />
      ) : (
        <>
          {/* Soft Feishu KPI Cards Grid */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-hairline bg-surface p-5 shadow-card">
              <div className="flex items-center justify-between text-xs text-ink-secondary">
                <span>累计会议场次</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-subtle text-ink-secondary">
                  <Layers className="h-3.5 w-3.5" />
                </span>
              </div>
              <div className="tabular-nums-strict mt-2.5 text-2xl font-semibold text-ink-primary">
                {usage ? usage.total.meeting_count : '—'}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">本机历史记录总计</div>
            </div>

            <div className="rounded-xl border border-hairline bg-surface p-5 shadow-card">
              <div className="flex items-center justify-between text-xs text-ink-secondary">
                <span>累计语音识别时长</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-soft text-brand dark:text-brand-hover">
                  <Clock className="h-3.5 w-3.5" />
                </span>
              </div>
              <div className="tabular-nums-strict mt-2.5 text-2xl font-semibold text-ink-primary">
                {usage
                  ? formatDurationMs(usage.total.asr_duration_s * 1000)
                  : '—'}
              </div>
              <div className="tabular-nums-strict mt-1 text-[11px] text-ink-muted">
                {usage ? `${usage.total.asr_duration_s.toFixed(1)} 秒` : '等待数据'}
              </div>
            </div>

            <div className="rounded-xl border border-hairline bg-surface p-5 shadow-card">
              <div className="flex items-center justify-between text-xs text-ink-secondary">
                <span>累计估算 Token</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-status-success/10 text-status-success">
                  <Cpu className="h-3.5 w-3.5" />
                </span>
              </div>
              <div className="tabular-nums-strict mt-2.5 text-2xl font-semibold text-ink-primary">
                {usage ? totalTokens.toLocaleString() : '—'}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                含解释模型与知识库向量化
              </div>
            </div>

            <div className="rounded-xl border border-hairline bg-surface p-5 shadow-card">
              <div className="flex items-center justify-between text-xs text-ink-secondary">
                <span>累计参考费用</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-status-warning/10 text-status-warning">
                  <Coins className="h-3.5 w-3.5" />
                </span>
              </div>
              <div
                data-testid="usage-overview-total-cost"
                className="tabular-nums-strict mt-2.5 text-xl font-semibold text-brand dark:text-brand-hover"
              >
                {usage
                  ? formatCostLabel(
                      usage.total.estimated_cost_cny,
                      usage.total.has_mock_usage,
                    )
                  : '—'}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                仅供参考，以服务商账单为准
              </div>
            </div>
          </div>

          {/* Current Meeting vs Cumulative Breakdown */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <section
              data-testid="usage-current-meeting-card"
              className="rounded-xl border border-hairline bg-surface p-5 shadow-soft"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[15px] font-semibold text-ink-primary">
                  本次会议用量
                </h3>
                {usage?.meeting ? (
                  <Badge variant="brand" size="sm" shape="pill">
                    当前会话
                  </Badge>
                ) : null}
              </div>

              {usage?.meeting ? (
                <div className="mt-4 space-y-4">
                  <dl className="space-y-3 text-sm">
                    <div className="flex items-center justify-between">
                      <dt className="text-ink-secondary">语音识别时长</dt>
                      <dd className="tabular-nums-strict font-medium text-ink-primary">
                        {formatDurationMs(usage.meeting.asr_duration_s * 1000)} (
                        {usage.meeting.asr_duration_s.toFixed(1)}s)
                      </dd>
                    </div>
                    <div className="flex items-center justify-between">
                      <dt className="text-ink-secondary">语言模型输入 / 输出</dt>
                      <dd className="tabular-nums-strict font-medium text-ink-primary">
                        {usage.meeting.llm_input_tokens.toLocaleString()} /{' '}
                        {usage.meeting.llm_output_tokens.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between">
                      <dt className="text-ink-secondary">向量检索 Token</dt>
                      <dd className="tabular-nums-strict font-medium text-ink-primary">
                        {usage.meeting.embedding_tokens.toLocaleString()}
                      </dd>
                    </div>
                    <div className="flex items-center justify-between border-t border-hairline pt-3">
                      <dt className="font-medium text-ink-primary">本次参考费用</dt>
                      <dd
                        data-testid="usage-meeting-cost"
                        className="tabular-nums-strict font-semibold text-brand dark:text-brand-hover"
                      >
                        {formatCostLabel(
                          usage.meeting.estimated_cost_cny,
                          usage.meeting.has_mock_usage,
                        )}
                      </dd>
                    </div>
                  </dl>

                  {totalTokens > 0 ? (
                    <div className="space-y-2 rounded-xl border border-callout-border bg-callout p-3.5">
                      <div className="flex items-center justify-between text-[11.5px] text-ink-secondary">
                        <span>本次 Token 占本机累计比例</span>
                        <span className="tabular-nums-strict font-mono font-semibold text-brand dark:text-brand-hover">
                          {meetingTokenSharePct}%
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-hairline">
                        <div
                          className="h-full rounded-full bg-brand transition-all duration-300"
                          style={{ width: `${meetingTokenSharePct}%` }}
                        />
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="mt-4 rounded-lg bg-subtle/60 px-4 py-6 text-center text-xs text-ink-muted">
                  当前暂无进行中的会议，开始会议后将自动展示本次实时消耗。
                </div>
              )}
            </section>

            <section
              data-testid="usage-total-card"
              className="rounded-xl border border-hairline bg-surface p-5 shadow-soft"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[15px] font-semibold text-ink-primary">
                  本机累计明细
                </h3>
                <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
                  {usage ? `共 ${usage.total.meeting_count} 场会议` : '—'}
                </Badge>
              </div>

              {usage ? (
                <dl className="mt-4 space-y-3 text-sm">
                  <div className="flex items-center justify-between">
                    <dt className="text-ink-secondary">语音识别总时长</dt>
                    <dd className="tabular-nums-strict font-medium text-ink-primary">
                      {formatDurationMs(usage.total.asr_duration_s * 1000)} (
                      {usage.total.asr_duration_s.toFixed(1)}s)
                    </dd>
                  </div>
                  <div className="flex items-center justify-between">
                    <dt className="text-ink-secondary">语言模型输入 / 输出</dt>
                    <dd className="tabular-nums-strict font-medium text-ink-primary">
                      {usage.total.llm_input_tokens.toLocaleString()} /{' '}
                      {usage.total.llm_output_tokens.toLocaleString()}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between">
                    <dt className="text-ink-secondary">向量化累计 Token</dt>
                    <dd className="tabular-nums-strict font-medium text-ink-primary">
                      {usage.total.embedding_tokens.toLocaleString()}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between border-t border-hairline pt-3">
                    <dt className="font-medium text-ink-primary">累计参考费用</dt>
                    <dd
                      data-testid="usage-total-cost"
                      className="tabular-nums-strict font-semibold text-brand dark:text-brand-hover"
                    >
                      {formatCostLabel(
                        usage.total.estimated_cost_cny,
                        usage.total.has_mock_usage,
                      )}
                    </dd>
                  </div>
                </dl>
              ) : (
                <div
                  data-testid="usage-overview-cumulative-placeholder"
                  className="mt-4 rounded-lg bg-subtle/60 px-4 py-6 text-center text-xs text-ink-muted"
                >
                  {!loading && error
                    ? '暂无法加载本机累计统计，请点击右上角刷新重试。'
                    : '正在加载本机累计统计...'}
                </div>
              )}
            </section>
          </div>

          <div className="flex items-center gap-2 text-xs text-ink-muted">
            <ShieldCheck className="h-4 w-4 text-status-success" />
            <span>
              用量数据全部保存在本机数据库中，演示模式下的参考费用始终诚实标注为 ¥0.00（演示模式）。
            </span>
          </div>
        </>
      )}
        </div>
      </div>
    </div>
  );
}
