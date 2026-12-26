import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, Download, ExternalLink, Loader2, Search } from 'lucide-react';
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
      className="flex h-full min-h-0 flex-col gap-4 overflow-auto pb-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-[26px] font-semibold leading-9 tracking-tight text-ink-primary">跨会待办</h2>
          <p className="mt-2 text-[13px] text-ink-secondary">
            只汇总本机已建立的行动项。导出最多 10,000 行，不含引文和内部编号。
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            size="md"
            variant="secondary"
            data-testid="cross-export-md-btn"
            disabled={!apiClient || exportingFormat !== null}
            onClick={() => void handleExport('md')}
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出 MD</span>
          </Button>
          <Button
            size="md"
            variant="primary"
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
        className="mt-1 flex flex-wrap items-center gap-2.5 text-sm"
      >
        <select
          aria-label="待办状态筛选"
          data-testid="cross-status-filter"
          value={statusFilter}
          onChange={(e) => {
            setOffset(0);
            setStatusFilter(e.target.value as ActionItemStatusFilter);
          }}
          className="w-[132px] h-[38px] rounded-lg border border-border-soft bg-surface px-2 py-1.5 text-ink-primary"
        >
          <option value="open">未完成</option>
          <option value="done">已完成</option>
          <option value="cancelled">已取消</option>
          <option value="all">全部状态</option>
        </select>
        <input
          value={ownerFilter}
          onChange={(e) => setOwnerFilter(e.target.value)}
          aria-label="负责人姓名" placeholder="负责人姓名"
          className="w-36 h-[38px] rounded-lg border border-border-soft bg-surface px-2.5 py-1.5 text-ink-primary"
        />
        <input
          value={qFilter}
          onChange={(e) => setQFilter(e.target.value)}
          aria-label="搜索任务、截止时间或会议名" placeholder="搜索任务、截止时间或会议名"
          className="min-w-[170px] max-w-[420px] flex-1 h-[38px] rounded-lg border border-border-soft bg-surface px-2.5 py-1.5 text-ink-primary"
        />
        <Button type="submit" size="md" variant="secondary">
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

      <h3 className="mt-2 text-base font-semibold">{total} 项
        {{open:'未完成',done:'已完成',cancelled:'已取消',all:'待办'}[statusFilter]}
      </h3>
      <div className="min-h-[162px] flex-1 overflow-auto">
        <table className="w-full min-w-[680px] table-fixed text-left text-sm">
          <thead className="sticky top-0 z-10 bg-canvas text-[13px] text-ink-muted">
            <tr className="h-11 border-b border-hairline [&>th]:px-2 [&>th]:font-medium">
              <th>任务</th><th className="w-[22%]">来源会议</th><th className="w-[10%]">负责人</th>
              <th className="w-[13%]">截止时间</th><th className="w-[98px]">证据</th><th className="w-[105px]"><span className="sr-only">操作</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline">
            {!items.length ? (
              <tr><td colSpan={6} className="py-16 text-center text-sm text-ink-muted">
                {loading ? <span><Loader2 className="mr-2 inline animate-spin" size={16}/>正在加载跨会议待办…</span> :
                  !error && <div className="space-y-3">
                    <p>当前筛选条件下暂无行动项。</p>
                    <Button variant="secondary" onClick={()=>{
                      setOffset(0); setStatusFilter('all'); setQFilter(''); setAppliedQ(''); setOwnerFilter(''); setAppliedOwner('');
                    }}>清除筛选</Button>
                  </div>}
              </td></tr>
            ) : items.map(item=>(
              <tr key={item.id} data-testid={`cross-action-item-${item.id}`}
                className="border-b border-hairline text-ink-secondary hover:bg-canvas [&>td]:break-words [&>td]:px-2 [&>td]:py-4">
                <td>
                  <strong className="font-semibold text-ink-primary">{item.title}</strong>
                  <p className="mt-1 text-xs text-ink-muted">{formatActionItemSourceLabel(item.source_mode,item)}
                    {statusFilter==='all' && ' · '+({open:'未完成',done:'已完成',cancelled:'已取消'}[item.status])}
                  </p>
                </td>
                <td>{item.meeting_title || item.meeting_id}</td>
                <td>{item.owner_name || '待定'}</td>
                <td>{item.due_text || '—'}</td>
                <td><Badge variant={item.evidence_status==='verified'?'success':'warning'} size="sm">
                  {evidenceStatusLabel(item.evidence_status)}
                </Badge></td>
                <td><button type="button" data-testid={`cross-jump-${item.id}`}
                  className="inline-flex items-center gap-1 text-[13px] text-brand hover:underline"
                  onClick={()=>onJumpToMeetingUtterance(item.meeting_id,item.source_utterance_id,{
                    title:item.meeting_title,started_at:item.started_at,source_mode:item.source_mode,
                  })}>
                  {item.source_utterance_id?'定位原句':'查看会议'}<ExternalLink size={14}/>
                </button></td>
              </tr>
            ))}
          </tbody>
        </table>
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
