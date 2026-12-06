import { useState } from 'react';
import {
  AlertTriangle,
  Edit3,
  Lock,
  MoreHorizontal,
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
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  cn,
} from '../ui';

export interface KnowledgeBaseSidebarPanelProps {
  kbs: KnowledgeBaseSummary[];
  selectedKbId: string | null;
  activeEmbedding: ActiveEmbeddingInfo | null;
  disabled?: boolean;
  loading?: boolean;
  onRefresh?: () => Promise<void>;
  onSelectKb: (kbId: string) => void;
  onCreateKb: (name: string, description: string) => Promise<void>;
  onRenameKb: (kbId: string, name: string, description: string) => Promise<void>;
  onToggleKbEnabled: (kbId: string, enabled: boolean) => Promise<void>;
  onDeleteKb: (kbId: string) => Promise<void>;
}

export function KnowledgeBaseSidebarPanel({
  kbs,
  selectedKbId,
  activeEmbedding,
  disabled = false,
  loading = false,
  onRefresh,
  onSelectKb,
  onCreateKb,
  onRenameKb,
  onToggleKbEnabled,
  onDeleteKb,
}: KnowledgeBaseSidebarPanelProps) {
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
    <aside
      aria-label="知识库列表"
      data-testid="kb-sidebar-panel"
      className="flex w-full shrink-0 flex-col justify-between border-b border-hairline bg-surface px-[14px] pb-[18px] pt-[20px] lg:h-full lg:w-[236px] lg:border-b-0 lg:border-r"
    >
      {/* Top Section: Header + KB Cards */}
      <div className="flex min-h-0 flex-1 flex-col gap-[12px]">
        <div className="flex items-center justify-between pl-[6px] pr-[4px]">
          <h2 className="text-[12.5px] font-bold leading-[18px] text-ink-secondary">
            全部知识库 ({kbs.length})
          </h2>
          <div className="flex items-center gap-1.5">
            {onRefresh ? (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    disabled={disabled || loading}
                    onClick={() => void onRefresh()}
                    aria-label="刷新知识库"
                    className="inline-flex h-5 w-5 items-center justify-center rounded text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-40"
                  >
                    <RefreshCw className={cn('h-3 w-3', loading && 'animate-spin')} />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">刷新知识库</TooltipContent>
              </Tooltip>
            ) : null}

            <button
              type="button"
              data-testid="kb-create-open-btn"
              disabled={disabled}
              onClick={() => setCreateOpen(true)}
              aria-label="新建知识库"
              className="text-[12.5px] font-medium leading-[18px] text-brand transition-opacity hover:opacity-80 disabled:opacity-40 dark:text-brand-hover"
            >
              + 新建
            </button>
          </div>
        </div>

        {/* KB list (Figma Screen C: 8px rounded cards with doc/chunk count & 已索引 dot) */}
        <div className="flex-1 space-y-[10px] overflow-y-auto">
          {kbs.length === 0 ? (
            <div className="px-3 py-8 text-center text-xs text-ink-muted">
              暂无知识库，请点击右上角「+ 新建」创建
            </div>
          ) : (
            kbs.map((kb) => {
              const isSelected = kb.id === selectedKbId;
              const isDefault = kb.id === 'default';

              return (
                <div
                  key={kb.id}
                  data-testid={`kb-item-${kb.id}`}
                  className={cn(
                    'group relative flex flex-col gap-[6px] rounded-[8px] border p-[12px] transition-colors',
                    isSelected
                      ? 'border-callout-border bg-brand-soft'
                      : 'border-hairline bg-surface hover:bg-subtle/50',
                  )}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <button
                      type="button"
                      onClick={() => onSelectKb(kb.id)}
                      className="flex min-w-0 flex-1 items-center gap-1.5 text-left focus:outline-none"
                    >
                      <span
                        className={cn(
                          'truncate text-[13.5px] leading-[18px]',
                          isSelected
                            ? 'font-bold text-brand dark:text-brand-hover'
                            : 'font-medium text-ink-primary',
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

                    {/* Hover / focus-visible Radix DropdownMenu */}
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <button
                          type="button"
                          disabled={disabled}
                          data-testid={`kb-menu-trigger-${kb.id}`}
                          aria-label={`更多操作 ${kb.name}`}
                          className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-ink-muted opacity-0 transition-opacity hover:bg-surface/80 hover:text-ink-primary focus:opacity-100 focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:opacity-30 group-hover:opacity-100 group-focus-within:opacity-100 data-[state=open]:opacity-100"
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
                  </div>

                  <button
                    type="button"
                    onClick={() => onSelectKb(kb.id)}
                    className="flex w-full items-center justify-between gap-2 text-left focus:outline-none"
                  >
                    <span className="tabular-nums-strict truncate text-[11.5px] font-normal leading-[16px] text-ink-secondary">
                      {kb.doc_count} 篇文档 · {kb.chunk_count} 切片
                    </span>
                    <span className="inline-flex shrink-0 items-center gap-[4px] text-[11px] font-medium leading-[16px]">
                      {kb.enabled ? (
                        <>
                          <img src={dotIndexed} alt="" width={6} height={6} />
                          <span className="text-status-success">已索引</span>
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
              );
            })
          )}
        </div>
      </div>

      {/* Active Embedding Engine Card (Figma Screen C bottom card) */}
      {activeEmbedding ? (() => {
        const selectedKb = kbs.find((kb) => kb.id === selectedKbId) ?? kbs[0] ?? null;
        const dimSuffix =
          selectedKb && selectedKb.embedding_dim > 0
            ? ` · ${selectedKb.embedding_dim}d`
            : '';
        return (
          <div className="mt-3 flex flex-col gap-[4px] rounded-[8px] bg-canvas p-[12px]">
            <div className="text-[11px] font-medium leading-[16px] text-ink-secondary">
              当前索引引擎
            </div>
            <div className="tabular-nums-strict truncate font-mono text-[11.5px] font-medium leading-[17px] text-ink-primary">
              {activeEmbedding.model}
              {dimSuffix}
            </div>
            <div className="truncate text-[11px] font-normal leading-[16px] text-ink-muted">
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
              删除「{deletingKb?.name}」将永久移除该库下的所有文档、切分片段与业务术语，此操作不可撤销。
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
    </aside>
  );
}
