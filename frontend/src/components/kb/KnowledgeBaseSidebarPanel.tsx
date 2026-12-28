import { useEffect, useId, useRef, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  Edit3,
  Library,
  Lock,
  MoreHorizontal,
  Plus,
  Power,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import dotIndexed from '../../assets/figma/dot-indexed.svg';
import type { ActiveEmbeddingInfo, KnowledgeBaseSummary } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';
import {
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
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Input,
  Switch,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';

export interface KnowledgeBaseSidebarPanelProps {
  kbs: KnowledgeBaseSummary[];
  totals?: { documents: number; chunks: number };
  selectedKbId: string | null;
  activeEmbedding: ActiveEmbeddingInfo | null;
  disabled?: boolean;
  loading?: boolean;
  onRefresh?: () => Promise<void>;
  onReindex?: (id: string) => Promise<void>;
  reindexingKbIds?: Record<string, boolean>;
  onSelectKb: (kbId: string) => void;
  onCreateKb: (name: string, description: string) => Promise<void>;
  onRenameKb: (kbId: string, name: string, description: string) => Promise<void>;
  onToggleKbEnabled: (kbId: string, enabled: boolean) => Promise<void>;
  onDeleteKb: (kbId: string) => Promise<void>;
}

const FOLDER_THEMES = [
  {
    id: 'blue',
    back: '#1D4ED8',
    frontStart: '#60A5FA',
    frontEnd: '#2563EB',
  },
  {
    id: 'purple',
    back: '#6D28D9',
    frontStart: '#A78BFA',
    frontEnd: '#7C3AED',
  },
  {
    id: 'teal',
    back: '#0F766E',
    frontStart: '#2DD4BF',
    frontEnd: '#0D9488',
  },
] as const;

function Folder3DIcon({ variantIdx }: { variantIdx: number }) {
  const theme = FOLDER_THEMES[variantIdx % FOLDER_THEMES.length];
  const rawUid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const gradId = `kb-folder3d-${theme.id}-${rawUid}`;
  return (
    <svg
      viewBox="0 0 32 28"
      width={28}
      height={26}
      className="h-[26px] w-[28px] shrink-0 drop-shadow-[0_2px_4px_rgba(37,99,235,0.16)]"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor={theme.frontStart} />
          <stop offset="100%" stopColor={theme.frontEnd} />
        </linearGradient>
      </defs>
      {/* Back folder tab */}
      <path
        d="M2.5 6C2.5 4.34 3.84 3 5.5 3H12.2C13.1 3 13.95 3.42 14.5 4.14L15.9 6H26.5C28.16 6 29.5 7.34 29.5 9V11H2.5V6Z"
        fill={theme.back}
      />
      {/* Crisp white document sheet peeking inside */}
      <rect x="6" y="7.5" width="20" height="6" rx="1.6" fill="#FFFFFF" opacity="0.94" />
      {/* Front frosted folder flap */}
      <path
        d="M2.5 10.5C2.5 9.12 3.62 8 5 8H27C28.38 8 29.5 9.12 29.5 10.5V22.5C29.5 24.43 27.93 26 26 26H6C4.07 26 2.5 24.43 2.5 22.5V10.5Z"
        fill={`url(#${gradId})`}
      />
      {/* Specular top rim */}
      <rect x="4.5" y="9.2" width="23" height="1.2" rx="0.6" fill="#FFFFFF" opacity="0.45" />
    </svg>
  );
}

export function KnowledgeBaseSidebarPanel({
  kbs,
  totals,
  selectedKbId,
  activeEmbedding,
  disabled = false,
  loading = false,
  onRefresh,
  onReindex,
  reindexingKbIds,
  onSelectKb,
  onCreateKb,
  onRenameKb,
  onToggleKbEnabled,
  onDeleteKb,
}: KnowledgeBaseSidebarPanelProps) {
  const picker = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const closeOutside = (event: Event) => {
      const root = picker.current;
      if (!root?.open || !(event.target instanceof Element)) return;
      if (!root.contains(event.target) && !event.target.closest('[role="menu"],[role="dialog"]')) {
        root.open = false;
      }
    };
    document.addEventListener('pointerdown', closeOutside);
    document.addEventListener('focusin', closeOutside);
    return () => {
      document.removeEventListener('pointerdown', closeOutside);
      document.removeEventListener('focusin', closeOutside);
    };
  }, []);

  const dismissPicker = () => {
    const root = picker.current;
    if (!root) return;
    root.open = false;
    root.querySelector('summary')?.focus();
  };

  const select = (kbId: string) => {
    onSelectKb(kbId);
    dismissPicker();
  };

  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [submittingCreate, setSubmittingCreate] = useState(false);

  const [renamingKb, setRenamingKb] = useState<KnowledgeBaseSummary | null>(null);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [submittingRename, setSubmittingRename] = useState(false);

  const [deletingKb, setDeletingKb] = useState<KnowledgeBaseSummary | null>(null);
  const [submittingDelete, setSubmittingDelete] = useState(false);

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed) {
      return;
    }
    setSubmittingCreate(true);
    try {
      await onCreateKb(trimmed, newDesc.trim());
      setNewName('');
      setNewDesc('');
      setCreateOpen(false);
    } catch {
      // Error surfaced via store
    } finally {
      setSubmittingCreate(false);
    }
  };

  const openRenameDialog = (kb: KnowledgeBaseSummary) => {
    setRenamingKb(kb);
    setEditName(kb.name);
    setEditDesc(kb.description);
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renamingKb) {
      return;
    }
    const trimmed = editName.trim();
    if (!trimmed) {
      return;
    }
    setSubmittingRename(true);
    try {
      await onRenameKb(renamingKb.id, trimmed, editDesc.trim());
      setRenamingKb(null);
    } catch {
      // Error surfaced via store
    } finally {
      setSubmittingRename(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingKb) {
      return;
    }
    setSubmittingDelete(true);
    try {
      await onDeleteKb(deletingKb.id);
      setDeletingKb(null);
    } catch {
      // Error surfaced via store
    } finally {
      setSubmittingDelete(false);
    }
  };

  return (
    <>
      <label className="ling-kb-switch">
        <Library size={16} />切换知识库<ChevronDown size={14} />
        <select aria-label="切换知识库" value={selectedKbId ?? ''} disabled={disabled || !kbs.length}
          onChange={event => onSelectKb(event.target.value)}>
          {!selectedKbId && <option value="">选择知识库</option>}
          {kbs.map(kb => <option key={kb.id} value={kb.id}>{kb.name}</option>)}
        </select>
      </label>
      <details
        ref={picker}
        className="ling-kb-picker"
        onKeyDown={(e) => {
          if (e.key === 'Escape' && !e.defaultPrevented && picker.current?.open) {
            e.stopPropagation();
            dismissPicker();
          }
        }}
      >
        <summary>管理库</summary>
        <aside aria-label="知识库列表" data-testid="kb-sidebar-panel" className="ling-kb-list">
      {/* Top Section: Header + KB Cards */}
      <div className="flex min-h-0 flex-1 flex-col gap-[10px]">
        <div className="flex items-center justify-between pl-[4px] pr-[2px]">
          <h2 className="text-[12.5px] font-bold leading-[18px] text-[#0F172A] dark:text-ink-secondary">
            知识库列表 ({kbs.length})
          </h2>
          {onRefresh ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  disabled={disabled || loading}
                  onClick={() => void onRefresh()}
                  aria-label="刷新知识库"
                  className="inline-flex h-6 w-6 items-center justify-center rounded-[7px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-40"
                >
                  <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">刷新知识库</TooltipContent>
            </Tooltip>
          ) : null}
        </div>

        {totals && (
          <p className="pl-1 text-xs text-ink-secondary">
            全部库 · {totals.documents} 篇文档 · {totals.chunks} 个切片
          </p>
        )}
        <div className="flex-1 space-y-[8px] overflow-y-auto pr-0.5">
          {kbs.length === 0 ? (
            <div className="px-3 py-8 text-center text-xs text-ink-muted">
              暂无知识库，请点击下方「新建知识库」创建
            </div>
          ) : (
            [true, false].map((enabled) => {
              const group = kbs.filter((kb) => kb.enabled === enabled);
              if (!group.length) return null;
              const label = enabled ? '已启用' : '已停用';
              return (
                <section key={label} aria-label={label} className="space-y-2">
                  <h3 className="pl-1 text-xs text-ink-muted">{label} · {group.length}</h3>
                  {group.map((kb, idx) => {
                    const isSelected = kb.id === selectedKbId;
                    const isDefault = kb.id === 'default';

                    return (
                      <div
                        key={kb.id}
                        data-testid={`kb-item-${kb.id}`}
                        className={cn(
                          'group relative flex items-start gap-[9px] rounded-[12px] border p-[10px] transition-all',
                          isSelected
                            ? 'border-[#BFDBFE] bg-[#EFF6FF]/95 shadow-[0_2px_10px_rgba(37,99,235,0.08)] dark:border-callout-border dark:bg-brand-soft'
                            : 'border-[#E8EEF8] bg-surface hover:border-[#D5E1F2] hover:bg-subtle/40 dark:border-hairline',
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => select(kb.id)}
                          className="mt-0.5 shrink-0 focus:outline-none"
                          tabIndex={-1}
                          aria-hidden="true"
                        >
                          <Folder3DIcon variantIdx={idx} />
                        </button>

                        <div className="min-w-0 flex-1 space-y-[5px]">
                          <div className="flex items-center justify-between gap-1">
                            <button
                              type="button"
                              onClick={() => select(kb.id)}
                              className="flex min-w-0 flex-1 items-center gap-1 text-left focus:outline-none"
                            >
                              <span
                                className={cn(
                                  'truncate text-[13px] leading-[18px]',
                                  isSelected
                                    ? 'font-bold text-[#2563EB] dark:text-brand-hover'
                                    : 'font-semibold text-ink-primary',
                                )}
                              >
                                {kb.name}
                              </span>
                              {kb.needs_reindex ? (
                                <AlertTriangle
                                  className="h-3.5 w-3.5 shrink-0 text-status-warning"
                                  aria-label="需要重建索引"
                                />
                              ) : null}
                            </button>

                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <button
                                  type="button"
                                  disabled={disabled}
                                  data-testid={`kb-menu-trigger-${kb.id}`}
                                  aria-label={`更多操作 ${kb.name}`}
                                  className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded text-ink-muted transition-all hover:bg-surface/80 hover:text-ink-primary focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:opacity-30"
                                >
                                  <MoreHorizontal className="h-3.5 w-3.5" />
                                </button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end" className="w-44">
                                <DropdownMenuItem
                                  data-testid={`kb-menu-rename-${kb.id}`}
                                  onSelect={() => openRenameDialog(kb)}
                                >
                                  <Edit3 className="h-3.5 w-3.5 text-ink-muted" />
                                  <span>重命名</span>
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  data-testid={`kb-menu-toggle-${kb.id}`}
                                  onSelect={() => void onToggleKbEnabled(kb.id, !kb.enabled)}
                                >
                                  <Power className="h-3.5 w-3.5 text-ink-muted" />
                                  <span>{kb.enabled ? '停用知识库' : '启用知识库'}</span>
                                </DropdownMenuItem>
                                {onReindex && (
                                  <DropdownMenuItem disabled={reindexingKbIds?.[kb.id]} onSelect={() => void onReindex(kb.id)}>
                                    <RefreshCw className="h-3.5 w-3.5 text-ink-muted" /> 重建索引
                                  </DropdownMenuItem>
                                )}
                                <DropdownMenuSeparator />
                                {isDefault ? (
                                  <DropdownMenuItem
                                    disabled
                                    aria-label="默认知识库不可删除"
                                    data-testid={`kb-menu-protected-${kb.id}`}
                                  >
                                    <Lock className="h-3.5 w-3.5 text-ink-muted" />
                                    <span>默认库不可删除</span>
                                  </DropdownMenuItem>
                                ) : (
                                  <DropdownMenuItem
                                    aria-label={`删除 ${kb.name}`}
                                    data-testid={`kb-menu-delete-${kb.id}`}
                                    onSelect={() => setDeletingKb(kb)}
                                    className="text-status-danger focus:bg-status-danger/10 focus:text-status-danger"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                    <span>删除知识库</span>
                                  </DropdownMenuItem>
                                )}
                              </DropdownMenuContent>
                            </DropdownMenu>

                            <div onClick={(e) => e.stopPropagation()} className="shrink-0">
                              <Switch
                                checked={kb.enabled}
                                disabled={disabled}
                                aria-label={`${kb.enabled ? '停用' : '启用'}知识库 ${kb.name}`}
                                onCheckedChange={(checked) => void onToggleKbEnabled(kb.id, checked)}
                              />
                            </div>
                          </div>

                          <button
                            type="button"
                            onClick={() => select(kb.id)}
                            className="flex w-full items-center justify-between gap-1.5 text-left focus:outline-none"
                          >
                            <span className="tabular-nums-strict truncate text-[11px] font-normal leading-[15px] text-ink-secondary">
                              {kb.doc_count} 篇 · {kb.chunk_count} 块
                            </span>
                            <span className="inline-flex shrink-0 items-center gap-[3px] text-[10.5px] font-medium leading-[15px]">
                              {kb.enabled ? (
                                <>
                                  <img src={dotIndexed} alt="" width={6} height={6} />
                                  <span className="text-status-success">已启用</span>
                                </>
                              ) : (
                                <>
                                  <span className="h-[6px] w-[6px] rounded-full bg-ink-muted/50" />
                                  <span className="text-ink-muted">已停用</span>
                                </>
                              )}
                            </span>
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </section>
              );
            })
          )}
        </div>

      </div>

      {/* Active Embedding Engine Card (Figma Screen C bottom card) */}
      {activeEmbedding ? (() => {
        const selectedKb = kbs.find((kb) => kb.id === selectedKbId) ?? kbs[0] ?? null;
        const dimSuffix =
          selectedKb && !selectedKb.needs_reindex && selectedKb.embedding_dim > 0
            ? ` · ${selectedKb.embedding_dim}d`
            : '';
        return (
          <div className="mt-2.5 flex flex-col gap-[3px] rounded-[10px] border border-[#E8EEF8] bg-[#F8FAFD] p-[11px] dark:border-hairline dark:bg-canvas">
            <div className="text-[10.5px] font-semibold leading-[15px] text-ink-secondary">
              当前索引引擎
            </div>
            <div className="tabular-nums-strict truncate font-mono text-[11px] font-semibold leading-[16px] text-ink-primary">
              {activeEmbedding.model}
              {dimSuffix}
            </div>
            <div className="truncate text-[10.5px] font-normal leading-[15px] text-ink-muted">
              LanceDB 向量 + BM25 混合召回
            </div>
            {activeEmbedding.is_mock ? (
              <MockModeBadge
                compact
                label="模拟模式（非真实云端 Embedding）"
                className="mt-1 self-start"
              />
            ) : null}
          </div>
        );
      })() : null}

      <Button
        data-testid="kb-create-open-btn"
        disabled={disabled}
        onClick={() => { dismissPicker(); setCreateOpen(true); }}
        aria-label="新建知识库"
      >
        <Plus size={16} />新建知识库
      </Button>

        </aside>
      </details>
      {/* Create KB Dialog */}
      <Dialog
        open={createOpen}
        onOpenChange={(open) => {
          setCreateOpen(open);
          if (!open) {
            setNewName('');
            setNewDesc('');
          }
        }}
      >
        <DialogContent data-testid="create-kb-dialog" className="max-w-md">
          <form onSubmit={(e) => void handleCreateSubmit(e)} className="space-y-4">
            <DialogHeader>
              <DialogTitle>新建知识库</DialogTitle>
              <DialogDescription className="text-xs">
                按项目或业务线隔离需求文档与术语词典，便于会议实时检索精准命中。
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-3">
              <div>
                <label
                  htmlFor="create-kb-name"
                  className="block text-xs font-medium text-ink-primary"
                >
                  知识库名称
                </label>
                <Input
                  id="create-kb-name"
                  aria-label="新知识库名称"
                  inputSize="md"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="例如：会员积分项目"
                  className="mt-1.5"
                  autoFocus
                />
              </div>

              <div>
                <label
                  htmlFor="create-kb-desc"
                  className="block text-xs font-medium text-ink-primary"
                >
                  简介（可选）
                </label>
                <Input
                  id="create-kb-desc"
                  aria-label="新知识库简介"
                  inputSize="md"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="简要说明存放的文档范围"
                  className="mt-1.5"
                />
              </div>
            </div>

            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setCreateOpen(false)}
              >
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                size="sm"
                disabled={!newName.trim() || submittingCreate}
              >
                {submittingCreate ? '创建中…' : '确认新建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Rename KB Dialog */}
      <Dialog
        open={Boolean(renamingKb)}
        onOpenChange={(open) => {
          if (!open) {
            setRenamingKb(null);
          }
        }}
      >
        <DialogContent data-testid="rename-kb-dialog" className="max-w-md">
          <form onSubmit={(e) => void handleRenameSubmit(e)} className="space-y-4">
            <DialogHeader>
              <DialogTitle>编辑知识库信息</DialogTitle>
              <DialogDescription className="text-xs">
                修改知识库名称或简介，不会影响已导入的文档与索引。
              </DialogDescription>
            </DialogHeader>

            <div className="space-y-3">
              <div>
                <label
                  htmlFor="rename-kb-name"
                  className="block text-xs font-medium text-ink-primary"
                >
                  知识库名称
                </label>
                <Input
                  id="rename-kb-name"
                  aria-label="重命名知识库"
                  inputSize="md"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  className="mt-1.5"
                  autoFocus
                />
              </div>

              <div>
                <label
                  htmlFor="rename-kb-desc"
                  className="block text-xs font-medium text-ink-primary"
                >
                  简介（可选）
                </label>
                <Input
                  id="rename-kb-desc"
                  aria-label="编辑知识库简介"
                  inputSize="md"
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  placeholder="简介（可选）"
                  className="mt-1.5"
                />
              </div>
            </div>

            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setRenamingKb(null)}
              >
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                size="sm"
                disabled={!editName.trim() || submittingRename}
              >
                {submittingRename ? '保存中…' : '保存'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete KB Confirmation Dialog */}
      <Dialog
        open={Boolean(deletingKb)}
        onOpenChange={(open) => {
          if (!open && !submittingDelete) {
            setDeletingKb(null);
          }
        }}
      >
        <DialogContent data-testid="delete-kb-dialog" className="max-w-md">
          <DialogHeader>
            <DialogTitle>确认删除知识库？</DialogTitle>
            <DialogDescription className="text-xs leading-relaxed">
              删除「{deletingKb?.name}」将永久移除该库的 {deletingKb?.doc_count} 篇文档、{deletingKb?.chunk_count} 个片段和所有业务术语。删除后无法恢复。如果只是暂时不用，可以取消后选择停用。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="secondary"
              size="sm"
              disabled={submittingDelete}
              onClick={() => setDeletingKb(null)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              disabled={submittingDelete}
              onClick={() => void handleConfirmDelete()}
            >
              {submittingDelete ? '删除中…' : '确认删除'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
