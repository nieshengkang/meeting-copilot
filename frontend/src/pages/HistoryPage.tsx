import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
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
  MoreHorizontal,
  Radio,
  RefreshCw,
  Save,
  Search,
  ServerOff,
  ShieldAlert,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import iconPaperclip from '../assets/figma/icon-paperclip.svg';
import iconSearch from '../assets/figma/icon-search.svg';
import { MarkdownChunkRenderer } from '../components/kb/MarkdownChunkRenderer';
import { MockModeBadge } from '../components/MockModeBadge';
import { useDeferredLoading } from '../hooks/useDeferredLoading';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  EmptyState,
  HistoryDetailPaperSkeleton,
  HistoryListSkeleton,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
  cn,
} from '../components/ui';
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

export type HistoryDetailTab = 'summary' | 'explain' | 'transcript' | 'qa';

export type MeetingDateGroupKey = 'today' | 'week' | 'earlier';

export interface MeetingDateGroup {
  key: MeetingDateGroupKey;
  label: string;
  items: HistoryMeetingItem[];
}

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
    hour12: false,
  });
}

function formatCompactRowTime(
  iso: string | null | undefined,
  groupKey: MeetingDateGroupKey,
): string {
  if (!iso) {
    return '';
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return iso;
  }
  if (groupKey === 'today') {
    return d.toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  }
  if (groupKey === 'week') {
    const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
    return weekdays[d.getDay()] ?? '';
  }
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${mm}-${dd}`;
}

export function groupMeetingsByDate(
  meetings: readonly HistoryMeetingItem[],
  now: Date = new Date(),
): MeetingDateGroup[] {
  const todayStart = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate(),
  ).getTime();

  const buckets: Record<MeetingDateGroupKey, HistoryMeetingItem[]> = {
    today: [],
    week: [],
    earlier: [],
  };

  for (const item of meetings) {
    const parsed = item.started_at ? new Date(item.started_at) : null;
    if (!parsed || Number.isNaN(parsed.getTime())) {
      buckets.earlier.push(item);
      continue;
    }
    const itemDayStart = new Date(
      parsed.getFullYear(),
      parsed.getMonth(),
      parsed.getDate(),
    ).getTime();
    const diffDays = Math.round((todayStart - itemDayStart) / 86_400_000);
    if (diffDays <= 0) {
      buckets.today.push(item);
    } else if (diffDays < 7) {
      buckets.week.push(item);
    } else {
      buckets.earlier.push(item);
    }
  }

  const ordered: MeetingDateGroup[] = [
    { key: 'today', label: '今天', items: buckets.today },
    { key: 'week', label: '本周', items: buckets.week },
    { key: 'earlier', label: '更早', items: buckets.earlier },
  ];
  return ordered.filter((group) => group.items.length > 0);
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
  initialTab = 'summary',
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
  const showDetailSkeleton = useDeferredLoading(loadingDetail, {
    delayMs: 240,
    immediate: !summary && utterances.length === 0 && segments.length === 0,
  });

  // Summary actions (per-meeting-ID busy maps prevent lockout on switch)
  const [generatingIds, setGeneratingIds] = useState<Record<string, boolean>>({});
  const [editingSummary, setEditingSummary] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState('');
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({});
  const [exportingIds, setExportingIds] = useState<Record<string, boolean>>({});
  const [copiedSummary, setCopiedSummary] = useState(false);

  const generatingSummary = Boolean(selectedMeetingId && generatingIds[selectedMeetingId]);
  const savingSummary = Boolean(selectedMeetingId && savingIds[selectedMeetingId]);
  const exportingSummary = Boolean(selectedMeetingId && exportingIds[selectedMeetingId]);

  // Embedded cross-meeting search
  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchSubmittedQuery, setSearchSubmittedQuery] = useState<string | null>(null);
  const [searchHits, setSearchHits] = useState<MeetingSearchHit[]>([]);

  // Delete confirmation Dialog
  const [confirmDeleteMeeting, setConfirmDeleteMeeting] =
    useState<HistoryMeetingItem | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Critical error banner
  const [error, setError] = useState<string | null>(null);

  // Monotonic request IDs, refs & unmount cleanup to guard against async race conditions
  const listReqIdRef = useRef(0);
  const detailReqIdRef = useRef(0);
  const searchReqIdRef = useRef(0);
  const mountedRef = useRef(true);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const activeMeetingIdRef = useRef<string | null>(selectedMeetingId);
  activeMeetingIdRef.current = selectedMeetingId;
  const meetingsRef = useRef<HistoryMeetingItem[]>(meetings);
  meetingsRef.current = meetings;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, []);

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
    const reqId = ++listReqIdRef.current;
    setLoadingList(true);
    setError(null);
    try {
      const res = await apiClient.listMeetings({ limit: 50, offset: 0 });
      if (!mountedRef.current || listReqIdRef.current !== reqId) {
        return;
      }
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
      if (mountedRef.current && listReqIdRef.current === reqId) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current && listReqIdRef.current === reqId) {
        setLoadingList(false);
      }
    }
  }, [apiClient]);

  useEffect(() => {
    void loadMeetings();
  }, [loadMeetings]);

  // Selection-driven detail loading with strict async cancellation & monotonic request ID guard
  useEffect(() => {
    let cancelled = false;
    const reqId = ++detailReqIdRef.current;

    setEditingSummary(false);

    if (!selectedMeetingId || !apiClient) {
      setUtterances([]);
      setSegments([]);
      setQas([]);
      setSummary(null);
      setSummaryDraft('');
      setLoadingDetail(false);
      return () => {
        cancelled = true;
      };
    }

    setLoadingDetail(true);
    setUtterances([]);
    setSegments([]);
    setQas([]);
    setSummary(null);
    setSummaryDraft('');
    setError(null);

    void (async () => {
      try {
        const [utts, segs, qaList, summaryResult] = await Promise.all([
          typeof apiClient.getMeetingUtterances === 'function'
            ? apiClient.getMeetingUtterances(selectedMeetingId)
            : Promise.resolve([] as MeetingUtterance[]),
          typeof apiClient.getMeetingSegments === 'function'
            ? apiClient.getMeetingSegments(selectedMeetingId)
            : Promise.resolve([] as MeetingSegment[]),
          typeof apiClient.getMeetingQas === 'function'
            ? apiClient.getMeetingQas(selectedMeetingId)
            : Promise.resolve([] as MeetingQaItem[]),
          typeof apiClient.getMeetingSummary === 'function'
            ? apiClient.getMeetingSummary(selectedMeetingId).catch((err) => {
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

        if (cancelled || detailReqIdRef.current !== reqId) {
          return;
        }

        setUtterances(utts);
        setSegments(segs);
        setQas(qaList);
        setSummary(summaryResult);
        setSummaryDraft(summaryResult?.content_md ?? '');
      } catch (err) {
        if (cancelled || detailReqIdRef.current !== reqId) {
          return;
        }
        setError(formatError(err));
      } finally {
        if (!cancelled && detailReqIdRef.current === reqId) {
          setLoadingDetail(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [selectedMeetingId, apiClient]);

  const selectedMeeting = meetings.find((m) => m.id === selectedMeetingId) ?? null;
  const dateGroups = useMemo(() => groupMeetingsByDate(meetings), [meetings]);

  const handleRunSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed || !apiClient) {
      return;
    }
    const reqId = ++searchReqIdRef.current;
    setSearching(true);
    setError(null);
    try {
      const res = await apiClient.searchMeetings(trimmed, 30);
      if (searchReqIdRef.current !== reqId) {
        return;
      }
      setSearchSubmittedQuery(res.query || trimmed);
      setSearchHits(Array.isArray(res.items) ? res.items : []);
    } catch (err) {
      if (searchReqIdRef.current === reqId) {
        setError(formatError(err));
      }
    } finally {
      if (searchReqIdRef.current === reqId) {
        setSearching(false);
      }
    }
  };

  const handleClearSearch = () => {
    searchReqIdRef.current += 1;
    setSearchQuery('');
    setSearchSubmittedQuery(null);
    setSearchHits([]);
    setSearching(false);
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
    try {
      await apiClient.deleteMeeting(meetingId);
      if (!mountedRef.current) {
        return;
      }
      setConfirmDeleteMeeting(null);
      const remaining = meetingsRef.current.filter((m) => m.id !== meetingId);
      setMeetings(remaining);
      if (activeMeetingIdRef.current === meetingId) {
        setSelectedMeetingId(remaining[0]?.id ?? null);
      }
      setSearchHits((prev) => prev.filter((hit) => hit.meeting_id !== meetingId));
      setTotalMeetings((prev) => Math.max(0, prev - 1));
      toast.success('历史会议及相关转写、解释与纪要已永久删除');
    } catch (err) {
      if (mountedRef.current) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setDeletingId((prev) => (prev === meetingId ? null : prev));
      }
    }
  };

  const handleGenerateSummary = async (forceRegenerate: boolean) => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setGeneratingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const doc = await apiClient.generateMeetingSummary(targetMeetingId, {
        force_regenerate: forceRegenerate,
      });
      if (!mountedRef.current) {
        return;
      }
      setMeetings((prev) =>
        prev.map((m) => (m.id === targetMeetingId ? { ...m, has_summary: true } : m)),
      );
      if (
        activeMeetingIdRef.current !== targetMeetingId ||
        detailReqIdRef.current !== capturedDetailReqId
      ) {
        return;
      }
      setSummary(doc);
      setSummaryDraft(doc.content_md);
      setEditingSummary(false);
      setActiveTab('summary');
      toast.success(forceRegenerate ? '会议纪要已重新生成' : '会议纪要生成完成');
    } catch (err) {
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setGeneratingIds((prev) => {
          const next = { ...prev };
          delete next[targetMeetingId];
          return next;
        });
      }
    }
  };

  const handleSaveSummary = async () => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setSavingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const updated = await apiClient.updateMeetingSummary(targetMeetingId, {
        content_md: summaryDraft,
      });
      if (
        !mountedRef.current ||
        activeMeetingIdRef.current !== targetMeetingId ||
        detailReqIdRef.current !== capturedDetailReqId
      ) {
        return;
      }
      setSummary(updated);
      setSummaryDraft(updated.content_md);
      setEditingSummary(false);
      toast.success('会议纪要修改已保存');
    } catch (err) {
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setSavingIds((prev) => {
          const next = { ...prev };
          delete next[targetMeetingId];
          return next;
        });
      }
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
    if (!mountedRef.current) {
      return;
    }
    setCopiedSummary(true);
    toast.success('已复制会议纪要到剪贴板');
    if (copyTimerRef.current !== null) {
      clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = setTimeout(() => {
      copyTimerRef.current = null;
      if (mountedRef.current) {
        setCopiedSummary(false);
      }
    }, 1800);
  };

  const handleExportSummary = async () => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setExportingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const exported = await apiClient.exportMeetingSummaryMarkdown(targetMeetingId);
      triggerBrowserMarkdownDownload(exported.content, exported.filename);
      toast.success(`已导出 Markdown 纪要：${exported.filename}`);
    } catch (err) {
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setExportingIds((prev) => {
          const next = { ...prev };
          delete next[targetMeetingId];
          return next;
        });
      }
    }
  };

  return (
    <TooltipProvider delayDuration={200}>
      <div
        data-testid="history-page"
        className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-canvas lg:flex-row"
      >
        {/* Left 318px Edge-to-Edge Meeting List & Embedded Cross-Meeting Search (Figma Screen D) */}
        <aside
          aria-label="历史会议列表"
          data-testid="history-sidebar"
          className="flex w-full shrink-0 flex-col border-b border-hairline bg-surface px-[16px] pb-[20px] pt-[14px] lg:h-full lg:w-[318px] lg:border-b-0 lg:border-r"
        >
          {/* Screen D Clean Header: 历史纪要 + 18 场 */}
          <div className="mb-[14px] flex items-center justify-between">
            <h2 className="text-[17px] font-bold leading-[24px] text-ink-primary">
              历史纪要
            </h2>

            <div className="flex items-center gap-2">
              <span className="tabular-nums-strict text-[12px] font-medium leading-[16px] text-ink-muted">
                {totalMeetings} 场
              </span>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    data-testid="refresh-history-btn"
                    disabled={!apiClient || loadingList}
                    onClick={() => void loadMeetings()}
                    aria-label="刷新列表"
                    className="inline-flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-40"
                  >
                    <RefreshCw
                      className={cn('h-3.5 w-3.5', loadingList && 'animate-spin')}
                    />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">刷新会议列表</TooltipContent>
              </Tooltip>
            </div>
          </div>

          {/* Screen D Embedded Cross-Meeting Search Box (unified single box) */}
          <form
            onSubmit={(e) => void handleRunSearch(e)}
            className="mb-[16px]"
          >
            <div className="relative flex h-[36px] items-center rounded-[8px] border border-hairline bg-canvas px-[12px] transition-colors focus-within:border-brand focus-within:bg-surface">
              <span className="mr-[8px] inline-flex h-[14px] w-[14px] shrink-0 items-center justify-center">
                <img
                  src={iconSearch}
                  alt=""
                  width={14}
                  height={14}
                  className="dark:brightness-125"
                />
              </span>
              <input
                type="text"
                data-testid="history-search-input"
                value={searchQuery}
                onChange={(e) => {
                  const nextValue = e.target.value;
                  setSearchQuery(nextValue);
                  if (nextValue === '' && searchSubmittedQuery !== null) {
                    handleClearSearch();
                  }
                }}
                placeholder="搜索会议主题、纪要或转写..."
                className="w-full bg-transparent text-[12.5px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
              />
              {searchQuery.length > 0 || searchSubmittedQuery !== null ? (
                <button
                  type="button"
                  data-testid="history-clear-search-btn"
                  onClick={handleClearSearch}
                  aria-label="清除搜索"
                  className="ml-1 rounded p-0.5 text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              ) : null}
              <button
                type="submit"
                data-testid="history-search-btn"
                disabled={!apiClient || searching || !searchQuery.trim()}
                aria-label="全文搜索"
                className="ml-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-brand disabled:opacity-35"
              >
                {searching ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
              </button>
            </div>
          </form>

          {/* Left Scrollable Body: Cross-Meeting Search Hits OR Date-Grouped Meeting List */}
          {searchSubmittedQuery !== null ? (
            <div
              data-testid="history-search-results"
              className="flex min-h-0 flex-1 flex-col overflow-hidden"
            >
              <div className="flex items-center justify-between border-b border-hairline bg-brand-soft/40 px-3 py-2 text-[11px]">
                <span className="truncate font-medium text-ink-primary">
                  「{searchSubmittedQuery}」命中 {searchHits.length} 条
                </span>
                <button
                  type="button"
                  onClick={handleClearSearch}
                  className="inline-flex shrink-0 items-center gap-1 font-medium text-brand hover:underline dark:text-brand-hover"
                >
                  <ArrowLeft className="h-3 w-3" />
                  <span>返回列表</span>
                </button>
              </div>

              <div className="flex-1 space-y-1.5 overflow-y-auto p-2">
                {searchHits.length === 0 ? (
                  <div className="px-3 py-10 text-center text-xs text-ink-muted">
                    未在历史会议转写或解释中找到匹配内容
                  </div>
                ) : (
                  searchHits.map((hit, idx) => (
                    <button
                      key={`${hit.meeting_id}-${hit.hit_type}-${hit.utterance_id ?? hit.segment_id ?? idx}`}
                      type="button"
                      data-testid={`search-hit-${idx}`}
                      onClick={() => handleClickSearchHit(hit)}
                      className="flex w-full flex-col gap-1 rounded-lg border border-hairline bg-surface p-2.5 text-left text-xs transition-colors hover:border-brand/40 hover:bg-brand-soft/40"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge
                          variant={hit.hit_type === 'explanation' ? 'brand' : 'default'}
                          size="sm"
                          shape="pill"
                        >
                          {hit.hit_type === 'explanation' ? '人话解释' : '实时转写'}
                        </Badge>
                        <span className="tabular-nums-strict font-mono text-[10px] text-ink-muted">
                          [{formatDurationMs(hit.start_ms)}]
                        </span>
                      </div>
                      <div className="truncate font-medium text-ink-primary">
                        {hit.meeting_title}
                        {hit.speaker_name ? (
                          <span className="ml-1.5 font-normal text-ink-muted">
                            · {hit.speaker_name}
                          </span>
                        ) : null}
                      </div>
                      <p className="line-clamp-2 text-[11px] leading-relaxed text-ink-secondary">
                        {hit.snippet}
                      </p>
                    </button>
                  ))
                )}
              </div>
            </div>
          ) : (
            <div
              data-testid="history-meeting-list"
              className="flex-1 overflow-y-auto p-2"
            >
              {loadingList && meetings.length === 0 ? (
                <HistoryListSkeleton rows={4} label="正在加载历史会议…" />
              ) : meetings.length === 0 ? (
                <div className="px-3 py-10 text-center text-xs leading-relaxed text-ink-muted">
                  暂无历史会议记录，可先在「实时会议」页开始监听或导入模拟会议。
                </div>
              ) : (
                <div className="space-y-3">
                  {dateGroups.map((group) => (
                    <div
                      key={group.key}
                      data-testid={`history-date-group-${group.key}`}
                    >
                      <div className="sticky top-0 z-10 flex items-center justify-between bg-surface/95 px-2 py-1 text-[11px] font-medium text-ink-muted backdrop-blur-[2px]">
                        <span>{group.label}</span>
                        <span className="tabular-nums-strict">{group.items.length}</span>
                      </div>

                      <div className="mt-[8px] space-y-[8px]">
                        {group.items.map((item) => {
                          const selected = item.id === selectedMeetingId;

                          return (
                            <div
                              key={item.id}
                              data-testid={`history-meeting-item-${item.id}`}
                              className={cn(
                                'group relative flex items-start gap-1.5 rounded-[8px] border px-[14px] py-[12px] transition-colors',
                                selected
                                  ? 'border-callout-border bg-brand-soft'
                                  : 'border-hairline bg-surface hover:bg-subtle/60',
                              )}
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  setSelectedMeetingId(item.id);
                                  setHighlightedUtteranceId(null);
                                  setHighlightedSegmentId(null);
                                }}
                                className="min-w-0 flex-1 text-left focus:outline-none"
                              >
                                <div className="flex items-center gap-1.5">
                                  <span
                                    className={cn(
                                      'truncate text-[13.5px] leading-[19px]',
                                      selected
                                        ? 'font-bold text-brand dark:text-brand-hover'
                                        : 'font-medium text-ink-primary',
                                    )}
                                  >
                                    {item.title || item.id}
                                  </span>
                                  {item.source_mode === 'mock' ? (
                                    <Badge
                                      variant="warning"
                                      size="sm"
                                      shape="pill"
                                      data-testid={`history-mock-badge-${item.id}`}
                                      className="shrink-0 px-1.5 py-0 text-[10px]"
                                    >
                                      演示模式数据
                                    </Badge>
                                  ) : item.source_mode === 'replay' ? (
                                    <Badge
                                      variant="default"
                                      size="sm"
                                      shape="pill"
                                      data-testid={`history-replay-badge-${item.id}`}
                                      className="shrink-0 px-1.5 py-0 text-[10px]"
                                    >
                                      回放数据
                                    </Badge>
                                  ) : null}
                                </div>

                                <div className="mt-[6px] flex items-center justify-between gap-2">
                                  <div className="tabular-nums-strict flex min-w-0 items-center gap-x-1 truncate text-[11.5px] leading-[16px] text-ink-muted">
                                    <span>
                                      {formatCompactRowTime(item.started_at, group.key)}
                                    </span>
                                    <span>·</span>
                                    <span>
                                      {(item.duration_s ?? 0) >= 60
                                        ? `${Math.max(1, Math.round((item.duration_s ?? 0) / 60))} 分钟`
                                        : `${Math.max(0, Math.round(item.duration_s ?? 0))} 秒`}
                                    </span>
                                    <span>·</span>
                                    <span>{item.speaker_count} 人</span>
                                  </div>

                                  {item.has_summary ? (
                                    <span
                                      data-testid={`summary-badge-${item.id}`}
                                      className="shrink-0 rounded-[5px] bg-success-soft px-[7px] py-[1px] text-[10.5px] font-medium leading-[16px] text-status-success"
                                    >
                                      已有纪要
                                    </span>
                                  ) : null}
                                </div>
                              </button>

                              <Tooltip>
                                <TooltipTrigger asChild>
                                  <button
                                    type="button"
                                    data-testid={`delete-meeting-btn-${item.id}`}
                                    aria-label={`删除会议 ${item.title || item.id}`}
                                    onClick={() => setConfirmDeleteMeeting(item)}
                                    className={cn(
                                      'mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-ink-muted transition-opacity hover:bg-status-danger/10 hover:text-status-danger focus:opacity-100 focus:outline-none focus:ring-2 focus:ring-brand/30',
                                      'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100',
                                    )}
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </TooltipTrigger>
                                <TooltipContent side="right">删除会议</TooltipContent>
                              </Tooltip>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </aside>

        {/* Right Full-Height Detail Canvas */}
        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-canvas">
          {!apiClient ? (
            <div className="p-6">
              <div className="flex w-full items-center gap-2.5 rounded-xl border border-hairline bg-subtle px-4 py-3 text-xs text-ink-secondary">
                <ServerOff className="h-4 w-4 shrink-0 text-ink-muted" />
                <span>
                  本地服务尚未就绪，历史会议列表与纪要导出将在引擎启动后自动启用。
                </span>
              </div>
            </div>
          ) : !selectedMeeting ? (
            <div className="flex flex-1 items-center justify-center p-8">
              <EmptyState
                icon={<History className="h-5 w-5 text-ink-muted" />}
                title="选择一场历史会议"
                description="在左侧点击任意历史会议，即可查阅会后纪要、人话解释、转写原文与追问记录。"
              />
            </div>
          ) : (
            <>
              {/* Clean Detail Header + Tabs (Summary first!) + Screen D Action Group */}
              <header className="shrink-0 border-b border-hairline bg-surface px-[32px] pt-[18px]">
                <div className="flex flex-wrap items-start justify-between gap-3 pb-[14px]">
                  <div className="min-w-0">
                    <h1
                      data-testid="history-selected-title"
                      className="truncate text-[20px] font-bold leading-[28px] text-ink-primary"
                    >
                      {selectedMeeting.title || selectedMeeting.id}
                    </h1>
                    <div className="tabular-nums-strict mt-[6px] flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] leading-[18px] text-ink-secondary">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3.5 w-3.5 text-ink-muted" />
                        <span>{formatIsoTime(selectedMeeting.started_at)}</span>
                      </span>
                      <span className="text-ink-muted">·</span>
                      <span>
                        时长 {formatDurationMs((selectedMeeting.duration_s ?? 0) * 1000)}
                      </span>
                      <span className="text-ink-muted">·</span>
                      <span>{selectedMeeting.speaker_count} 位说话人</span>
                      {selectedMeeting.source_mode === 'mock' ? (
                        <Badge
                          variant="warning"
                          size="sm"
                          shape="pill"
                          data-testid="history-header-mock-badge"
                        >
                          演示模式数据
                        </Badge>
                      ) : selectedMeeting.source_mode === 'replay' ? (
                        <Badge variant="default" size="sm" shape="pill">
                          导入回放数据
                        </Badge>
                      ) : (
                        <Badge variant="success" size="sm" shape="pill">
                          真实采集会议
                        </Badge>
                      )}
                    </div>
                  </div>

                  {/* Screen D Action Group Order: 复制 Markdown · 重新生成 · 导出 .md */}
                  <div className="flex shrink-0 flex-wrap items-center gap-[8px]">
                    {summary ? (
                      <>
                        <Button
                          variant="secondary"
                          size="sm"
                          data-testid="history-copy-summary-btn"
                          onClick={() => void handleCopySummary()}
                        >
                          {copiedSummary ? (
                            <>
                              <Check className="h-3.5 w-3.5 text-status-success" />
                              <span>已复制</span>
                            </>
                          ) : (
                            <>
                              <Copy className="h-3.5 w-3.5" />
                              <span>复制 Markdown</span>
                            </>
                          )}
                        </Button>

                        <Button
                          variant="secondary"
                          size="sm"
                          data-testid="history-regenerate-summary-btn"
                          disabled={!apiClient || generatingSummary}
                          onClick={() => void handleGenerateSummary(true)}
                        >
                          <RefreshCw
                            className={cn(
                              'h-3.5 w-3.5',
                              generatingSummary && 'animate-spin',
                            )}
                          />
                          <span>{generatingSummary ? '重生成中…' : '重新生成'}</span>
                        </Button>

                        <Button
                          variant="primary"
                          size="sm"
                          data-testid="history-export-summary-btn"
                          disabled={!apiClient || exportingSummary}
                          onClick={() => void handleExportSummary()}
                        >
                          {exportingSummary ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Download className="h-3.5 w-3.5" />
                          )}
                          <span>导出 .md</span>
                        </Button>
                      </>
                    ) : (
                      <Button
                        variant="primary"
                        size="sm"
                        data-testid="history-header-generate-btn"
                        disabled={!apiClient || generatingSummary}
                        onClick={() => void handleGenerateSummary(false)}
                      >
                        {generatingSummary ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5" />
                        )}
                        <span>{generatingSummary ? '生成中…' : '生成纪要'}</span>
                      </Button>
                    )}

                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          data-testid="history-detail-menu-trigger"
                          aria-label="更多会议操作"
                        >
                          <MoreHorizontal className="h-4 w-4" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-40">
                        <DropdownMenuItem
                          data-testid="history-header-delete-btn"
                          onSelect={() => setConfirmDeleteMeeting(selectedMeeting)}
                          className="text-status-danger focus:bg-status-danger/10 focus:text-status-danger"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          <span>删除此会议</span>
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                </div>

                {/* Screen D: Soft Pill Tabs (会议纪要 / 人话解释 / 完整转写 / 追问记录) */}
                <div
                  className="flex flex-wrap items-center gap-[6px] pb-[14px]"
                  role="tablist"
                  aria-label="历史会议详情页签"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'summary'}
                    data-testid="history-tab-summary"
                    onClick={() => setActiveTab('summary')}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] px-[12px] py-[6px] text-[13px] leading-[18px] transition-colors',
                      activeTab === 'summary'
                        ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <span>会议纪要</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'explain'}
                    data-testid="history-tab-explain"
                    onClick={() => setActiveTab('explain')}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] px-[12px] py-[6px] text-[13px] leading-[18px] transition-colors',
                      activeTab === 'explain'
                        ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <span>人话解释 ({segments.length})</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'transcript'}
                    data-testid="history-tab-transcript"
                    onClick={() => setActiveTab('transcript')}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] px-[12px] py-[6px] text-[13px] leading-[18px] transition-colors',
                      activeTab === 'transcript'
                        ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <span>完整转写 ({utterances.length})</span>
                  </button>

                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'qa'}
                    data-testid="history-tab-qa"
                    onClick={() => setActiveTab('qa')}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] px-[12px] py-[6px] text-[13px] leading-[18px] transition-colors',
                      activeTab === 'qa'
                        ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:bg-subtle hover:text-ink-primary',
                    )}
                  >
                    <span>追问记录 ({qas.length})</span>
                  </button>
                </div>
              </header>

              {/* Scrollable Detail Body */}
              <div className="flex-1 overflow-y-auto px-6 py-5">
                <div data-testid="history-content-container" className="w-full space-y-4">
                  {error ? (
                    <div
                      data-testid="history-error-banner"
                      role="alert"
                      className="flex items-center justify-between gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300"
                    >
                      <span className="flex items-center gap-2">
                        <AlertCircle className="h-4 w-4 shrink-0 text-status-danger" />
                        <span>{error}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => setError(null)}
                        aria-label="关闭错误提示"
                        className="rounded p-0.5 text-rose-700 hover:bg-status-danger/15 dark:text-rose-300"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : null}

                  {showDetailSkeleton ? (
                    <HistoryDetailPaperSkeleton label="正在加载会议详情…" />
                  ) : activeTab === 'summary' ? (
                    /* Tab 1: Reading-First Markdown Summary Dual-View */
                    <div data-testid="history-summary-panel" className="space-y-4">
                      {!summary ? (
                        <div className="space-y-4">
                          <EmptyState
                            icon={
                              <FileText className="h-5 w-5 text-brand dark:text-brand-hover" />
                            }
                            title={
                              generatingSummary
                                ? '后台正在生成 7 段结构化会议纪要'
                                : '该会议尚未生成会议纪要'
                            }
                            description={
                              generatingSummary
                                ? '正在执行 Map-Reduce 结构化汇总，可先切换其他页面，完成后将自动刷新展示。'
                                : '点击下方按钮即可基于转写、语义解释与知识库引用出处，一键生成结构化 Markdown 会议纪要。'
                            }
                            action={
                              <Button
                                variant="primary"
                                size="md"
                                data-testid="history-generate-summary-btn"
                                aria-busy={generatingSummary}
                                disabled={!apiClient || generatingSummary}
                                onClick={() => void handleGenerateSummary(false)}
                              >
                                {generatingSummary ? (
                                  <Loader2 className="h-4 w-4 animate-spin" />
                                ) : (
                                  <Sparkles className="h-4 w-4" />
                                )}
                                <span>
                                  {generatingSummary ? '正在生成纪要…' : '一键生成会议纪要'}
                                </span>
                              </Button>
                            }
                          />
                          {generatingSummary ? (
                            <HistoryDetailPaperSkeleton
                              label="正在生成结构化纪要…"
                              bannerText="后台正在生成 7 段结构化纪要（Map-Reduce），可先切换其他页面，完成后自动刷新"
                            />
                          ) : null}
                        </div>
                      ) : (
                        /* Screen D: Pure-White Granola MinutesEditorialSheet (zero heavy gray header bar) */
                        <div className="rounded-[12px] border border-hairline bg-surface px-[30px] py-[26px] shadow-card">
                          <div className="mb-[18px] flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2 text-xs">
                              {summary.is_mock ? (
                                <MockModeBadge compact label="模拟纪要（非真实云端）" />
                              ) : null}
                              {summary.used_map_reduce ? (
                                <Badge
                                  variant="brand"
                                  size="sm"
                                  shape="pill"
                                  data-testid="summary-map-reduce-badge"
                                >
                                  Map-Reduce 长会议汇总
                                </Badge>
                              ) : null}
                              <span className="tabular-nums-strict text-[11.5px] text-ink-muted">
                                {summary.provider}/{summary.model} · 更新于{' '}
                                {formatIsoTime(summary.updated_at)}
                              </span>
                            </div>

                            <div className="flex items-center gap-2">
                              {editingSummary ? (
                                <>
                                  <Button
                                    variant="secondary"
                                    size="xs"
                                    data-testid="cancel-edit-summary-btn"
                                    disabled={savingSummary}
                                    onClick={() => {
                                      setEditingSummary(false);
                                      setSummaryDraft(summary.content_md);
                                    }}
                                  >
                                    取消编辑
                                  </Button>
                                  <Button
                                    variant="primary"
                                    size="xs"
                                    data-testid="history-save-summary-btn"
                                    disabled={!apiClient || savingSummary}
                                    onClick={() => void handleSaveSummary()}
                                  >
                                    {savingSummary ? (
                                      <Loader2 className="h-3 w-3 animate-spin" />
                                    ) : (
                                      <Save className="h-3 w-3" />
                                    )}
                                    <span>保存修改</span>
                                  </Button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  data-testid="edit-summary-btn"
                                  onClick={() => {
                                    setSummaryDraft(summary.content_md);
                                    setEditingSummary(true);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-[6px] px-[9px] py-[4px] text-[12px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary"
                                >
                                  <Edit3 className="h-3 w-3" />
                                  <span>编辑纪要</span>
                                </button>
                              )}
                            </div>
                          </div>

                          {/* Reading View (Default) vs Markdown Edit View */}
                          {editingSummary ? (
                            <textarea
                              data-testid="history-summary-editor"
                              value={summaryDraft}
                              onChange={(e) => setSummaryDraft(e.target.value)}
                              rows={20}
                              className="w-full rounded-[10px] border border-border-soft bg-canvas p-4 font-mono text-sm leading-relaxed text-ink-primary focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
                            />
                          ) : (
                            <div data-testid="history-summary-preview" className="w-full">
                              <MarkdownChunkRenderer
                                content={summary.content_md}
                                className="space-y-4 text-[14px] leading-[24px]"
                              />
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  ) : activeTab === 'explain' ? (
                    /* Tab 2: 人话解释 (Granola typography — zero raw emojis) */
                    <div data-testid="history-explain-panel" className="space-y-[14px]">
                      {segments.length === 0 ? (
                        <EmptyState
                          compact
                          icon={<Sparkles className="h-5 w-5 text-ink-muted" />}
                          title="暂无语义段解释记录"
                          description="该会议未生成实时人话解释卡片。"
                        />
                      ) : (
                        segments.map((seg) => {
                          const isHighlighted = highlightedSegmentId === seg.segment_id;
                          const exp = seg.explanation;
                          return (
                            <article
                              key={seg.segment_id}
                              data-testid={`history-segment-${seg.segment_id}`}
                              data-highlighted={isHighlighted ? 'true' : 'false'}
                              className={cn(
                                'rounded-[12px] border p-[20px] shadow-card transition-colors',
                                isHighlighted
                                  ? 'border-brand bg-callout/50 ring-1 ring-brand/30'
                                  : 'border-hairline bg-surface',
                              )}
                            >
                              <div className="mb-[14px] flex flex-wrap items-center justify-between gap-2 text-[12px]">
                                <div className="flex items-center gap-[8px]">
                                  <span className="tabular-nums-strict font-medium text-ink-muted">
                                    第 {seg.seq_num} 段 · {formatDurationMs(seg.start_ms)}
                                  </span>
                                  <span className="rounded-[5px] bg-subtle px-[8px] py-[2px] text-[11px] font-medium text-ink-secondary">
                                    {seg.speaker_name}
                                  </span>
                                </div>
                                <div className="flex items-center gap-1.5">
                                  {seg.is_merged ? (
                                    <Badge variant="brand" size="sm" shape="pill">
                                      <GitMerge className="h-3 w-3" />
                                      <span>合并解释</span>
                                    </Badge>
                                  ) : null}
                                  {exp?.used_fallback ? (
                                    <Badge variant="warning" size="sm" shape="pill">
                                      <ShieldAlert className="h-3 w-3" />
                                      <span>备用模型</span>
                                    </Badge>
                                  ) : null}
                                  {exp?.is_mock ? (
                                    <MockModeBadge compact label="模拟解释" />
                                  ) : null}
                                </div>
                              </div>

                              <div className="space-y-[14px]">
                                <div>
                                  <div className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                                    通俗讲了啥
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.talk || '（暂无）'}
                                    className="mt-1.5 text-[13.5px] leading-[22px]"
                                  />
                                </div>
                                <div>
                                  <div className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                                    底层逻辑
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.logic || '（暂无）'}
                                    className="mt-1.5 text-[13.5px] leading-[22px]"
                                  />
                                </div>
                                <div>
                                  <div className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                                    和以往需求的关系
                                  </div>
                                  <div className="mt-2 rounded-[8px] border-l-[3px] border-brand bg-callout px-[14px] py-[11px]">
                                    <MarkdownChunkRenderer
                                      content={
                                        exp?.sections.relation || '知识库中未找到相关内容'
                                      }
                                      className="text-[13px] leading-[21px] text-ink-primary"
                                    />
                                    {exp?.citations && exp.citations.length > 0 ? (
                                      <div className="mt-[9px] flex flex-wrap gap-[6px]">
                                        {exp.citations.map((cit) => (
                                          <span
                                            key={`${cit.chunk_id}-${cit.citation_index}`}
                                            className="inline-flex items-center gap-[5px] rounded-[6px] bg-brand-soft px-[9px] py-[3px] text-[11.5px] font-medium text-brand dark:text-brand-hover"
                                          >
                                            <img
                                              src={iconPaperclip}
                                              alt=""
                                              width={11}
                                              height={11}
                                              className="shrink-0"
                                            />
                                            <span>
                                              {cit.doc_name} · {cit.heading_path}
                                            </span>
                                          </span>
                                        ))}
                                      </div>
                                    ) : null}
                                  </div>
                                </div>
                                <div>
                                  <div className="text-[13.5px] font-bold leading-[20px] text-ink-primary">
                                    建议追问
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.questions || '（暂无）'}
                                    className="mt-1.5 text-[13px] leading-[21px]"
                                  />
                                </div>
                              </div>
                            </article>
                          );
                        })
                      )}
                    </div>
                  ) : activeTab === 'transcript' ? (
                    /* Tab 3: 转写原文 */
                    <div data-testid="history-transcript-panel" className="space-y-2">
                      {utterances.length === 0 ? (
                        <EmptyState
                          compact
                          icon={<Radio className="h-5 w-5 text-ink-muted" />}
                          title="暂无转写记录"
                          description="该会议没有保存语音转写文本。"
                        />
                      ) : (
                        utterances.map((u) => {
                          const isHighlighted = highlightedUtteranceId === u.utterance_id;
                          return (
                            <article
                              key={u.utterance_id}
                              data-testid={`history-utterance-${u.utterance_id}`}
                              data-highlighted={isHighlighted ? 'true' : 'false'}
                              className={cn(
                                'rounded-xl border px-4 py-3 transition-colors',
                                isHighlighted
                                  ? 'border-status-warning bg-status-warning/10 ring-1 ring-status-warning/40'
                                  : 'border-hairline bg-surface',
                              )}
                            >
                              <div className="flex items-center gap-2 text-xs">
                                <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
                                  [{formatDurationMs(u.start_ms)}]
                                </span>
                                <span
                                  className="inline-block h-2 w-2 rounded-full"
                                  style={{ backgroundColor: u.speaker_color || '#3370FF' }}
                                />
                                <span
                                  className="font-semibold"
                                  style={{ color: u.speaker_color || '#3370FF' }}
                                >
                                  {u.speaker_name}
                                </span>
                                <span className="ml-auto rounded-md bg-subtle px-1.5 py-0.5 text-[10px] text-ink-muted">
                                  {u.channel === 'mic' ? '我 · 麦克风' : '他人 · 扬声器'}
                                </span>
                              </div>
                              <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-ink-primary">
                                {u.text}
                              </p>
                            </article>
                          );
                        })
                      )}
                    </div>
                  ) : (
                    /* Tab 4: 追问记录 */
                    <div data-testid="history-qa-panel" className="space-y-3">
                      {qas.length === 0 ? (
                        <EmptyState
                          compact
                          icon={<MessageSquare className="h-5 w-5 text-ink-muted" />}
                          title="暂无追问记录"
                          description="该会议过程中未发起会中追问。"
                        />
                      ) : (
                        qas.map((qa) => (
                          <article
                            key={qa.ask_id}
                            data-testid={`history-qa-${qa.ask_id}`}
                            className="rounded-xl border border-hairline bg-surface p-4 text-xs shadow-soft"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="text-sm font-semibold text-ink-primary">
                                Q：{qa.question}
                              </span>
                              {qa.is_mock ? (
                                <MockModeBadge compact label="模拟回答" />
                              ) : null}
                            </div>
                            {qa.selected_text ? (
                              <div className="mt-2 rounded-lg border border-status-warning/25 bg-status-warning/10 px-3 py-1.5 text-[11px] text-amber-800 dark:text-amber-200">
                                引用片段：「{qa.selected_text}」
                              </div>
                            ) : null}
                            <div className="mt-2.5">
                              <MarkdownChunkRenderer
                                content={qa.answer_md || '（无回答内容）'}
                                className="text-xs"
                              />
                            </div>
                          </article>
                        ))
                      )}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </section>

        {/* Delete Meeting Confirmation Radix Dialog */}
        <Dialog
          open={Boolean(confirmDeleteMeeting)}
          onOpenChange={(open) => {
            if (!open && !deletingId) {
              setConfirmDeleteMeeting(null);
            }
          }}
        >
          <DialogContent data-testid="delete-meeting-confirm-dialog" className="max-w-md">
            <DialogHeader>
              <DialogTitle>确认永久删除此会议？</DialogTitle>
              <DialogDescription className="text-xs leading-relaxed">
                删除「{confirmDeleteMeeting?.title || confirmDeleteMeeting?.id}」后，关联的全部语音转写、人话解释、追问记录与会议纪要将被永久移除，且无法恢复。
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(deletingId)}
                onClick={() => setConfirmDeleteMeeting(null)}
              >
                取消
              </Button>
              {confirmDeleteMeeting ? (
                <Button
                  variant="danger"
                  size="sm"
                  data-testid={`confirm-delete-meeting-btn-${confirmDeleteMeeting.id}`}
                  disabled={deletingId === confirmDeleteMeeting.id}
                  onClick={() =>
                    void handleConfirmDeleteMeeting(confirmDeleteMeeting.id)
                  }
                >
                  {deletingId === confirmDeleteMeeting.id ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : null}
                  <span>确认删除</span>
                </Button>
              ) : null}
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </TooltipProvider>
  );
}
