import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookMarked,
  BookOpen,
  CheckCircle2,
  FileText,
  RefreshCw,
  Search,
  ServerOff,
  X,
  XCircle,
} from 'lucide-react';
import { DocumentManagerTab } from '../components/kb/DocumentManagerTab';
import { DocumentPreviewDrawer } from '../components/kb/DocumentPreviewDrawer';
import { GlossaryTab } from '../components/kb/GlossaryTab';
import { KnowledgeBaseSidebarPanel } from '../components/kb/KnowledgeBaseSidebarPanel';
import { SearchTestTab } from '../components/kb/SearchTestTab';
import { UploadConflictModal } from '../components/kb/UploadConflictModal';
import { MockModeBadge } from '../components/MockModeBadge';
import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';

export type KbWorkspaceTab = 'documents' | 'search' | 'glossary';

export function KnowledgeBasePage() {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const [activeTab, setActiveTab] = useState<KbWorkspaceTab>('documents');
  const [resolvingConflict, setResolvingConflict] = useState(false);

  const {
    kbs,
    activeEmbedding,
    selectedKbId,
    loadingKbs,
    reindexingKbIds,
    documents,
    loadingDocs,
    docActionMap,
    uploadQueue,
    activeConflict,
    preview,
    search,
    notice,
    error,
    clearNotice,
    clearError,
    loadKnowledgeBases,
    selectKnowledgeBase,
    createKnowledgeBase,
    updateKnowledgeBase,
    deleteKnowledgeBase,
    reindexKnowledgeBase,
    loadDocuments,
    enqueueAndUploadFiles,
    resolveUploadConflict,
    clearFinishedUploads,
    toggleDocumentEnabled,
    reparseDocument,
    deleteDocument,
    openDocumentPreview,
    setPreviewHighlightChunk,
    closeDocumentPreview,
    setSearchQuery,
    setSearchMeetingTopic,
    setSearchTermsInput,
    setSearchSelectedKbIds,
    toggleSearchKbId,
    setSearchTopK,
    runSearch,
  } = useKbStore();

  useEffect(() => {
    if (!apiClient) {
      return;
    }
    void loadKnowledgeBases(apiClient).catch(() => undefined);
  }, [apiClient, loadKnowledgeBases]);

  useEffect(() => {
    if (!apiClient || !selectedKbId) {
      return;
    }
    void loadDocuments(apiClient, selectedKbId).catch(() => undefined);
  }, [apiClient, selectedKbId, loadDocuments]);

  const selectedKb = kbs.find((kb) => kb.id === selectedKbId) ?? null;
  const kbsNeedingReindex = kbs.filter((kb) => kb.needs_reindex);
  const bannerKb =
    selectedKb?.needs_reindex
      ? selectedKb
      : (kbsNeedingReindex[0] ?? null);

  const handleRefreshAll = async () => {
    if (!apiClient) {
      return;
    }
    try {
      const res = await loadKnowledgeBases(apiClient);
      const targetId = useKbStore.getState().selectedKbId ?? res.items[0]?.id;
      if (targetId) {
        await loadDocuments(apiClient, targetId);
      }
    } catch {
      // Handled in store
    }
  };

  const handleResolveConflict = async (
    choice: 'overwrite' | 'keep_new_version' | 'cancel',
  ) => {
    if (!apiClient) {
      return;
    }
    setResolvingConflict(true);
    try {
      await resolveUploadConflict(apiClient, choice);
    } finally {
      setResolvingConflict(false);
    }
  };

  const isMockEmbedding =
    activeEmbedding?.is_mock === true || search.result?.is_mock === true;

  return (
    <div className="mx-auto max-w-7xl space-y-5 p-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <BookOpen className="h-5 w-5 text-indigo-600" />
            <h1 className="text-xl font-bold text-slate-900">
              本地知识库（PRD / 业务文档）
            </h1>
            {isMockEmbedding ? (
              <MockModeBadge label="模拟模式（非真实云端 Embedding）" />
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            按项目维护历史需求文档，支持 .docx / .md 语义分块、LanceDB 向量 + BM25 混合检索与原文分块高亮定位。
          </p>
        </div>

        <button
          type="button"
          disabled={!apiClient || loadingKbs}
          onClick={() => void handleRefreshAll()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingKbs ? 'animate-spin' : ''}`} />
          <span>刷新知识库</span>
        </button>
      </div>

      {/* Backend unavailable banner */}
      {!apiClient ? (
        <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-100 px-4 py-3 text-xs text-slate-700">
          <ServerOff className="h-4 w-4 shrink-0 text-slate-500" />
          <span>
            本地后端服务尚未就绪（或处于浏览器预览模式），知识库读写与检索测试将在本地后端在线后自动启用。
          </span>
        </div>
      ) : null}

      {/* needs_reindex prominent banner */}
      {bannerKb ? (
        <div
          data-testid="kb-needs-reindex-banner"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3.5 text-amber-950 shadow-sm"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
            <div className="text-xs leading-relaxed">
              <div className="text-sm font-bold">
                知识库「{bannerKb.name}」需要重建向量索引
                {kbsNeedingReindex.length > 1
                  ? `（共 ${kbsNeedingReindex.length} 个知识库待重建）`
                  : ''}
              </div>
              <p className="mt-0.5 text-amber-900">
                当前 Embedding 模型已切换为{' '}
                <code className="rounded bg-amber-100 px-1 py-0.5 font-mono">
                  {activeEmbedding
                    ? `${activeEmbedding.provider} / ${activeEmbedding.model}`
                    : '新模型'}
                </code>
                ，与该库既有向量（{bannerKb.embedding_provider} / {bannerKb.embedding_model}，
                {bannerKb.embedding_dim} 维）不一致。请重建索引以确保混合检索正常。
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={!apiClient || Boolean(reindexingKbIds[bannerKb.id])}
            onClick={() =>
              apiClient ? void reindexKnowledgeBase(apiClient, bannerKb.id) : undefined
            }
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-amber-700 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${reindexingKbIds[bannerKb.id] ? 'animate-spin' : ''}`}
            />
            <span>
              {reindexingKbIds[bannerKb.id] ? '正在重建索引...' : '一键重建索引'}
            </span>
          </button>
        </div>
      ) : null}

      {/* Feedback banners */}
      {notice ? (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900">
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{notice}</span>
          </span>
          <button
            type="button"
            onClick={clearNotice}
            aria-label="关闭提示"
            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {error ? (
        <div
          data-testid="kb-error-banner"
          className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-900"
        >
          <span className="flex items-center gap-2">
            <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </span>
          <button
            type="button"
            onClick={clearError}
            aria-label="关闭错误提示"
            className="rounded p-0.5 text-rose-700 hover:bg-rose-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* Main 2-column workspace */}
      <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
        <KnowledgeBaseSidebarPanel
          kbs={kbs}
          selectedKbId={selectedKbId}
          activeEmbedding={activeEmbedding}
          disabled={!apiClient}
          onSelectKb={selectKnowledgeBase}
          onCreateKb={async (name, description) => {
            if (!apiClient) return;
            await createKnowledgeBase(apiClient, { name, description });
          }}
          onRenameKb={async (kbId, name, description) => {
            if (!apiClient) return;
            await updateKnowledgeBase(apiClient, kbId, { name, description });
          }}
          onToggleKbEnabled={async (kbId, enabled) => {
            if (!apiClient) return;
            await updateKnowledgeBase(apiClient, kbId, { enabled });
          }}
          onDeleteKb={async (kbId) => {
            if (!apiClient) return;
            await deleteKnowledgeBase(apiClient, kbId);
          }}
        />

        {/* Right workspace */}
        <div className="min-w-0 flex-1 space-y-4">
          {/* Selected KB Header + Sub-tabs */}
          <div className="rounded-xl border border-slate-200 bg-white px-5 pt-4 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3 pb-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="truncate text-base font-bold text-slate-900">
                    {selectedKb ? selectedKb.name : '未选择知识库'}
                  </h2>
                  {selectedKb ? (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        selectedKb.enabled
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-slate-100 text-slate-500'
                      }`}
                    >
                      {selectedKb.enabled ? '已启用' : '已停用'}
                    </span>
                  ) : null}
                </div>
                {selectedKb ? (
                  <p className="mt-1 text-xs text-slate-500">
                    {selectedKb.description || '用于沉淀该项目相关的需求文档与业务规范'}
                    {' · '}
                    索引模型：
                    <span className="font-mono">
                      {selectedKb.embedding_provider}/{selectedKb.embedding_model} (
                      {selectedKb.embedding_dim}d)
                    </span>
                  </p>
                ) : null}
              </div>

              {selectedKb ? (
                <button
                  type="button"
                  disabled={!apiClient || Boolean(reindexingKbIds[selectedKb.id])}
                  onClick={() =>
                    apiClient
                      ? void reindexKnowledgeBase(apiClient, selectedKb.id)
                      : undefined
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${
                      reindexingKbIds[selectedKb.id] ? 'animate-spin' : ''
                    }`}
                  />
                  <span>
                    {reindexingKbIds[selectedKb.id] ? '重建中...' : '重建索引'}
                  </span>
                </button>
              ) : null}
            </div>

            {/* Tabs */}
            <div className="flex gap-6 border-t border-slate-100" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'documents'}
                onClick={() => setActiveTab('documents')}
                className={`inline-flex items-center gap-2 border-b-2 py-3 text-sm font-semibold transition-colors ${
                  activeTab === 'documents'
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                <FileText className="h-4 w-4" />
                <span>文档管理</span>
                {selectedKb ? (
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                    {selectedKb.doc_count}
                  </span>
                ) : null}
              </button>

              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'search'}
                onClick={() => setActiveTab('search')}
                className={`inline-flex items-center gap-2 border-b-2 py-3 text-sm font-semibold transition-colors ${
                  activeTab === 'search'
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                <Search className="h-4 w-4" />
                <span>检索测试</span>
              </button>

              <button
                type="button"
                role="tab"
                data-testid="kb-tab-glossary"
                aria-selected={activeTab === 'glossary'}
                onClick={() => setActiveTab('glossary')}
                className={`inline-flex items-center gap-2 border-b-2 py-3 text-sm font-semibold transition-colors ${
                  activeTab === 'glossary'
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                <BookMarked className="h-4 w-4" />
                <span>术语表</span>
              </button>
            </div>
          </div>

          {/* Active Tab Body */}
          {activeTab === 'documents' ? (
            <DocumentManagerTab
              kbId={selectedKbId}
              kbName={selectedKb?.name ?? ''}
              documents={documents}
              loadingDocs={loadingDocs}
              docActionMap={docActionMap}
              uploadQueue={uploadQueue}
              disabled={!apiClient}
              onUploadFiles={async (files) => {
                if (!apiClient || !selectedKbId) return;
                await enqueueAndUploadFiles(apiClient, selectedKbId, files);
              }}
              onClearFinishedUploads={clearFinishedUploads}
              onToggleEnabled={async (docId, enabled) => {
                if (!apiClient) return;
                await toggleDocumentEnabled(apiClient, docId, enabled).catch(
                  () => undefined,
                );
              }}
              onPreview={async (docId) => {
                if (!apiClient) return;
                await openDocumentPreview(apiClient, docId, null);
              }}
              onReparse={async (docId) => {
                if (!apiClient) return;
                await reparseDocument(apiClient, docId).catch(() => undefined);
              }}
              onDelete={async (docId) => {
                if (!apiClient) return;
                await deleteDocument(apiClient, docId).catch(() => undefined);
              }}
            />
          ) : activeTab === 'search' ? (
            <SearchTestTab
              kbs={kbs}
              search={search}
              reindexingKbIds={reindexingKbIds}
              disabled={!apiClient}
              onQueryChange={setSearchQuery}
              onMeetingTopicChange={setSearchMeetingTopic}
              onTermsInputChange={setSearchTermsInput}
              onToggleKbId={toggleSearchKbId}
              onClearSelectedKbs={() => setSearchSelectedKbIds([])}
              onTopKChange={setSearchTopK}
              onRunSearch={async () => {
                if (!apiClient) return;
                await runSearch(apiClient);
              }}
              onTriggerReindex={async (kbId) => {
                if (!apiClient) return;
                await reindexKnowledgeBase(apiClient, kbId).catch(() => undefined);
              }}
              onOpenHitPreview={async (docId, chunkId) => {
                if (!apiClient) return;
                await openDocumentPreview(apiClient, docId, chunkId);
              }}
            />
          ) : (
            <GlossaryTab
              apiClient={apiClient}
              kbId={selectedKbId}
              kbName={selectedKb?.name ?? ''}
            />
          )}
        </div>
      </div>

      {/* Upload Conflict Decision Modal */}
      <UploadConflictModal
        conflict={activeConflict}
        busy={resolvingConflict}
        onResolve={(choice) => void handleResolveConflict(choice)}
      />

      {/* Right Slide-Over Document Preview Drawer */}
      <DocumentPreviewDrawer
        open={preview.open}
        loading={preview.loading}
        data={preview.data}
        highlightChunkId={preview.highlightChunkId}
        error={preview.error}
        onClose={closeDocumentPreview}
        onSelectChunk={setPreviewHighlightChunk}
      />
    </div>
  );
}
