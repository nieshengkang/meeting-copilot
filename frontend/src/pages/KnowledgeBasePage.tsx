import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Upload,
  RefreshCw,
  ServerOff,
  UploadCloud,
  X,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import '../components/kb/knowledge.css';
import { DocumentManagerTab } from '../components/kb/DocumentManagerTab';
import { DocumentPreviewDrawer } from '../components/kb/DocumentPreviewDrawer';
import { GlossaryTab } from '../components/kb/GlossaryTab';
import { KnowledgeBaseSidebarPanel } from '../components/kb/KnowledgeBaseSidebarPanel';
import { SearchTestTab } from '../components/kb/SearchTestTab';
import { UploadConflictModal } from '../components/kb/UploadConflictModal';
import {
  DataSendScopeList,
  resolveEmbeddingTarget,
  resolveLlmTarget,
} from '../components/meeting/PrivacyConsentModal';
import { MockModeBadge } from '../components/MockModeBadge';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  TooltipProvider,
  cn,
} from '../components/ui';
import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import { useSettingsStore } from '../stores/settingsStore';
import { KB_ALLOWED_FILE_ACCEPT, KB_ALLOWED_FILE_DISPLAY } from '../types/contract';

export type KbWorkspaceTab = 'documents' | 'glossary' | 'search';

function hasDraggedFiles(e: React.DragEvent): boolean {
  const types = e.dataTransfer?.types;
  if (!types) {
    return true;
  }
  return Array.from(types).includes('Files');
}

export function KnowledgeBasePage(_props: {
  onOpenCommandPalette?: () => void;
} = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const settings = useSettingsStore((s) => s.settings);
  const [actionSlot, setActionSlot] = useState<HTMLDivElement | null>(null);
  const [activeTab, setActiveTab] = useState<KbWorkspaceTab>('documents');
  const [glossaryCount, setGlossaryCount] = useState<number | null>(null);
  const [resolvingConflict, setResolvingConflict] = useState(false);
  const [draggingOver, setDraggingOver] = useState(false);
  const [importScopeNotice, setImportScopeNotice] = useState<
    { kind: 'pick' } | { kind: 'drop'; files: File[] } | null
  >(null);
  const [importScopeAcknowledged, setImportScopeAcknowledged] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);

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
      setGlossaryCount(null);
      return;
    }
    setGlossaryCount(null);
    void loadDocuments(apiClient, selectedKbId).catch(() => undefined);
    if (typeof apiClient.listKbTerms === 'function') {
      let cancelled = false;
      void apiClient
        .listKbTerms(selectedKbId)
        .then((res) => {
          if (!cancelled) {
            setGlossaryCount(Array.isArray(res.items) ? res.items.length : 0);
          }
        })
        .catch(() => undefined);
      return () => {
        cancelled = true;
      };
    }
  }, [apiClient, selectedKbId, loadDocuments]);

  // Surface routine store success notices through sonner Toast instead of jumping banners
  useEffect(() => {
    if (!notice) {
      return;
    }
    toast.success(notice);
    clearNotice();
  }, [notice, clearNotice]);

  const selectedKb = kbs.find((kb) => kb.id === selectedKbId) ?? null;
  const kbsNeedingReindex = kbs.filter((kb) => kb.needs_reindex);
  const bannerKb = selectedKb?.needs_reindex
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

  const handleUploadFiles = async (files: File[]) => {
    if (!apiClient || !selectedKbId || files.length === 0) {
      return;
    }
    if (activeTab !== 'documents') {
      setActiveTab('documents');
    }
    await enqueueAndUploadFiles(apiClient, selectedKbId, files);
  };

  const handleRequestFileSelect = () => {
    if (!apiClient || !selectedKbId) {
      return;
    }
    if (!importScopeAcknowledged) {
      setImportScopeNotice({ kind: 'pick' });
      return;
    }
    fileInputRef.current?.click();
  };

  const handleImportScopeContinue = () => {
    const notice = importScopeNotice;
    setImportScopeNotice(null);
    setImportScopeAcknowledged(true);
    if (notice?.kind === 'pick') {
      fileInputRef.current?.click();
    } else if (notice?.kind === 'drop') {
      void handleUploadFiles(notice.files);
    }
  };

  const handleImportScopeCancel = () => {
    setImportScopeNotice(null);
  };

  // Reset drag-over overlay if a drag is canceled or window loses focus
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const resetDragState = () => {
      dragDepthRef.current = 0;
      setDraggingOver(false);
    };
    window.addEventListener('dragend', resetDragState);
    window.addEventListener('blur', resetDragState);
    return () => {
      window.removeEventListener('dragend', resetDragState);
      window.removeEventListener('blur', resetDragState);
    };
  }, []);

  const handleWorkspaceDragEnter = (e: React.DragEvent<HTMLDivElement>) => {
    if (!hasDraggedFiles(e)) {
      return;
    }
    e.preventDefault();
    if (!apiClient || !selectedKbId) {
      return;
    }
    dragDepthRef.current += 1;
    setDraggingOver(true);
  };

  const handleWorkspaceDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    if (!hasDraggedFiles(e)) {
      return;
    }
    e.preventDefault();
    if (!apiClient || !selectedKbId) {
      return;
    }
    if (e.dataTransfer) {
      e.dataTransfer.dropEffect = 'copy';
    }
    if (dragDepthRef.current === 0) {
      dragDepthRef.current = 1;
      setDraggingOver(true);
    }
  };

  const handleWorkspaceDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    if (!hasDraggedFiles(e)) {
      return;
    }
    e.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setDraggingOver(false);
    }
  };

  const handleWorkspaceDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    dragDepthRef.current = 0;
    setDraggingOver(false);
    if (!apiClient || !selectedKbId) {
      return;
    }
    const files = Array.from(e.dataTransfer?.files ?? []);
    if (files.length > 0) {
      void handleUploadFiles(files);
    }
  };

  const isMockEmbedding =
    activeEmbedding?.is_mock === true || search.result?.is_mock === true;
  const tabs: [KbWorkspaceTab, string][] = [
    ['documents', '文档管理'],
    ['glossary', glossaryCount ? `术语表 (${glossaryCount})` : '术语表'],
    ['search', '检索测试'],
  ];
  const reindex = async (id: string) => {
    if (apiClient) await reindexKnowledgeBase(apiClient, id).catch(() => undefined);
  };

  return (
    <TooltipProvider delayDuration={200}>
      <div
        data-testid="kb-page"
        className="kb-workbench relative flex h-full min-h-0 w-full overflow-hidden bg-surface text-ink-primary"
      >
        <KnowledgeBaseSidebarPanel
          kbs={kbs}
          selectedKbId={selectedKbId}
          activeEmbedding={activeEmbedding}
          disabled={!apiClient}
          loading={loadingKbs}
          onRefresh={handleRefreshAll}
          onReindex={reindex}
          reindexingKbIds={reindexingKbIds}
          onSelectKb={(id) => {
            if (id !== selectedKbId) closeDocumentPreview();
            selectKnowledgeBase(id);
          }}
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

        <section
          data-testid="kb-workspace-dropzone"
          data-dragging={draggingOver}
          onDragEnter={handleWorkspaceDragEnter}
          onDragOver={handleWorkspaceDragOver}
          onDragLeave={handleWorkspaceDragLeave}
          onDrop={handleWorkspaceDrop}
          className="kb-workspace relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
        >
          <header className="kb-heading flex shrink-0 items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-4">
              <span className="kb-folder" aria-hidden="true"><span /></span>
              <div className="min-w-0">
                <h1 className="truncate text-[25px] font-semibold leading-snug tracking-tight" title={selectedKb?.name}>
                  {selectedKb?.name ?? '知识库'}
                </h1>
                <p className="mt-1 truncate text-[13px] text-ink-secondary" title={selectedKb?.description}>
                  {selectedKb?.description || (selectedKb ? '管理项目文档与业务术语' : '选择或新建一个知识库')}
                </p>
              </div>
            </div>
            <div className="flex shrink-0 items-center gap-3">
              {activeTab === 'documents' && (
                <Button
                  variant="primary"
                  className="kb-import-trigger"
                  data-testid="kb-upload-btn"
                  disabled={!apiClient || !selectedKbId}
                  onClick={handleRequestFileSelect}
                >
                  <Upload className="h-4 w-4" /> 导入文档
                </Button>
              )}
              {activeTab === 'glossary' && <div ref={setActionSlot} />}
            </div>
          </header>
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 border-b border-hairline">
            <div className="flex shrink-0 items-center gap-6" role="tablist" aria-label="知识库工作区页签">
              {tabs.map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === id}
                  data-testid={`kb-tab-${id}`}
                  onClick={() => setActiveTab(id)}
                  className={cn(
                    'h-[50px] border-b-2 text-sm font-medium transition-colors',
                    activeTab === id
                      ? 'border-brand font-semibold text-brand dark:text-brand-hover'
                      : 'border-transparent text-ink-muted hover:text-ink-primary',
                  )}
                >
                  {label}
                  {id === 'glossary' && <span className="sr-only">业务术语热词</span>}
                </button>
              ))}
            </div>
            {isMockEmbedding ? (
              <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
            ) : selectedKb ? (
              <span className="truncate text-xs tabular-nums text-ink-muted">
                {selectedKb.doc_count} 篇文档　·　{selectedKb.chunk_count} 个片段
              </span>
            ) : null}
          </div>
          {/* Shared Hidden File Input */}
          <input
            ref={fileInputRef}
            data-testid="kb-file-input"
            type="file"
            multiple
            accept={KB_ALLOWED_FILE_ACCEPT}
            disabled={!apiClient || !selectedKbId}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length > 0) {
                void handleUploadFiles(files);
              }
              e.target.value = '';
            }}
            className="hidden"
          />

          {/* Keep the destination folder visible while the whole workspace accepts drops. */}
          {draggingOver ? (
            <div
              data-testid="kb-drag-overlay"
              className="kb-drop-hint pointer-events-none absolute inset-x-3 bottom-3 z-30 flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-brand bg-surface/95 px-8 text-center backdrop-blur-sm motion-safe:animate-mc-fade-in"
            >
              <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-brand-soft text-brand shadow-popover dark:text-brand-hover">
                <UploadCloud className="h-6 w-6" />
              </div>
              <p className="mt-5 break-all text-xl font-semibold text-ink-primary">
                松开以导入「{selectedKb?.name || '当前知识库'}」
              </p>
              <p className="mt-3 text-sm text-ink-secondary">
                支持 {KB_ALLOWED_FILE_DISPLAY} 文档，单文件上限 50 MB
              </p>
              <p className="mt-6 max-w-lg border-t border-hairline pt-5 text-[13px] leading-6 text-ink-secondary">
                释放前请知悉：文档分块将发送至 {resolveEmbeddingTarget(settings).label}；术语抽取将发送文档分块摘录至 {resolveLlmTarget(settings).label}。
              </p>
            </div>
          ) : null}

          {/* Scrollable Main Content */}
          <div className="min-h-0 flex-1 overflow-y-auto">
            <div data-testid="kb-content-container" className="w-full space-y-3 pb-5">
              {/* Backend unavailable banner */}
              {!apiClient ? (
                <div className="flex items-center gap-2.5 rounded-xl border border-hairline bg-subtle px-4 py-3 text-xs text-ink-secondary">
                  <ServerOff className="h-4 w-4 shrink-0 text-ink-muted" />
                  <span>
                    本地服务尚未就绪，知识库文档管理与检索测试将在引擎启动后自动启用。
                  </span>
                </div>
              ) : null}

              {/* Single-row subtle amber reindex alert banner */}
              {bannerKb ? (
                <div
                  data-testid="kb-needs-reindex-banner"
                  className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-3 text-[13px] text-amber-900 dark:text-amber-200"
                >
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
                    <span className="break-all">
                      <strong>「{bannerKb.name}」</strong>
                      向量模型与已有索引不一致
                      {kbsNeedingReindex.length > 1
                        ? `（共 ${kbsNeedingReindex.length} 个知识库待重建）`
                        : ''}
                      。重建时，文档正文和章节路径会重新发送给 {resolveEmbeddingTarget(settings).label}。
                    </span>
                  </div>

                  <Button
                    variant="primary"
                    size="xs"
                    disabled={!apiClient || Boolean(reindexingKbIds[bannerKb.id])}
                    onClick={() => void reindex(bannerKb.id)}
                    className="shrink-0 bg-status-warning text-white hover:opacity-90"
                  >
                    <RefreshCw
                      className={cn(
                        'h-3 w-3',
                        reindexingKbIds[bannerKb.id] && 'animate-spin',
                      )}
                    />
                    <span>
                      {reindexingKbIds[bannerKb.id] ? '正在重建索引…' : '一键重建索引'}
                    </span>
                  </Button>
                </div>
              ) : null}

              {/* Critical Error Banner */}
              {error ? (
                <div
                  data-testid="kb-error-banner"
                  role="alert"
                  className="flex items-center justify-between gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300"
                >
                  <span className="flex items-center gap-2">
                    <XCircle className="h-4 w-4 shrink-0 text-status-danger" />
                    <span>{error}</span>
                  </span>
                  <button
                    type="button"
                    onClick={clearError}
                    aria-label="关闭错误提示"
                    className="rounded p-0.5 text-rose-700 transition-colors hover:bg-status-danger/15 dark:text-rose-300"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : null}

              {/* Active Tab Body */}
              {activeTab === 'documents' ? (
                <DocumentManagerTab
                  kbId={selectedKbId}
                  kbName={selectedKb?.name ?? ''}
                  documents={documents}
                  selectedDocId={
                    preview.open ? (preview.data?.document.id ?? preview.docId) : null
                  }
                  onReindex={selectedKb ? () => reindex(selectedKb.id) : undefined}
                  reindexing={Boolean(selectedKbId && reindexingKbIds[selectedKbId])}
                  loadingDocs={loadingDocs}
                  docActionMap={docActionMap}
                  uploadQueue={uploadQueue}
                  disabled={!apiClient}
                  onRequestUpload={handleRequestFileSelect}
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
              ) : activeTab === 'glossary' ? (
                <GlossaryTab
                  apiClient={apiClient}
                  kbId={selectedKbId}
                  kbName={selectedKb?.name ?? ''}
                  actionsContainer={actionSlot}
                  onTermsCountChange={setGlossaryCount}
                />
              ) : (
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
                  onTriggerReindex={reindex}
                  onOpenHitPreview={async (docId, chunkId) => {
                    if (!apiClient) return;
                    await openDocumentPreview(apiClient, docId, chunkId);
                  }}
                />
              )}
            </div>
          </div>
        </section>

        <DocumentPreviewDrawer
          mode="inline"
          open={preview.open && activeTab !== 'glossary'}
          loading={preview.loading}
          data={preview.data}
          highlightChunkId={preview.highlightChunkId}
          error={preview.error}
          onClose={closeDocumentPreview}
          onSelectChunk={setPreviewHighlightChunk}
        />

        {/* Upload Conflict Decision Dialog */}
        <UploadConflictModal
          conflict={activeConflict}
          busy={resolvingConflict}
          onResolve={(choice) => void handleResolveConflict(choice)}
        />

        {/* M21-FE-007：首次导入前的数据发送说明（仅本次页面会话内存态，不持久化） */}
        <Dialog
          open={importScopeNotice !== null}
          onOpenChange={(open) => {
            if (!open) {
              setImportScopeNotice(null);
            }
          }}
        >
          <DialogContent data-testid="kb-import-scope-notice" className="max-h-[88vh] max-w-[610px] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>首次导入前的数据发送说明</DialogTitle>
              <DialogDescription className="text-xs leading-relaxed">
                导入前请核对当前服务配置下的发送目标。本地保存不等于本地处理。
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-2 text-xs text-ink-secondary">
              <p>
                当前向量模型：{resolveEmbeddingTarget(settings).label} · 当前解释大模型：{resolveLlmTarget(settings).label}
              </p>
              <p>
                导入、重建索引或重新解析会逐块发送文档分块正文（含章节路径）到 Embedding 服务；自动抽取术语会发送文档分块摘录到解释大模型。
              </p>
              <p>热词不发送文档正文；但文档分块正文会发送至向量模型，其他链路见下。</p>
              <DataSendScopeList
                settings={settings}
                mode="knowledge"
                testIdPrefix="kb-import-scope-notice"
              />
            </div>
            <DialogFooter>
              <Button
                variant="secondary"
                size="sm"
                data-testid="kb-import-scope-cancel"
                onClick={handleImportScopeCancel}
              >
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-testid="kb-import-scope-confirm"
                onClick={handleImportScopeContinue}
              >
                我已知晓，继续选择文件
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </TooltipProvider>
  );
}
