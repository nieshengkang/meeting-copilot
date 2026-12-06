import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  RefreshCw,
  ServerOff,
  UploadCloud,
  X,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import iconPlus from '../assets/figma/icon-plus.svg';
import { DocumentManagerTab } from '../components/kb/DocumentManagerTab';
import { DocumentPreviewDrawer } from '../components/kb/DocumentPreviewDrawer';
import { GlossaryTab } from '../components/kb/GlossaryTab';
import { KnowledgeBaseSidebarPanel } from '../components/kb/KnowledgeBaseSidebarPanel';
import { SearchTestTab } from '../components/kb/SearchTestTab';
import { UploadConflictModal } from '../components/kb/UploadConflictModal';
import { MockModeBadge } from '../components/MockModeBadge';
import {
  Button,
  TooltipProvider,
  cn,
} from '../components/ui';
import { useConnectionStore } from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import { KB_ALLOWED_FILE_ACCEPT, KB_ALLOWED_FILE_DISPLAY } from '../types/contract';

export type KbWorkspaceTab = 'documents' | 'glossary' | 'search';

function hasDraggedFiles(e: React.DragEvent): boolean {
  const types = e.dataTransfer?.types;
  if (!types) {
    return true;
  }
  return Array.from(types).includes('Files');
}

export function KnowledgeBasePage() {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const [activeTab, setActiveTab] = useState<KbWorkspaceTab>('documents');
  const [glossaryCount, setGlossaryCount] = useState<number | null>(null);
  const [resolvingConflict, setResolvingConflict] = useState(false);
  const [draggingOver, setDraggingOver] = useState(false);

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
    fileInputRef.current?.click();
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

  return (
    <TooltipProvider delayDuration={200}>
      <div
        data-testid="kb-page"
        className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-surface"
      >
        {/* Screen C: 54px Flush KbTopHeader */}
        <header className="flex h-[54px] shrink-0 flex-wrap items-center justify-between gap-3 border-b border-hairline bg-surface px-[22px]">
          <div className="flex min-w-0 items-center gap-[10px]">
            <h1 className="truncate text-[17px] font-bold leading-[24px] text-ink-primary">
              知识库管理
            </h1>
            <span className="hidden shrink-0 rounded-[6px] bg-subtle px-[9px] py-[3px] text-[11.5px] font-normal leading-[16px] text-ink-secondary xl:inline-flex">
              支持 7 种格式 · 单文件 ≤ 50 MB
            </span>
            {isMockEmbedding ? (
              <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
            ) : null}
          </div>

          {/* Screen C Segmented KbTabs */}
          <div
            className="inline-flex shrink-0 items-center gap-[3px] rounded-[8px] bg-subtle p-[3px]"
            role="tablist"
            aria-label="知识库工作区页签"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'documents'}
              data-testid="kb-tab-documents"
              onClick={() => setActiveTab('documents')}
              className={cn(
                'rounded-[6px] px-[14px] py-[5px] text-[13px] leading-[18px] transition-all',
                activeTab === 'documents'
                  ? 'bg-surface font-medium text-ink-primary shadow-card'
                  : 'font-normal text-ink-secondary hover:text-ink-primary',
              )}
            >
              文档管理
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'glossary'}
              data-testid="kb-tab-glossary"
              onClick={() => setActiveTab('glossary')}
              className={cn(
                'rounded-[6px] px-[14px] py-[5px] text-[13px] leading-[18px] transition-all',
                activeTab === 'glossary'
                  ? 'bg-surface font-medium text-ink-primary shadow-card'
                  : 'font-normal text-ink-secondary hover:text-ink-primary',
              )}
            >
              {glossaryCount !== null && glossaryCount > 0
                ? `业务术语热词 (${glossaryCount})`
                : '业务术语热词'}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'search'}
              data-testid="kb-tab-search"
              onClick={() => setActiveTab('search')}
              className={cn(
                'rounded-[6px] px-[14px] py-[5px] text-[13px] leading-[18px] transition-all',
                activeTab === 'search'
                  ? 'bg-surface font-medium text-ink-primary shadow-card'
                  : 'font-normal text-ink-secondary hover:text-ink-primary',
              )}
            >
              检索测试
            </button>
          </div>

          {/* Screen C Right Actions: 重建索引 + Primary + 上传文档 */}
          <div className="flex shrink-0 items-center gap-[10px]">
            {selectedKb ? (
              <button
                type="button"
                disabled={!apiClient || Boolean(reindexingKbIds[selectedKb.id])}
                onClick={() =>
                  apiClient
                    ? void reindexKnowledgeBase(apiClient, selectedKb.id)
                    : undefined
                }
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[13px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
              >
                {reindexingKbIds[selectedKb.id] ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : null}
                <span>
                  {reindexingKbIds[selectedKb.id] ? '重建中…' : '重建索引'}
                </span>
              </button>
            ) : null}

            <button
              type="button"
              data-testid="kb-upload-btn"
              disabled={!apiClient || !selectedKbId}
              onClick={handleRequestFileSelect}
              className="inline-flex items-center gap-[6px] rounded-[8px] bg-brand px-[14px] py-[7px] text-[13px] font-medium leading-[18px] text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
            >
              <img src={iconPlus} alt="" width={14} height={14} />
              <span>上传文档</span>
            </button>
          </div>
        </header>

        {/* Below Header: Left 236px KB List + Main Canvas */}
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-canvas lg:flex-row">
          <KnowledgeBaseSidebarPanel
            kbs={kbs}
            selectedKbId={selectedKbId}
            activeEmbedding={activeEmbedding}
            disabled={!apiClient}
            loading={loadingKbs}
            onRefresh={handleRefreshAll}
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

          {/* Right Full-Height Main Workspace with Full-Area Drag & Drop */}
          <section
            data-testid="kb-workspace-dropzone"
            onDragEnter={handleWorkspaceDragEnter}
            onDragOver={handleWorkspaceDragOver}
            onDragLeave={handleWorkspaceDragLeave}
            onDrop={handleWorkspaceDrop}
            className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-canvas"
          >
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

            {/* Full-Area Drag-Over Overlay */}
            {draggingOver ? (
              <div
                data-testid="kb-drag-overlay"
                className="pointer-events-none absolute inset-3 z-30 flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-brand bg-brand-soft/90 text-center backdrop-blur-[2px] animate-mc-fade-in"
              >
                <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-surface text-brand shadow-popover dark:text-brand-hover">
                  <UploadCloud className="h-6 w-6" />
                </div>
                <p className="mt-3 text-base font-semibold text-brand dark:text-brand-hover">
                  释放即可上传文档至「{selectedKb?.name || '当前知识库'}」
                </p>
                <p className="mt-1 text-xs text-ink-secondary">
                  支持 {KB_ALLOWED_FILE_DISPLAY} 文档，单文件上限 50 MB
                </p>
              </div>
            ) : null}

            {/* Scrollable Main Content */}
            <div className="flex-1 overflow-y-auto px-[22px] py-[20px]">
              <div data-testid="kb-content-container" className="w-full space-y-[14px]">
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
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-warning/35 bg-status-warning/10 px-4 py-2.5 text-xs text-amber-900 dark:text-amber-200"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
                    <span className="truncate">
                      <strong>「{bannerKb.name}」</strong>
                      向量模型与已有索引不一致
                      {kbsNeedingReindex.length > 1
                        ? `（共 ${kbsNeedingReindex.length} 个知识库待重建）`
                        : ''}
                      ，请重建索引以保障检索准确度。
                    </span>
                  </div>

                  <Button
                    variant="primary"
                    size="xs"
                    disabled={!apiClient || Boolean(reindexingKbIds[bannerKb.id])}
                    onClick={() =>
                      apiClient
                        ? void reindexKnowledgeBase(apiClient, bannerKb.id)
                        : undefined
                    }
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
                  onTriggerReindex={async (kbId) => {
                    if (!apiClient) return;
                    await reindexKnowledgeBase(apiClient, kbId).catch(() => undefined);
                  }}
                  onOpenHitPreview={async (docId, chunkId) => {
                    if (!apiClient) return;
                    await openDocumentPreview(apiClient, docId, chunkId);
                  }}
                />
              )}
            </div>
          </div>
          </section>

          {/* Screen C 3rd Column: Docked 387px Right Document Preview Panel (Documents & Search tabs) */}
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
        </div>

        {/* Upload Conflict Decision Dialog */}
        <UploadConflictModal
          conflict={activeConflict}
          busy={resolvingConflict}
          onResolve={(choice) => void handleResolveConflict(choice)}
        />
      </div>
    </TooltipProvider>
  );
}
