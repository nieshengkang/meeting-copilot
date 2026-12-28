import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookA,
  CircleCheck,
  Files,
  RefreshCw,
  Search,
  ServerOff,
  ScanSearch,
  Sparkle,
  Upload,
  UploadCloud,
  X,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { Ling } from '../components/Ling';
import '../components/kb/library.css';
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

export function KnowledgeBasePage({
  onOpenCommandPalette,
}: {
  onOpenCommandPalette?: () => void;
} = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const settings = useSettingsStore((s) => s.settings);
  const [activeTab, setActiveTab] = useState<KbWorkspaceTab>('documents');
  const [glossaryCount, setGlossaryCount] = useState<number | null>(null);
  const [previewActions, setPreviewActions] = useState<HTMLDivElement | null>(null);
  const [docFilterText, setDocFilterText] = useState('');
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
    setGlossaryCount(null);
    if (!apiClient || !selectedKbId) {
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

  // Preview the first indexed document once per library. Respect an explicit dismissal.
  const previewedLibrary = useRef<string | null>(null);
  useEffect(() => {
    if (!apiClient || !selectedKbId || activeTab !== 'documents' || loadingDocs) return;
    if (previewedLibrary.current === selectedKbId) return;
    const first = documents.find(doc => doc.kb_id === selectedKbId && doc.status === 'ready');
    if (!first) return;
    previewedLibrary.current = selectedKbId;
    if (!preview.open && typeof apiClient.getKbDocumentPreview === 'function') {
      void openDocumentPreview(apiClient, first.id, null);
    }
  }, [apiClient, selectedKbId, activeTab, loadingDocs, documents, preview.open, openDocumentPreview]);

  // Surface routine store success notices through sonner Toast instead of jumping banners
  useEffect(() => {
    if (!notice) {
      return;
    }
    toast.success(notice);
    clearNotice();
  }, [notice, clearNotice]);

  const reindex = async (id: string) => {
    if (apiClient) await reindexKnowledgeBase(apiClient, id).catch(() => undefined);
  };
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
    if (!files.length) return;
    if (!importScopeAcknowledged) {
      setImportScopeNotice({ kind: 'drop', files });
      return;
    }
    void handleUploadFiles(files);
  };

  const isMockEmbedding =
    activeEmbedding?.is_mock === true || search.result?.is_mock === true;
  const tabs = [
    { id: 'documents', label: '文档管理', icon: Files },
    { id: 'glossary', label: '术语表', icon: BookA },
    { id: 'search', label: '检索测试', icon: ScanSearch },
  ] as const;

  return (
    <TooltipProvider delayDuration={200}>
      <div data-testid="kb-page" className="ling-kb">
        <section className="ling-kb-hero" aria-label="当前知识库">
          <div className="ling-kb-art" aria-hidden="true">
            <Ling pose="study" size={148} />
            <Sparkle size={20} className="absolute right-1 top-7 text-brand" />
            <Sparkle size={13} className="absolute bottom-10 left-2 text-white" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-3">
              <h2 className="truncate font-bold text-ink-primary" title={selectedKb?.name}>
                {selectedKb?.name ?? (loadingKbs ? '正在加载知识库…' : '知识库管理')}
              </h2>
              {selectedKb ? (
                <span className={cn('ling-kb-status', selectedKb.enabled ? 'text-brand' : 'text-ink-secondary')}>
                  {selectedKb.enabled && <CircleCheck size={14} />}
                  {selectedKb.enabled ? '已启用' : '已停用'}
                </span>
              ) : null}
            </div>
            {selectedKb ? (
              <div className="ling-kb-stats">
                <span>{selectedKb.doc_count} 篇文档</span>
                <span>{selectedKb.chunk_count} 个切片</span>
                {glossaryCount !== null && <span>{glossaryCount} 条术语</span>}
              </div>
            ) : (
              <p className="mt-2 text-sm text-ink-secondary">选择或新建知识库以管理项目文档</p>
            )}
            {isMockEmbedding && <MockModeBadge compact className="mt-2" label="模拟模式（非真实云端 Embedding）" />}
          </div>
          <div className="ling-kb-actions">
            <KnowledgeBaseSidebarPanel
              kbs={kbs}
              totals={{
                documents: kbs.reduce((acc, kb) => acc + kb.doc_count, 0) || documents.length,
                chunks: kbs.reduce((acc, kb) => acc + kb.chunk_count, 0) ||
                  documents.reduce((acc, doc) => acc + doc.chunk_count, 0),
              }}
              selectedKbId={selectedKbId}
              activeEmbedding={activeEmbedding}
              disabled={!apiClient}
              loading={loadingKbs}
              onRefresh={handleRefreshAll}
              onReindex={reindex}
              reindexingKbIds={reindexingKbIds}
              onSelectKb={(id) => {
                if (id !== selectedKbId) {
                  previewedLibrary.current = null;
                  closeDocumentPreview();
                  setDocFilterText('');
                }
                selectKnowledgeBase(id);
              }}
              onCreateKb={async (name, description) => {
                if (!apiClient) return;
                await createKnowledgeBase(apiClient, { name, description });
                closeDocumentPreview();
                setDocFilterText('');
              }}
              onRenameKb={async (kbId, name, description) => {
                if (!apiClient) return;
                await updateKnowledgeBase(apiClient, kbId, { name, description });
              }}
              onToggleKbEnabled={async (kbId, enabled) => {
                if (!apiClient) return;
                await updateKnowledgeBase(apiClient, kbId, { enabled }).catch(() => undefined);
              }}
              onDeleteKb={async (kbId) => {
                if (!apiClient) return;
                await deleteKnowledgeBase(apiClient, kbId);
                if (kbId === selectedKbId) {
                  closeDocumentPreview();
                  setDocFilterText('');
                }
              }}
            />

            <Button
              variant="primary"
              data-testid="kb-upload-btn"
              disabled={!apiClient || !selectedKbId}
              onClick={handleRequestFileSelect}
            >
              <Upload size={16} />导入文档
            </Button>
          </div>
        </section>

        <div className="ling-kb-columns">
          <section
            data-testid="kb-workspace-dropzone"
            onDragEnter={handleWorkspaceDragEnter}
            onDragOver={handleWorkspaceDragOver}
            onDragLeave={handleWorkspaceDragLeave}
            onDrop={handleWorkspaceDrop}
            className="ling-kb-panel relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
          >
            <div className="ling-kb-tabs">
              <div role="tablist" aria-label="知识库工作区页签" className="flex h-full items-stretch">
                {tabs.map(({ id, label, icon: Icon }) => (
                  <button
                    type="button"
                    key={id}
                    role="tab"
                    aria-selected={activeTab === id}
                    data-testid={`kb-tab-${id}`}
                    onClick={() => setActiveTab(id)}
                  >
                    <Icon size={16} aria-hidden="true" />
                    {label}
                    {id === 'glossary' && <span className="sr-only">业务术语热词</span>}
                  </button>
                ))}
              </div>
              {selectedKb && reindexingKbIds[selectedKb.id] && (
                <span role="status" className="inline-flex items-center gap-2 text-xs text-ink-muted">
                  <RefreshCw size={14} className="animate-spin" />重建中…
                </span>
              )}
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
                  <p className="mt-1 text-[11px] text-ink-secondary">
                    释放前请知悉：文档分块将发送至 {resolveEmbeddingTarget(settings).label}；术语抽取将发送文档分块摘录至 {resolveLlmTarget(settings).label}。
                  </p>
                </div>
              ) : null}

              {/* Scrollable Main Content */}
              <div className="ling-kb-scroll min-h-0 flex-1 overflow-y-auto">
                <div data-testid="kb-content-container" className="w-full space-y-[12px]">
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
                    <span className="break-all leading-5">
                      <strong>「{bannerKb.name}」</strong>
                      向量模型与已有索引不一致
                      {kbsNeedingReindex.length > 1
                        ? `（共 ${kbsNeedingReindex.length} 个知识库待重建）`
                        : ''}
                      ，请重建索引以保障检索准确度。重建时，文档正文和章节路径会重新发送给 {resolveEmbeddingTarget(settings).label}。
                    </span>
                  </div>

                  <Button
                    variant="primary"
                    size="xs"
                    disabled={!apiClient || Boolean(reindexingKbIds[bannerKb.id])}
                    onClick={() =>
                      apiClient
                        ? void reindex(bannerKb.id)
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
              {activeTab === 'documents' && (
                <div className="ling-kb-bar flex flex-wrap items-center justify-between gap-2">
                  <h3 className="flex items-center gap-2 text-base font-bold text-ink-primary">
                    项目文档
                    <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs font-medium text-brand">{documents.length}</span>
                  </h3>
                  <div className="ling-kb-filter flex h-9 items-center gap-2 rounded-[10px] border border-hairline bg-subtle px-3 text-ink-muted focus-within:border-brand">
                    <Search size={16} className="shrink-0" />
                    <input
                      type="search"
                      value={docFilterText}
                      onChange={(e) => setDocFilterText(e.target.value)}
                      aria-label="搜索文档名或格式"
                      placeholder="搜索文档名称"
                      className="min-w-0 flex-1 bg-transparent text-[13px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
                    />
                    {onOpenCommandPalette && (
                      <button type="button" onClick={onOpenCommandPalette} title="打开全局命令面板 (Ctrl+K)" className="sr-only focus:not-sr-only">
                        Ctrl+K
                      </button>
                    )}
                  </div>
                </div>
              )}
              {activeTab === 'documents' ? (
                <DocumentManagerTab
                  kbId={selectedKbId}
                  kbName={selectedKb?.name ?? ''}
                  documents={documents}
                  selectedDocId={
                    preview.open ? (preview.data?.document.id ?? preview.docId) : null
                  }
                  externalFilterText={docFilterText}
                  previewActions={previewActions}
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

          <DocumentPreviewDrawer
            mode="inline"
            actionsRef={activeTab === 'documents' ? setPreviewActions : undefined}
            onSearch={activeTab === 'documents' ? () => setActiveTab('search') : undefined}
            open={preview.open && (activeTab === 'documents' || (activeTab === 'search' && Boolean(preview.highlightChunkId)))}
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

        {/* M21-FE-007：首次导入前的数据发送说明（仅本次页面会话内存态，不持久化） */}
        <Dialog
          open={importScopeNotice !== null}
          onOpenChange={(open) => {
            if (!open) {
              setImportScopeNotice(null);
            }
          }}
        >
          <DialogContent data-testid="kb-import-scope-notice" className="max-h-[92vh] max-w-[492px] gap-[14px] overflow-y-auto break-words p-6 text-[13px] leading-[1.8]">
            <DialogHeader>
              <DialogTitle>导入文档</DialogTitle>
              <DialogDescription className="text-[13px]">
                导入到「{selectedKb?.name}」
              </DialogDescription>
            </DialogHeader>
            <div className="flex items-center gap-3 rounded-xl bg-subtle p-[14px]">
              <UploadCloud size={20} className="shrink-0 text-brand" />
              <strong className="min-w-0 flex-1 truncate">
                {importScopeNotice?.kind === 'drop' ? importScopeNotice.files[0]?.name : '从本机选择文件'}
              </strong>
              <span className="text-ink-muted">{importScopeNotice?.kind === 'drop' ? `共 ${importScopeNotice.files.length} 个文件` : '支持多选'}</span>
            </div>
            <p className="text-ink-secondary">
              支持 {KB_ALLOWED_FILE_DISPLAY}，单个文件最大 50 MB。PDF 仅支持电子文字版。
            </p>
            <div className="space-y-1 rounded-xl bg-brand-soft p-[14px] text-ink-secondary [overflow-wrap:anywhere]">
              <strong className="text-brand">首次导入前的数据发送说明</strong>
              <p>导入、重建索引或重新解析会将文档分块正文和章节路径发送至当前向量模型 {resolveEmbeddingTarget(settings).label}。</p>
              <p>自动抽取术语会将文档摘录发送至当前解释大模型 {resolveLlmTarget(settings).label}。热词不发送文档正文。</p>
            </div>
            <DialogFooter className="flex-wrap items-center">
              <details className="mr-auto open:order-first open:basis-full">
                <summary className="w-fit cursor-pointer rounded text-brand focus-visible:outline-brand">查看逐项数据发送范围</summary>
                <DataSendScopeList settings={settings} mode="knowledge" testIdPrefix="kb-import-scope-notice" />
              </details>
              <Button
                variant="secondary"
                data-testid="kb-import-scope-cancel"
                onClick={handleImportScopeCancel}
              >
                取消
              </Button>
              <Button
                variant="primary"
                data-testid="kb-import-scope-confirm"
                onClick={handleImportScopeContinue}
              >
                {importScopeNotice?.kind === 'drop' ? '我已知晓，继续导入' : '我已知晓，继续选择文件'}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>
    </TooltipProvider>
  );
}
