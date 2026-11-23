import { useState } from 'react';
import {
  AlertTriangle,
  Database,
  Edit3,
  Lock,
  MoreHorizontal,
  Plus,
  Power,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import type { ActiveEmbeddingInfo, KnowledgeBaseSummary } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';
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
      className="flex w-full shrink-0 flex-col border-b border-hairline bg-surface lg:h-full lg:w-[256px] lg:border-b-0 lg:border-r"
    >
      {/* Compact Header */}
      <div className="flex items-center justify-between border-b border-hairline px-3.5 py-3">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-brand dark:text-brand-hover" />
          <h2 className="text-sm font-semibold text-ink-primary">知识库</h2>
          <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
            {kbs.length}
          </Badge>
        </div>
        <div className="flex items-center gap-1">
          {onRefresh ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  disabled={disabled || loading}
                  onClick={() => void onRefresh()}
                  aria-label="刷新知识库"
                >
                  <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom">刷新知识库</TooltipContent>
            </Tooltip>
          ) : null}

          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="subtle"
                size="xs"
                data-testid="kb-create-open-btn"
                disabled={disabled}
                onClick={() => setCreateOpen(true)}
                aria-label="新建知识库"
                className="gap-1 px-2 text-ink-primary"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>新建</span>
              </Button>
            </TooltipTrigger>
            <TooltipContent side="bottom">新建项目知识库</TooltipContent>
          </Tooltip>
        </div>
      </div>

      {/* KB list */}
      <div className="flex-1 space-y-1 overflow-y-auto p-2">
        {kbs.length === 0 ? (
          <div className="px-3 py-8 text-center text-xs text-ink-muted">
            暂无知识库，请点击右上角「新建」创建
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
                  'group relative flex items-center gap-1.5 rounded-lg px-2.5 py-2 transition-colors',
                  isSelected
                    ? 'bg-brand-soft text-brand dark:text-brand-hover'
                    : 'text-ink-primary hover:bg-subtle',
                )}
              >
                <button
                  type="button"
                  onClick={() => onSelectKb(kb.id)}
                  className="flex min-w-0 flex-1 items-center gap-2 text-left focus:outline-none"
                >
                  <span
                    className={cn(
                      'h-2 w-2 shrink-0 rounded-full',
                      kb.enabled ? 'bg-status-success' : 'bg-ink-muted/40',
                    )}
                    title={kb.enabled ? '已启用' : '已停用'}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={cn(
                          'truncate text-sm font-medium',
                          isSelected
                            ? 'text-brand dark:text-brand-hover'
                            : 'text-ink-primary',
                        )}
                      >
                        {kb.name}
                      </span>
                      {isDefault ? (
                        <span className="shrink-0 rounded bg-subtle px-1 py-0.5 text-[10px] font-medium text-ink-muted">
                          默认
                        </span>
                      ) : null}
                      {kb.needs_reindex ? (
                        <AlertTriangle
                          className="h-3.5 w-3.5 shrink-0 text-status-warning"
                          aria-label="需要重建索引"
                        />
                      ) : null}
                    </div>
                  </div>
                </button>

                <span
                  className={cn(
                    'tabular-nums-strict shrink-0 rounded-full px-1.5 py-0.5 text-[11px] font-medium',
                    isSelected
                      ? 'bg-brand/15 text-brand dark:text-brand-hover'
                      : 'bg-subtle text-ink-muted',
                  )}
                  title={`${kb.doc_count} 篇文档 · ${kb.chunk_count} 分块`}
                >
                  {kb.doc_count}
                </span>

                {/* Hover / focus-visible Radix DropdownMenu */}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      disabled={disabled}
                      data-testid={`kb-menu-trigger-${kb.id}`}
                      aria-label={`更多操作 ${kb.name}`}
                      className={cn(
                        'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-ink-muted transition-opacity hover:bg-surface/80 hover:text-ink-primary focus:opacity-100 focus:outline-none focus:ring-2 focus:ring-brand/30 disabled:opacity-30',
                        'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 data-[state=open]:opacity-100',
                      )}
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
            );
          })
        )}
      </div>

      {/* Active Embedding summary footer */}
      {activeEmbedding ? (
        <div className="space-y-1.5 border-t border-hairline bg-subtle/40 px-3.5 py-3 text-[11px] text-ink-secondary">
          <div className="font-medium text-ink-primary">当前向量索引模型</div>
          <div className="truncate font-mono text-ink-muted">
            {activeEmbedding.provider} / {activeEmbedding.model}
          </div>
          {activeEmbedding.is_mock ? (
            <MockModeBadge
              compact
              label="模拟模式（非真实云端 Embedding）"
              className="mt-1"
            />
          ) : null}
        </div>
      ) : null}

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
