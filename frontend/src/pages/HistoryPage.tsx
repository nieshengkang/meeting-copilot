import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Download,
  AudioLines,
  Edit3,
  FileText,
  GitMerge,
  Loader2,
  MessageSquare,
  CalendarDays,
  Radio,
  RefreshCw,
  Save,
  Search,
  ServerOff,
  ShieldAlert,
  Sparkles,
  Users,
  Trash2,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { CitationList } from '../components/meeting/CitationList';
import { DocumentPreviewDrawer } from '../components/kb/DocumentPreviewDrawer';
import { matchesCitation, safeRagMessage } from '../stores/meetingStoreHelpers';
import { Ling } from '../components/Ling';
import { SummaryReader } from '../components/history/SummaryReader';
import '../components/history/history.css';
import { CrossMeetingActionItemsView } from '../components/history/CrossMeetingActionItemsView';
import { MeetingActionItemsPanel } from '../components/history/MeetingActionItemsPanel';
import {
  SUMMARY_TEMPLATE_OPTIONS,
  formatConflictReasonMessage,
  getSummaryTemplateLabel,
  getSummaryTemplateOption,
} from '../components/history/summaryHelpers';
import { MarkdownChunkRenderer } from '../components/kb/MarkdownChunkRenderer';
import { UploadConflictModal } from '../components/kb/UploadConflictModal';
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
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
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
import { memoryBuild, reviewBuild } from '../review/availability';
import { ApiClientError } from '../services/apiClient';
import { useConnectionStore } from '../stores/connectionStore';
import type { UploadConflictState } from '../stores/kbStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';
import type {
  ActionItemRecord,
  CitationItem,
  HistoryMeetingItem,
  KbDocumentPreviewResponse,
  KnowledgeBaseSummary,
  MeetingQaItem,
  MeetingSearchHit,
  MeetingSegment,
  MeetingSummaryDocument,
  MeetingUtterance,
  SummaryExportFormat,
  SummaryTemplateId,
  TranscriptExportFormat,
} from '../types/contract';

export type HistoryDetailTab = 'summary' | 'explain' | 'transcript' | 'qa' | 'actions';

const ReviewWorkspace = reviewBuild
  ? lazy(() => import('../review/ReviewWorkspace'))
  : null;

export type MeetingDateGroupKey = 'today' | 'week' | 'earlier';

export interface MeetingDateGroup {
  key: MeetingDateGroupKey;
  label: string;
  items: HistoryMeetingItem[];
}

export interface HistoryPageProps {
  initialMeetingId?: string | null;
  initialTab?: HistoryDetailTab;
  onOpenCommandPalette?: () => void;
}

type ClipboardCopyOutcome =
  | { ok: true }
  | { ok: false; reason: 'unavailable' | 'denied' | 'error'; message: string };

async function writeTextToClipboard(text: string): Promise<ClipboardCopyOutcome> {
  if (
    typeof navigator === 'undefined' ||
    !navigator.clipboard ||
    typeof navigator.clipboard.writeText !== 'function'
  ) {
    return { ok: false, reason: 'unavailable', message: '当前环境不支持访问剪贴板' };
  }
  try {
    await navigator.clipboard.writeText(text);
    return { ok: true };
  } catch (err) {
    const name = err instanceof Error ? err.name : '';
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      return { ok: false, reason: 'denied', message: '剪贴板访问被拒绝' };
    }
    return {
      ok: false,
      reason: 'error',
      message: err instanceof Error ? err.message : String(err),
    };
  }
}

function clipboardCopyFailureMessage(
  outcome: Exclude<ClipboardCopyOutcome, { ok: true }>,
): string {
  if (outcome.reason === 'unavailable') {
    return '剪贴板不可用，未复制纪要；请手动选择纪要正文复制。';
  }
  if (outcome.reason === 'denied') {
    return '剪贴板访问被拒绝，未复制纪要；请允许剪贴板权限后重试，或手动选择纪要正文复制。';
  }
  return `复制纪要失败：${outcome.message}`;
}

interface DepositSnapshot {
  meetingId: string;
  title: string;
  contentMd: string;
  filename: string;
}

interface DepositFailurePrompt {
  snapshot: DepositSnapshot;
  stage: 'upload' | 'copy';
  kbName: string | null;
  targetKb?: KnowledgeBaseSummary | null;
  message: string;
}

interface DepositTargetKbPrompt {
  snapshot: DepositSnapshot;
  enabledKbs: KnowledgeBaseSummary[];
  selectedKbId: string;
}

interface DepositConflictPrompt {
  snapshot: DepositSnapshot;
  targetKb: KnowledgeBaseSummary;
  conflict: UploadConflictState;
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

function triggerBrowserDownload(blob: Blob, filename: string) {
  if (typeof document === 'undefined' || typeof URL === 'undefined') {
    return;
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 500);
}

function triggerBrowserMarkdownDownload(content: string, filename: string) {
  triggerBrowserDownload(
    new Blob([content], { type: 'text/markdown;charset=utf-8' }),
    filename.endsWith('.md') ? filename : `${filename}.md`,
  );
}

/**
 * Readable export error text: API errors keep their `[CODE] message` shape, while
 * Electron IPC rejections are unwrapped from their
 * `Error invoking remote method '<channel>': Error: <message>` wrapper.
 */
function formatExportError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  const raw = err instanceof Error ? err.message : String(err);
  const stripped = raw.replace(/^Error invoking remote method '[^']+':\s*/, '');
  const inner = stripped.match(/(?:^|:\s*)Error:\s*(.+)$/s);
  return (inner?.[1] ?? stripped).trim() || '未知错误';
}

const SUMMARY_EXPORT_LABELS: Record<SummaryExportFormat, string> = {
  md: 'Markdown',
  docx: 'Word',
  html: 'HTML',
};

const TRANSCRIPT_EXPORT_LABELS: Record<TranscriptExportFormat, string> = {
  srt: 'SRT',
  vtt: 'VTT',
  txt: 'TXT',
  md: 'Markdown',
};

// Cross-meeting action items supply a partial header. Never invent counts or recording mode.
type MeetingHeader = Pick<HistoryMeetingItem, 'id' | 'title' | 'started_at' | 'source_mode'> &
  Partial<Pick<HistoryMeetingItem, 'duration_s' | 'speaker_count'>>;

const HISTORY_PAGE_SIZE = 50;

function timelineTime(ms: number) {
  return formatDurationMs(ms).replace(/^00:/, '');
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
  const [viewMode, setViewMode] = useState<'meetings' | 'all_actions' | 'review'>('meetings');
  const reviewing = viewMode === 'review';
  const reviewingRef = useRef(reviewing);
  reviewingRef.current = reviewing;
  const [externalMeetingMeta, setExternalMeetingMeta] = useState<MeetingHeader | null>(null);
  const externalMeetingMetaRef = useRef<MeetingHeader | null>(null);
  externalMeetingMetaRef.current = externalMeetingMeta;
  const [loadedMeetingId, setLoadedMeetingId] = useState<string | null>(null);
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
  const [actionItems, setActionItems] = useState<ActionItemRecord[]>([]);
  const [actionRevision, setActionRevision] = useState(0);
  const [loadingActionItems, setLoadingActionItems] = useState(false);
  const [selectedTemplateId, setSelectedTemplateId] = useState<SummaryTemplateId>('prd_review');
  const [overwritePrompt, setOverwritePrompt] = useState<{
    meetingId: string;
    targetTemplateId: SummaryTemplateId;
    expectedRevision: number;
    hasDirtyDraft: boolean;
  } | null>(null);
  const [confirmOverwriteChecked, setConfirmOverwriteChecked] = useState(false);
  const [summaryConflict, setSummaryConflict] = useState<string | null>(null);
  const showDetailSkeleton = useDeferredLoading(loadingDetail, {
    delayMs: 240,
    immediate: !summary && utterances.length === 0 && segments.length === 0,
  });

  const llmSettings = useSettingsStore((s) => s.settings.llm);
  const activeTargetModelLabel = useMemo(() => {
    const profile =
      llmSettings.profiles.find((p) => p.id === llmSettings.primary_profile_id) ??
      llmSettings.profiles[0];
    if (!profile) {
      return '未配置模型';
    }
    return `${profile.provider}/${profile.model || profile.name}`;
  }, [llmSettings]);

  // Summary actions (per-meeting-ID busy maps prevent lockout on switch)
  const [generatingIds, setGeneratingIds] = useState<Record<string, boolean>>({});
  const [editingSummary, setEditingSummary] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState('');
  const [savingIds, setSavingIds] = useState<Record<string, boolean>>({});
  const [exportingIds, setExportingIds] = useState<Record<string, boolean>>({});
  const [exportingTranscriptIds, setExportingTranscriptIds] = useState<Record<string, boolean>>(
    {},
  );
  const [copiedSummary, setCopiedSummary] = useState(false);
  const [depositBusyIds, setDepositBusyIds] = useState<Record<string, boolean>>({});
  const [depositFailure, setDepositFailure] = useState<DepositFailurePrompt | null>(null);
  const [depositTargetPrompt, setDepositTargetPrompt] = useState<DepositTargetKbPrompt | null>(
    null,
  );
  const [depositConflict, setDepositConflict] = useState<DepositConflictPrompt | null>(null);

  const generatingSummary = Boolean(selectedMeetingId && generatingIds[selectedMeetingId]);
  const savingSummary = Boolean(selectedMeetingId && savingIds[selectedMeetingId]);
  const exportingSummary = Boolean(selectedMeetingId && exportingIds[selectedMeetingId]);
  const exportingTranscript = Boolean(
    selectedMeetingId && exportingTranscriptIds[selectedMeetingId],
  );
  const exportBusy = exportingSummary || exportingTranscript;
  const depositBusy = Boolean(selectedMeetingId && depositBusyIds[selectedMeetingId]);

  // Embedded cross-meeting search
  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchSubmittedQuery, setSearchSubmittedQuery] = useState<string | null>(null);
  const [searchHits, setSearchHits] = useState<MeetingSearchHit[]>([]);
  const [hitStatus, setHitStatus] = useState<'loading' | 'failed' | null>(null);
  const hitRequest = useRef<AbortController | null>(null);
  const cancelHitLookup = useCallback(() => {
    hitRequest.current?.abort();
    hitRequest.current = null;
    setHitStatus(null);
  }, []);
  useEffect(() => {
    cancelHitLookup();
    return () => hitRequest.current?.abort();
  }, [apiClient, selectedMeetingId, viewMode, cancelHitLookup]);

  // Delete confirmation Dialog
  const [confirmDeleteMeeting, setConfirmDeleteMeeting] =
    useState<(Pick<MeetingHeader, 'id' | 'title'> & { error?: string }) | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Critical error banner
  const [error, setError] = useState<string | null>(null);

  // Monotonic request IDs, refs & unmount cleanup to guard against async race conditions
  const listReqIdRef = useRef(0);
  const detailReqIdRef = useRef(0);
  const searchReqIdRef = useRef(0);
  const mountedRef = useRef(true);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const depositInFlightRef = useRef<Set<string>>(new Set());
  const [selection, setSelection] = useState<{
    citation: CitationItem;
    meetingId: string | null;
    client: typeof apiClient;
  } | null>(null);
  const [preview, setPreview] = useState<{ data?: KbDocumentPreviewResponse; error?: string } | null>(null);
  // Never reissue an old citation request to a replacement local client.
  const source = selection && selection.meetingId === selectedMeetingId && selection.client === apiClient
    ? selection.citation : null;
  const showSource = (citation: CitationItem) => {
    setPreview(null);
    setSelection({ citation, meetingId: selectedMeetingId, client: apiClient });
  };
  useEffect(() => {
    setSelection(null);
    setPreview(null);
  }, [selectedMeetingId, apiClient]);
  useEffect(() => {
    if (!source || !apiClient) return;
    if (!source.doc_id || !source.kb_id || !source.chunk_id || typeof source.version !== 'string') {
      setPreview({ error: '无法确定原出处版本或归属。' });
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    void apiClient.getDocumentDetail(source.doc_id, signal).then((data) => {
      if (signal.aborted) return;
      setPreview(matchesCitation(data, source)
        ? { data }
        : { error: '原出处已失效，文档或分块已变更。' });
    }).catch(() => {
      if (!signal.aborted) setPreview({ error: '原出处已失效或暂时不可用。' });
    });
    return () => controller.abort();
  }, [source, apiClient]);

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
    cancelHitLookup();
    const reqId = ++listReqIdRef.current;
    setLoadingList(true);
    setError(null);
    try {
      const res = await apiClient.listMeetings({ limit: HISTORY_PAGE_SIZE, offset: 0 });
      if (!mountedRef.current || listReqIdRef.current !== reqId) {
        return;
      }
      const items = Array.isArray(res.items) ? res.items : [];
      setMeetings(items);
      setTotalMeetings(typeof res.total === 'number' ? res.total : items.length);
      setSelectedMeetingId((prev) => {
        if (prev && (items.some((m) => m.id === prev) || externalMeetingMetaRef.current?.id === prev)) {
          return prev;
        }
        // A refresh must never substitute another meeting as the review's evidence.
        return reviewingRef.current ? null : items[0]?.id ?? null;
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
  }, [apiClient, cancelHitLookup]);

  useEffect(() => {
    void loadMeetings();
  }, [loadMeetings]);

  // Selection-driven detail loading with strict async cancellation & monotonic request ID guard
  useEffect(() => {
    if (reviewing) return;
    let cancelled = false;
    const reqId = ++detailReqIdRef.current;

    setEditingSummary(false);
    setSummaryConflict(null);
    setOverwritePrompt(null);
    setConfirmOverwriteChecked(false);
    setLoadedMeetingId(null);

    if (!selectedMeetingId || !apiClient) {
      setUtterances([]);
      setSegments([]);
      setQas([]);
      setSummary(null);
      setSummaryDraft('');
      setActionItems([]);
      setActionRevision(0);
      setLoadingDetail(false);
      return () => {
        cancelled = true;
      };
    }

    setLoadingDetail(true);
    setLoadingActionItems(true);
    setUtterances([]);
    setSegments([]);
    setQas([]);
    setSummary(null);
    setSummaryDraft('');
    setActionItems([]);
    setActionRevision(0);
    setError(null);

    void (async () => {
      try {
        const [utts, segs, qaList, summaryResult, actionRes] = await Promise.all([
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
          typeof apiClient.getMeetingActionItems === 'function'
            ? apiClient.getMeetingActionItems(selectedMeetingId).catch((err) => {
                if (err instanceof ApiClientError && err.status === 404) {
                  return {
                    meeting_id: selectedMeetingId,
                    action_revision: 0,
                    items: [] as ActionItemRecord[],
                  };
                }
                throw err;
              })
            : Promise.resolve({
                meeting_id: selectedMeetingId,
                action_revision: 0,
                items: [] as ActionItemRecord[],
              }),
        ]);

        if (cancelled || detailReqIdRef.current !== reqId) {
          return;
        }

        setUtterances(utts);
        setSegments(segs);
        setQas(qaList);
        setSummary(summaryResult);
        setSummaryDraft(summaryResult?.content_md ?? '');
        if (summaryResult?.template_id) {
          const valid = SUMMARY_TEMPLATE_OPTIONS.some((o) => o.id === summaryResult.template_id);
          if (valid) {
            setSelectedTemplateId(summaryResult.template_id as SummaryTemplateId);
          }
        } else {
          setSelectedTemplateId('prd_review');
        }
        setActionItems(Array.isArray(actionRes.items) ? actionRes.items : []);
        setActionRevision(typeof actionRes.action_revision === 'number' ? actionRes.action_revision : 0);
        setLoadedMeetingId(selectedMeetingId);
      } catch (err) {
        if (cancelled || detailReqIdRef.current !== reqId) {
          return;
        }
        setError(formatError(err));
      } finally {
        if (!cancelled && detailReqIdRef.current === reqId) {
          setLoadingDetail(false);
          setLoadingActionItems(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [selectedMeetingId, apiClient, reviewing]);

  const refreshActionItems = useCallback(async () => {
    if (!apiClient || !selectedMeetingId || typeof apiClient.getMeetingActionItems !== 'function') {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedReqId = detailReqIdRef.current;
    setLoadingActionItems(true);
    try {
      const res = await apiClient.getMeetingActionItems(targetMeetingId);
      if (
        !mountedRef.current ||
        activeMeetingIdRef.current !== targetMeetingId ||
        detailReqIdRef.current !== capturedReqId
      ) {
        return;
      }
      setActionItems(Array.isArray(res.items) ? res.items : []);
      setActionRevision(typeof res.action_revision === 'number' ? res.action_revision : 0);
    } finally {
      if (mountedRef.current && activeMeetingIdRef.current === targetMeetingId) {
        setLoadingActionItems(false);
      }
    }
  }, [apiClient, selectedMeetingId]);

  const reloadCurrentSummary = useCallback(async () => {
    if (!apiClient || !selectedMeetingId || typeof apiClient.getMeetingSummary !== 'function') {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedReqId = detailReqIdRef.current;
    try {
      const latest = await apiClient.getMeetingSummary(targetMeetingId);
      if (
        !mountedRef.current ||
        activeMeetingIdRef.current !== targetMeetingId ||
        detailReqIdRef.current !== capturedReqId
      ) {
        return;
      }
      setSummary(latest);
      setSummaryDraft(latest.content_md);
      if (SUMMARY_TEMPLATE_OPTIONS.some((o) => o.id === latest.template_id)) {
        setSelectedTemplateId(latest.template_id as SummaryTemplateId);
      }
      setSummaryConflict(null);
      setEditingSummary(false);
      toast.info('已重新加载最新纪要版本');
    } catch (err) {
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedReqId
      ) {
        setError(formatError(err));
      }
    }
  }, [apiClient, selectedMeetingId]);

  // Cross-page jump highlight & scrollIntoView + missing utterance warning (H-2, M-4)
  useEffect(() => {
    if (
      activeTab !== 'transcript' ||
      !highlightedUtteranceId ||
      loadingDetail ||
      loadedMeetingId !== selectedMeetingId
    ) {
      return;
    }
    const exists = utterances.some((u) => u.utterance_id === highlightedUtteranceId);
    if (!exists) {
      toast.warning('关联的转写原句已不存在或已被删除，无法精确高亮定位。');
      return;
    }
    const targetTestId = `history-utterance-${highlightedUtteranceId}`;
    let el: Element | null = null;
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
      el = document.querySelector(`[data-testid="${CSS.escape(targetTestId)}"]`);
    } else {
      const candidates = document.querySelectorAll('[data-testid]');
      for (const node of candidates) {
        if (node.getAttribute('data-testid') === targetTestId) {
          el = node;
          break;
        }
      }
    }
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [activeTab, highlightedUtteranceId, loadingDetail, loadedMeetingId, selectedMeetingId, utterances]);

  const selectedMeeting =
    meetings.find((m) => m.id === selectedMeetingId) ??
    (externalMeetingMeta && externalMeetingMeta.id === selectedMeetingId
      ? externalMeetingMeta
      : null);
  const dateGroups = useMemo(() => groupMeetingsByDate(meetings), [meetings]);

  const handleJumpToMeetingUtterance = useCallback(
    (
      meetingId: string,
      utteranceId: string | null,
      meta?: Omit<MeetingHeader, 'id'>,
    ) => {
      cancelHitLookup();
      if (meta && !meetingsRef.current.some((m) => m.id === meetingId)) {
        setExternalMeetingMeta({ ...meta, id: meetingId });
      }
      setViewMode('meetings');
      if (meetingId !== activeMeetingIdRef.current) {
        setLoadingDetail(true);
        setUtterances([]);
        setLoadedMeetingId(null);
      }
      setSelectedMeetingId(meetingId);
      setActiveTab('transcript');
      setHighlightedSegmentId(null);
      setHighlightedUtteranceId(utteranceId);
      if (!utteranceId) {
        toast.info('该行动项未关联具体转写原句，已跳转至该场会议转写。');
      }
    },
    [cancelHitLookup],
  );

  const handleRunSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed || !apiClient) {
      return;
    }
    cancelHitLookup();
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
    cancelHitLookup();
    searchReqIdRef.current += 1;
    setSearchQuery('');
    setSearchSubmittedQuery(null);
    setSearchHits([]);
    setSearching(false);
    setHighlightedUtteranceId(null);
    setHighlightedSegmentId(null);
  };

  const handleClickSearchHit = async (hit: MeetingSearchHit) => {
    if (!apiClient || searching) return;
    cancelHitLookup();
    const listed = meetings.find(row => row.id === hit.meeting_id);
    let target = listed;
    if (!target) {
      // Search hits omit source_mode. Read only catalog pages, bounded by the
      // original total and a deadline. Never issue detail reads for bystanders.
      const controller = new AbortController();
      hitRequest.current = controller;
      const { signal } = controller;
      setHitStatus('loading');
      const timeout = setTimeout(() => {
        if (signal.aborted) return;
        controller.abort();
        setHitStatus('failed');
      }, 15_000);
      try {
        let end = totalMeetings;
        // A local deletion shortens the first page before the next refresh.
        for (let offset = meetings.length; offset < end; offset += HISTORY_PAGE_SIZE) {
          const page = await apiClient.listMeetings({ limit: HISTORY_PAGE_SIZE, offset }, signal);
          if (signal.aborted) return;
          target = page.items.find(row => row.id === hit.meeting_id);
          if (target || !page.items.length) break;
          end = Math.min(end, page.total);
        }
      } catch {
        if (!signal.aborted) setHitStatus('failed');
        return;
      } finally {
        clearTimeout(timeout);
        if (hitRequest.current === controller) hitRequest.current = null;
      }
    }
    if (!target || !['live', 'mock', 'replay'].includes(target.source_mode) ||
        (hit.started_at && target.started_at !== hit.started_at)) {
      setHitStatus('failed');
      return;
    }
    setHitStatus(null);
    setExternalMeetingMeta(listed ? null : target);
    setViewMode('meetings');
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
    cancelHitLookup();
    setDeletingId(meetingId);
    setError(null);
    try {
      await apiClient.deleteMeeting(meetingId);
      useMeetingStore.getState().forgetDeletedMeeting(meetingId);
      if (!mountedRef.current) {
        return;
      }
      setConfirmDeleteMeeting(null);
      const remaining = meetingsRef.current.filter((m) => m.id !== meetingId);
      setMeetings(remaining);
      if (externalMeetingMetaRef.current?.id === meetingId) setExternalMeetingMeta(null);
      if (activeMeetingIdRef.current === meetingId) {
        setSelectedMeetingId(reviewingRef.current ? null : remaining[0]?.id ?? null);
      }
      setSearchHits((prev) => prev.filter((hit) => hit.meeting_id !== meetingId));
      setTotalMeetings((prev) => Math.max(0, prev - 1));
      toast.success('历史会议及相关转写、解释与纪要已永久删除');
    } catch (err) {
      if (mountedRef.current) {
        const message = err instanceof ApiClientError && err.status === 409
          ? '会议正在进行或已暂停，请先结束会议再删除。'
          : err instanceof ApiClientError && err.status === 404
            ? '未找到该会议，请关闭对话框并刷新列表。'
            : '删除会议失败，请检查本地服务后重试。';
        setConfirmDeleteMeeting(current => current?.id === meetingId
          ? { ...current, error: message } : current);
      }
    } finally {
      if (mountedRef.current) {
        setDeletingId((prev) => (prev === meetingId ? null : prev));
      }
    }
  };

  const handleGenerateSummary = async (
    forceRegenerate: boolean,
    opts?: {
      templateId?: SummaryTemplateId;
      expectedRevision?: number;
      confirmOverwrite?: boolean;
    },
  ) => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const targetTemplate = opts?.templateId ?? selectedTemplateId;
    // Existing summary overwrite MUST go through explicit versioned confirmation dialog.
    if (forceRegenerate && summary && !opts?.confirmOverwrite) {
      setConfirmOverwriteChecked(false);
      setOverwritePrompt({
        meetingId: targetMeetingId,
        targetTemplateId: targetTemplate,
        expectedRevision: summary.revision,
        hasDirtyDraft: editingSummary && summaryDraft !== summary.content_md,
      });
      return;
    }
    const capturedDetailReqId = detailReqIdRef.current;
    setGeneratingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    setSummaryConflict(null);
    try {
      const doc = await apiClient.generateMeetingSummary(targetMeetingId, {
        force_regenerate: forceRegenerate,
        template_id: targetTemplate,
        expected_revision:
          forceRegenerate && summary ? (opts?.expectedRevision ?? summary.revision) : undefined,
        confirm_overwrite: forceRegenerate && summary ? Boolean(opts?.confirmOverwrite) : undefined,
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
      if (SUMMARY_TEMPLATE_OPTIONS.some((o) => o.id === doc.template_id)) {
        setSelectedTemplateId(doc.template_id as SummaryTemplateId);
      }
      setEditingSummary(false);
      setOverwritePrompt(null);
      setActiveTab('summary');
      toast.success(
        forceRegenerate
          ? `会议纪要已按「${getSummaryTemplateLabel(doc.template_id)}」重新生成${typeof doc.revision === 'number' ? `（v${doc.revision}）` : ''}`
          : `会议纪要生成完成（${getSummaryTemplateLabel(doc.template_id)}${typeof doc.revision === 'number' ? ` · v${doc.revision}` : ''}）`,
      );
    } catch (err) {
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        if (err instanceof ApiClientError && (err.code === 'SUMMARY_CONFLICT' || err.status === 409)) {
          const msg = formatConflictReasonMessage(err.details?.reason, err.message);
          setSummaryConflict(msg);
          setError(msg);
          toast.error(msg);
        } else {
          setError(formatError(err));
        }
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
    if (!apiClient || !selectedMeetingId || !summary) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setSavingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    setSummaryConflict(null);
    try {
      const updated = await apiClient.updateMeetingSummary(targetMeetingId, {
        content_md: summaryDraft,
        expected_revision: summary.revision,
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
        if (err instanceof ApiClientError && (err.code === 'SUMMARY_CONFLICT' || err.status === 409)) {
          const msg = formatConflictReasonMessage(err.details?.reason, err.message);
          setSummaryConflict(msg);
          setError(msg);
          toast.error(msg);
        } else {
          setError(formatError(err));
        }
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
    const outcome = await writeTextToClipboard(content);
    if (!mountedRef.current) {
      return;
    }
    if (!outcome.ok) {
      setCopiedSummary(false);
      toast.error(clipboardCopyFailureMessage(outcome));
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

  const handleExportSummaryAs = async (format: SummaryExportFormat) => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setExportingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const exported = await apiClient.exportMeetingSummary(targetMeetingId, format);
      triggerBrowserDownload(exported.blob, exported.filename);
      toast.success(`已导出 ${SUMMARY_EXPORT_LABELS[format]} 纪要：${exported.filename}`);
    } catch (err) {
      const message = formatExportError(err);
      toast.error(`导出失败：${message}`);
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(message);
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

  const handleExportSummaryPdf = async () => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const bridge = typeof window !== 'undefined' ? window.copilotBridge : undefined;
    if (!bridge?.exportSummaryPdf) {
      const message = '当前环境不支持本地 PDF 导出（仅桌面客户端可用）';
      toast.error(message);
      setError(message);
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setExportingIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const exported = await apiClient.exportMeetingSummaryHtml(targetMeetingId);
      const suggestedFilename = `${exported.filename.replace(/\.html?$/i, '')}.pdf`;
      const result = await bridge.exportSummaryPdf({
        html: exported.html,
        suggestedFilename,
      });
      if (result?.canceled) {
        return;
      }
      const savedName =
        (result?.filePath ?? suggestedFilename).split(/[\\/]/).pop() ?? suggestedFilename;
      toast.success(`已导出 PDF 纪要：${savedName}`);
    } catch (err) {
      const message = formatExportError(err);
      toast.error(`导出 PDF 失败：${message}`);
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(message);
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

  const handleExportTranscript = async (format: TranscriptExportFormat) => {
    if (!apiClient || !selectedMeetingId) {
      return;
    }
    const targetMeetingId = selectedMeetingId;
    const capturedDetailReqId = detailReqIdRef.current;
    setExportingTranscriptIds((prev) => ({ ...prev, [targetMeetingId]: true }));
    setError(null);
    try {
      const exported = await apiClient.exportMeetingTranscript(targetMeetingId, format, 'all');
      triggerBrowserDownload(exported.blob, exported.filename);
      toast.success(`已导出 ${TRANSCRIPT_EXPORT_LABELS[format]} 转写：${exported.filename}`);
    } catch (err) {
      const message = formatExportError(err);
      toast.error(`导出失败：${message}`);
      if (
        mountedRef.current &&
        activeMeetingIdRef.current === targetMeetingId &&
        detailReqIdRef.current === capturedDetailReqId
      ) {
        setError(message);
      }
    } finally {
      if (mountedRef.current) {
        setExportingTranscriptIds((prev) => {
          const next = { ...prev };
          delete next[targetMeetingId];
          return next;
        });
      }
    }
  };

  const captureDepositSnapshot = (): DepositSnapshot | null => {
    if (!selectedMeetingId || !summary?.content_md) {
      return null;
    }
    const title = selectedMeeting?.title || selectedMeeting?.id || '会议纪要';
    return {
      meetingId: selectedMeetingId,
      title,
      contentMd: summary.content_md,
      filename: `${title.replace(/[\\/:*?"<>|]/g, '_')}.md`,
    };
  };

  const handleDepositCopyFallback = async (snapshot: DepositSnapshot, cause?: string) => {
    const outcome = await writeTextToClipboard(snapshot.contentMd);
    if (!mountedRef.current) {
      return;
    }
    if (outcome.ok) {
      setDepositFailure(null);
      toast.info('已复制纪要 Markdown 内容，可在知识库页面导入沉淀');
      return;
    }
    const detail = clipboardCopyFailureMessage(outcome);
    setDepositFailure({
      snapshot,
      stage: 'copy',
      kbName: null,
      message: cause ? `${cause}：${detail}` : detail,
    });
    toast.error(detail);
  };

  const performDepositUpload = async (
    snapshot: DepositSnapshot,
    targetKb: KnowledgeBaseSummary,
    conflictPolicy: 'ask' | 'overwrite' | 'keep_new_version',
  ) => {
    if (!apiClient || typeof apiClient.uploadKbDocument !== 'function') {
      await handleDepositCopyFallback(snapshot);
      return;
    }
    const mdFile = new File([snapshot.contentMd], snapshot.filename, {
      type: 'text/markdown',
    });
    try {
      const uploaded = await apiClient.uploadKbDocument(targetKb.id, mdFile, conflictPolicy);
      if (uploaded && uploaded.status === 'failed') {
        throw new Error(uploaded.error_message || '文档解析失败');
      }
      if (uploaded && uploaded.status && uploaded.status !== 'ready') {
        throw new Error(uploaded.error_message || `文档尚未就绪：${uploaded.status}`);
      }
      if (!mountedRef.current) {
        return;
      }
      setDepositConflict(null);
      toast.success(`已将纪要沉淀至知识库「${targetKb.name}」`);
      return;
    } catch (err) {
      if (!mountedRef.current) {
        return;
      }
      if (
        conflictPolicy === 'ask' &&
        err instanceof ApiClientError &&
        err.code === 'DOC_CONFLICT'
      ) {
        const existingDocId =
          typeof err.details?.existing_doc_id === 'string' ? err.details.existing_doc_id : null;
        setDepositConflict({
          snapshot,
          targetKb,
          conflict: {
            queueItemId: `deposit:${snapshot.meetingId}`,
            kbId: targetKb.id,
            file: mdFile,
            filename: snapshot.filename,
            existingDocId,
            message: err.message,
          },
        });
        return;
      }
      const message = formatError(err);
      setDepositFailure({
        snapshot,
        stage: 'upload',
        kbName: targetKb.name,
        targetKb,
        message,
      });
      toast.error(`沉淀失败：${message}`);
      return;
    }
  };

  const handleDepositToKb = async (
    presetSnapshot?: DepositSnapshot,
    presetTargetKb?: KnowledgeBaseSummary,
  ) => {
    const snapshot = presetSnapshot ?? captureDepositSnapshot();
    if (!snapshot) {
      return;
    }
    if (depositInFlightRef.current.has(snapshot.meetingId)) {
      return;
    }
    depositInFlightRef.current.add(snapshot.meetingId);
    setDepositBusyIds((prev) => ({ ...prev, [snapshot.meetingId]: true }));
    setDepositFailure(null);

    try {
      if (
        !apiClient ||
        typeof apiClient.listKnowledgeBases !== 'function' ||
        typeof apiClient.uploadKbDocument !== 'function'
      ) {
        await handleDepositCopyFallback(snapshot);
        return;
      }

      if (presetTargetKb) {
        await performDepositUpload(snapshot, presetTargetKb, 'ask');
        return;
      }

      let listItems: KnowledgeBaseSummary[] = [];
      try {
        const listRes = await apiClient.listKnowledgeBases();
        listItems = Array.isArray(listRes.items) ? listRes.items : [];
      } catch (err) {
        await handleDepositCopyFallback(snapshot, `读取知识库列表失败：${formatError(err)}`);
        return;
      }

      const enabledKbs = listItems.filter((kb) => kb.enabled === true);
      if (enabledKbs.length === 0) {
        await handleDepositCopyFallback(snapshot, '没有启用的知识库');
        return;
      }

      // CCR-021 (M21-FE-005 B): when multiple enabled KBs exist, let the user choose target KB.
      if (enabledKbs.length >= 2) {
        if (!mountedRef.current) {
          return;
        }
        setDepositTargetPrompt({
          snapshot,
          enabledKbs,
          selectedKbId: enabledKbs[0].id,
        });
        return;
      }

      // Single enabled KB: still upload with `conflict_policy='ask'` so same-name docs never overwrite silently.
      await performDepositUpload(snapshot, enabledKbs[0], 'ask');
    } finally {
      depositInFlightRef.current.delete(snapshot.meetingId);
      if (mountedRef.current) {
        setDepositBusyIds((prev) => {
          const next = { ...prev };
          delete next[snapshot.meetingId];
          return next;
        });
      }
    }
  };

  const handleConfirmDepositTargetKb = async () => {
    const prompt = depositTargetPrompt;
    if (!prompt) {
      return;
    }
    const chosen =
      prompt.enabledKbs.find((kb) => kb.id === prompt.selectedKbId) ?? prompt.enabledKbs[0];
    setDepositTargetPrompt(null);
    if (chosen) {
      await handleDepositToKb(prompt.snapshot, chosen);
    }
  };

  const handleResolveDepositConflict = async (
    choice: 'overwrite' | 'keep_new_version' | 'cancel',
  ) => {
    const pending = depositConflict;
    setDepositConflict(null);
    if (!pending || choice === 'cancel') {
      return;
    }
    const { snapshot, targetKb } = pending;
    if (depositInFlightRef.current.has(snapshot.meetingId)) {
      return;
    }
    depositInFlightRef.current.add(snapshot.meetingId);
    setDepositBusyIds((prev) => ({ ...prev, [snapshot.meetingId]: true }));
    try {
      await performDepositUpload(snapshot, targetKb, choice);
    } finally {
      depositInFlightRef.current.delete(snapshot.meetingId);
      if (mountedRef.current) {
        setDepositBusyIds((prev) => {
          const next = { ...prev };
          delete next[snapshot.meetingId];
          return next;
        });
      }
    }
  };

  const handleDepositRetry = () => {
    const snapshot = depositFailure?.snapshot;
    const targetKb = depositFailure?.targetKb ?? undefined;
    if (!snapshot) {
      return;
    }
    setDepositFailure(null);
    void handleDepositToKb(snapshot, targetKb);
  };

  const hasSummary = Boolean(summary);
  const transcriptFormats = (
    <>
        <DropdownMenuLabel>转写</DropdownMenuLabel>
        <DropdownMenuItem
          data-testid="history-export-transcript-srt"
          onSelect={() => void handleExportTranscript('srt')}
        >
          <span>SRT 字幕</span>
          <DropdownMenuShortcut>.srt</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-transcript-vtt"
          onSelect={() => void handleExportTranscript('vtt')}
        >
          <span>VTT 字幕</span>
          <DropdownMenuShortcut>.vtt</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-transcript-txt"
          onSelect={() => void handleExportTranscript('txt')}
        >
          <span>纯文本</span>
          <DropdownMenuShortcut>.txt</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-transcript-md"
          onSelect={() => void handleExportTranscript('md')}
        >
          <span>Markdown</span>
          <DropdownMenuShortcut>.md</DropdownMenuShortcut>
        </DropdownMenuItem>
        <div className="m-1 rounded-lg bg-canvas px-3 py-2 text-xs text-ink-secondary">本机生成，不含解释与追问记录。待办请从「行动项」导出。</div>
    </>
  );
  const exportMenu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          data-testid="history-export-menu-trigger"
          aria-label="更多导出格式"
          disabled={!apiClient || exportBusy}
          className="inline-flex h-9 w-9 items-center justify-center rounded-[10px] border border-hairline bg-surface text-brand hover:bg-subtle disabled:opacity-50"
        >
          {exportBusy ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[270px]" data-testid="history-export-menu">
        <DropdownMenuLabel>{hasSummary ? '纪要' : '纪要（尚未生成）'}</DropdownMenuLabel>
        <DropdownMenuItem
          data-testid="history-export-summary-md"
          disabled={!hasSummary}
          onSelect={() => void handleExportSummaryAs('md')}
        >
          <span>Markdown</span>
          <DropdownMenuShortcut>.md</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-summary-docx"
          disabled={!hasSummary}
          onSelect={() => void handleExportSummaryAs('docx')}
        >
          <span>Word</span>
          <DropdownMenuShortcut>.docx</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-summary-html"
          disabled={!hasSummary}
          onSelect={() => void handleExportSummaryAs('html')}
        >
          <span>HTML</span>
          <DropdownMenuShortcut>.html</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem
          data-testid="history-export-summary-pdf"
          disabled={!hasSummary}
          onSelect={() => void handleExportSummaryPdf()}
        >
          <span>PDF（本地打印）</span>
          <DropdownMenuShortcut>.pdf</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {transcriptFormats}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  return (
    <TooltipProvider delayDuration={200}>
      <div className="ling-history flex min-h-0 flex-1 flex-col">
        <div data-testid="history-page" className="ling-history-layout">
        <aside aria-label="历史会议列表" data-testid="history-sidebar" className="ling-history-list">
          <div className="ling-list-mode">
            <button
              type="button"
              data-testid="history-sidebar-mode-meetings"
              title={`共 ${totalMeetings} 场`}
              aria-pressed={viewMode === 'meetings'}
              onClick={() => setViewMode('meetings')}
              className={cn(
                'flex-1 rounded-[6px] py-1 font-medium transition-colors',
                viewMode === 'meetings'
                  ? 'bg-surface font-semibold text-brand shadow-sm dark:text-brand-hover'
                  : 'text-ink-secondary hover:text-ink-primary',
              )}
            >
              历史会议
            </button>
            <button
              type="button"
              data-testid="history-sidebar-mode-actions"
              aria-pressed={viewMode === 'all_actions'}
              onClick={() => setViewMode('all_actions')}
              className={cn(
                'flex flex-1 items-center justify-center gap-1 rounded-[6px] py-1 font-medium transition-colors',
                viewMode === 'all_actions'
                  ? 'bg-surface font-semibold text-brand shadow-sm dark:text-brand-hover'
                  : 'text-ink-secondary hover:text-ink-primary',
              )}
            >
              <CheckSquare className="h-3 w-3" />
              <span>跨会待办</span>
            </button>
            {ReviewWorkspace && (
              <button
                type="button"
                data-testid="history-sidebar-mode-review"
                disabled={editingSummary}
                title={editingSummary ? '请先保存或取消纪要编辑' : '本地需求评审'}
                aria-pressed={reviewing}
                onClick={() => setViewMode('review')}
                className={cn(
                  'flex-1 rounded-[6px] py-1 font-medium transition-colors',
                  reviewing
                    ? 'bg-surface font-semibold text-brand shadow-sm dark:text-brand-hover'
                    : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                需求评审
              </button>
            )}
          </div>
          <form
            onSubmit={(e) => void handleRunSearch(e)}
            className="my-[14px]"
          >
            <div className="relative flex h-[36px] items-center rounded-[10px] border border-hairline bg-surface px-2 transition-colors focus-within:border-brand focus-within:bg-surface">
              <input
                type="text"
                data-testid="history-search-input"
                value={searchQuery}
                onChange={(e) => {
                  const nextValue = e.target.value;
                  cancelHitLookup();
                  setSearchQuery(nextValue);
                  if (nextValue === '' && searchSubmittedQuery !== null) {
                    handleClearSearch();
                  }
                }}
                placeholder="搜索转写或人话解释"
                aria-label="搜索转写或人话解释"
                className="min-w-0 flex-1 bg-transparent text-[13px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
              />
              {!searchQuery && searchSubmittedQuery === null && (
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
                <TooltipContent side="bottom">刷新会议列表 · 共 {totalMeetings} 场</TooltipContent>
              </Tooltip>
              )}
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
                className="order-first mr-2 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[6px] text-ink-muted transition-colors hover:bg-subtle hover:text-brand"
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

              {hitStatus === 'loading' && (
                <p role="status" className="px-3 py-2 text-xs text-ink-muted">正在定位历史会议…</p>
              )}
              {hitStatus === 'failed' && (
                <p role="alert" className="px-3 py-2 text-xs text-status-danger">
                  无法核对该场会议，请刷新列表后重新搜索。
                </p>
              )}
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
                      disabled={!apiClient || searching}
                      onClick={() => void handleClickSearchHit(hit)}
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
              className="min-h-0 flex-1 overflow-y-auto"
            >
              {loadingList && meetings.length === 0 ? (
                <HistoryListSkeleton rows={4} label="正在加载历史会议…" />
              ) : meetings.length === 0 ? (
                <div className="px-3 py-10 text-center text-xs leading-relaxed text-ink-muted">
                  暂无历史会议记录。
                </div>
              ) : (
                <div className="space-y-3">
                  {dateGroups.map((group) => (
                    <div
                      key={group.key}
                      data-testid={`history-date-group-${group.key}`}
                    >
                      <div className="sr-only">
                        <span>{group.label}</span>
                        <span className="tabular-nums-strict">{group.items.length}</span>
                      </div>

                      <div className="mt-1 space-y-1">
                        {group.items.map((item) => {
                          const selected = item.id === selectedMeetingId && viewMode !== 'all_actions';

                          return (
                            <div
                              key={item.id}
                              data-testid={`history-meeting-item-${item.id}`}
                              className={cn(
                                'group relative flex items-start gap-1 rounded-xl px-3 py-4 transition-colors',
                                selected
                                  ? 'bg-brand-soft'
                                  : 'bg-surface hover:bg-subtle',
                              )}
                            >
                              <button
                                type="button"
                                aria-pressed={selected}
                                onClick={() => {
                                  if (viewMode === 'all_actions') setViewMode('meetings');
                                  setExternalMeetingMeta(null);
                                  setSelectedMeetingId(item.id);
                                  setHighlightedUtteranceId(null);
                                  setHighlightedSegmentId(null);
                                }}
                                title={item.has_summary ? '已有纪要' : undefined}
                                className="min-w-0 flex-1 rounded-lg text-left focus-visible:ring-2 focus-visible:ring-brand/40"
                              >
                                <div className="flex flex-wrap items-center gap-1.5">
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

                                <div className="mt-2 flex flex-wrap items-center justify-between gap-1">
                                  <div className="tabular-nums-strict flex min-w-0 flex-wrap items-center gap-x-1.5 text-xs leading-[16px] text-ink-muted">
                                    <CalendarDays size={14} />
                                    <span>
                                      {group.label} {formatCompactRowTime(item.started_at, group.key)}
                                    </span>
                                    <Clock size={14} />
                                    <span>
                                      {(item.duration_s ?? 0) >= 60
                                        ? `${Math.max(1, Math.round((item.duration_s ?? 0) / 60))} 分钟`
                                        : `${Math.max(0, Math.round(item.duration_s ?? 0))} 秒`}
                                    </span>
                                    <span className="sr-only">{item.speaker_count} 人</span>
                                  </div>

                                  {item.has_summary ? (
                                    <span
                                      data-testid={`summary-badge-${item.id}`}
                                      className="sr-only text-xs text-status-success"
                                    >
                                      已有纪要
                                    </span>
                                  ) : null}
                                </div>
                              </button>

                              <ChevronRight size={15} className={cn("absolute right-4 top-5 pointer-events-none group-hover:opacity-0 group-focus-within:opacity-0", selected ? 'text-brand' : 'text-ink-muted')} />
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
        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-transparent">
          {viewMode === 'all_actions' ? (
            <CrossMeetingActionItemsView
              apiClient={apiClient}
              onJumpToMeetingUtterance={handleJumpToMeetingUtterance}
            />
          ) : !apiClient ? (
            <div className="p-4">
              <div className="flex w-full items-center gap-2.5 rounded-[14px] border border-hairline bg-surface px-4 py-3 text-xs text-ink-secondary">
                <ServerOff className="h-4 w-4 shrink-0 text-ink-muted" />
                <span>
                  本地服务尚未就绪，历史会议列表与纪要导出将在引擎启动后自动启用。
                </span>
              </div>
            </div>
          ) : reviewing && ReviewWorkspace ? (
            <Suspense fallback={<div role="status" className="p-6 text-sm text-ink-secondary">正在加载本地评审…</div>}>
              <ReviewWorkspace
                api={apiClient}
                meetings={meetings}
                total={totalMeetings}
                selectedId={selectedMeetingId}
                onSelect={meeting => {
                  setExternalMeetingMeta(meeting?.offset ? meeting : null);
                  setSelectedMeetingId(meeting?.id ?? null);
                  setHighlightedUtteranceId(null);
                  setHighlightedSegmentId(null);
                }}
                onJump={handleJumpToMeetingUtterance}
              />
            </Suspense>
          ) : !selectedMeeting ? (
            <div className="flex flex-1 flex-col items-center justify-center rounded-2xl border border-hairline bg-surface p-8">
              <Ling pose="listen" size={116} />
              <EmptyState className="py-4"
                title={totalMeetings ? '选择一场历史会议' : '还没有历史会议'}
                description="会议结束后，可以在这里查阅转写、解释、追问和纪要。"
              />
            </div>
          ) : (
            <>
              <header className="ling-history-hero" data-testid="history-hero-card">
                <div className="min-w-0 flex-1">
                    <div className="mb-2 text-xs">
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
                      ) : selectedMeeting.source_mode === 'live' ? (
                        <Badge variant="success" size="sm" shape="pill">
                          实时采集
                        </Badge>
                      ) : (
                        <span>来源未知</span>
                      )}
                    </div>
                    <h1
                      data-testid="history-selected-title"
                      title={selectedMeeting.title || selectedMeeting.id}
                      className="truncate text-[23px] font-bold leading-[30px] tracking-tight text-ink-primary"
                    >
                      {selectedMeeting.title || selectedMeeting.id}
                    </h1>
                    <div className="ling-history-meta">
                      <span><CalendarDays size={15} />{formatIsoTime(selectedMeeting.started_at)}</span>
                      {selectedMeeting.duration_s != null && (
                        <span><Clock size={15} />时长 {formatDurationMs(selectedMeeting.duration_s * 1000)}</span>
                      )}
                      {selectedMeeting.speaker_count != null && (
                        <span><Users size={15} />{selectedMeeting.speaker_count} 位说话人</span>
                      )}

                    </div>
                  </div>

                <Ling pose={generatingSummary ? 'note' : summary ? 'finish' : 'study'} size={120} className="ling-history-owl" />
                <div className="ling-history-output">
                    {summary ? (
                      <>
                        <button
                          type="button"
                          data-testid="history-deposit-kb-btn"
                          disabled={depositBusy}
                          aria-busy={depositBusy || undefined}
                          onClick={() => void handleDepositToKb()}
                          className="ling-deposit inline-flex h-7 items-center gap-1.5 rounded-lg px-2 text-[13px] font-medium text-brand hover:bg-surface disabled:opacity-50"
                        >
                          <Sparkles className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                          <span>沉淀到知识库</span>
                        </button>

                        <button
                          type="button"
                          data-testid="history-export-summary-btn"
                          disabled={!apiClient || exportingSummary}
                          onClick={() => void handleExportSummary()}
                          className="ling-action inline-flex h-9 items-center gap-2 rounded-[10px] bg-brand px-4 text-[13px] font-semibold text-white shadow-soft transition-colors hover:bg-brand-hover disabled:opacity-50"
                        >
                          {exportingSummary ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Download className="h-3.5 w-3.5" />
                          )}
                          <span>导出 Markdown</span>
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        data-testid="history-header-generate-btn"
                        disabled={!apiClient || generatingSummary}
                        onClick={() => void handleGenerateSummary(false)}
                        className="ling-action inline-flex h-9 items-center gap-2 rounded-[10px] bg-brand px-4 text-[13px] font-semibold text-white shadow-soft transition-colors hover:bg-brand-hover disabled:opacity-50"
                      >
                        {generatingSummary ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5" />
                        )}
                        <span>{generatingSummary ? '生成中…' : '生成纪要'}</span>
                      </button>
                    )}
                    {exportMenu}
                </div>
              </header>
              <div className="ling-history-paper">
                <div className="ling-history-nav">
                  <div className="ling-history-tabs" role="tablist" aria-label="历史会议详情页签">
                    {([
                      ['summary', '会议纪要', FileText, undefined],
                      ['explain', '人话解释', Sparkles, segments.length],
                      ['transcript', '完整转写', Radio, utterances.length],
                      ['qa', '追问记录', MessageSquare, qas.length],
                      ['actions', '行动项', CheckSquare, actionItems.length],
                    ] as const).map(([id, label, Icon, count]) => (
                      <button
                        key={id}
                        type="button"
                        role="tab"
                        title={count == null ? label : label + ' (' + count + ')'}
                        aria-selected={activeTab === id}
                        data-testid={'history-tab-' + id}
                        onClick={() => setActiveTab(id)}
                      >
                        <Icon size={16} aria-hidden="true" />
                        <span>{label}{count !== undefined && <span className="sr-only">{' (' + count + ')'}</span>}</span>
                      </button>
                    ))}
                  </div>
                  <div className="ling-history-commands">
                    <Button variant="ghost" size="icon-sm" data-testid="history-header-delete-btn"
                      title="删除此会议" aria-label="删除此会议"
                      onClick={() => setConfirmDeleteMeeting(selectedMeeting)}
                      className="text-ink-muted hover:text-status-danger">
                      <Trash2 size={16} />
                    </Button>
                  </div>
                </div>
              <div className="ling-history-scroll">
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
                        generatingSummary ? (
                          <HistoryDetailPaperSkeleton
                            label="正在生成结构化纪要…"
                            bannerText={`后台正在生成 ${getSummaryTemplateOption(selectedTemplateId)?.sectionCount ?? 7} 段「${getSummaryTemplateLabel(selectedTemplateId)}」纪要，完成后自动刷新`}
                            bannerAction={
                              <Button
                                variant="secondary"
                                size="xs"
                                data-testid="history-generate-summary-btn"
                                aria-busy="true"
                                disabled
                              >
                                <Loader2 className="h-3 w-3 animate-spin" />
                                <span>正在生成纪要…</span>
                              </Button>
                            }
                          />
                        ) : (
                          <EmptyState
                            icon={
                              <FileText className="h-5 w-5 text-brand dark:text-brand-hover" />
                            }
                            title="该会议尚未生成会议纪要"
                            description="选择适合本场会议的结构，再生成第一版纪要。"
                            action={
                              <div className="space-y-3">
                                <div className="flex flex-wrap items-center justify-center gap-2">
                                  <select
                                    aria-label="选择纪要模板"
                                    data-testid="history-summary-template-select"
                                    value={selectedTemplateId}
                                    onChange={(e) =>
                                      setSelectedTemplateId(e.target.value as SummaryTemplateId)
                                    }
                                    className="h-9 rounded-md border border-hairline bg-surface px-2.5 text-xs text-ink-primary"
                                  >
                                    {SUMMARY_TEMPLATE_OPTIONS.map((opt) => (
                                      <option key={opt.id} value={opt.id}>
                                        {opt.label}（{opt.sectionCount} 节）
                                      </option>
                                    ))}
                                  </select>
                                  <Button
                                    variant="primary"
                                    size="md"
                                    data-testid="history-generate-summary-btn"
                                    disabled={!apiClient}
                                    onClick={() => void handleGenerateSummary(false)}
                                  >
                                    <Sparkles className="h-4 w-4" />
                                    <span>一键生成会议纪要</span>
                                  </Button>
                                </div>
                                <div className="max-w-lg rounded-xl bg-subtle px-4 py-3 text-xs leading-6 text-ink-secondary">
                                  <strong>{getSummaryTemplateOption(selectedTemplateId)?.description}</strong>
                                  <p>{getSummaryTemplateOption(selectedTemplateId)?.headings.join('、')}</p>
                                </div>
                              </div>
                            }
                          />
                        )
                      ) : (
                          <div className="space-y-3">
                            {summaryConflict ? (
                              <div
                                role="alert"
                                data-testid="history-summary-conflict-banner"
                                className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-status-warning/40 bg-status-warning/10 px-4 py-2 text-xs text-amber-800 dark:text-amber-200"
                              >
                                <span>{summaryConflict}</span>
                                <Button
                                  variant="secondary"
                                  size="xs"
                                  data-testid="history-summary-reload-btn"
                                  onClick={() => void reloadCurrentSummary()}
                                >
                                  <RefreshCw className="h-3 w-3" />
                                  <span>重新加载最新版本</span>
                                </Button>
                              </div>
                            ) : null}

                            <div className="ling-summary-strip flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2 text-xs">
                                {!editingSummary ? (
                                  <select
                                    aria-label="切换纪要模板"
                                    data-testid="history-summary-template-select"
                                    value={selectedTemplateId}
                                    onChange={(e) => {
                                      const nextTpl = e.target.value as SummaryTemplateId;
                                      setSelectedTemplateId(nextTpl);
                                      if (nextTpl !== summary.template_id) {
                                        void handleGenerateSummary(true, { templateId: nextTpl });
                                      }
                                    }}
                                    className="h-9 rounded-[10px] border border-hairline bg-surface px-3 text-[13px] text-ink-primary"
                                  >
                                    {SUMMARY_TEMPLATE_OPTIONS.map((opt) => (
                                      <option key={opt.id} value={opt.id}>
                                        {opt.label} · {opt.sectionCount} 节
                                      </option>
                                    ))}
                                  </select>
                                ) : null}

                                <Badge
                                  variant="default"
                                  size="sm"
                                  shape="pill"
                                  className={editingSummary ? undefined : "sr-only"}
                                  data-testid="summary-template-badge"
                                >
                                  {getSummaryTemplateLabel(summary.template_id)}
                                </Badge>
                                {editingSummary && (
                                  <strong>编辑 Markdown{summaryDraft !== summary.content_md ? ' · 有未保存的修改' : ''}</strong>
                                )}
                                {typeof summary.revision === 'number' && <span
                                  data-testid="summary-revision-badge"
                                  className="tabular-nums-strict font-mono text-[11px] text-ink-muted"
                                >
                                  v{summary.revision}
                                </span>}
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
                                  <span className={editingSummary ? undefined : 'ling-summary-model'}>{summary.provider}/{summary.model} · </span>更新于{' '}
                                  {formatIsoTime(summary.updated_at)}
                                </span>
                              </div>

                              <div className="flex items-center gap-2">
                                <div className="ling-history-commands">
                    {activeTab === 'summary' && summary ? (
                      <>
                        <button
                          type="button"
                          data-testid="history-copy-summary-btn"
                          title="复制 Markdown"
                          aria-label={copiedSummary ? '已复制 Markdown' : '复制 Markdown'}
                          onClick={() => void handleCopySummary()}
                          className="inline-flex h-[30px] items-center gap-1 rounded-full border border-[#E2E9F5] bg-surface px-[10px] text-[11.5px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary dark:border-hairline"
                        >
                          {copiedSummary ? (
                            <>
                              <Check className="h-3 w-3 text-status-success" />
                              <span className="sr-only">已复制</span>
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              <span className="sr-only">复制 Markdown</span>
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          data-testid="history-regenerate-summary-btn"
                          title="重新生成纪要"
                          disabled={!apiClient || generatingSummary}
                          onClick={() => void handleGenerateSummary(true)}
                          className="inline-flex h-[30px] items-center gap-1 rounded-full border border-[#E2E9F5] bg-surface px-[10px] text-[11.5px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50 dark:border-hairline"
                        >
                          <RefreshCw
                            className={cn(
                              'h-3 w-3',
                              generatingSummary && 'animate-spin',
                            )}
                          />
                          <span>{generatingSummary ? '重生成中…' : '重新生成'}</span>
                        </button>

                        {!editingSummary ? (
                          <button
                            type="button"
                            data-testid="edit-summary-btn"
                            title="编辑纪要"
                            onClick={() => {
                              setSummaryDraft(summary.content_md);
                              setEditingSummary(true);
                            }}
                            className="inline-flex h-[30px] items-center gap-1 rounded-full border border-[#E2E9F5] bg-surface px-[10px] text-[11.5px] font-medium text-ink-secondary transition-colors hover:bg-brand-soft hover:text-brand dark:border-hairline dark:hover:text-brand-hover"
                          >
                            <Edit3 className="h-3 w-3" />
                            <span>编辑</span>
                            <span className="sr-only">纪要</span>
                          </button>
                        ) : null}
                      </>
                    ) : null}

                                </div>
                                {editingSummary ? (
                                  <div className="flex items-center gap-2">
                                    <Button
                                      variant="secondary"
                                      size="xs"
                                      data-testid="cancel-edit-summary-btn"
                                      disabled={savingSummary}
                                      onClick={() => {
                                        setEditingSummary(false);
                                        setSummaryDraft(summary.content_md);
                                        setSummaryConflict(null);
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
                                  </div>
                                ) : null}
                              </div>
                            </div>

                            {editingSummary ? (
                              <div className="bg-surface">
                                <textarea
                                  data-testid="history-summary-editor"
                                  aria-label="纪要 Markdown 正文"
                                  value={summaryDraft}
                                  onChange={(e) => setSummaryDraft(e.target.value)}
                                  rows={20}
                                  className="w-full rounded-[10px] border border-border-soft bg-canvas p-4 font-mono text-sm leading-relaxed text-ink-primary focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
                                />
                              </div>
                            ) : (
                              <SummaryReader
                                key={summary.revision}
                                summary={summary}
                                onShowTranscript={() => setActiveTab('transcript')}
                              />
                            )}
                          </div>
                      )}
                    </div>
                  ) : activeTab === 'explain' ? (
                    /* Tab 2: 人话解释 (Granola typography — zero raw emojis) */
                    <div data-testid="history-explain-panel" className="space-y-6">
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
                          const exp = seg.status === 'done' ? seg.explanation : null;
                          return (
                            <article
                              key={seg.segment_id}
                              data-testid={`history-segment-${seg.segment_id}`}
                              data-highlighted={isHighlighted ? 'true' : 'false'}
                              className={cn(
                                'transition-colors',
                                isHighlighted
                                  ? 'rounded-xl border border-brand bg-callout/50 p-4 ring-1 ring-brand/30'
                                  : 'bg-surface pb-4',
                              )}
                            >
                              <div className="mb-6 flex flex-wrap items-center gap-2 border-b border-hairline py-[18px] text-sm">
                                <div className="flex items-center gap-[8px]">
                                  <AudioLines size={16} />
                                  <span className="tabular-nums-strict font-semibold text-ink-primary">
                                    <span className="sr-only">第 {seg.seq_num} 段 · </span>
                                    {timelineTime(seg.start_ms)} – {timelineTime(seg.end_ms)}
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

                              <div className="ling-archive-text space-y-6">
                                <div>
                                  <div className="text-base font-semibold text-ink-primary">
                                    通俗讲了啥
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.talk || '（暂无）'}
                                    className="mt-1.5 text-sm leading-[1.8]"
                                  />
                                </div>
                                <div>
                                  <div className="text-base font-semibold text-ink-primary">
                                    底层逻辑
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.logic || '（暂无）'}
                                    className="mt-1.5 text-sm leading-[1.8]"
                                  />
                                </div>
                                <div>
                                  <div className="text-base font-semibold text-ink-primary">
                                    和以往需求的关系
                                  </div>
                                  <div className="mt-1.5">
                                    <MarkdownChunkRenderer
                                      content={
                                        seg.status === 'failed'
                                          ? safeRagMessage(seg.explanation?.error_message) || '生成失败'
                                          : exp?.verbosity === 'concise'
                                            ? '简洁模式未生成历史关系'
                                            : exp?.sections.relation || '（暂无历史关系）'
                                      }
                                      className="text-sm leading-[1.8]"
                                    />
                                    {exp ? (
                                      <CitationList
                                        citations={exp.citations}
                                        text={exp.verbosity === 'concise' ? '' : exp.sections.relation}
                                        testIdPrefix={`history-citation-${seg.segment_id}`}
                                        onSelect={showSource}
                                      />
                                    ) : null}
                                  </div>
                                </div>
                                <div>
                                  <div className="text-base font-semibold text-ink-primary">
                                    建议追问
                                  </div>
                                  <MarkdownChunkRenderer
                                    content={exp?.sections.questions || '（暂无）'}
                                    className="mt-1.5 text-sm leading-[1.8]"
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
                    <div data-testid="history-transcript-panel">
                      <div className="flex items-center gap-3 border-b border-hairline pb-[18px] pt-1">
                        <h3 className="text-base font-semibold">转写原文</h3>
                        <span className="text-xs text-ink-muted">{utterances.length} 句</span>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <button type="button" disabled={!apiClient || exportBusy || !utterances.length}
                              className="ml-auto inline-flex items-center gap-2 text-[13px] text-brand disabled:opacity-50">
                              导出转写 <Download size={15} />
                            </button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-[270px]">{transcriptFormats}</DropdownMenuContent>
                        </DropdownMenu>
                        {highlightedUtteranceId && !searchSubmittedQuery && (
                          <button type="button" className="text-[13px] text-brand" onClick={() => setActiveTab('actions')}>
                            返回行动项 →
                          </button>
                        )}
                      </div>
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
                                'transition-colors',
                                isHighlighted
                                  ? 'rounded-xl bg-brand-soft p-4'
                                  : 'border-b border-hairline bg-surface py-[18px] last:border-0',
                              )}
                            >
                              <div className="flex flex-wrap items-baseline gap-2 text-sm">
                                <strong className="inline-flex items-center gap-1.5 font-semibold">
                                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: u.speaker_color || '#3370FF' }} />
                                  {u.speaker_name}
                                </strong>
                                <span className="tabular-nums-strict text-xs text-ink-muted">
                                  {timelineTime(u.start_ms)}
                                </span>
                                {isHighlighted && <Badge variant="brand">{searchSubmittedQuery ? '搜索命中' : '关联原句'}</Badge>}
                                <span className="ml-auto text-[11px] text-ink-muted">
                                  {u.channel === 'mic' ? '我 · 麦克风' : '他人 · 扬声器'}
                                </span>
                              </div>
                              <p className="mt-[5px] whitespace-pre-wrap text-sm leading-[1.8] text-ink-secondary">
                                {u.text}
                              </p>
                            </article>
                          );
                        })
                      )}
                    </div>
                  ) : activeTab === 'actions' ? (
                    /* Tab 5: 结构化行动项（Wave 22） */
                    <MeetingActionItemsPanel
                      apiClient={apiClient}
                      meetingId={selectedMeeting.id}
                      meetingTitle={selectedMeeting.title || selectedMeeting.id}
                      sourceMode={selectedMeeting.source_mode}
                      actionRevision={actionRevision}
                      items={actionItems}
                      utterances={utterances}
                      summary={summary}
                      hasUnsavedSummaryDraft={
                        Boolean(summary) && editingSummary && summaryDraft !== summary?.content_md
                      }
                      targetModelLabel={activeTargetModelLabel}
                      loading={loadingActionItems}
                      onRefresh={refreshActionItems}
                      onJumpToUtterance={(mid, uid) =>
                        handleJumpToMeetingUtterance(mid, uid)
                      }
                      onCopyText={writeTextToClipboard}
                    />
                  ) : (
                    /* Tab 4: 追问记录 */
                    <div data-testid="history-qa-panel" className="ling-archive-text space-y-3">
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
                            className="pt-[26px] text-sm leading-[1.8]"
                          >
                            <p className="mb-6 ml-auto w-fit max-w-full rounded-[15px] rounded-tr-[4px] bg-brand-soft px-4 py-[14px] text-ink-primary">
                              {qa.question}
                            </p>
                            <div className="flex flex-wrap items-center gap-2">
                              <Ling pose={qa.provider === 'local_rule' ? 'study' : 'listen'} size={42} />
                              <strong>小聆</strong>
                              {qa.provider === 'local_rule' ? <Badge variant="brand" size="sm" shape="pill">本地提示</Badge> : null}
                              {!qa.is_mock && qa.provider !== 'local_rule' && qa.status === 'done' && (
                                <Badge variant="default" size="sm" shape="pill" title={[qa.provider, qa.model].filter(Boolean).join(' · ')}>历史回答</Badge>
                              )}
                              {qa.is_mock ? (
                                <MockModeBadge compact label="模拟回答" />
                              ) : null}
                            </div>
                            {qa.selected_text ? (
                              <div className="mt-2 rounded-lg border border-status-warning/25 bg-status-warning/10 px-3 py-1.5 text-[11px] text-amber-800 dark:text-amber-200">
                                引用片段：「{qa.selected_text}」
                              </div>
                            ) : null}
                            <div>
                              {qa.status === 'failed' ? (
                                <span role="alert" className="text-status-danger">{safeRagMessage(qa.error_message) || '追问生成失败'}</span>
                              ) : qa.status === 'done' ? (
                                <>
                                  <MarkdownChunkRenderer content={qa.answer_md || '（无回答内容）'} className="max-w-[700px] text-sm leading-[1.8]" />
                                  <CitationList
                                    citations={qa.citations}
                                    text={qa.answer_md}
                                    testIdPrefix={`history-qa-citation-${qa.ask_id}`}
                                    onSelect={showSource}
                                  />
                                  {qa.citations.length > 0 && (
                                    <p className="mt-3 text-xs text-ink-muted">历史引用保留原回答里的编号。检索候选未被引用，不能据此确认结论。</p>
                                  )}
                                </>
                              ) : <span>尚无最终回答</span>}
                            </div>
                          </article>
                        ))
                      )}
                    </div>
                  )}
                </div>
              </div>
              </div>
            </>
          )}
        </section>

        {source && (
          <DocumentPreviewDrawer
            open
            loading={!preview}
            data={preview?.data ?? null}
            error={preview?.error ?? null}
            highlightChunkId={source.chunk_id}
            onClose={() => setSelection(null)}
          />
        )}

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
                删除「{confirmDeleteMeeting?.title || confirmDeleteMeeting?.id}」后，关联的全部语音转写、人话解释、追问记录、会议纪要、行动项与用量记录将被永久移除，且无法恢复。
                {memoryBuild && '若本机保存过以此会议为依据的决定，相关版本、后续修订和回执也会一并清除，旧版本不会恢复生效。'}
              </DialogDescription>
            </DialogHeader>
            {confirmDeleteMeeting?.error && !deletingId && (
              <p role="alert" className="text-sm text-status-danger">{confirmDeleteMeeting.error}</p>
            )}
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

        {/* M21-FE-005 A: 沉淀失败后的手动选择 Dialog */}
        <Dialog
          open={Boolean(depositFailure)}
          onOpenChange={(open) => {
            if (!open) {
              setDepositFailure(null);
            }
          }}
        >
          <DialogContent data-testid="history-deposit-failure-dialog" className="max-w-md">
            <DialogHeader>
              <DialogTitle>
                {depositFailure?.stage === 'copy' ? '纪要未复制到剪贴板' : '沉淀到知识库失败'}
              </DialogTitle>
              <DialogDescription className="text-xs leading-relaxed">
                {depositFailure?.stage === 'copy'
                  ? depositFailure.message
                  : `上传到知识库「${depositFailure?.kbName ?? ''}」未成功：${depositFailure?.message ?? ''}`}
              </DialogDescription>
            </DialogHeader>
            {depositFailure?.stage === 'copy' ? (
              <textarea
                data-testid="history-deposit-manual-text"
                aria-label="纪要 Markdown 正文"
                readOnly
                value={depositFailure.snapshot.contentMd}
                rows={8}
                className="w-full rounded-[10px] border border-border-soft bg-canvas p-3 font-mono text-xs leading-relaxed text-ink-primary"
              />
            ) : (
              <p className="text-xs leading-relaxed text-ink-secondary">
                你可以重试上传，或复制 Markdown 到剪贴板后到知识库页面手动导入。
              </p>
            )}
            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                data-testid="history-deposit-cancel-btn"
                onClick={() => setDepositFailure(null)}
              >
                取消
              </Button>
              <Button
                variant="subtle"
                size="sm"
                data-testid="history-deposit-copy-btn"
                onClick={() => {
                  if (depositFailure) {
                    void handleDepositCopyFallback(depositFailure.snapshot);
                  }
                }}
              >
                复制 Markdown 手动导入
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-testid="history-deposit-retry-btn"
                disabled={depositBusy}
                onClick={() => void handleDepositRetry()}
              >
                重试上传
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {/* M21-FE-005 B (CCR-021): 多启用知识库时选择目标库 */}
        <Dialog
          open={Boolean(depositTargetPrompt)}
          onOpenChange={(open) => {
            if (!open) {
              setDepositTargetPrompt(null);
            }
          }}
        >
          <DialogContent data-testid="history-deposit-target-kb-dialog" className="max-w-md">
            <DialogHeader>
              <DialogTitle>选择沉淀目标知识库</DialogTitle>
              <DialogDescription className="text-xs leading-relaxed">
                当前有多个已启用的知识库，请选择要将纪要「{depositTargetPrompt?.snapshot.filename ?? ''}」保存到的目标库。同名文档会先弹窗确认，不会静默覆盖。
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-2 py-1" role="radiogroup" aria-label="目标知识库">
              {depositTargetPrompt?.enabledKbs.map((kb) => {
                const selected = kb.id === depositTargetPrompt.selectedKbId;
                return (
                  <label
                    key={kb.id}
                    data-testid={`history-deposit-target-option-${kb.id}`}
                    className={cn(
                      'flex cursor-pointer items-center justify-between rounded-[10px] border px-3 py-2 text-sm transition-colors',
                      selected
                        ? 'border-brand bg-brand-soft/60 text-ink-primary'
                        : 'border-border-soft bg-surface text-ink-secondary hover:border-brand/40',
                    )}
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="deposit-target-kb"
                        checked={selected}
                        onChange={() =>
                          setDepositTargetPrompt((prev) =>
                            prev ? { ...prev, selectedKbId: kb.id } : null,
                          )
                        }
                      />
                      <span className="font-medium text-ink-primary">{kb.name}</span>
                    </span>
                    <span className="text-xs text-ink-muted">{kb.doc_count} 篇文档</span>
                  </label>
                );
              })}
            </div>
            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                data-testid="history-deposit-target-cancel-btn"
                onClick={() => setDepositTargetPrompt(null)}
              >
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-testid="history-deposit-target-confirm-btn"
                onClick={() => void handleConfirmDepositTargetKb()}
              >
                确认沉淀
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>

        {/* M21-FE-005 B (CCR-021): 同名文档冲突确认（覆盖 / 另存新版本 / 取消） */}
        <UploadConflictModal
          conflict={depositConflict?.conflict ?? null}
          busy={Boolean(
            depositConflict && depositBusyIds[depositConflict.snapshot.meetingId],
          )}
          onResolve={(choice) => void handleResolveDepositConflict(choice)}
        />

        {/* Wave 22 (CCR-024 G1-07): 模板切换 / 重新生成覆盖确认（含脏草稿保护） */}
        <Dialog
          open={overwritePrompt !== null}
          onOpenChange={(open) => {
            if (!open) {
              if (summary && SUMMARY_TEMPLATE_OPTIONS.some((o) => o.id === summary.template_id)) {
                setSelectedTemplateId(summary.template_id as SummaryTemplateId);
              }
              setOverwritePrompt(null);
            }
          }}
        >
          <DialogContent data-testid="summary-overwrite-dialog" className="max-w-md">
            <DialogHeader>
              <DialogTitle>确认重新生成并覆盖纪要</DialogTitle>
              <DialogDescription className="text-xs leading-relaxed">
                将按模板「
                {getSummaryTemplateLabel(overwritePrompt?.targetTemplateId)}
                」重新生成并覆盖当前纪要（版本 v{overwritePrompt?.expectedRevision ?? 1}），旧版本不会自动保留历史副本。
              </DialogDescription>
            </DialogHeader>
            {overwritePrompt?.hasDirtyDraft ? (
              <div
                role="alert"
                data-testid="summary-dirty-draft-warning"
                className="rounded-lg border border-status-warning/40 bg-status-warning/10 p-2.5 text-xs text-amber-800 dark:text-amber-200"
              >
                当前编辑器存在未保存的人工修改草稿。继续覆盖将丢弃该草稿；如需保留请先取消并保存修改。
              </div>
            ) : null}
            <label className="flex items-center gap-2 text-xs text-ink-primary cursor-pointer">
              <input
                type="checkbox"
                data-testid="summary-confirm-overwrite-checkbox"
                checked={confirmOverwriteChecked}
                onChange={(e) => setConfirmOverwriteChecked(e.target.checked)}
              />
              我已了解覆盖风险，确认重新生成纪要
            </label>
            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  if (summary && SUMMARY_TEMPLATE_OPTIONS.some((o) => o.id === summary.template_id)) {
                    setSelectedTemplateId(summary.template_id as SummaryTemplateId);
                  }
                  setOverwritePrompt(null);
                }}
              >
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-testid="summary-confirm-overwrite-btn"
                disabled={!confirmOverwriteChecked || generatingSummary}
                onClick={() => {
                  if (!overwritePrompt || overwritePrompt.meetingId !== selectedMeetingId) {
                    setOverwritePrompt(null);
                    return;
                  }
                  void handleGenerateSummary(true, {
                    templateId: overwritePrompt.targetTemplateId,
                    expectedRevision: overwritePrompt.expectedRevision,
                    confirmOverwrite: true,
                  });
                }}
              >
                确认覆盖生成
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
        </div>
      </div>
    </TooltipProvider>
  );
}
