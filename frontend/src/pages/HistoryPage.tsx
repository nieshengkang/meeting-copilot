import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  Clock,
  Copy,
  Download,
  Edit3,
  FileText,
  GitMerge,
  History,
  Loader2,
  MessageSquare,
  Radio,
  RefreshCw,
  Save,
  Search,
  ServerOff,
  ShieldAlert,
  Sparkles,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import { MarkdownChunkRenderer } from '../components/kb/MarkdownChunkRenderer';
import { MockModeBadge } from '../components/MockModeBadge';
import { ApiClientError } from '../services/apiClient';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs } from '../stores/meetingStore';
import type {
  HistoryMeetingItem,
  MeetingQaItem,
  MeetingSearchHit,
  MeetingSegment,
  MeetingSummaryDocument,
  MeetingUtterance,
} from '../types/contract';

export type HistoryDetailTab = 'transcript' | 'explain' | 'qa' | 'summary';

export interface HistoryPageProps {
  initialMeetingId?: string | null;
  initialTab?: HistoryDetailTab;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

function formatIsoTime(iso: string | null | undefined): string {
  if (!iso) {
    return '未知时间';
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return iso;
  }
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function triggerBrowserMarkdownDownload(content: string, filename: string) {
  if (typeof document === 'undefined' || typeof URL === 'undefined') {
    return;
  }
  const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename.endsWith('.md') ? filename : `${filename}.md`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 500);
}

export function HistoryPage({
  initialMeetingId = null,
  initialTab = 'transcript',
}: HistoryPageProps = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);

  const [meetings, setMeetings] = useState<HistoryMeetingItem[]>([]);
  const [totalMeetings, setTotalMeetings] = useState(0);
  const [loadingList, setLoadingList] = useState(false);

  const [selectedMeetingId, setSelectedMeetingId] = useState<string | null>(
    initialMeetingId,
  );
  const [activeTab, setActiveTab] = useState<HistoryDetailTab>(initialTab);
  const [highlightedUtteranceId, setHighlightedUtteranceId] = useState<string | null>(
    null,
  );
  const [highlightedSegmentId, setHighlightedSegmentId] = useState<string | null>(null);

  // Selected meeting details
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [utterances, setUtterances] = useState<MeetingUtterance[]>([]);
  const [segments, setSegments] = useState<MeetingSegment[]>([]);
  const [qas, setQas] = useState<MeetingQaItem[]>([]);
  const [summary, setSummary] = useState<MeetingSummaryDocument | null>(null);

  // Summary actions
  const [generatingSummary, setGeneratingSummary] = useState(false);
  const [editingSummary, setEditingSummary] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState('');
  const [savingSummary, setSavingSummary] = useState(false);
  const [exportingSummary, setExportingSummary] = useState(false);
  const [copiedSummary, setCopiedSummary] = useState(false);

  // Cross-meeting search
  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchSubmittedQuery, setSearchSubmittedQuery] = useState<string | null>(null);
  const [searchHits, setSearchHits] = useState<MeetingSearchHit[]>([]);

  // Delete confirmation
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Feedback banners
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Sync external navigation target (e.g., from MeetingPage post-meeting modal)
  useEffect(() => {
    if (initialMeetingId) {
      setSelectedMeetingId(initialMeetingId);
    }
    if (initialTab) {
      setActiveTab(initialTab);
    }
  }, [initialMeetingId, initialTab]);

  const loadMeetings = useCallback(async () => {
    if (!apiClient || typeof apiClient.listMeetings !== 'function') {
      return;
    }
    setLoadingList(true);
    setError(null);
    try {
      const res = await apiClient.listMeetings({ limit: 50, offset: 0 });
      const items = Array.isArray(res.items) ? res.items : [];
      setMeetings(items);
      setTotalMeetings(typeof res.total === 'number' ? res.total : items.length);
      setSelectedMeetingId((prev) => {
        if (prev && items.some((m) => m.id === prev)) {
          return prev;
        }
        return items[0]?.id ?? null;
      });
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoadingList(false);
    }
  }, [apiClient]);

  useEffect(() => {
    void loadMeetings();
  }, [loadMeetings]);

  const loadMeetingDetail = useCallback(
    async (meetingId: string) => {
      if (!apiClient) {
        return;
      }
      setLoadingDetail(true);
      setEditingSummary(false);
      setError(null);
      try {
        const [utts, segs, qaList, summaryResult] = await Promise.all([
          typeof apiClient.getMeetingUtterances === 'function'
            ? apiClient.getMeetingUtterances(meetingId)
            : Promise.resolve([] as MeetingUtterance[]),
          typeof apiClient.getMeetingSegments === 'function'
            ? apiClient.getMeetingSegments(meetingId)
            : Promise.resolve([] as MeetingSegment[]),
          typeof apiClient.getMeetingQas === 'function'
            ? apiClient.getMeetingQas(meetingId)
            : Promise.resolve([] as MeetingQaItem[]),
          typeof apiClient.getMeetingSummary === 'function'
            ? apiClient.getMeetingSummary(meetingId).catch((err) => {
                if (
                  err instanceof ApiClientError &&
                  (err.status === 404 || err.code === 'SUMMARY_NOT_FOUND')
                ) {
                  return null;
                }
                throw err;
              })
            : Promise.resolve(null),
        ]);
        setUtterances(utts);
        setSegments(segs);
        setQas(qaList);
        setSummary(summaryResult);
        setSummaryDraft(summaryResult?.content_md ?? '');
      } catch (err) {
        setError(formatError(err));
      } finally {
        setLoadingDetail(false);
      }
    },
    [apiClient],
  );

  useEffect(() => {
    if (!selectedMeetingId) {
      setUtterances([]);
      setSegments([]);
      setQas([]);
      setSummary(null);
      return;
    }
    void loadMeetingDetail(selectedMeetingId);
  }, [selectedMeetingId, loadMeetingDetail]);

  const selectedMeeting = meetings.find((m) => m.id === selectedMeetingId) ?? null;

  const handleRunSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed || !apiClient) {
      return;
    }
    setSearching(true);
    setError(null);
    try {
      const res = await apiClient.searchMeetings(trimmed, 30);
      setSearchSubmittedQuery(res.query || trimmed);
      setSearchHits(Array.isArray(res.items) ? res.items : []);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSearching(false);
    }
  };

  const handleClearSearch = () => {
    setSearchQuery('');
    setSearchSubmittedQuery(null);
    setSearchHits([]);
    setHighlightedUtteranceId(null);
    setHighlightedSegmentId(null);
  };

  const handleClickSearchHit = (hit: MeetingSearchHit) => {
    setSelectedMeetingId(hit.meeting_id);
    if (hit.hit_type === 'explanation') {
      setActiveTab('explain');
      setHighlightedSegmentId(hit.segment_id ?? null);
      setHighlightedUtteranceId(null);
    } else {
      setActiveTab('transcript');
      setHighlightedUtteranceId(hit.utterance_id ?? null);
      setHighlightedSegmentId(null);
    }
  };

  const handleConfirmDeleteMeeting = async (meetingId: string) => {
    if (!apiClient) {
      return;
    }
    setDeletingId(meetingId);
    setError(null);
    setNotice(null);
    try {
      await apiClient.deleteMeeting(meetingId);
      setConfirmDeleteId(null);
      setMeetings((prev) => {
        const remaining = prev.filter((m) => m.id !== meetingId);
        if (selectedMeetingId === meetingId) {
          setSelectedMeetingId(remaining[0]?.id ?? null);
        }
        return remaining;
      });
      setTotalMeetings((prev) => Math.max(0, prev - 1));
      setNotice('历史会议及相关转写、解释、纪要已永久删除');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setDeletingId(null);
    }
  };

  const handleGenerateSummary = async (forceRegenerate: boolean) => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    setGeneratingSummary(true);
    setError(null);
    setNotice(null);
    try {
      const doc = await apiClient.generateMeetingSummary(selectedMeetingId, {
        force_regenerate: forceRegenerate,
      });
      setSummary(doc);
      setSummaryDraft(doc.content_md);
      setEditingSummary(false);
      setMeetings((prev) =>
        prev.map((m) => (m.id === selectedMeetingId ? { ...m, has_summary: true } : m)),
      );
      setNotice(forceRegenerate ? '会议纪要已重新生成' : '会议纪要生成完成');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setGeneratingSummary(false);
    }
  };

  const handleSaveSummary = async () => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    setSavingSummary(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiClient.updateMeetingSummary(selectedMeetingId, {
        content_md: summaryDraft,
      });
      setSummary(updated);
      setSummaryDraft(updated.content_md);
      setEditingSummary(false);
      setNotice('会议纪要修改已保存');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSavingSummary(false);
    }
  };

  const handleCopySummary = async () => {
    const content = editingSummary ? summaryDraft : (summary?.content_md ?? '');
    if (!content) {
      return;
    }
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
      }
    } catch {
      // Clipboard may be unavailable in headless tests
    }
    setCopiedSummary(true);
    setTimeout(() => setCopiedSummary(false), 1800);
  };

  const handleExportSummary = async () => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    setExportingSummary(true);
    setError(null);
    try {
      const exported = await apiClient.exportMeetingSummaryMarkdown(selectedMeetingId);
      triggerBrowserMarkdownDownload(exported.content, exported.filename);
      setNotice(`已导出 Markdown 纪要：${exported.filename}`);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setExportingSummary(false);
    }
  };

  return (
    <div data-testid="history-page" className="mx-auto flex h-full max-w-7xl flex-col gap-4 p-6">
      {/* Page Header + Cross-Meeting Full-Text Search Bar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <History className="h-5 w-5 text-indigo-600" />
            <div>
              <h1 className="text-lg font-bold text-slate-900">历史会议与会后纪要</h1>
              <p className="text-xs text-slate-500">
                回看历次需求评审的转写、人话解释与追问记录，跨会议全文检索，并一键生成、编辑与导出 Markdown 纪要。
              </p>
            </div>
          </div>

          <button
            type="button"
            data-testid="refresh-history-btn"
            disabled={!apiClient || loadingList}
            onClick={() => void loadMeetings()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? 'animate-spin' : ''}`} />
            <span>刷新列表</span>
          </button>
        </div>

        {/* Cross-Meeting Full-Text Search Bar */}
        <form
          onSubmit={(e) => void handleRunSearch(e)}
          className="mt-3 flex flex-wrap items-center gap-2"
        >
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              data-testid="history-search-input"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="跨会议全文搜索转写内容与人话解释（如：滚动12个月、自然年清零）…"
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>
          <button
            type="submit"
            data-testid="history-search-btn"
            disabled={!apiClient || searching || !searchQuery.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {searching ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Search className="h-3.5 w-3.5" />
            )}
            <span>全文搜索</span>
          </button>
          {searchSubmittedQuery !== null ? (
            <button
              type="button"
              data-testid="history-clear-search-btn"
              onClick={handleClearSearch}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              <X className="h-3.5 w-3.5" />
              <span>清除结果</span>
            </button>
          ) : null}
        </form>

        {/* Cross-Meeting Search Hits Panel */}
        {searchSubmittedQuery !== null ? (
          <div
            data-testid="history-search-results"
            className="mt-3 rounded-lg border border-indigo-100 bg-indigo-50/40 p-3"
          >
            <div className="mb-2 flex items-center justify-between text-xs font-semibold text-indigo-950">
              <span>
                搜索「{searchSubmittedQuery}」共命中 {searchHits.length} 条记录（点击直达对应会议与 Tab）
              </span>
            </div>
            {searchHits.length === 0 ? (
              <div className="text-xs text-slate-500">未在历史会议转写或解释中找到匹配内容。</div>
            ) : (
              <ul className="max-h-48 space-y-1.5 overflow-y-auto">
                {searchHits.map((hit, idx) => (
                  <li key={`${hit.meeting_id}-${hit.hit_type}-${hit.utterance_id ?? hit.segment_id ?? idx}`}>
                    <button
                      type="button"
                      data-testid={`search-hit-${idx}`}
                      onClick={() => handleClickSearchHit(hit)}
                      className="flex w-full flex-col gap-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-xs transition-colors hover:border-indigo-400 hover:bg-indigo-50/50"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            hit.hit_type === 'explanation'
                              ? 'bg-purple-100 text-purple-800'
                              : 'bg-sky-100 text-sky-800'
                          }`}
                        >
                          {hit.hit_type === 'explanation' ? '人话解释' : '实时转写'}
                        </span>
                        <span className="font-bold text-slate-900">{hit.meeting_title}</span>
                        <span className="font-mono text-[11px] text-slate-400">
                          [{formatDurationMs(hit.start_ms)}]
                        </span>
                        {hit.speaker_name ? (
                          <span className="text-[11px] font-medium text-slate-600">
                            {hit.speaker_name}
                          </span>
                        ) : null}
                      </div>
                      <p className="line-clamp-2 text-slate-700">{hit.snippet}</p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}
      </div>

      {/* Backend offline banner */}
      {!apiClient ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-100 px-4 py-3 text-xs text-slate-700">
          <ServerOff className="h-4 w-4 shrink-0 text-slate-500" />
          <span>本地后端服务尚未就绪，历史会议列表与纪要导出将在后端在线后自动启用。</span>
        </div>
      ) : null}

      {notice ? (
        <div
          data-testid="history-notice-banner"
          className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900"
        >
          <span>{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="关闭提示"
            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {error ? (
        <div
          data-testid="history-error-banner"
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-900"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </span>
          <button
            type="button"
            onClick={() => setError(null)}
            aria-label="关闭错误提示"
            className="rounded p-0.5 text-rose-700 hover:bg-rose-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* Main Two-Column Workspace */}
      <div className="grid min-h-[480px] flex-1 grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left Sidebar: History Meeting List */}
        <aside className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-4">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-900">历史会议列表</h2>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
              共 {totalMeetings} 场
            </span>
          </div>

          <div data-testid="history-meeting-list" className="flex-1 space-y-2 overflow-y-auto p-3">
            {loadingList && meetings.length === 0 ? (
              <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                <span>正在加载历史会议…</span>
              </div>
            ) : meetings.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-10 text-center text-xs text-slate-500">
                暂无历史会议记录，可先在「会议实时」页开始监听或导入模拟会议。
              </div>
            ) : (
              meetings.map((item) => {
                const selected = item.id === selectedMeetingId;
                const confirmingDelete = confirmDeleteId === item.id;
                const isDeleting = deletingId === item.id;

                return (
                  <div
                    key={item.id}
                    data-testid={`history-meeting-item-${item.id}`}
                    className={`rounded-xl border p-3 transition-colors ${
                      selected
                        ? 'border-indigo-400 bg-indigo-50/50 shadow-sm'
                        : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedMeetingId(item.id);
                        setHighlightedUtteranceId(null);
                        setHighlightedSegmentId(null);
                      }}
                      className="w-full text-left"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span className="truncate text-sm font-bold text-slate-900">
                          {item.title || item.id}
                        </span>
                        {item.has_summary ? (
                          <span
                            data-testid={`summary-badge-${item.id}`}
                            className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700"
                          >
                            已有纪要
                          </span>
                        ) : null}
                      </div>

                      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          <span>{formatIsoTime(item.started_at)}</span>
                        </span>
                        <span className="font-mono">
                          {formatDurationMs((item.duration_s ?? 0) * 1000)}
                        </span>
                      </div>

                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <Users className="h-3 w-3" />
                          <span>{item.speaker_count} 人</span>
                        </span>
                        <span>· {item.utterance_count} 条转写</span>
                        <span>· {item.segment_count} 段解释</span>
                      </div>
                    </button>

                    {/* Delete with secondary confirmation */}
                    <div className="mt-2 flex items-center justify-end border-t border-slate-100 pt-2">
                      {confirmingDelete ? (
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <span className="text-rose-700">确认永久删除？</span>
                          <button
                            type="button"
                            data-testid={`confirm-delete-meeting-btn-${item.id}`}
                            disabled={isDeleting}
                            onClick={() => void handleConfirmDeleteMeeting(item.id)}
                            className="inline-flex items-center gap-1 rounded bg-rose-600 px-2 py-0.5 font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                          >
                            {isDeleting ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : null}
                            <span>确认删除</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-slate-100"
                          >
                            取消
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          data-testid={`delete-meeting-btn-${item.id}`}
                          onClick={() => setConfirmDeleteId(item.id)}
                          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] text-slate-400 hover:bg-rose-50 hover:text-rose-700"
                        >
                          <Trash2 className="h-3 w-3" />
                          <span>删除</span>
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Right Detail Panel: 4 Tabs (转写 / 解释 / 追问 / 纪要) */}
        <section className="flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-8">
          {!selectedMeeting ? (
            <div className="flex flex-1 items-center justify-center p-10 text-xs text-slate-500">
              请在左侧选择一场历史会议查看详情。
            </div>
          ) : (
            <>
              {/* Selected Meeting Header + 4 Tabs */}
              <div className="border-b border-slate-200 px-5 pt-4">
                <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
                  <div>
                    <h2
                      data-testid="history-selected-title"
                      className="text-base font-bold text-slate-900"
                    >
                      {selectedMeeting.title || selectedMeeting.id}
                    </h2>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      <span>{formatIsoTime(selectedMeeting.started_at)}</span>
                      <span>· 时长 {formatDurationMs((selectedMeeting.duration_s ?? 0) * 1000)}</span>
                      <span>· {selectedMeeting.speaker_count} 位说话人</span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-5 border-t border-slate-100" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    data-testid="history-tab-transcript"
                    aria-selected={activeTab === 'transcript'}
                    onClick={() => setActiveTab('transcript')}
                    className={`inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-semibold transition-colors ${
                      activeTab === 'transcript'
                        ? 'border-indigo-600 text-indigo-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <Radio className="h-3.5 w-3.5" />
                    <span>转写 ({utterances.length})</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    data-testid="history-tab-explain"
                    aria-selected={activeTab === 'explain'}
                    onClick={() => setActiveTab('explain')}
                    className={`inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-semibold transition-colors ${
                      activeTab === 'explain'
                        ? 'border-indigo-600 text-indigo-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>解释 ({segments.length})</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    data-testid="history-tab-qa"
                    aria-selected={activeTab === 'qa'}
                    onClick={() => setActiveTab('qa')}
                    className={`inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-semibold transition-colors ${
                      activeTab === 'qa'
                        ? 'border-indigo-600 text-indigo-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    <span>追问 ({qas.length})</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    data-testid="history-tab-summary"
                    aria-selected={activeTab === 'summary'}
                    onClick={() => setActiveTab('summary')}
                    className={`inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-semibold transition-colors ${
                      activeTab === 'summary'
                        ? 'border-indigo-600 text-indigo-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <FileText className="h-3.5 w-3.5" />
                    <span>纪要</span>
                  </button>
                </div>
              </div>

              {/* Detail Body */}
              <div className="flex-1 overflow-y-auto p-5">
                {loadingDetail ? (
                  <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-500">
                    <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
                    <span>正在加载会议详情…</span>
                  </div>
                ) : activeTab === 'transcript' ? (
                  <div data-testid="history-transcript-panel" className="space-y-2">
                    {utterances.length === 0 ? (
                      <div className="py-10 text-center text-xs text-slate-500">
                        该会议暂无转写记录。
                      </div>
                    ) : (
                      utterances.map((u) => {
                        const isHighlighted = highlightedUtteranceId === u.utterance_id;
                        return (
                          <article
                            key={u.utterance_id}
                            data-testid={`history-utterance-${u.utterance_id}`}
                            data-highlighted={isHighlighted ? 'true' : 'false'}
                            className={`rounded-lg border px-3 py-2 text-xs ${
                              isHighlighted
                                ? 'border-amber-400 bg-amber-50/70 ring-1 ring-amber-300'
                                : 'border-slate-100 bg-slate-50/50'
                            }`}
                          >
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[11px] text-slate-400">
                                [{formatDurationMs(u.start_ms)}]
                              </span>
                              <span
                                className="inline-block h-2 w-2 rounded-full"
                                style={{ backgroundColor: u.speaker_color || '#2563eb' }}
                              />
                              <span
                                className="font-semibold"
                                style={{ color: u.speaker_color || '#2563eb' }}
                              >
                                {u.speaker_name}
                              </span>
                              <span className="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-400">
                                {u.channel === 'mic' ? '我·麦' : '他人·声卡'}
                              </span>
                            </div>
                            <p className="mt-1 whitespace-pre-wrap text-sm text-slate-900">
                              {u.text}
                            </p>
                          </article>
                        );
                      })
                    )}
                  </div>
                ) : activeTab === 'explain' ? (
                  <div data-testid="history-explain-panel" className="space-y-3">
                    {segments.length === 0 ? (
                      <div className="py-10 text-center text-xs text-slate-500">
                        该会议暂无语义段解释记录。
                      </div>
                    ) : (
                      segments.map((seg) => {
                        const isHighlighted = highlightedSegmentId === seg.segment_id;
                        const exp = seg.explanation;
                        return (
                          <article
                            key={seg.segment_id}
                            data-testid={`history-segment-${seg.segment_id}`}
                            data-highlighted={isHighlighted ? 'true' : 'false'}
                            className={`rounded-xl border p-4 ${
                              isHighlighted
                                ? 'border-amber-400 bg-amber-50/40 ring-1 ring-amber-300'
                                : 'border-slate-200 bg-white'
                            }`}
                          >
                            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2 text-xs">
                              <div className="flex items-center gap-2">
                                <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] font-bold text-indigo-700">
                                  #{seg.seq_num}
                                </span>
                                <span className="font-mono text-[11px] text-slate-400">
                                  [{formatDurationMs(seg.start_ms)}]
                                </span>
                                <span className="font-semibold text-slate-800">
                                  {seg.speaker_name}
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5">
                                {seg.is_merged ? (
                                  <span className="inline-flex items-center gap-1 rounded-full border border-purple-200 bg-purple-50 px-2 py-0.5 text-[10px] font-semibold text-purple-800">
                                    <GitMerge className="h-3 w-3" />
                                    <span>合并解释</span>
                                  </span>
                                ) : null}
                                {exp?.used_fallback ? (
                                  <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                                    <ShieldAlert className="h-3 w-3" />
                                    <span>备用模型</span>
                                  </span>
                                ) : null}
                                {exp?.is_mock ? (
                                  <MockModeBadge compact label="模拟解释" />
                                ) : null}
                              </div>
                            </div>

                            <div className="space-y-2 text-xs">
                              <div>
                                <div className="font-bold text-slate-900">🗣 他在说什么</div>
                                <MarkdownChunkRenderer
                                  content={exp?.sections.talk || '（暂无）'}
                                  className="mt-1 text-xs"
                                />
                              </div>
                              <div>
                                <div className="font-bold text-slate-900">🧩 业务逻辑</div>
                                <MarkdownChunkRenderer
                                  content={exp?.sections.logic || '（暂无）'}
                                  className="mt-1 text-xs"
                                />
                              </div>
                              <div>
                                <div className="font-bold text-indigo-950">
                                  📚 和以往需求的关系
                                </div>
                                <MarkdownChunkRenderer
                                  content={exp?.sections.relation || '知识库中未找到相关内容'}
                                  className="mt-1 text-xs"
                                />
                                {exp?.citations && exp.citations.length > 0 ? (
                                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                                    {exp.citations.map((cit) => (
                                      <span
                                        key={`${cit.chunk_id}-${cit.citation_index}`}
                                        className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] text-indigo-700"
                                      >
                                        📎 {cit.doc_name} › {cit.heading_path}
                                      </span>
                                    ))}
                                  </div>
                                ) : null}
                              </div>
                              <div>
                                <div className="font-bold text-amber-950">❓ 你可以问</div>
                                <MarkdownChunkRenderer
                                  content={exp?.sections.questions || '（暂无）'}
                                  className="mt-1 text-xs"
                                />
                              </div>
                            </div>
                          </article>
                        );
                      })
                    )}
                  </div>
                ) : activeTab === 'qa' ? (
                  <div data-testid="history-qa-panel" className="space-y-3">
                    {qas.length === 0 ? (
                      <div className="py-10 text-center text-xs text-slate-500">
                        该会议暂无会中追问记录。
                      </div>
                    ) : (
                      qas.map((qa) => (
                        <article
                          key={qa.ask_id}
                          data-testid={`history-qa-${qa.ask_id}`}
                          className="rounded-xl border border-slate-200 bg-white p-4 text-xs"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-bold text-slate-900">
                              Q：{qa.question}
                            </span>
                            {qa.is_mock ? <MockModeBadge compact label="模拟回答" /> : null}
                          </div>
                          {qa.selected_text ? (
                            <div className="mt-1.5 rounded bg-amber-50 px-2.5 py-1 text-[11px] text-amber-900">
                              引用片段：「{qa.selected_text}」
                            </div>
                          ) : null}
                          <div className="mt-2">
                            <MarkdownChunkRenderer
                              content={qa.answer_md || '（无回答内容）'}
                              className="text-xs"
                            />
                          </div>
                        </article>
                      ))
                    )}
                  </div>
                ) : (
                  /* Summary Tab */
                  <div data-testid="history-summary-panel" className="space-y-4">
                    {!summary ? (
                      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-indigo-200 bg-indigo-50/40 px-6 py-12 text-center">
                        <FileText className="h-8 w-8 text-indigo-500" />
                        <div className="mt-2 text-sm font-bold text-slate-900">
                          该会议尚未生成会议纪要
                        </div>
                        <p className="mt-1 max-w-md text-xs text-slate-600">
                          点击下方按钮即可基于转写、语义解释与知识库引用出处，一键生成固定 7 块 Markdown 结构化会议纪要。
                        </p>
                        <button
                          type="button"
                          data-testid="history-generate-summary-btn"
                          disabled={!apiClient || generatingSummary}
                          onClick={() => void handleGenerateSummary(false)}
                          className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
                        >
                          {generatingSummary ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Sparkles className="h-3.5 w-3.5" />
                          )}
                          <span>
                            {generatingSummary ? '正在生成纪要…' : '一键生成会议纪要'}
                          </span>
                        </button>
                      </div>
                    ) : (
                      <>
                        {/* Summary Toolbar */}
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            {summary.is_mock ? (
                              <MockModeBadge compact label="模拟纪要（非真实云端）" />
                            ) : null}
                            {summary.used_map_reduce ? (
                              <span
                                data-testid="summary-map-reduce-badge"
                                className="rounded-full border border-indigo-200 bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800"
                              >
                                Map-Reduce 长会议汇总
                              </span>
                            ) : null}
                            <span className="text-[11px] text-slate-500">
                              模型：{summary.provider}/{summary.model} · 更新于{' '}
                              {formatIsoTime(summary.updated_at)}
                            </span>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              data-testid="history-regenerate-summary-btn"
                              disabled={!apiClient || generatingSummary}
                              onClick={() => void handleGenerateSummary(true)}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                            >
                              <RefreshCw
                                className={`h-3 w-3 ${generatingSummary ? 'animate-spin' : ''}`}
                              />
                              <span>重新生成</span>
                            </button>

                            {editingSummary ? (
                              <>
                                <button
                                  type="button"
                                  data-testid="history-save-summary-btn"
                                  disabled={!apiClient || savingSummary}
                                  onClick={() => void handleSaveSummary()}
                                  className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                                >
                                  {savingSummary ? (
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                  ) : (
                                    <Save className="h-3 w-3" />
                                  )}
                                  <span>保存修改</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingSummary(false);
                                    setSummaryDraft(summary.content_md);
                                  }}
                                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100"
                                >
                                  取消
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                data-testid="history-edit-summary-btn"
                                onClick={() => {
                                  setSummaryDraft(summary.content_md);
                                  setEditingSummary(true);
                                }}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                              >
                                <Edit3 className="h-3 w-3" />
                                <span>编辑 Markdown</span>
                              </button>
                            )}

                            <button
                              type="button"
                              data-testid="history-copy-summary-btn"
                              onClick={() => void handleCopySummary()}
                              className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                            >
                              {copiedSummary ? (
                                <>
                                  <Check className="h-3 w-3 text-emerald-600" />
                                  <span className="text-emerald-700">已复制</span>
                                </>
                              ) : (
                                <>
                                  <Copy className="h-3 w-3" />
                                  <span>一键复制</span>
                                </>
                              )}
                            </button>

                            <button
                              type="button"
                              data-testid="history-export-summary-btn"
                              disabled={!apiClient || exportingSummary}
                              onClick={() => void handleExportSummary()}
                              className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-2.5 py-1 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
                            >
                              {exportingSummary ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <Download className="h-3 w-3" />
                              )}
                              <span>导出 .md</span>
                            </button>
                          </div>
                        </div>

                        {/* Summary Content / Editor */}
                        {editingSummary ? (
                          <textarea
                            data-testid="history-summary-editor"
                            value={summaryDraft}
                            onChange={(e) => setSummaryDraft(e.target.value)}
                            rows={18}
                            className="w-full rounded-xl border border-indigo-300 bg-white p-4 font-mono text-xs leading-relaxed text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                          />
                        ) : (
                          <div
                            data-testid="history-summary-preview"
                            className="rounded-xl border border-slate-200 bg-white p-5"
                          >
                            <MarkdownChunkRenderer content={summary.content_md} />
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
