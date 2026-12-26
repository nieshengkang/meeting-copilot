import { useState } from 'react';
import {
  AlertTriangle,
  Edit3,
  Folder,
  FolderOpen,
  Blend,
  Lock,
  MoreHorizontal,
  Plus,
  Power,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import type { ActiveEmbeddingInfo, KnowledgeBaseSummary } from '../../types/contract';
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
  onReindex?: (id: string) => Promise<void>;
  reindexingKbIds?: Record<string, boolean>;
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
  onReindex,
  reindexingKbIds,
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
      className="kb-list flex min-h-0 shrink-0 flex-col border-r border-hairline bg-subtle"
    >
      <div className="flex shrink-0 items-center justify-between px-3 pb-4">
        <h2 className="text-[17px] font-semibold">知识库列表</h2>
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

      <div className="min-h-0 flex-1 overflow-y-auto">
        {!kbs.length && !loading && (
          <p className="px-3 py-5 text-sm text-ink-muted">还没有知识库，请先新建一个。</p>
        )}
        {[true, false].map((enabled) => {
          const group = kbs.filter((kb) => kb.enabled === enabled);
          if (!group.length) return null;
          const label = enabled ? '已启用' : '已停用';
          return (
            <section key={label} aria-label={label}>
              <h3 className="mb-2 mt-4 px-3 text-xs font-medium text-ink-muted">{label}</h3>
              {group.map((kb) => {
                const isSelected = kb.id === selectedKbId;
                const isDefault = kb.id === 'default';
                return (
                  <div
                    key={kb.id}
                    data-testid={`kb-item-${kb.id}`}
                    className={cn(
                      'kb-library mb-1 flex h-11 items-center gap-1 rounded-[9px] pl-3 pr-2',
                      isSelected
                        ? 'bg-brand-soft font-semibold text-brand dark:text-brand-hover'
                        : 'text-ink-secondary hover:bg-surface',
                      !enabled && !isSelected && 'text-ink-muted',
                    )}
                  >
                    <button
                      type="button"
                      title={kb.name}
                      aria-current={isSelected ? 'true' : undefined}
                      onClick={() => onSelectKb(kb.id)}
                      className="flex h-full min-w-0 flex-1 items-center gap-[11px] text-left text-sm"
                    >
                      {isSelected ? <FolderOpen size={18} className="shrink-0" /> : <Folder size={18} className="shrink-0" />}
                      <span className="truncate">{kb.name}</span>
                      {kb.needs_reindex && (
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-status-warning" aria-label="需要重建索引" />
                      )}
                    </button>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <button
                            type="button"
                            disabled={disabled}
                            data-testid={`kb-menu-trigger-${kb.id}`}
                            aria-label={`更多操作 ${kb.name}`}
                            className="kb-menu-toggle h-7 w-7 rounded-md hover:bg-surface disabled:opacity-30"
                          >
                            <span className="kb-menu-count text-xs tabular-nums">{kb.doc_count}</span>
                            <MoreHorizontal className="h-4 w-4" />
                          </button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-44">
                          <DropdownMenuItem
                            data-testid={`kb-menu-rename-${kb.id}`}
                            onSelect={() => openRenameDialog(kb)}
                          >
                            <Edit3 className="h-3.5 w-3.5 text-ink-muted" />
                            <span>编辑名称与简介</span>
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            data-testid={`kb-menu-toggle-${kb.id}`}
                            onSelect={() => void onToggleKbEnabled(kb.id, !kb.enabled).catch(() => undefined)}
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
                  </div>
                );
              })}
            </section>
          );
        })}
        <div className="mx-3 mb-2 mt-4 border-t border-hairline" />
        <button
          type="button"
          data-testid="kb-create-open-btn"
          disabled={disabled}
          onClick={() => setCreateOpen(true)}
          aria-label="新建知识库"
          className="flex h-11 w-full items-center gap-2.5 rounded-lg px-3 text-sm font-medium text-brand dark:text-brand-hover hover:bg-brand-soft disabled:opacity-40"
        >
          <Plus size={18} /> 新建知识库
        </button>
      </div>
      {activeEmbedding && (
        <div className="mx-2 mt-3 shrink-0 border-t border-hairline pt-4 text-xs text-ink-muted">
          <div className="mb-1 flex items-center gap-2 font-medium text-ink-secondary">
            <Blend size={15} /> 混合检索
          </div>
          <p title={activeEmbedding.model} className="truncate">关键词与语义共同匹配</p>
          <p title={activeEmbedding.model} className="mt-1 truncate">{activeEmbedding.model}</p>
        </div>
      )}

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
        <DialogContent data-testid="create-kb-dialog" className="max-h-[90vh] max-w-[526px] overflow-y-auto">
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
                <textarea
                  id="create-kb-desc"
                  aria-label="新知识库简介"
                  rows={3}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="简要说明存放的文档范围"
                  className="mt-1.5 w-full rounded-lg border border-border-soft bg-surface px-3 py-2 text-sm text-ink-primary"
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
        <DialogContent data-testid="rename-kb-dialog" className="max-h-[90vh] max-w-[526px] overflow-y-auto">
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
                <textarea
                  id="rename-kb-desc"
                  aria-label="编辑知识库简介"
                  rows={3}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  placeholder="简介（可选）"
                  className="mt-1.5 w-full rounded-lg border border-border-soft bg-surface px-3 py-2 text-sm text-ink-primary"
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
        <DialogContent data-testid="delete-kb-dialog" className="max-h-[90vh] max-w-[526px] overflow-y-auto">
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
    </aside>
  );
}
