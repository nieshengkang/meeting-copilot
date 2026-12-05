import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  BarChart3,
  FlaskConical,
  RefreshCw,
} from 'lucide-react';
import { Badge, EmptyState } from '../components/ui';
import { ApiClientError } from '../services/apiClient';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';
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

function formatTokenCompact(n: number): string {
  if (n >= 1000) {
    return `${(n / 1000).toFixed(1)}K`;
  }
  return n.toLocaleString();
}

function formatAsrDurationShort(seconds: number): string {
  const totalMin = Math.floor(seconds / 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h > 0) {
    return `${h}h ${m}m`;
  }
  if (m > 0) {
    return `${m}m ${Math.round(seconds % 60)}s`;
  }
  return `${Math.round(seconds)}s`;
}

export function UsageOverviewPage({
  onNavigateToSettings,
}: UsageOverviewPageProps) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const activeMeetingId = useMeetingStore((s) => s.meetingId);
  const activeMeetingTitle = useMeetingStore((s) => s.meetingTitle);
  const settings = useSettingsStore((s) => s.settings);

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

  const llmTokens = usage
    ? usage.total.llm_input_tokens + usage.total.llm_output_tokens
    : 0;

  const totalTokens = usage ? llmTokens + usage.total.embedding_tokens : 0;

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

  const currentMonthLabel = `${new Date().getFullYear()}-${String(new Date().getMonth() + 1).padStart(2, '0')}`;
  const llmInputPct =
    totalTokens > 0 && usage
      ? Math.round((usage.total.llm_input_tokens / totalTokens) * 100)
      : 0;
  const llmOutputPct =
    totalTokens > 0 && usage
      ? Math.round((usage.total.llm_output_tokens / totalTokens) * 100)
      : 0;
  const embeddingPct =
    totalTokens > 0 && usage
      ? Math.max(0, 100 - llmInputPct - llmOutputPct)
      : 0;
  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );

  return (
    <div
      data-testid="usage-overview-page"
      className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-surface"
    >
      {/* Screen G: 54px Flush Top Header */}
      <header className="flex h-[54px] shrink-0 flex-wrap items-center justify-between gap-3 border-b border-hairline bg-surface px-[28px]">
        <div className="flex min-w-0 items-center gap-[10px]">
          <h2 className="truncate text-[17px] font-bold leading-[24px] text-ink-primary">
            用量与费用统计
          </h2>
          <span className="shrink-0 rounded-[6px] bg-subtle px-[9px] py-[3px] text-[11.5px] font-normal leading-[16px] text-ink-secondary">
            本月账期 · {currentMonthLabel}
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
            disabled={!apiClient || loading}
            onClick={() => void fetchUsage()}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : null}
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

      {/* Scrollable Full-Width Body (Figma Screen G UsageDashboardBody) */}
      <div className="flex-1 overflow-y-auto bg-canvas px-[28px] py-[22px]">
        <div data-testid="usage-content-container" className="w-full space-y-[18px]">
          {error ? (
            <div className="flex items-center gap-2 rounded-[10px] border border-status-danger/25 bg-danger-soft px-4 py-3 text-xs text-status-danger">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>获取用量统计失败：{error}</span>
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
              {/* Screen G: 4 KPI Cards Row */}
              <div className="grid grid-cols-1 gap-[16px] sm:grid-cols-2 lg:grid-cols-4">
                <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[20px] py-[18px] shadow-card">
                  <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                    本月预估总费用
                  </p>
                  <p
                    data-testid="usage-overview-total-cost"
                    className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary"
                  >
                    {usage
                      ? formatCostLabel(
                          usage.total.estimated_cost_cny,
                          usage.total.has_mock_usage,
                        )
                      : '—'}
                  </p>
                  <span className="inline-flex rounded-[6px] bg-success-soft px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-status-success">
                    按官方公开单价本机估算
                  </span>
                </div>

                <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[20px] py-[18px] shadow-card">
                  <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                    实时语音识别（ASR）
                  </p>
                  <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                    {usage ? formatAsrDurationShort(usage.total.asr_duration_s) : '—'}
                  </p>
                  <span className="tabular-nums-strict inline-flex rounded-[6px] bg-brand-soft px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-brand dark:text-brand-hover">
                    {usage ? `${usage.total.meeting_count} 场会议` : '等待数据'}
                  </span>
                </div>

                <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[20px] py-[18px] shadow-card">
                  <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                    大模型解释与纪要（LLM）
                  </p>
                  <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                    {usage ? formatTokenCompact(llmTokens) : '—'}
                  </p>
                  <span className="tabular-nums-strict inline-flex rounded-[6px] bg-subtle px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-ink-secondary">
                    {usage
                      ? `输入 ${formatTokenCompact(usage.total.llm_input_tokens)} · 输出 ${formatTokenCompact(usage.total.llm_output_tokens)}`
                      : '输入 0 · 输出 0'}
                  </span>
                </div>

                <div className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[20px] py-[18px] shadow-card">
                  <p className="text-[12.5px] font-medium leading-[18px] text-ink-secondary">
                    知识库向量化（Embedding）
                  </p>
                  <p className="tabular-nums-strict text-[24px] font-bold leading-[32px] text-ink-primary">
                    {usage ? formatTokenCompact(usage.total.embedding_tokens) : '—'}
                  </p>
                  <span className="inline-flex rounded-[6px] bg-subtle px-[8px] py-[3px] text-[11.5px] font-medium leading-[16px] text-ink-secondary">
                    本地 LanceDB 增量缓存
                  </span>
                </div>
              </div>

              {/* Screen G: Analytics Middle Row (Real cumulative token structure + Recent meeting share & transparent billing) */}
              <div className="grid grid-cols-1 gap-[16px] lg:grid-cols-12">
                <section className="flex flex-col justify-between gap-[16px] rounded-[12px] border border-hairline bg-surface px-[22px] py-[20px] shadow-card lg:col-span-7">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-[14.5px] font-bold leading-[20px] text-ink-primary">
                      本机累计 Token 结构分布
                    </h3>
                    <span className="tabular-nums-strict rounded-[6px] bg-subtle px-[8px] py-[2px] text-[11.5px] text-ink-secondary">
                      累计 {usage ? totalTokens.toLocaleString() : '0'} tokens
                    </span>
                  </div>

                  <div className="space-y-[14px]">
                    {[
                      {
                        label: '大模型输入（Prompt / 上下文）',
                        value: usage?.total.llm_input_tokens ?? 0,
                        pct: llmInputPct,
                        barClass: 'bg-brand',
                      },
                      {
                        label: '大模型输出（人话解释 / 追问 / 纪要）',
                        value: usage?.total.llm_output_tokens ?? 0,
                        pct: llmOutputPct,
                        barClass: 'bg-speaker-teal',
                      },
                      {
                        label: '知识库文档向量化（Embedding）',
                        value: usage?.total.embedding_tokens ?? 0,
                        pct: embeddingPct,
                        barClass: 'bg-speaker-purple',
                      },
                    ].map((item) => (
                      <div key={item.label} className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-[12.5px]">
                          <span className="font-medium text-ink-primary">
                            {item.label}
                          </span>
                          <span className="tabular-nums-strict text-ink-secondary">
                            {item.value.toLocaleString()} tokens ({item.pct}%)
                          </span>
                        </div>
                        <div className="h-[8px] w-full overflow-hidden rounded-full bg-canvas">
                          <div
                            className={`h-full rounded-full transition-all ${item.barClass}`}
                            style={{ width: `${item.value > 0 ? Math.max(3, item.pct) : 0}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>

                  <p className="text-[11.5px] leading-[17px] text-ink-muted">
                    所有数值均直接来自本机引擎真实统计（无模拟补齐）；按日趋势图与按服务商独立账单需后端扩展明细统计接口后开启。
                  </p>
                </section>

                <section
                  data-testid="usage-current-meeting-card"
                  className="flex flex-col justify-between gap-[14px] rounded-[12px] border border-hairline bg-surface px-[22px] py-[20px] shadow-card lg:col-span-5"
                >
                  <div className="space-y-[12px]">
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
                      <div className="space-y-2 rounded-[10px] bg-canvas p-[14px]">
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
                        {!loading && error
                          ? '暂无法加载本机累计统计，请点击右上角刷新重试。'
                          : '正在加载本机累计统计...'}
                      </div>
                    ) : (
                      <div className="rounded-[10px] bg-canvas px-4 py-4 text-xs text-ink-secondary">
                        当前暂无进行中的会议，开会后将自动展示本场实时用量与占比。
                      </div>
                    )}
                  </div>

                  <ul className="space-y-[8px] text-[12px] leading-[18px] text-ink-secondary">
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-status-success" />
                      <span>本地声纹分离（CAM++）与本地混合检索完全免费（¥0.00）</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-brand" />
                      <span>动态热词上限 100 词仅含术语/标题，不额外消耗长文费用</span>
                    </li>
                    <li className="flex items-start gap-2">
                      <span className="mt-1.5 h-[5px] w-[5px] shrink-0 rounded-full bg-ink-muted" />
                      <span>演示模式（Mock）用量单独隔离标记，绝不混入真实云端账单</span>
                    </li>
                  </ul>
                </section>
              </div>

              {/* Screen G: Provider Cost Breakdown Table */}
              <div className="overflow-hidden rounded-[12px] border border-hairline bg-surface shadow-card">
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-hairline text-left text-[13px]">
                    <thead className="bg-canvas/70 text-[12px] font-medium text-ink-secondary">
                      <tr>
                        <th className="px-[20px] py-[11px]">服务商与模型</th>
                        <th className="px-[16px] py-[11px]">能力类型</th>
                        <th className="px-[16px] py-[11px]">本月累计用量</th>
                        <th className="px-[16px] py-[11px]">单价参考</th>
                        <th className="px-[20px] py-[11px] text-right">预估费用</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline bg-surface">
                      <tr className="h-[48px]">
                        <td className="px-[20px] font-medium text-ink-primary">
                          {settings.asr.provider === 'volcengine'
                            ? '火山引擎 · 豆包 Seed-ASR'
                            : settings.asr.provider === 'dashscope'
                              ? '阿里云百炼 · 实时语音识别'
                              : `${settings.asr.provider} (${settings.asr.engine})`}
                        </td>
                        <td className="px-[16px] text-ink-secondary">实时双路语音转写</td>
                        <td className="tabular-nums-strict px-[16px] font-medium text-ink-primary">
                          {usage ? formatAsrDurationShort(usage.total.asr_duration_s) : '—'}
                        </td>
                        <td className="px-[16px] text-ink-muted">按有效音频时长计费</td>
                        <td className="px-[20px] text-right text-ink-secondary">
                          计入汇总估算
                        </td>
                      </tr>
                      <tr className="h-[48px]">
                        <td className="px-[20px] font-medium text-ink-primary">
                          {primaryLlm?.name || primaryLlm?.model || '实时解释大模型'}
                        </td>
                        <td className="px-[16px] text-ink-secondary">人话解释 / 追问 / 纪要</td>
                        <td className="tabular-nums-strict px-[16px] font-medium text-ink-primary">
                          {usage ? `${formatTokenCompact(llmTokens)} tokens` : '—'}
                        </td>
                        <td className="px-[16px] text-ink-muted">按输入/输出 Token 计费</td>
                        <td className="px-[20px] text-right text-ink-secondary">计入汇总估算</td>
                      </tr>
                      <tr className="h-[48px]">
                        <td className="px-[20px] font-medium text-ink-primary">
                          {settings.embedding.provider} · {settings.embedding.model}
                        </td>
                        <td className="px-[16px] text-ink-secondary">知识库文档向量化</td>
                        <td className="tabular-nums-strict px-[16px] font-medium text-ink-primary">
                          {usage
                            ? `${formatTokenCompact(usage.total.embedding_tokens)} tokens`
                            : '—'}
                        </td>
                        <td className="px-[16px] text-ink-muted">仅文档入库时计费</td>
                        <td className="px-[20px] text-right text-ink-secondary">计入汇总估算</td>
                      </tr>
                    </tbody>
                    <tfoot className="border-t border-hairline bg-canvas/50">
                      <tr className="h-[46px]">
                        <td
                          colSpan={4}
                          className="px-[20px] text-[12.5px] font-medium text-ink-secondary"
                        >
                          本机累计估算总费用（以各云厂商实际账单为准）
                        </td>
                        <td
                          data-testid="usage-total-cost"
                          className="tabular-nums-strict px-[20px] text-right font-bold text-ink-primary"
                        >
                          {usage
                            ? formatCostLabel(
                                usage.total.estimated_cost_cny,
                                usage.total.has_mock_usage,
                              )
                            : '—'}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
