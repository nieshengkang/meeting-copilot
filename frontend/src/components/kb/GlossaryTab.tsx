import { useCallback, useEffect, useState } from 'react';
import {
  BookMarked,
  Check,
  Edit2,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { ApiClientError, type LocalCoreApiClient } from '../../services/apiClient';
import type { KbTermItem } from '../../types/contract';
import { MockModeBadge } from '../MockModeBadge';

export interface GlossaryTabProps {
  apiClient: LocalCoreApiClient | null;
  kbId: string | null;
  kbName: string;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

export function GlossaryTab({ apiClient, kbId, kbName }: GlossaryTabProps) {
  const [terms, setTerms] = useState<KbTermItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [submittingNew, setSubmittingNew] = useState(false);
  const [savingTermId, setSavingTermId] = useState<string | null>(null);
  const [deletingTermId, setDeletingTermId] = useState<string | null>(null);

  const [newTerm, setNewTerm] = useState('');
  const [newDefinition, setNewDefinition] = useState('');

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTerm, setEditTerm] = useState('');
  const [editDefinition, setEditDefinition] = useState('');

  const [notice, setNotice] = useState<string | null>(null);
  const [extractIsMock, setExtractIsMock] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTerms = useCallback(async () => {
    if (!apiClient || !kbId || typeof apiClient.listKbTerms !== 'function') {
      setTerms([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listKbTerms(kbId);
      setTerms(Array.isArray(res.items) ? res.items : []);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [apiClient, kbId]);

  useEffect(() => {
    setNotice(null);
    setError(null);
    setExtractIsMock(false);
    setEditingId(null);
    void loadTerms();
  }, [loadTerms]);

  const handleExtractTerms = async () => {
    if (!apiClient || !kbId) {
      return;
    }
    setExtracting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiClient.extractKbTerms(kbId);
      setTerms(Array.isArray(res.items) ? res.items : []);
      setExtractIsMock(Boolean(res.is_mock));
      setNotice(
        `自动抽取完成：新增 ${res.extracted_count} 条术语，跳过已存在 ${res.skipped_count} 条`,
      );
    } catch (err) {
      setError(formatError(err));
    } finally {
      setExtracting(false);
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

    setSubmittingNew(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiClient.createKbTerm(kbId, {
        term: trimmedTerm,
        definition: trimmedDef,
      });
      setTerms((prev) => [created, ...prev]);
      setNewTerm('');
      setNewDefinition('');
      setNotice(`已添加术语「${created.term}」`);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSubmittingNew(false);
    }
  };

  const startEdit = (item: KbTermItem) => {
    setEditingId(item.id);
    setEditTerm(item.term);
    setEditDefinition(item.definition);
    setError(null);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditTerm('');
    setEditDefinition('');
  };

  const handleSaveEdit = async (termId: string) => {
    if (!apiClient) {
      return;
    }
    const trimmedTerm = editTerm.trim();
    const trimmedDef = editDefinition.trim();
    if (!trimmedTerm || !trimmedDef) {
      setError('术语名称与释义均不能为空');
      return;
    }

    setSavingTermId(termId);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiClient.updateTerm(termId, {
        term: trimmedTerm,
        definition: trimmedDef,
      });
      setTerms((prev) => prev.map((t) => (t.id === termId ? updated : t)));
      cancelEdit();
      setNotice(`术语「${updated.term}」已更新`);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSavingTermId(null);
    }
  };

  const handleDeleteTerm = async (item: KbTermItem) => {
    if (!apiClient) {
      return;
    }
    setDeletingTermId(item.id);
    setError(null);
    setNotice(null);
    try {
      await apiClient.deleteTerm(item.id);
      setTerms((prev) => prev.filter((t) => t.id !== item.id));
      if (editingId === item.id) {
        cancelEdit();
      }
      setNotice(`已删除术语「${item.term}」`);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setDeletingTermId(null);
    }
  };

  if (!kbId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
        请先在左侧选择一个知识库，再管理该库的业务术语表。
      </div>
    );
  }

  return (
    <div data-testid="glossary-tab-panel" className="space-y-4">
      {/* Header & Auto-Extract Action */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <BookMarked className="h-4 w-4 text-indigo-600" />
              <h3 className="text-sm font-bold text-slate-900">
                「{kbName || kbId}」业务术语表
              </h3>
              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                {terms.length} 条
              </span>
              {extractIsMock ? (
                <MockModeBadge compact label="模拟抽取（规则引擎）" />
              ) : null}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              启用知识库的术语将自动同步至会中实时高亮与悬浮释义，并可在设置中开启 ASR 热词增强。
            </p>
          </div>

          <button
            type="button"
            data-testid="extract-terms-btn"
            disabled={!apiClient || extracting}
            onClick={() => void handleExtractTerms()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {extracting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>{extracting ? '正在抽取术语…' : '一键自动抽取术语'}</span>
          </button>
        </div>

        {notice ? (
          <div
            data-testid="glossary-notice-banner"
            className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900"
          >
            {notice}
          </div>
        ) : null}

        {error ? (
          <div
            data-testid="glossary-error-banner"
            role="alert"
            className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
          >
            {error}
          </div>
        ) : null}
      </div>

      {/* Manual Add Form */}
      <form
        data-testid="add-term-form"
        onSubmit={(e) => void handleAddTerm(e)}
        className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
      >
        <div className="mb-2.5 text-xs font-bold text-slate-800">手动新增术语</div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-3">
            <label
              htmlFor="glossary-new-term"
              className="block text-[11px] font-semibold text-slate-600"
            >
              术语名称
            </label>
            <input
              id="glossary-new-term"
              data-testid="add-term-name-input"
              type="text"
              value={newTerm}
              onChange={(e) => setNewTerm(e.target.value)}
              placeholder="例如：滚动12个月"
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="md:col-span-7">
            <label
              htmlFor="glossary-new-def"
              className="block text-[11px] font-semibold text-slate-600"
            >
              大白话释义
            </label>
            <input
              id="glossary-new-def"
              data-testid="add-term-definition-input"
              type="text"
              value={newDefinition}
              onChange={(e) => setNewDefinition(e.target.value)}
              placeholder="例如：每笔积分自获得之日起满 12 个月后独立过期"
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="flex items-end md:col-span-2">
            <button
              type="submit"
              data-testid="add-term-submit-btn"
              disabled={!apiClient || submittingNew || !newTerm.trim() || !newDefinition.trim()}
              className="inline-flex w-full items-center justify-center gap-1 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {submittingNew ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              <span>新增</span>
            </button>
          </div>
        </div>
      </form>

      {/* Term List */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 px-4 py-3 text-xs font-bold text-slate-800">
          术语列表
        </div>

        {loading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
            <span>正在加载术语表…</span>
          </div>
        ) : terms.length === 0 ? (
          <div className="px-4 py-10 text-center text-xs text-slate-500">
            当前知识库暂无术语，可点击上方「一键自动抽取术语」或手动新增。
          </div>
        ) : (
          <ul data-testid="glossary-term-list" className="divide-y divide-slate-100">
            {terms.map((item) => {
              const isEditing = editingId === item.id;
              const isSaving = savingTermId === item.id;
              const isDeleting = deletingTermId === item.id;
              const sourceLabel = item.source_doc_name
                ? item.source_heading_path
                  ? `${item.source_doc_name} › ${item.source_heading_path}`
                  : item.source_doc_name
                : '手动维护';

              return (
                <li
                  key={item.id}
                  data-testid={`term-row-${item.id}`}
                  className="px-4 py-3 transition-colors hover:bg-slate-50/70"
                >
                  {isEditing ? (
                    <div className="space-y-2">
                      <div className="grid grid-cols-1 gap-2 md:grid-cols-12">
                        <input
                          type="text"
                          data-testid={`edit-term-name-${item.id}`}
                          value={editTerm}
                          onChange={(e) => setEditTerm(e.target.value)}
                          className="rounded-lg border border-indigo-300 px-2.5 py-1.5 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-indigo-100 md:col-span-3"
                          aria-label="编辑术语名称"
                        />
                        <input
                          type="text"
                          data-testid={`edit-term-def-${item.id}`}
                          value={editDefinition}
                          onChange={(e) => setEditDefinition(e.target.value)}
                          className="rounded-lg border border-indigo-300 px-2.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100 md:col-span-7"
                          aria-label="编辑术语释义"
                        />
                        <div className="flex items-center justify-end gap-1.5 md:col-span-2">
                          <button
                            type="button"
                            data-testid={`save-term-btn-${item.id}`}
                            disabled={isSaving}
                            onClick={() => void handleSaveEdit(item.id)}
                            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                          >
                            {isSaving ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <Check className="h-3 w-3" />
                            )}
                            <span>保存</span>
                          </button>
                          <button
                            type="button"
                            onClick={cancelEdit}
                            className="rounded-md border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-100"
                            aria-label="取消编辑术语"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded bg-indigo-50 px-2 py-0.5 text-xs font-bold text-indigo-800">
                            {item.term}
                          </span>
                          <span
                            data-testid={`term-source-${item.id}`}
                            className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600"
                          >
                            📎 {sourceLabel}
                          </span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-slate-700">
                          {item.definition}
                        </p>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          data-testid={`edit-term-btn-${item.id}`}
                          onClick={() => startEdit(item)}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
                        >
                          <Edit2 className="h-3 w-3" />
                          <span>编辑</span>
                        </button>
                        <button
                          type="button"
                          data-testid={`delete-term-btn-${item.id}`}
                          disabled={isDeleting}
                          onClick={() => void handleDeleteTerm(item)}
                          className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-white px-2 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
                        >
                          {isDeleting ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Trash2 className="h-3 w-3" />
                          )}
                          <span>删除</span>
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
