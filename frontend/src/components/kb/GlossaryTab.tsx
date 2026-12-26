import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useSettingsStore } from '../../stores/settingsStore';
import { resolveLlmTarget } from '../meeting/PrivacyConsentModal';
import {
  AlertCircle,
  AudioLines,
  BookMarked,
  Edit2,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import iconPaperclip from '../../assets/figma/icon-paperclip.svg';
import { ApiClientError, type LocalCoreApiClient } from '../../services/apiClient';
import type { KbTermItem } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  GlossaryListSkeleton,
  Input,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '../ui';

export interface GlossaryTabProps {
  apiClient: LocalCoreApiClient | null;
  kbId: string | null;
  kbName: string;
  actionsContainer?: HTMLElement | null;
  onTermsCountChange?: (count: number) => void;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

export function GlossaryTab({
  apiClient,
  kbId,
  kbName,
  actionsContainer,
  onTermsCountChange,
}: GlossaryTabProps) {
  const [extractConfirmOpen, setExtractConfirmOpen] = useState(false);
  const settings = useSettingsStore((s) => s.settings);
  const [terms, setTerms] = useState<KbTermItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [extractingKbIds, setExtractingKbIds] = useState<Record<string, boolean>>({});
  const [submittingNew, setSubmittingNew] = useState(false);
  const [savingTermId, setSavingTermId] = useState<string | null>(null);
  const [deletingTermId, setDeletingTermId] = useState<string | null>(null);

  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [newTerm, setNewTerm] = useState('');
  const [newDefinition, setNewDefinition] = useState('');

  const [editingTerm, setEditingTerm] = useState<KbTermItem | null>(null);
  const [editTerm, setEditTerm] = useState('');
  const [editDefinition, setEditDefinition] = useState('');

  const [extractIsMock, setExtractIsMock] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Monotonic KB epoch & mounted ref to prevent stale writes across A -> B -> A switches
  const kbEpochRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const extracting = Boolean(kbId && extractingKbIds[kbId]);

  useEffect(() => {
    onTermsCountChange?.(terms.length);
  }, [terms.length, onTermsCountChange]);

  useEffect(() => {
    let cancelled = false;
    const epoch = ++kbEpochRef.current;

    setError(null);
    setExtractIsMock(false);
    setExtractConfirmOpen(false);
    setEditingTerm(null);
    setAddDialogOpen(false);
    setNewTerm('');
    setNewDefinition('');
    setSubmittingNew(false);
    setSavingTermId(null);
    setDeletingTermId(null);

    if (!apiClient || !kbId || typeof apiClient.listKbTerms !== 'function') {
      setTerms([]);
      setLoading(false);
      return () => {
        cancelled = true;
      };
    }

    setLoading(true);
    setTerms([]);

    void (async () => {
      try {
        const res = await apiClient.listKbTerms(kbId);
        if (cancelled || kbEpochRef.current !== epoch) {
          return;
        }
        setTerms(Array.isArray(res.items) ? res.items : []);
      } catch (err) {
        if (cancelled || kbEpochRef.current !== epoch) {
          return;
        }
        setError(formatError(err));
      } finally {
        if (!cancelled && kbEpochRef.current === epoch) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [apiClient, kbId]);

  const handleExtractTerms = async () => {
    if (!apiClient || !kbId) {
      return;
    }
    const targetKbId = kbId;
    const capturedEpoch = kbEpochRef.current;
    setExtractingKbIds((prev) => ({ ...prev, [targetKbId]: true }));
    setError(null);
    try {
      const res = await apiClient.extractKbTerms(targetKbId);
      if (!mountedRef.current || kbEpochRef.current !== capturedEpoch) {
        return;
      }
      setTerms(Array.isArray(res.items) ? res.items : []);
      setExtractIsMock(Boolean(res.is_mock));
      toast.success(
        `自动抽取完成：新增 ${res.extracted_count} 条术语，跳过已存在 ${res.skipped_count} 条`,
      );
    } catch (err) {
      if (mountedRef.current && kbEpochRef.current === capturedEpoch) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setExtractingKbIds((prev) => {
          const next = { ...prev };
          delete next[targetKbId];
          return next;
        });
      }
    }
  };

  const handleAddTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!apiClient || !kbId) {
      return;
    }
    const trimmedTerm = newTerm.trim();
    const trimmedDef = newDefinition.trim();
    if (!trimmedTerm || !trimmedDef) {
      setError('术语名称与释义均不能为空');
      return;
    }

    const targetKbId = kbId;
    const capturedEpoch = kbEpochRef.current;
    setSubmittingNew(true);
    setError(null);
    try {
      const created = await apiClient.createKbTerm(targetKbId, {
        term: trimmedTerm,
        definition: trimmedDef,
      });
      if (!mountedRef.current || kbEpochRef.current !== capturedEpoch) {
        return;
      }
      setTerms((prev) => [created, ...prev]);
      setNewTerm('');
      setNewDefinition('');
      setAddDialogOpen(false);
      toast.success(`已添加术语「${created.term}」`);
    } catch (err) {
      if (mountedRef.current && kbEpochRef.current === capturedEpoch) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setSubmittingNew(false);
      }
    }
  };

  const openEditDialog = (item: KbTermItem) => {
    setEditingTerm(item);
    setEditTerm(item.term);
    setEditDefinition(item.definition);
    setError(null);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!apiClient || !editingTerm) {
      return;
    }
    const trimmedTerm = editTerm.trim();
    const trimmedDef = editDefinition.trim();
    if (!trimmedTerm || !trimmedDef) {
      setError('术语名称与释义均不能为空');
      return;
    }

    const capturedEpoch = kbEpochRef.current;
    const termId = editingTerm.id;
    setSavingTermId(termId);
    setError(null);
    try {
      const updated = await apiClient.updateTerm(termId, {
        term: trimmedTerm,
        definition: trimmedDef,
      });
      if (!mountedRef.current || kbEpochRef.current !== capturedEpoch) {
        return;
      }
      setTerms((prev) => prev.map((t) => (t.id === termId ? updated : t)));
      setEditingTerm(null);
      toast.success(`术语「${updated.term}」已更新`);
    } catch (err) {
      if (mountedRef.current && kbEpochRef.current === capturedEpoch) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setSavingTermId((prev) => (prev === termId ? null : prev));
      }
    }
  };

  const handleDeleteTerm = async (item: KbTermItem) => {
    if (!apiClient) {
      return;
    }
    const capturedEpoch = kbEpochRef.current;
    setDeletingTermId(item.id);
    setError(null);
    try {
      await apiClient.deleteTerm(item.id);
      if (!mountedRef.current || kbEpochRef.current !== capturedEpoch) {
        return;
      }
      setTerms((prev) => prev.filter((t) => t.id !== item.id));
      if (editingTerm?.id === item.id) {
        setEditingTerm(null);
      }
      toast.success(`已删除术语「${item.term}」`);
    } catch (err) {
      if (mountedRef.current && kbEpochRef.current === capturedEpoch) {
        setError(formatError(err));
      }
    } finally {
      if (mountedRef.current) {
        setDeletingTermId((prev) => (prev === item.id ? null : prev));
      }
    }
  };

  if (!kbId) {
    return (
      <EmptyState
        icon={<BookMarked className="h-5 w-5 text-ink-muted" />}
        title="未选择知识库"
        description="请先在左侧选择一个知识库，再管理该库的业务术语词典。"
      />
    );
  }

  const actions = (
    <div className="flex shrink-0 items-center gap-2">
      <Button
        variant="secondary"
        data-testid="extract-terms-btn"
        disabled={!apiClient || extracting}
        onClick={() => setExtractConfirmOpen(true)}
      >
        {extracting ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
        {extracting ? '正在抽取…' : '自动提取'}
      </Button>
      <Button
        variant="primary"
        data-testid="open-add-term-dialog-btn"
        disabled={!apiClient}
        onClick={() => {
          setNewTerm('');
          setNewDefinition('');
          setAddDialogOpen(true);
        }}
      >
        <Plus size={16} />新增术语
      </Button>
    </div>
  );
  return (
    <div data-testid="glossary-tab-panel" className="space-y-[14px]">
      {error ? (
        <div
          data-testid="glossary-error-banner"
          role="alert"
          className="flex items-center gap-2 rounded-[10px] border border-status-danger/30 bg-danger-soft px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-status-danger" />
          <span>{error}</span>
        </div>
      ) : null}

      <div>
        {actionsContainer ? createPortal(actions, actionsContainer) : actions}
        <div className="flex min-h-[80px] items-center gap-3 py-3 text-[13px] leading-6 text-ink-secondary">
          <AudioLines aria-hidden="true" size={17} className="shrink-0" />
          开启热词后，术语会与会议及文档标题一起参与语音识别，合计最多 100 个词。
          {extractIsMock && <MockModeBadge compact label="模拟抽取（规则引擎）" />}
        </div>

        {loading ? (
          <GlossaryListSkeleton rows={4} label="正在加载术语词典…" />
        ) : terms.length === 0 ? (
          <div className="p-6">
            <EmptyState
              compact
              icon={<BookMarked className="h-5 w-5 text-brand dark:text-brand-hover" />}
              title="当前知识库暂无术语"
              description="从已导入的文档中自动提取，或点击「新增术语」手动录入名称和释义。"
            />
          </div>
        ) : (
          <div
            data-testid="glossary-term-list"
            className="bg-surface"
          >
            <div className="kb-term-row kb-terms-head rounded-lg bg-subtle text-xs font-medium text-ink-muted">
              <span>术语</span><span>通俗释义</span><span>来源</span><span className="text-center">操作</span>
            </div>
            {terms.map((item) => {
              const isDeleting = deletingTermId === item.id;
              const sourceLabel = item.source_doc_name
                ? item.source_heading_path
                  ? `${item.source_doc_name} › ${item.source_heading_path}`
                  : item.source_doc_name
                : '手动维护';

              return (
                <div
                  key={item.id}
                  data-testid={`term-row-${item.id}`}
                  className="kb-term-row group min-h-[71px] border-b border-hairline hover:bg-subtle/50"
                >
                  <strong className="break-words text-sm font-semibold text-ink-primary">{item.term}</strong>
                  <div className="break-words text-sm leading-6 text-ink-secondary">{item.definition}</div>
                  <span
                      data-testid={`term-source-${item.id}`}
                      className="inline-flex min-w-0 items-center gap-1.5 text-xs leading-5 text-ink-secondary"
                      title={sourceLabel}
                    >
                      <img
                        src={iconPaperclip}
                        alt=""
                        width={11}
                        height={11}
                        className="shrink-0 opacity-75"
                      />
                      <span className="truncate">{sourceLabel}</span>
                    </span>

                    <div className="inline-flex items-center gap-0.5 opacity-80 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            data-testid={`edit-term-btn-${item.id}`}
                            onClick={() => openEditDialog(item)}
                            aria-label={`编辑术语 ${item.term}`}
                            className="h-7 w-7 text-ink-muted hover:text-brand dark:hover:text-brand-hover"
                          >
                            <Edit2 className="h-3.5 w-3.5" />
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent side="top">编辑术语</TooltipContent>
                      </Tooltip>

                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            data-testid={`delete-term-btn-${item.id}`}
                            disabled={isDeleting}
                            onClick={() => void handleDeleteTerm(item)}
                            aria-label={`删除术语 ${item.term}`}
                            className="h-7 w-7 text-ink-muted hover:bg-status-danger/10 hover:text-status-danger"
                          >
                            {isDeleting ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent side="top">删除术语</TooltipContent>
                      </Tooltip>
                    </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <Dialog open={extractConfirmOpen} onOpenChange={setExtractConfirmOpen}>
        <DialogContent className="max-h-[90vh] max-w-[544px] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="break-all pr-6">从「{kbName || kbId}」提取术语？</DialogTitle>
            <DialogDescription>新词将直接加入当前术语表。已有词条会跳过。</DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-3 rounded-xl border border-hairline bg-subtle p-4 text-sm">
            <Sparkles size={20} className="shrink-0 text-brand dark:text-brand-hover" />
            <span className="break-all">{resolveLlmTarget(settings).label}</span>
          </div>
          <p className="text-sm leading-6 text-ink-secondary">
            提取时，解释大模型会收到文件名、章节路径和正文摘录。每段最多 500 字，合计最多 6,000 字。调用模型可能产生费用。
          </p>
          <DialogFooter>
            <Button variant="secondary" onClick={() => setExtractConfirmOpen(false)}>取消</Button>
            <Button
              variant="primary"
              data-testid="confirm-extract-terms-btn"
              disabled={!apiClient || extracting}
              onClick={() => {
                setExtractConfirmOpen(false);
                void handleExtractTerms();
              }}
            >
              开始提取
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {/* Add Term Radix Dialog */}
      <Dialog open={addDialogOpen} onOpenChange={setAddDialogOpen}>
        <DialogContent data-testid="add-term-dialog" className="max-h-[90vh] max-w-[526px] overflow-y-auto">
          <form
            data-testid="add-term-form"
            onSubmit={(e) => void handleAddTerm(e)}
            className="space-y-4"
          >
            <DialogHeader>
              <DialogTitle>手动新增术语</DialogTitle>
              <DialogDescription className="text-xs">
                添加项目专有名词与通俗释义，会中实时转写与解释会自动高亮提示。
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-3">
              <div>
                <label
                  htmlFor="glossary-new-term"
                  className="block text-xs font-medium text-ink-primary"
                >
                  术语名称
                </label>
                <Input
                  id="glossary-new-term"
                  data-testid="add-term-name-input"
                  value={newTerm}
                  onChange={(e) => setNewTerm(e.target.value)}
                  placeholder="例如：滚动12个月"
                  className="mt-1.5"
                  autoFocus
                />
              </div>

              <div>
                <label
                  htmlFor="glossary-new-def"
                  className="block text-xs font-medium text-ink-primary"
                >
                  通俗释义
                </label>
                <textarea
                  id="glossary-new-def"
                  data-testid="add-term-definition-input"
                  rows={3}
                  value={newDefinition}
                  onChange={(e) => setNewDefinition(e.target.value)}
                  placeholder="例如：每笔积分自获得之日起满 12 个月后独立过期"
                  className="mt-1.5 w-full rounded-lg border border-border-soft bg-surface px-3 py-2 text-sm text-ink-primary shadow-soft placeholder:text-ink-muted focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
                />
              </div>
            </div>

            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setAddDialogOpen(false)}
              >
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                size="sm"
                data-testid="add-term-submit-btn"
                disabled={
                  !apiClient ||
                  submittingNew ||
                  !newTerm.trim() ||
                  !newDefinition.trim()
                }
              >
                {submittingNew ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Plus className="h-3.5 w-3.5" />
                )}
                <span>确认新增</span>
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit Term Radix Dialog */}
      <Dialog
        open={Boolean(editingTerm)}
        onOpenChange={(open) => {
          if (!open) {
            setEditingTerm(null);
          }
        }}
      >
        <DialogContent data-testid="edit-term-dialog" className="max-h-[90vh] max-w-[526px] overflow-y-auto">
          {editingTerm ? (
            <form onSubmit={(e) => void handleSaveEdit(e)} className="space-y-4">
              <DialogHeader>
                <DialogTitle>编辑术语</DialogTitle>
                <DialogDescription className="text-xs">
                  更新术语名称或释义，修改后将立即应用于会中术语高亮。
                </DialogDescription>
              </DialogHeader>

              <div className="space-y-3">
                <div>
                  <label
                    htmlFor="glossary-edit-term"
                    className="block text-xs font-medium text-ink-primary"
                  >
                    术语名称
                  </label>
                  <Input
                    id="glossary-edit-term"
                    data-testid={`edit-term-name-${editingTerm.id}`}
                    aria-label="编辑术语名称"
                    value={editTerm}
                    onChange={(e) => setEditTerm(e.target.value)}
                    className="mt-1.5"
                    autoFocus
                  />
                </div>

                <div>
                  <label
                    htmlFor="glossary-edit-def"
                    className="block text-xs font-medium text-ink-primary"
                  >
                    大白话释义
                  </label>
                  <textarea
                    id="glossary-edit-def"
                    data-testid={`edit-term-def-${editingTerm.id}`}
                    aria-label="编辑术语释义"
                    rows={3}
                    value={editDefinition}
                    onChange={(e) => setEditDefinition(e.target.value)}
                    className="mt-1.5 w-full rounded-lg border border-border-soft bg-surface px-3 py-2 text-sm text-ink-primary shadow-soft placeholder:text-ink-muted focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20"
                  />
                </div>
              </div>

              <DialogFooter>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setEditingTerm(null)}
                >
                  取消
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  data-testid={`save-term-btn-${editingTerm.id}`}
                  disabled={
                    savingTermId === editingTerm.id ||
                    !editTerm.trim() ||
                    !editDefinition.trim()
                  }
                >
                  {savingTermId === editingTerm.id ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : null}
                  <span>保存修改</span>
                </Button>
              </DialogFooter>
            </form>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
