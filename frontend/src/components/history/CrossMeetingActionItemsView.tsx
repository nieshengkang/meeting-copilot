import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, Download, ExternalLink, Loader2, Search } from 'lucide-react';
import { Ling } from '../Ling';
import { toast } from 'sonner';
import type { LocalCoreApiClient } from '../../services/apiClient';
import type {
  ActionItemStatusFilter,
  ActionItemWithMeeting,
  ActionItemsExportFormat,
} from '../../types/contract';
import { Badge, Button } from '../ui';
import {
  evidenceStatusLabel,
  formatActionItemSourceLabel,
  triggerBlobDownload,
} from './summaryHelpers';

const statusLabels = { open: '未完成', done: '已完成', cancelled: '已取消', all: '待办' };

export interface CrossMeetingActionItemsViewProps {
  apiClient: LocalCoreApiClient | null;
  onJumpToMeetingUtterance: (
    meetingId: string,
    utteranceId: string | null,
    meetingMeta?: { title: string; started_at: string | null; source_mode: string },
  ) => void;
}

export function CrossMeetingActionItemsView({
  apiClient,
  onJumpToMeetingUtterance,
}: CrossMeetingActionItemsViewProps) {
  const [statusFilter, setStatusFilter] = useState<ActionItemStatusFilter>('open');
  const [ownerFilter, setOwnerFilter] = useState('');
  const [qFilter, setQFilter] = useState('');
  const [appliedOwner, setAppliedOwner] = useState('');
  const [appliedQ, setAppliedQ] = useState('');
  const [items, setItems] = useState<ActionItemWithMeeting[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exportingFormat, setExportingFormat] = useState<ActionItemsExportFormat | null>(null);

  const limit = 50;
  const reqIdRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    if (!apiClient) {
      return;
    }
    const reqId = ++reqIdRef.current;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listActionItems({
        status: statusFilter,
        owner: appliedOwner || undefined,
        q: appliedQ || undefined,
        limit,
        offset,
      });
      if (!mountedRef.current || reqIdRef.current !== reqId) {
        return;
      }
      setItems(Array.isArray(res.items) ? res.items : []);
      setTotal(typeof res.total === 'number' ? res.total : 0);
    } catch (err) {
      if (mountedRef.current && reqIdRef.current === reqId) {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (mountedRef.current && reqIdRef.current === reqId) {
        setLoading(false);
      }
    }
  }, [apiClient, statusFilter, appliedOwner, appliedQ, offset]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleApplyFilters = (e: React.FormEvent) => {
    e.preventDefault();
    setOffset(0);
    setAppliedOwner(ownerFilter.trim());
    setAppliedQ(qFilter.trim());
  };

  const handleExport = async (format: ActionItemsExportFormat) => {
    if (!apiClient) {
      return;
    }
    setExportingFormat(format);
    setError(null);
    try {
      const exported = await apiClient.exportActionItems({
        status: statusFilter,
        owner: appliedOwner || undefined,
        q: appliedQ || undefined,
        format,
      });
      triggerBlobDownload(exported.blob, exported.filename);
      toast.success(`已导出跨会议待办（${format.toUpperCase()}）：${exported.filename}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      toast.error(`导出失败：${msg}`);
    } finally {
      setExportingFormat(null);
    }
  };

  return (
    <div
      data-testid="cross-meeting-action-items-view"
      className="ling-action-all h-full [overflow-wrap:anywhere]"
    >
      <div className="ling-action-header flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="mb-1 text-xl font-bold text-ink-primary">跨会待办</h2>
          <p className="text-xs leading-5 text-ink-secondary">
            只汇总本机已建立的行动项。导出最多 10,000 行，不含引文和内部编号。
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            size="sm"
            variant="secondary"
            data-testid="cross-export-md-btn"
            disabled={!apiClient || exportingFormat !== null}
            onClick={() => void handleExport('md')}
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出 MD</span>
          </Button>
          <Button
            size="sm"
            variant="secondary"
            data-testid="cross-export-csv-btn"
            disabled={!apiClient || exportingFormat !== null}
            onClick={() => void handleExport('csv')}
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出 CSV</span>
          </Button>
        </div>
      </div>

      <form
        onSubmit={handleApplyFilters}
        className="flex flex-wrap items-center gap-2 border-b border-hairline px-4 py-4 text-[13px]"
      >
        <select
          aria-label="待办状态筛选"
          data-testid="cross-status-filter"
          value={statusFilter}
          onChange={(e) => {
            setOffset(0);
            setStatusFilter(e.target.value as ActionItemStatusFilter);
          }}
          className="rounded-md border border-hairline bg-surface px-2 py-1.5 text-ink-primary"
        >
          <option value="open">未完成</option>
          <option value="done">已完成</option>
          <option value="cancelled">已取消</option>
          <option value="all">全部状态</option>
        </select>
        <input
          value={ownerFilter}
          onChange={(e) => setOwnerFilter(e.target.value)}
          aria-label="负责人姓名"
          placeholder="负责人姓名…"
          className="w-36 rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
        />
        <input
          value={qFilter}
          onChange={(e) => setQFilter(e.target.value)}
          aria-label="搜索任务、截止时间或会议名"
          placeholder="搜索任务、截止时间或会议名"
          className="min-w-[180px] flex-1 rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
        />
        <Button type="submit" size="sm" variant="secondary">
          <Search className="h-3.5 w-3.5" />
          <span>筛选</span>
        </Button>
      </form>

      {error ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2 text-xs text-rose-700 dark:text-rose-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      {!loading && !error && (
        <h3 className="px-4 py-2 text-sm font-semibold text-ink-primary">{total} 项{statusLabels[statusFilter]}</h3>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto px-4">
        {loading && items.length === 0 ? (
          <div className="flex items-center justify-center rounded-xl border border-hairline bg-surface py-12 text-xs text-ink-muted">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            正在加载跨会议待办…
          </div>
        ) : items.length === 0 ? !error && (
          <div className="flex min-h-[85%] flex-col items-center justify-center gap-3 text-sm text-ink-muted">
            <Ling pose="note" size={124} className="mx-auto mb-2" />
            <p>当前筛选条件下暂无行动项。</p>
            <Button variant="secondary" size="sm" onClick={() => {
              setOffset(0);
              setStatusFilter('all');
              setOwnerFilter('');
              setAppliedOwner('');
              setQFilter('');
              setAppliedQ('');
            }}>清除筛选</Button>
          </div>
        ) : (
          items.map((item) => (
            <div
              key={item.id}
              data-testid={`cross-action-item-${item.id}`}
              className="flex items-start justify-between gap-3 border-b border-hairline bg-surface py-4"
            >
              <div className="min-w-0 flex-1 space-y-2">
                <button type="button" className="inline-flex max-w-full items-center gap-1 text-left text-[13px] text-brand hover:underline"
                  onClick={() => onJumpToMeetingUtterance(item.meeting_id, null, {
                    title: item.meeting_title, started_at: item.started_at, source_mode: item.source_mode,
                  })}>
                  <span className="truncate">{item.meeting_title || item.meeting_id}</span>
                  <ExternalLink size={14} />
                </button>
                <div className={item.status === 'done' ? 'text-sm text-ink-muted line-through' : 'text-sm font-semibold text-ink-primary'}>{item.title}</div>
                <div className="flex flex-wrap items-center gap-1.5 text-xs leading-5 text-ink-secondary">
                  <Badge
                    variant={item.evidence_status === 'verified' ? 'success' : 'warning'}
                    size="sm"
                    shape="pill"
                  >
                    {item.evidence_status === 'verified' ? (
                      <CheckCircle2 className="mr-1 h-3 w-3" />
                    ) : null}
                    {evidenceStatusLabel(item.evidence_status)}
                  </Badge>
                  {statusFilter === 'all' && <Badge size="sm">{statusLabels[item.status]}</Badge>}
                  <span>负责人：{item.owner_name || '待定'}</span>
                  {item.due_text ? <span>· 截止：{item.due_text}</span> : null}
                  <span className="text-ink-muted">
                    · {formatActionItemSourceLabel(item.source_mode, item)}
                  </span>
                </div>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-testid={`cross-jump-${item.id}`}
                onClick={() =>
                  onJumpToMeetingUtterance(item.meeting_id, item.source_utterance_id, {
                    title: item.meeting_title,
                    started_at: item.started_at,
                    source_mode: item.source_mode,
                  })
                }
              >
                <ExternalLink className="h-3.5 w-3.5" />
                <span>{item.source_utterance_id ? '定位原句' : '查看会议'}</span>
              </Button>
            </div>
          ))
        )}
      </div>

      {total > limit ? (
        <div className="flex items-center justify-between rounded-xl border border-hairline bg-surface px-4 py-2 text-xs text-ink-secondary">
          <span>
            共 {total} 条 · 第 {Math.floor(offset / limit) + 1} / {Math.ceil(total / limit)} 页
          </span>
          <div className="flex gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              disabled={offset === 0}
              onClick={() => setOffset((prev) => Math.max(0, prev - limit))}
            >
              上一页
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={offset + limit >= total}
              onClick={() => setOffset((prev) => prev + limit)}
            >
              下一页
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
