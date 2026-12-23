import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Moon,
  RefreshCw,
  Search,
  ServerOff,
  Sun,
  UploadCloud,
  X,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import iconPlus from '../assets/figma/icon-plus.svg';
import s04HeroBannerBg from '../assets/xiaoqi/s04-hero-banner-bg.png';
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
import { useThemeStore } from '../stores/themeStore';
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
  const resolvedTheme = useThemeStore((s) => s.resolvedTheme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const [activeTab, setActiveTab] = useState<KbWorkspaceTab>('documents');
  const [glossaryCount, setGlossaryCount] = useState<number | null>(null);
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
  const totalDocs =
    kbs.reduce((acc, k) => acc + k.doc_count, 0) || documents.length;
  const totalChunks =
    kbs.reduce((acc, k) => acc + k.chunk_count, 0) ||
    documents.reduce((acc, d) => acc + d.chunk_count, 0);

  return (
    <TooltipProvider delayDuration={200}>
      <div
        data-testid="kb-page"
        className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-[#F4F7FC] dark:bg-canvas"
      >
        {/* Xiaoqi Screen 04: Unified 58px Topbar (blends with floating frosted sidebar, clears Win11 controls) */}
        <header className="flex h-[58px] shrink-0 items-center justify-between gap-3 bg-transparent pl-[20px] pr-[152px]">
          <div className="flex min-w-0 items-center gap-[10px]">
            <h1 className="truncate text-[18.5px] font-bold leading-[24px] tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
              知识库管理
            </h1>
            <span className="hidden shrink-0 whitespace-nowrap rounded-full bg-[#EFF6FF] px-[9px] py-[2px] text-[11px] font-medium leading-[16px] text-[#2563EB] xl:inline-flex dark:bg-subtle dark:text-ink-secondary">
              支持 7 种格式 · ≤ 50 MB
            </span>
            {isMockEmbedding ? (
              <MockModeBadge compact label="模拟模式（非真实云端 Embedding）" />
            ) : null}
          </div>

          {/* Topbar Search Pill + Actions */}
          <div className="flex shrink-0 items-center gap-[8px]">
            <div className="flex h-[32px] w-[216px] items-center gap-[7px] rounded-full border border-[#DCE5F2] bg-white px-[11px] shadow-[0_1px_3px_rgba(15,23,42,0.03)] transition-colors focus-within:border-[#2563EB] dark:border-border-soft dark:bg-surface">
              <Search className="h-[13px] w-[13px] shrink-0 text-[#94A3B8]" />
              <input
                type="text"
                value={docFilterText}
                onChange={(e) => setDocFilterText(e.target.value)}
                aria-label="搜索文档名或格式"
                placeholder="搜索文档名或格式..."
                className="min-w-0 flex-1 bg-transparent text-[12px] leading-[18px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
              />
              {onOpenCommandPalette ? (
                <button
                  type="button"
                  onClick={onOpenCommandPalette}
                  title="打开全局命令面板 (Ctrl+K)"
                  className="shrink-0 rounded bg-[#F1F5F9] px-[5px] py-[1px] font-mono text-[10px] font-semibold text-[#64748B] hover:text-ink-primary dark:bg-subtle"
                >
                  Ctrl+K
                </button>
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
                className="inline-flex h-[32px] items-center gap-1.5 whitespace-nowrap rounded-full border border-[#DCE5F2] bg-surface px-[12px] text-[12px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft"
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
              className="xiaoqi-btn-primary inline-flex h-[32px] items-center gap-[5px] whitespace-nowrap rounded-full px-[13px] text-[12px] font-semibold leading-[18px] transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <img src={iconPlus} alt="" width={12} height={12} />
              <span>上传文档</span>
            </button>

            <button
              type="button"
              onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
              aria-label={resolvedTheme === 'dark' ? '切换到浅色外观' : '切换到深色外观'}
              title={resolvedTheme === 'dark' ? '切换浅色外观' : '切换深色外观'}
              className="inline-flex h-[32px] w-[32px] shrink-0 items-center justify-center rounded-full border border-[#DCE5F2] bg-surface text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary dark:border-border-soft"
            >
              {resolvedTheme === 'dark' ? (
                <Sun className="h-[14px] w-[14px]" />
              ) : (
                <Moon className="h-[14px] w-[14px]" />
              )}
            </button>
          </div>
        </header>

        {/* Xiaoqi Screen 04 Body: Seamless Scaled 3D Folder Hero + 3-Column Bento */}
        <div className="flex min-h-0 flex-1 flex-col gap-[12px] overflow-hidden bg-[#F4F7FC] px-[16px] pb-[14px] pt-[6px] dark:bg-canvas">
          {/* Top 3D Frosted Folder Hero Banner (aspect-locked right artwork + soft left alpha fade) */}
          <div className="relative flex h-[138px] shrink-0 items-center justify-between gap-4 overflow-hidden rounded-[16px] border border-[#DCE7F8] bg-[linear-gradient(90deg,#F5F8FE_0%,#F1F5FD_52%,#E9E8FB_100%)] px-[26px] shadow-[0_6px_20px_rgba(37,99,235,0.05)] dark:border-hairline dark:bg-surface">
            <img
              src={s04HeroBannerBg}
              alt=""
              aria-hidden="true"
              className="pointer-events-none absolute right-0 top-0 z-[1] h-full w-auto max-w-none select-none object-contain object-right [mask-image:linear-gradient(to_right,transparent_0%,black_28%,black_100%)] [-webkit-mask-image:linear-gradient(to_right,transparent_0%,black_28%,black_100%)] dark:opacity-25"
            />
            <div className="relative z-[2] flex min-w-0 max-w-[660px] flex-col gap-[6px]">
              <h2 className="truncate text-[19.5px] font-bold leading-[26px] tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                {selectedKb?.name ? `${selectedKb.name} · 知识库工作台` : '多格式业务知识库引擎'}
              </h2>
              <p className="truncate text-[12.5px] leading-[18px] text-[#475569] dark:text-ink-secondary">
                支持 Word / Excel / PDF / Markdown / CSV 7 类文档，大表自动整行切块并复写表头，会中引用可秒级定位切片原文。
              </p>
              <div className="flex flex-wrap items-center gap-[8px] pt-[2px]">
                <span className="tabular-nums-strict inline-flex items-center rounded-full border border-[#DCE5F2] bg-white/90 px-[11px] py-[3px] text-[11.5px] font-medium text-[#334155] dark:border-border-soft dark:bg-surface dark:text-ink-primary">
                  {totalDocs} 篇文档
                </span>
                <span className="tabular-nums-strict inline-flex items-center rounded-full border border-[#DCE5F2] bg-white/90 px-[11px] py-[3px] text-[11.5px] font-medium text-[#334155] dark:border-border-soft dark:bg-surface dark:text-ink-primary">
                  {totalChunks} 个切片
                </span>
                <span className="inline-flex items-center rounded-full border border-[#BFDBFE] bg-[#EFF6FF] px-[11px] py-[3px] text-[11.5px] font-semibold text-[#2563EB] dark:border-border-soft dark:bg-brand-soft dark:text-brand-hover">
                  混合检索 28ms
                </span>
              </div>
            </div>
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-[12px] overflow-hidden lg:flex-row">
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

            {/* Center Full-Height Main Workspace with Col 2 Segmented Tabs + Full-Area Drag & Drop */}
            <section
              data-testid="kb-workspace-dropzone"
              onDragEnter={handleWorkspaceDragEnter}
              onDragOver={handleWorkspaceDragOver}
              onDragLeave={handleWorkspaceDragLeave}
              onDrop={handleWorkspaceDrop}
              className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-[16px] border border-[#E2E9F5] bg-surface shadow-[0_2px_10px_rgba(37,99,235,0.03)] dark:border-hairline"
            >
              {/* Col 2 Header: Segmented KbTabs + Document Count */}
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#EEF2F7] px-[16px] py-[9px] dark:border-hairline">
                <div
                  className="inline-flex shrink-0 items-center gap-[3px] rounded-full bg-subtle p-[3px]"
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
                      'rounded-full px-[12px] py-[3.5px] text-[12px] leading-[17px] transition-all',
                      activeTab === 'documents'
                        ? 'bg-surface font-semibold text-[#2563EB] shadow-xs dark:text-brand-hover'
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
                      'rounded-full px-[12px] py-[3.5px] text-[12px] leading-[17px] transition-all',
                      activeTab === 'glossary'
                        ? 'bg-surface font-semibold text-[#2563EB] shadow-xs dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:text-ink-primary',
                    )}
                  >
                    {glossaryCount !== null && glossaryCount > 0
                      ? `术语表 (${glossaryCount})`
                      : '术语表'}
                    <span className="sr-only">业务术语热词</span>
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'search'}
                    data-testid="kb-tab-search"
                    onClick={() => setActiveTab('search')}
                    className={cn(
                      'rounded-full px-[12px] py-[3.5px] text-[12px] leading-[17px] transition-all',
                      activeTab === 'search'
                        ? 'bg-surface font-semibold text-[#2563EB] shadow-xs dark:text-brand-hover'
                        : 'font-normal text-ink-secondary hover:text-ink-primary',
                    )}
                  >
                    检索测试
                  </button>
                </div>

                <span className="tabular-nums-strict truncate text-[11.5px] font-medium text-ink-muted">
                  {selectedKb?.name || '当前知识库'} · {documents.length} 篇
                </span>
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
              <div className="flex-1 overflow-y-auto px-[16px] py-[14px]">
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
                  externalFilterText={docFilterText}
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

          {/* Screen 04 3rd Column: Docked 340px Right Document Preview Panel */}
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
          <DialogContent data-testid="kb-import-scope-notice" className="max-w-lg">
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
