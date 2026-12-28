import { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ClipboardCopy,
  Download,
  Edit3,
  ExternalLink,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { Ling } from '../Ling';
import { toast } from 'sonner';
import type { LocalCoreApiClient } from '../../services/apiClient';
import { ApiClientError } from '../../services/apiClient';
import type {
  ActionItemPriority,
  ActionItemRecord,
  ActionItemReplaceMode,
  ActionItemStatus,
  ActionItemsExportFormat,
  MeetingSummaryDocument,
  MeetingUtterance,
} from '../../types/contract';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  cn,
} from '../ui';
import {
  ACTION_ITEMS_MAX_WINDOWS,
  buildBriefReportMarkdown,
  estimateActionExtractWindowCount,
  evidenceStatusLabel,
  formatActionItemSourceLabel,
  formatConflictReasonMessage,
  generateRequestId,
  triggerBlobDownload,
} from './summaryHelpers';

export interface MeetingActionItemsPanelProps {
  apiClient: LocalCoreApiClient | null;
  meetingId: string;
  meetingTitle: string;
  sourceMode: string;
  actionRevision: number;
  items: ActionItemRecord[];
  utterances: MeetingUtterance[];
  summary: MeetingSummaryDocument | null;
  hasUnsavedSummaryDraft: boolean;
  targetModelLabel: string;
  loading: boolean;
  onRefresh: () => Promise<void>;
  onJumpToUtterance: (meetingId: string, utteranceId: string) => void;
  onCopyText: (text: string) => Promise<
    { ok: true } | { ok: false; reason: 'unavailable' | 'denied' | 'error'; message: string }
  >;
}

const PRIORITY_LABELS: Record<ActionItemPriority, string> = {
  high: '高优先级',
  medium: '中优先级',
  low: '低优先级',
};

const STATUS_LABELS: Record<ActionItemStatus, string> = {
  open: '未完成',
  done: '已完成',
  cancelled: '已取消',
};

export function MeetingActionItemsPanel({
  apiClient,
  meetingId,
  meetingTitle,
  sourceMode,
  actionRevision,
  items,
  utterances,
  summary,
  hasUnsavedSummaryDraft,
  targetModelLabel,
  loading,
  onRefresh,
  onJumpToUtterance,
  onCopyText,
}: MeetingActionItemsPanelProps) {
  const [extractDialogOpen, setExtractDialogOpen] = useState(false);
  const [extractSnapshotRev, setExtractSnapshotRev] = useState(0);
  const [extractSnapshotCount, setExtractSnapshotCount] = useState(0);
  const [replaceMode, setReplaceMode] = useState<ActionItemReplaceMode>('keep_edited');
  const [confirmReplaceChecked, setConfirmReplaceChecked] = useState(false);
  const [extracting, setExtracting] = useState(false);

  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [createTitle, setCreateTitle] = useState('');
  const [createOwner, setCreateOwner] = useState('');
  const [createDue, setCreateDue] = useState('');
  const [createPriority, setCreatePriority] = useState<ActionItemPriority>('medium');
  const [createSourceUttId, setCreateSourceUttId] = useState('');
  const [creating, setCreating] = useState(false);

  const [editingItem, setEditingItem] = useState<ActionItemRecord | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editOwner, setEditOwner] = useState('');
  const [editDue, setEditDue] = useState('');
  const [editPriority, setEditPriority] = useState<ActionItemPriority>('medium');
  const [editStatus, setEditStatus] = useState<ActionItemStatus>('open');
  const [savingEdit, setSavingEdit] = useState(false);

  const [deletingItem, setDeletingItem] = useState<ActionItemRecord | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [exportingFormat, setExportingFormat] = useState<ActionItemsExportFormat | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const activeMeetingIdRef = useRef(meetingId);
  activeMeetingIdRef.current = meetingId;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Reset open dialogs, error banners, and transient flags when switching meetings (H-3).
  useEffect(() => {
    setExtractDialogOpen(false);
    setConfirmReplaceChecked(false);
    setCreateDialogOpen(false);
    setEditingItem(null);
    setDeletingItem(null);
    setPanelError(null);
    setExtracting(false);
    setCreating(false);
    setSavingEdit(false);
    setDeleting(false);
    setExportingFormat(null);
  }, [meetingId]);

  const estimatedWindows = estimateActionExtractWindowCount(utterances);
  const exceedsWindowCap = estimatedWindows > ACTION_ITEMS_MAX_WINDOWS;
  const openCount = items.filter((it) => it.status === 'open').length;

  const formatApiError = (err: unknown): string => {
    if (err instanceof ApiClientError) {
      if (err.code === 'ACTION_ITEM_CONFLICT' || err.status === 409) {
        return formatConflictReasonMessage(err.details?.reason, err.message);
      }
      return err.message;
    }
    return err instanceof Error ? err.message : String(err);
  };

  const isCurrent = (targetMeetingId: string) =>
    mountedRef.current && activeMeetingIdRef.current === targetMeetingId;

  const handleConfirmExtract = async () => {
    if (!apiClient || exceedsWindowCap) {
      return;
    }
    if (replaceMode === 'replace_all' && !confirmReplaceChecked) {
      return;
    }
    const targetMeetingId = meetingId;
    const expectedRev = replaceMode === 'replace_all' ? extractSnapshotRev : actionRevision;
    setExtracting(true);
    setPanelError(null);
    try {
      const res = await apiClient.extractMeetingActionItems(targetMeetingId, {
        request_id: generateRequestId(),
        expected_revision: expectedRev,
        replace_mode: replaceMode,
        confirm_replace: replaceMode === 'replace_all' ? true : undefined,
      });
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      setExtractDialogOpen(false);
      setConfirmReplaceChecked(false);
      await onRefresh();
      if (res.outcome === 'empty') {
        toast.info('本轮未提取到新行动项，原有列表已完整保留');
      } else if (res.outcome === 'unchanged') {
        toast.info('提取结果与当前列表一致或已被去重/删除保护跳过');
      } else {
        toast.success(
          `提取完成：新增/更新 ${res.extracted_count} 项，保留 ${res.kept_count} 项${res.is_mock ? '（模拟模型）' : ''}`,
        );
      }
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(msg);
      if (err instanceof ApiClientError && err.status === 409) {
        await onRefresh();
      }
    } finally {
      if (isCurrent(targetMeetingId)) {
        setExtracting(false);
      }
    }
  };

  const handleCreate = async () => {
    if (!apiClient || !createTitle.trim()) {
      return;
    }
    const targetMeetingId = meetingId;
    setCreating(true);
    setPanelError(null);
    try {
      await apiClient.createMeetingActionItem(targetMeetingId, {
        request_id: generateRequestId(),
        expected_revision: actionRevision,
        title: createTitle.trim(),
        owner_name: createOwner.trim(),
        due_text: createDue.trim(),
        priority: createPriority,
        source_utterance_id: createSourceUttId || null,
      });
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      setCreateDialogOpen(false);
      setCreateTitle('');
      setCreateOwner('');
      setCreateDue('');
      setCreatePriority('medium');
      setCreateSourceUttId('');
      await onRefresh();
      toast.success('已新增人工行动项');
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(msg);
      if (err instanceof ApiClientError && err.status === 409) {
        await onRefresh();
      }
    } finally {
      if (isCurrent(targetMeetingId)) {
        setCreating(false);
      }
    }
  };

  const handleQuickToggleStatus = async (item: ActionItemRecord) => {
    if (!apiClient) {
      return;
    }
    const targetMeetingId = meetingId;
    const nextStatus: ActionItemStatus = item.status === 'done' ? 'open' : 'done';
    setPanelError(null);
    try {
      await apiClient.updateActionItem(item.id, {
        expected_revision: actionRevision,
        status: nextStatus,
      });
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      await onRefresh();
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(msg);
      if (err instanceof ApiClientError && err.status === 409) {
        await onRefresh();
      }
    }
  };

  const openEditDialog = (item: ActionItemRecord) => {
    setEditingItem(item);
    setEditTitle(item.title);
    setEditOwner(item.owner_name);
    setEditDue(item.due_text);
    setEditPriority(item.priority);
    setEditStatus(item.status);
  };

  const handleSaveEdit = async () => {
    if (!apiClient || !editingItem || !editTitle.trim()) {
      return;
    }
    const nextTitle = editTitle.trim();
    const nextOwner = editOwner.trim();
    const nextDue = editDue.trim();
    // Build minimal PATCH diff (H-1): avoid sending unchanged fields or conflicting owner_speaker_id.
    const patchPayload: Parameters<LocalCoreApiClient['updateActionItem']>[1] = {
      expected_revision: actionRevision,
    };
    let changedSubstantive = false;
    let changedAny = false;
    if (nextTitle !== editingItem.title) {
      patchPayload.title = nextTitle;
      changedSubstantive = true;
      changedAny = true;
    }
    if (nextOwner !== editingItem.owner_name) {
      patchPayload.owner_name = nextOwner;
      if (editingItem.owner_speaker_id !== null) {
        patchPayload.owner_speaker_id = null;
      }
      changedSubstantive = true;
      changedAny = true;
    }
    if (nextDue !== editingItem.due_text) {
      patchPayload.due_text = nextDue;
      changedSubstantive = true;
      changedAny = true;
    }
    if (editPriority !== editingItem.priority) {
      patchPayload.priority = editPriority;
      changedAny = true;
    }
    if (editStatus !== editingItem.status) {
      patchPayload.status = editStatus;
      changedAny = true;
    }
    if (!changedAny) {
      setEditingItem(null);
      return;
    }

    const targetMeetingId = meetingId;
    setSavingEdit(true);
    setPanelError(null);
    try {
      await apiClient.updateActionItem(editingItem.id, patchPayload);
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      setEditingItem(null);
      await onRefresh();
      toast.success(
        changedSubstantive
          ? '行动项已更新（修改内容后证据状态已标记为待核对）'
          : '行动项已更新',
      );
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(msg);
      if (err instanceof ApiClientError && err.status === 409) {
        await onRefresh();
      }
    } finally {
      if (isCurrent(targetMeetingId)) {
        setSavingEdit(false);
      }
    }
  };

  const handleConfirmDelete = async () => {
    if (!apiClient || !deletingItem) {
      return;
    }
    const targetMeetingId = meetingId;
    setDeleting(true);
    setPanelError(null);
    try {
      await apiClient.deleteActionItem(deletingItem.id, actionRevision);
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      setDeletingItem(null);
      await onRefresh();
      toast.success('行动项已删除（普通重提取不会复活该项）');
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(msg);
      if (err instanceof ApiClientError && err.status === 409) {
        await onRefresh();
      }
    } finally {
      if (isCurrent(targetMeetingId)) {
        setDeleting(false);
      }
    }
  };

  const handleExport = async (format: ActionItemsExportFormat) => {
    if (!apiClient) {
      return;
    }
    const targetMeetingId = meetingId;
    setExportingFormat(format);
    setPanelError(null);
    try {
      const exported = await apiClient.exportActionItems({
        meeting_id: targetMeetingId,
        status: 'all',
        format,
      });
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      triggerBlobDownload(exported.blob, exported.filename);
      toast.success(`已导出行动项（${format.toUpperCase()}）：${exported.filename}`);
    } catch (err) {
      if (!isCurrent(targetMeetingId)) {
        return;
      }
      const msg = formatApiError(err);
      setPanelError(msg);
      toast.error(`导出失败：${msg}`);
    } finally {
      if (isCurrent(targetMeetingId)) {
        setExportingFormat(null);
      }
    }
  };

  const handleCopyBrief = async () => {
    const built = buildBriefReportMarkdown({
      meetingTitle,
      sourceMode,
      summary,
      actionItems: items,
      hasUnsavedDraft: hasUnsavedSummaryDraft,
    });
    if (!built.ok) {
      toast.error(built.message);
      setPanelError(built.message);
      return;
    }
    const outcome = await onCopyText(built.text);
    if (!outcome.ok) {
      if (outcome.reason === 'unavailable') {
        toast.error('剪贴板不可用，未能复制短报，请手动复制。');
      } else if (outcome.reason === 'denied') {
        toast.error('剪贴板访问被拒绝，请允许权限后重试。');
      } else {
        toast.error(`复制短报失败：${outcome.message}`);
      }
      return;
    }
    setPanelError(null);
    toast.success('已复制会议短报到剪贴板（未拼接旧纪要行动项段）');
  };

  return (
    <div data-testid="meeting-action-items-panel" className={cn('ling-task-panel space-y-3', !loading && items.length === 0 && 'ling-tasks-empty')}>
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-surface pb-3">
        {items.length > 0 && <div className="flex flex-wrap items-center gap-2 text-xs text-ink-secondary">
          <span className="text-base font-semibold text-ink-primary">行动项</span>
          <Badge variant="default" size="sm" shape="pill">
            共 {items.length} 项 · 未完成 {openCount}
          </Badge>
          <span className="tabular-nums-strict font-mono text-[11px] text-ink-muted">
            v{actionRevision}
          </span>
        </div>}

        <div className="flex flex-wrap items-center gap-1.5">
          {items.length > 0 && <>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            data-testid="action-items-copy-brief-btn"
            onClick={() => void handleCopyBrief()}
          >
            <ClipboardCopy className="h-3.5 w-3.5" />
            <span>复制短报</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            data-testid="action-items-export-md-btn"
            disabled={!apiClient || exportingFormat !== null}
            onClick={() => void handleExport('md')}
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出 MD</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            data-testid="action-items-export-csv-btn"
            disabled={!apiClient || exportingFormat !== null}
            onClick={() => void handleExport('csv')}
          >
            <Download className="h-3.5 w-3.5" />
            <span>导出 CSV</span>
          </Button>
          </>}
          <Button
            type="button"
            size={items.length ? "sm" : "md"}
            variant="secondary"
            data-testid="action-items-add-btn"
            disabled={!apiClient}
            onClick={() => setCreateDialogOpen(true)}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>新建待办</span>
          </Button>
          <Button
            type="button"
            size={items.length ? "sm" : "md"}
            variant="primary"
            data-testid="action-items-extract-btn"
            disabled={!apiClient || extracting || utterances.length === 0}
            onClick={() => {
              setReplaceMode('keep_edited');
              setConfirmReplaceChecked(false);
              setExtractSnapshotRev(actionRevision);
              setExtractSnapshotCount(items.length);
              setExtractDialogOpen(true);
            }}
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span>提取行动项</span>
          </Button>
        </div>
      </div>

      {panelError ? (
        <div
          role="alert"
          data-testid="action-items-error-banner"
          className="flex items-center gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{panelError}</span>
        </div>
      ) : null}

      {/* Evidence semantics note */}
      {items.length === 0 ? (
        <p className="text-xs text-ink-muted">提取前会请你确认发送内容和费用。</p>
      ) : (
      <p className="rounded-lg bg-subtle px-3 py-2 text-xs leading-5 text-ink-secondary">
        说明：「原文已定位」仅表示引文片段可在对应转写原句中逐字核对，不代表承诺一定成立；待办看板与纪要正文互不回写。
      </p>
      )}

      {/* Items List */}
      {loading && items.length === 0 ? (
        <div className="flex items-center justify-center rounded-xl border border-hairline bg-surface py-10 text-xs text-ink-muted">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          正在加载行动项…
        </div>
      ) : items.length === 0 ? (
        <div
          data-testid="action-items-empty"
          className="px-6 pt-5 text-center text-sm text-ink-muted"
        >
          <Ling pose="note" size={125} className="mx-auto mb-2" />
          <h2 className="mb-2 text-xl font-semibold text-ink-primary">本场会议还没有行动项</h2>
          从最终转写中提取待办，逐条核对负责人和原话。
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((item) => (
            <div
              key={item.id}
              data-testid={`action-item-row-${item.id}`}
              className="flex flex-col gap-2 border-b border-hairline bg-surface py-4"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 flex-1 items-start gap-2.5">
                  <button
                    type="button"
                    aria-label={item.status === 'done' ? '标记为未完成' : '标记为已完成'}
                    data-testid={`action-item-toggle-${item.id}`}
                    onClick={() => void handleQuickToggleStatus(item)}
                    className={cn(
                      'mt-0.5 flex h-[21px] w-[21px] shrink-0 items-center justify-center rounded-full border-2 transition-colors',
                      item.status === 'done'
                        ? 'border-status-success bg-status-success text-white'
                        : 'border-border-soft bg-surface hover:border-brand',
                    )}
                  >
                    {item.status === 'done' ? <Check className="h-3 w-3" /> : null}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div
                      className={cn(
                        'text-sm font-semibold leading-snug text-ink-primary',
                        item.status === 'done' && 'text-ink-muted line-through',
                      )}
                    >
                      {item.title}
                    </div>
                    <div className="mt-[9px] flex flex-wrap items-center gap-2 text-xs">
                      <Badge
                        variant={item.evidence_status === 'verified' ? 'success' : 'warning'}
                        size="sm"
                        shape="pill"
                        data-testid={`action-item-evidence-${item.id}`}
                      >
                        {item.evidence_status === 'verified' ? (
                          <CheckCircle2 className="mr-1 h-3 w-3" />
                        ) : null}
                        {evidenceStatusLabel(item.evidence_status)}
                      </Badge>
                      <Badge variant="default" size="sm" shape="pill">
                        {PRIORITY_LABELS[item.priority]}
                      </Badge>
                      <Badge variant="default" size="sm" shape="pill">
                        {STATUS_LABELS[item.status]}
                      </Badge>
                      {item.owner_name ? (
                        <span className="text-ink-secondary">负责人：{item.owner_name}</span>
                      ) : (
                        <span className="text-ink-muted">负责人：待定</span>
                      )}
                      {item.due_text ? (
                        <span className="text-ink-secondary">截止：{item.due_text}</span>
                      ) : null}
                      <span className="text-ink-muted">
                        · {formatActionItemSourceLabel(sourceMode, item)}
                      </span>
                    </div>
                    {item.evidence_quote ? (
                      <blockquote className="mt-2 rounded-md border-l-2 border-brand/40 bg-brand-soft px-3 py-2 text-[13px] leading-relaxed text-ink-secondary">
                        {item.evidence_quote}
                      </blockquote>
                    ) : null}
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-1">
                  {item.source_utterance_id ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      data-testid={`action-item-jump-${item.id}`}
                      onClick={() => onJumpToUtterance(item.meeting_id, item.source_utterance_id!)}
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      <span>定位原句</span>
                    </Button>
                  ) : null}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="编辑行动项"
                    data-testid={`action-item-edit-${item.id}`}
                    onClick={() => openEditDialog(item)}
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="删除行动项"
                    data-testid={`action-item-delete-${item.id}`}
                    onClick={() => setDeletingItem(item)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-status-danger" />
                  </Button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Pre-extraction Disclosure Dialog */}
      <Dialog open={extractDialogOpen} onOpenChange={setExtractDialogOpen}>
        <DialogContent data-testid="action-extract-disclosure-dialog" className="max-h-[90vh] max-w-lg overflow-y-auto">
          <DialogHeader>
            <DialogTitle>确认提取结构化行动项</DialogTitle>
            <DialogDescription>
              本次操作仅在您主动确认后调用模型，不会在结束会议或切换模板时自动触发。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 text-xs text-ink-secondary">
            <div className="rounded-lg border border-hairline bg-subtle p-3 space-y-1.5">
              <div>
                <span className="font-semibold text-ink-primary">发送字段：</span>
                仅发送本场最终转写原句、相对时间与必要的参会说话人显示名（不含其他会议、知识库正文、声纹、解释、追问或密钥）。
              </div>
              <div>
                <span className="font-semibold text-ink-primary">目标模型：</span>
                <span data-testid="extract-target-model">{targetModelLabel}</span>
              </div>
              <div>
                <span className="font-semibold text-ink-primary">预估窗口数：</span>
                <span data-testid="extract-window-count" className="tabular-nums-strict font-mono">
                  {estimatedWindows}
                </span>{' '}
                窗（单次上限 {ACTION_ITEMS_MAX_WINDOWS} 窗；长会议可能产生多窗模型费用）
              </div>
              <div>
                <span className="font-semibold text-ink-primary">费用提示：</span>
                按当前模型单价计费（多窗任务可能产生多次调用消耗），合法空结果不清空旧列表。
              </div>
            </div>

            {exceedsWindowCap ? (
              <div
                role="alert"
                className="rounded-lg border border-status-danger/30 bg-status-danger/10 p-2.5 text-rose-700 dark:text-rose-300"
              >
                预估窗口数（{estimatedWindows}）超过单次上限 {ACTION_ITEMS_MAX_WINDOWS} 窗，后端将拒绝本次提取。
              </div>
            ) : null}

            <div className="space-y-2">
              <label className="flex items-start gap-2 rounded-lg border border-hairline p-2.5 cursor-pointer">
                <input
                  type="radio"
                  name="extract-replace-mode"
                  checked={replaceMode === 'keep_edited'}
                  onChange={() => {
                    setReplaceMode('keep_edited');
                    setConfirmReplaceChecked(false);
                  }}
                />
                <span>
                  <span className="font-semibold text-ink-primary">保留人工项（默认）</span>
                  <span className="block text-[11px] text-ink-muted">
                    保留全部手工录入或已人工编辑项，已删除项不会复活。
                  </span>
                </span>
              </label>
              <label className="flex items-start gap-2 rounded-lg border border-hairline p-2.5 cursor-pointer">
                <input
                  type="radio"
                  name="extract-replace-mode"
                  checked={replaceMode === 'replace_all'}
                  onChange={() => setReplaceMode('replace_all')}
                />
                <span>
                  <span className="font-semibold text-ink-primary">全部替换</span>
                  <span className="block text-[11px] text-ink-muted">
                    将覆盖当前 {extractSnapshotCount} 条记录（版本 v{extractSnapshotRev}）；仅在结果完整、非空且无待核对冲突时允许。
                  </span>
                </span>
              </label>
              {replaceMode === 'replace_all' ? (
                <label className="flex items-center gap-2 pl-2 text-[11px] text-status-danger cursor-pointer">
                  <input
                    type="checkbox"
                    data-testid="confirm-replace-all-checkbox"
                    checked={confirmReplaceChecked}
                    onChange={(e) => setConfirmReplaceChecked(e.target.checked)}
                  />
                  我已确认替换当前 {extractSnapshotCount} 项（含人工记录与删除标记）
                </label>
              ) : null}
            </div>
          </div>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setExtractDialogOpen(false)}>
              取消
            </Button>
            <Button
              variant={replaceMode === 'replace_all' ? 'danger' : 'primary'}
              data-testid="confirm-extract-submit-btn"
              disabled={
                extracting ||
                exceedsWindowCap ||
                (replaceMode === 'replace_all' && !confirmReplaceChecked)
              }
              onClick={() => void handleConfirmExtract()}
            >
              {extracting ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
              确认提取
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Create Dialog */}
      <Dialog open={createDialogOpen} onOpenChange={setCreateDialogOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>新建行动项</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs">
            <label className="block space-y-1">
              <span className="text-ink-secondary">任务标题 *</span>
              <input
                value={createTitle}
                onChange={(e) => setCreateTitle(e.target.value)}
                maxLength={240}
                placeholder="例如：周五前提交联调报告"
                className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
              />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block space-y-1">
                <span className="text-ink-secondary">负责人</span>
                <input
                  value={createOwner}
                  onChange={(e) => setCreateOwner(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-ink-secondary">截止时间原文</span>
                <input
                  value={createDue}
                  onChange={(e) => setCreateDue(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                />
              </label>
            </div>
            <label className="block space-y-1">
              <span className="text-ink-secondary">优先级</span>
              <select
                value={createPriority}
                onChange={(e) => setCreatePriority(e.target.value as ActionItemPriority)}
                className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
              >
                <option value="high">高优先级</option>
                <option value="medium">中优先级</option>
                <option value="low">低优先级</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-ink-secondary">关联原句（可选，绑定后自动取纯前缀并标「原文已定位」）</span>
              <select
                value={createSourceUttId}
                onChange={(e) => setCreateSourceUttId(e.target.value)}
                className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
              >
                <option value="">不关联原句（标记待核对）</option>
                {utterances.map((u) => (
                  <option key={u.utterance_id} value={u.utterance_id}>
                    {u.speaker_name}: {(u.text ?? '').slice(0, 40)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setCreateDialogOpen(false)}>
              取消
            </Button>
            <Button disabled={creating || !createTitle.trim()} onClick={() => void handleCreate()}>
              创建
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit Dialog */}
      <Dialog open={editingItem !== null} onOpenChange={(open) => !open && setEditingItem(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>编辑行动项</DialogTitle>
            <DialogDescription>
              修改标题、负责人或截止时间后，证据状态将确定性降为「待核对」。
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 text-xs">
            <label className="block space-y-1">
              <span className="text-ink-secondary">任务标题 *</span>
              <input
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                maxLength={240}
                className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
              />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block space-y-1">
                <span className="text-ink-secondary">负责人</span>
                <input
                  value={editOwner}
                  onChange={(e) => setEditOwner(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-ink-secondary">截止时间原文</span>
                <input
                  value={editDue}
                  onChange={(e) => setEditDue(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="block space-y-1">
                <span className="text-ink-secondary">优先级</span>
                <select
                  value={editPriority}
                  onChange={(e) => setEditPriority(e.target.value as ActionItemPriority)}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                >
                  <option value="high">高优先级</option>
                  <option value="medium">中优先级</option>
                  <option value="low">低优先级</option>
                </select>
              </label>
              <label className="block space-y-1">
                <span className="text-ink-secondary">状态</span>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as ActionItemStatus)}
                  className="w-full rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-ink-primary"
                >
                  <option value="open">未完成</option>
                  <option value="done">已完成</option>
                  <option value="cancelled">已取消</option>
                </select>
              </label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setEditingItem(null)}>
              取消
            </Button>
            <Button disabled={savingEdit || !editTitle.trim()} onClick={() => void handleSaveEdit()}>
              保存修改
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Confirm Dialog */}
      <Dialog open={deletingItem !== null} onOpenChange={(open) => !open && setDeletingItem(null)}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>删除行动项</DialogTitle>
            <DialogDescription>
              将物理删除「{deletingItem?.title}」，普通重提取不会复活该项（删除标记随删会或有效全量替换清理）。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setDeletingItem(null)}>
              取消
            </Button>
            <Button
              variant="danger"
              disabled={deleting}
              onClick={() => void handleConfirmDelete()}
            >
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
