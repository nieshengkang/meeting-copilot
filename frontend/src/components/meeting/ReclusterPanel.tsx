import { useEffect, useState } from 'react';
import { ArrowRight, Check, Loader2, RefreshCw, Users, X } from 'lucide-react';
import type { ReclusterStatus } from '../../stores/meetingStore';
import type { MeetingState, ReclusterSuggestion } from '../../types/contract';
import { Badge, Button, cn } from '../ui';

export interface ReclusterPanelProps {
  meetingId: string | null;
  meetingState: MeetingState;
  canCallApi: boolean;
  status: ReclusterStatus;
  suggestions: ReclusterSuggestion[];
  clusterCount: number;
  utteranceCount: number;
  error: string | null;
  appliedCount: number | null;
  onRequest: () => void;
  onAccept: () => void;
  onDiscard: () => void;
}

const COLLAPSED_SUGGESTION_LIMIT = 5;

function formatConfidence(confidence: number): string {
  if (typeof confidence !== 'number' || !Number.isFinite(confidence)) {
    return '—';
  }
  return `${Math.round(Math.min(1, Math.max(0, confidence)) * 100)}%`;
}

function resolveSpeakerLabel(name: string | undefined, id: string): string {
  const trimmed = (name ?? '').trim();
  return trimmed || id || '未知说话人';
}

/**
 * Wave 18 / M18-FE-002：会议页说话人「重新聚类」建议 diff。
 *
 * - 建议接口只读；「接受」才会调用应用接口，「放弃」只清空本地建议（无任何副作用）。
 * - 会议进行中（`listening`）入口禁用并说明原因；已暂停 / 已结束可用。
 */
export function ReclusterPanel({
  meetingId,
  meetingState,
  canCallApi,
  status,
  suggestions,
  clusterCount,
  utteranceCount,
  error,
  appliedCount,
  onRequest,
  onAccept,
  onDiscard,
}: ReclusterPanelProps) {
  const [expanded, setExpanded] = useState(false);

  // A new suggestion set always starts collapsed
  useEffect(() => {
    setExpanded(false);
  }, [status, suggestions.length]);

  if (!meetingId) {
    return null;
  }

  const busy = status === 'loading' || status === 'applying';
  const disabledReason =
    meetingState === 'listening'
      ? '会议进行中不可重新聚类，请先结束会议'
      : !canCallApi
        ? '本地引擎尚未就绪，稍后即可重新聚类'
        : null;
  const hasDiff = suggestions.length > 0;
  const visibleSuggestions = expanded
    ? suggestions
    : suggestions.slice(0, COLLAPSED_SUGGESTION_LIMIT);
  const hiddenCount = suggestions.length - visibleSuggestions.length;

  return (
    <section
      data-testid="recluster-panel"
      aria-label="说话人重新聚类"
      className="mb-2 shrink-0 rounded-2xl border border-hairline bg-surface px-3 py-2 [container-type:inline-size]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Users className="h-4 w-4 shrink-0 text-brand dark:text-brand-hover" />
          <h3 className="truncate text-[13px] font-semibold text-ink-primary">
            说话人重新聚类
          </h3>
          {hasDiff ? (
            <Badge variant="brand" size="sm" shape="pill" data-testid="recluster-count-badge">
              {suggestions.length} 条建议
            </Badge>
          ) : null}
        </div>

        <Button
          variant="secondary"
          size="xs"
          data-testid="recluster-btn"
          aria-label={status === 'loading' ? '正在计算…' : '重新聚类'}
          disabled={busy || disabledReason !== null}
          title={disabledReason ?? '基于本场会议逐句声纹重新聚类（只读建议）'}
          onClick={onRequest}
        >
          {status === 'loading' ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          <span className="ling-recluster-action">{status === 'loading' ? '正在计算…' : '重新聚类'}</span>
        </Button>
      </div>

      {disabledReason ? (
        <p
          data-testid="recluster-disabled-reason"
          className="mt-1.5 text-[11.5px] text-ink-muted"
        >
          {disabledReason}
        </p>
      ) : null}

      {status === 'loading' ? (
        <p data-testid="recluster-loading" className="mt-1.5 text-[11.5px] text-ink-secondary">
          正在基于逐句声纹计算聚类建议…
        </p>
      ) : null}

      {status === 'ready' && !hasDiff ? (
        <p
          data-testid="recluster-empty"
          role="status"
          className="mt-1.5 text-[12px] text-ink-secondary"
        >
          无需调整：当前说话人归属与声纹聚类结果一致。
        </p>
      ) : null}

      {hasDiff ? (
        <div className="mt-2">
          <p className="text-[11.5px] text-ink-secondary">
            以下 {suggestions.length} 句的说话人归属与声纹聚类结果不一致（聚类 {clusterCount} 簇 · 有声纹{' '}
            {utteranceCount} 句）。接受后才会写回会议数据。
          </p>
          <ul
            data-testid="recluster-suggestion-list"
            className="mt-1.5 max-h-[240px] space-y-1.5 overflow-y-auto pr-1"
          >
            {visibleSuggestions.map((item) => (
              <li
                key={item.utterance_id}
                data-testid={`recluster-suggestion-${item.utterance_id}`}
                className="rounded-[8px] border border-hairline bg-canvas px-2.5 py-1.5"
              >
                <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
                  <span
                    data-testid="recluster-current-speaker"
                    className="font-medium text-ink-secondary"
                  >
                    {resolveSpeakerLabel(item.current_speaker_name, item.current_speaker_id)}
                  </span>
                  <ArrowRight className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
                  <span
                    data-testid="recluster-suggested-speaker"
                    className="font-semibold text-ink-primary"
                  >
                    {resolveSpeakerLabel(item.suggested_speaker_name, item.suggested_speaker_id)}
                  </span>
                  {item.is_new_speaker ? (
                    <Badge
                      variant="warning"
                      size="sm"
                      shape="pill"
                      data-testid={`recluster-new-speaker-${item.utterance_id}`}
                    >
                      新说话人
                    </Badge>
                  ) : null}
                  <span
                    data-testid="recluster-confidence"
                    className="tabular-nums-strict ml-auto text-[11.5px] text-ink-muted"
                  >
                    置信度 {formatConfidence(item.confidence)}
                  </span>
                </div>
                <p
                  data-testid="recluster-snippet"
                  className="mt-0.5 truncate text-[11.5px] text-ink-secondary"
                  title={item.text_snippet}
                >
                  {item.text_snippet}
                </p>
              </li>
            ))}
          </ul>

          {suggestions.length > COLLAPSED_SUGGESTION_LIMIT ? (
            <button
              type="button"
              data-testid="recluster-toggle-expand-btn"
              className="mt-1.5 text-[11.5px] font-medium text-brand hover:underline dark:text-brand-hover"
              onClick={() => setExpanded((prev) => !prev)}
            >
              {expanded ? '收起' : `展开全部 ${suggestions.length} 条`}
              {hiddenCount > 0 && !expanded ? `（还有 ${hiddenCount} 条）` : ''}
            </button>
          ) : null}

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              size="xs"
              data-testid="recluster-accept-btn"
              disabled={busy}
              onClick={onAccept}
            >
              {status === 'applying' ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Check className="h-3.5 w-3.5" />
              )}
              <span>{status === 'applying' ? '正在应用…' : '接受'}</span>
            </Button>
            <Button
              variant="ghost"
              size="xs"
              data-testid="recluster-discard-btn"
              disabled={busy}
              onClick={onDiscard}
            >
              <X className="h-3.5 w-3.5" />
              <span>放弃</span>
            </Button>
            <span className="text-[11px] text-ink-muted">
              放弃不会产生任何变更，可随时重新计算。
            </span>
          </div>
        </div>
      ) : null}

      {error ? (
        <p
          data-testid="recluster-error"
          role="alert"
          className={cn(
            'mt-2 rounded-[8px] border border-status-danger/25 bg-status-danger/10 px-2.5 py-1.5 text-[11.5px] text-rose-700 dark:text-rose-300',
          )}
        >
          {error}
        </p>
      ) : null}

      {status === 'idle' && appliedCount !== null ? (
        <p
          data-testid="recluster-applied"
          role="status"
          className="mt-1.5 text-[11.5px] text-emerald-700 dark:text-emerald-300"
        >
          已应用 {appliedCount} 条说话人归属调整。
        </p>
      ) : null}
    </section>
  );
}
