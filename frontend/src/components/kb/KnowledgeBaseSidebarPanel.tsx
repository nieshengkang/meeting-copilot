import { useState } from 'react';
import {
  AlertTriangle,
  Check,
  Database,
  Edit3,
  FolderPlus,
  Lock,
  Power,
  Trash2,
  X,
} from 'lucide-react';
import type { ActiveEmbeddingInfo, KnowledgeBaseSummary } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';

export interface KnowledgeBaseSidebarPanelProps {
  kbs: KnowledgeBaseSummary[];
  selectedKbId: string | null;
  activeEmbedding: ActiveEmbeddingInfo | null;
  disabled?: boolean;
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
  onSelectKb,
  onCreateKb,
  onRenameKb,
  onToggleKbEnabled,
  onDeleteKb,
}: KnowledgeBaseSidebarPanelProps) {
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [submittingCreate, setSubmittingCreate] = useState(false);

  const [editingKbId, setEditingKbId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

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
      setCreating(false);
    } catch {
      // Error surfaced via store
    } finally {
      setSubmittingCreate(false);
    }
  };

  const startEdit = (kb: KnowledgeBaseSummary) => {
    setEditingKbId(kb.id);
    setEditName(kb.name);
    setEditDesc(kb.description);
    setConfirmDeleteId(null);
  };

  const handleSaveEdit = async (kbId: string) => {
    const trimmed = editName.trim();
    if (!trimmed) {
      return;
    }
    try {
      await onRenameKb(kbId, trimmed, editDesc.trim());
      setEditingKbId(null);
    } catch {
      // Error surfaced via store
    }
  };

  const handleConfirmDelete = async (kbId: string) => {
    try {
      await onDeleteKb(kbId);
      setConfirmDeleteId(null);
    } catch {
      // Error surfaced via store
    }
  };

  return (
    <section
      aria-label="知识库列表"
      className="flex w-full flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:w-72 lg:shrink-0"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-indigo-600" />
          <h2 className="text-sm font-bold text-slate-900">知识库 ({kbs.length})</h2>
        </div>
        <button
          type="button"
          disabled={disabled}
          onClick={() => {
            setCreating((prev) => !prev);
            setEditingKbId(null);
          }}
          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          <FolderPlus className="h-3.5 w-3.5" />
          <span>新建</span>
        </button>
      </div>

      {/* Create form */}
      {creating ? (
        <form
          onSubmit={(e) => void handleCreateSubmit(e)}
          className="space-y-2 border-b border-slate-200 bg-indigo-50/40 p-3"
        >
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="输入知识库名称（如：积分项目）"
            aria-label="新知识库名称"
            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            autoFocus
          />
          <input
            type="text"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="简介（可选）"
            aria-label="新知识库简介"
            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
          <div className="flex justify-end gap-1.5">
            <button
              type="button"
              onClick={() => {
                setCreating(false);
                setNewName('');
                setNewDesc('');
              }}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={!newName.trim() || submittingCreate}
              className="rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {submittingCreate ? '创建中...' : '确认新建'}
            </button>
          </div>
        </form>
      ) : null}

      {/* KB list */}
      <div className="flex-1 divide-y divide-slate-100 overflow-y-auto p-2">
        {kbs.length === 0 ? (
          <div className="px-3 py-8 text-center text-xs text-slate-400">
            暂无知识库，请先连接本地后端或点击新建
          </div>
        ) : (
          kbs.map((kb) => {
            const isSelected = kb.id === selectedKbId;
            const isDefault = kb.id === 'default';
            const isEditing = editingKbId === kb.id;
            const isConfirmingDelete = confirmDeleteId === kb.id;

            return (
              <div
                key={kb.id}
                data-testid={`kb-item-${kb.id}`}
                className={`rounded-lg p-2.5 transition-colors ${
                  isSelected
                    ? 'bg-indigo-50/90 ring-1 ring-indigo-200'
                    : 'hover:bg-slate-50'
                }`}
              >
                {isEditing ? (
                  <div className="space-y-2">
                    <input
                      type="text"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      aria-label="重命名知识库"
                      className="w-full rounded border border-indigo-300 bg-white px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      autoFocus
                    />
                    <input
                      type="text"
                      value={editDesc}
                      onChange={(e) => setEditDesc(e.target.value)}
                      placeholder="简介（可选）"
                      aria-label="编辑知识库简介"
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    />
                    <div className="flex justify-end gap-1">
                      <button
                        type="button"
                        onClick={() => setEditingKbId(null)}
                        className="inline-flex items-center gap-0.5 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
                      >
                        <X className="h-3 w-3" />
                        取消
                      </button>
                      <button
                        type="button"
                        disabled={!editName.trim()}
                        onClick={() => void handleSaveEdit(kb.id)}
                        className="inline-flex items-center gap-0.5 rounded bg-indigo-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                      >
                        <Check className="h-3 w-3" />
                        保存
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => onSelectKb(kb.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${
                              kb.enabled ? 'bg-emerald-500' : 'bg-slate-300'
                            }`}
                            title={kb.enabled ? '已启用' : '已停用'}
                          />
                          <span
                            className={`truncate text-sm font-semibold ${
                              isSelected ? 'text-indigo-900' : 'text-slate-800'
                            }`}
                          >
                            {kb.name}
                          </span>
                          {isDefault ? (
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                              默认
                            </span>
                          ) : null}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                          <span>{kb.doc_count} 篇文档</span>
                          <span>·</span>
                          <span>{kb.chunk_count} 分块</span>
                          {kb.needs_reindex ? (
                            <span className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-800">
                              <AlertTriangle className="h-3 w-3" />
                              需重建索引
                            </span>
                          ) : null}
                        </div>
                      </button>

                      {/* Actions */}
                      <div className="flex shrink-0 items-center gap-0.5">
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => void onToggleKbEnabled(kb.id, !kb.enabled)}
                          title={kb.enabled ? '停用知识库' : '启用知识库'}
                          aria-label={kb.enabled ? `停用 ${kb.name}` : `启用 ${kb.name}`}
                          className={`rounded p-1 transition-colors disabled:opacity-40 ${
                            kb.enabled
                              ? 'text-emerald-600 hover:bg-emerald-50'
                              : 'text-slate-400 hover:bg-slate-100'
                          }`}
                        >
                          <Power className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => startEdit(kb)}
                          title="重命名知识库"
                          aria-label={`重命名 ${kb.name}`}
                          className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                        </button>
                        {isDefault ? (
                          <span
                            title="默认知识库受系统保护，不可删除"
                            aria-label="默认知识库不可删除"
                            className="inline-flex items-center rounded p-1 text-slate-300"
                          >
                            <Lock className="h-3.5 w-3.5" />
                          </span>
                        ) : (
                          <button
                            type="button"
                            disabled={disabled}
                            onClick={() =>
                              setConfirmDeleteId(isConfirmingDelete ? null : kb.id)
                            }
                            title="删除知识库"
                            aria-label={`删除 ${kb.name}`}
                            className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-40"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    {isConfirmingDelete ? (
                      <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-900">
                        <span>确认删除该库及所有文档？</span>
                        <div className="flex gap-1">
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded bg-white px-2 py-0.5 text-slate-600 hover:bg-slate-100"
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleConfirmDelete(kb.id)}
                            className="rounded bg-rose-600 px-2 py-0.5 font-semibold text-white hover:bg-rose-700"
                          >
                            确认删除
                          </button>
                        </div>
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Active Embedding summary footer */}
      {activeEmbedding ? (
        <div className="space-y-1.5 border-t border-slate-200 bg-slate-50 px-3.5 py-3 text-[11px] text-slate-600">
          <div className="font-semibold text-slate-700">当前 Embedding 模型</div>
          <div className="truncate font-mono text-slate-600">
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
    </section>
  );
}
