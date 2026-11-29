import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import {
  KB_ALLOWED_FILE_DISPLAY,
  KB_ALLOWED_FILE_EXTENSIONS,
  KB_MAX_FILE_SIZE_BYTES,
  type ActiveEmbeddingInfo,
  type CreateKnowledgeBaseRequest,
  type DeleteKbDocumentResponse,
  type DeleteKnowledgeBaseResponse,
  type KbDocumentPreviewResponse,
  type KbDocumentSummary,
  type KbDocumentUploadResponse,
  type KbSearchResponse,
  type KnowledgeBaseListResponse,
  type KnowledgeBaseSummary,
  type ReindexKnowledgeBaseResponse,
  type UpdateKnowledgeBaseRequest,
  type UploadConflictPolicy,
} from '../types/contract';

export type UploadItemStatus =
  | 'queued'
  | 'uploading'
  | 'conflict'
  | 'done'
  | 'failed'
  | 'cancelled';

export interface UploadQueueItem {
  id: string;
  kbId: string;
  file: File;
  filename: string;
  fileSize: number;
  status: UploadItemStatus;
  progress: number;
  error?: string;
  errorCode?: string;
  existingDocId?: string | null;
  resultDoc?: KbDocumentSummary;
}

export interface UploadConflictState {
  queueItemId: string;
  kbId: string;
  file: File;
  filename: string;
  existingDocId: string | null;
  message: string;
}

export interface PreviewDrawerState {
  open: boolean;
  loading: boolean;
  docId: string | null;
  highlightChunkId: string | null;
  data: KbDocumentPreviewResponse | null;
  error: string | null;
}

export interface SearchPanelState {
  query: string;
  meetingTopic: string;
  termsInput: string;
  selectedKbIds: string[];
  topK: number;
  loading: boolean;
  result: KbSearchResponse | null;
  error: string | null;
  reindexRequired: boolean;
  reindexRequiredKbId: string | null;
}

export interface FileValidationResult {
  valid: boolean;
  code?: 'UNSUPPORTED_FILE_TYPE' | 'FILE_TOO_LARGE';
  message?: string;
}

export function validateKbUploadFile(file: Pick<File, 'name' | 'size'>): FileValidationResult {
  const lowerName = file.name.trim().toLowerCase();
  if (lowerName.endsWith('.doc')) {
    return {
      valid: false,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: '暂不支持旧版 .doc，请在 Word/WPS 中另存为 .docx 或 .pdf 后上传',
    };
  }
  const hasAllowedExt = KB_ALLOWED_FILE_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!hasAllowedExt) {
    return {
      valid: false,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: `不支持的文件格式「${file.name}」，支持 ${KB_ALLOWED_FILE_DISPLAY} 文件`,
    };
  }
  if (file.size > KB_MAX_FILE_SIZE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      code: 'FILE_TOO_LARGE',
      message: `文件「${file.name}」大小 ${sizeMb} MB，超过 50 MB 单文件上限`,
    };
  }
  return { valid: true };
}

export function formatKbParseOrUploadError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.code === 'UNSUPPORTED_FILE_TYPE') {
      if (err.details?.legacy_doc_hint === true) {
        return '暂不支持旧版 .doc，请在 Word/WPS 中另存为 .docx 或 .pdf 后上传';
      }
      return `不支持的文件格式，支持 ${KB_ALLOWED_FILE_DISPLAY} 文件`;
    }
    if (err.code === 'DOC_PARSE_FAILED') {
      const reason = err.details?.reason;
      if (reason === 'pdf_encrypted') {
        return '该 PDF 已加密保护，请移除密码或导出无密码电子版后上传';
      }
      if (reason === 'pdf_image_only') {
        return '该 PDF 为扫描图片版或无有效可提取文字，请上传可复制文字的电子版文档';
      }
      if (reason === 'table_too_many_rows') {
        const maxRows =
          typeof err.details?.max_rows === 'number' ? err.details.max_rows : 10000;
        return `表格非空数据行超过 ${maxRows} 行上限，请拆分或筛选核心业务规则表后上传`;
      }
      if (reason === 'empty_file' || reason === 'no_extractable_text') {
        return '文档内容为空，无法提取有效文本进行分块';
      }
    }
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

export function parseSearchTerms(raw: string): string[] {
  const seen = new Set<string>();
  const terms: string[] = [];
  for (const part of raw.split(/[,，;；\r\n]+/)) {
    const trimmed = part.trim();
    if (trimmed.length > 0 && !seen.has(trimmed)) {
      seen.add(trimmed);
      terms.push(trimmed);
    }
  }
  return terms;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

function extractExistingDocId(err: ApiClientError): string | null {
  const raw = err.details?.existing_doc_id;
  return typeof raw === 'string' && raw.length > 0 ? raw : null;
}

function extractDetailKbId(err: ApiClientError): string | null {
  const raw = err.details?.kb_id;
  if (typeof raw === 'string' && raw.length > 0) {
    return raw;
  }
  const list = err.details?.kb_ids;
  if (Array.isArray(list) && typeof list[0] === 'string' && list[0].length > 0) {
    return list[0];
  }
  return null;
}

let uploadSeq = 0;
function nextUploadId(): string {
  uploadSeq += 1;
  return `upl_${Date.now()}_${uploadSeq}`;
}

let docLoadSeq = 0;

function createInitialPreviewState(): PreviewDrawerState {
  return {
    open: false,
    loading: false,
    docId: null,
    highlightChunkId: null,
    data: null,
    error: null,
  };
}

function createInitialSearchState(): SearchPanelState {
  return {
    query: '',
    meetingTopic: '',
    termsInput: '',
    selectedKbIds: [],
    topK: 5,
    loading: false,
    result: null,
    error: null,
    reindexRequired: false,
    reindexRequiredKbId: null,
  };
}

function upsertDocumentList(
  current: KbDocumentSummary[],
  doc: KbDocumentSummary,
): { nextDocs: KbDocumentSummary[]; docDelta: number; chunkDelta: number } {
  const existingIdx = current.findIndex((item) => item.id === doc.id);
  if (existingIdx >= 0) {
    const prev = current[existingIdx];
    const nextDocs = [...current];
    nextDocs[existingIdx] = doc;
    return {
      nextDocs,
      docDelta: 0,
      chunkDelta: doc.chunk_count - prev.chunk_count,
    };
  }
  return {
    nextDocs: [doc, ...current],
    docDelta: 1,
    chunkDelta: doc.chunk_count,
  };
}

export interface KbStoreState {
  kbs: KnowledgeBaseSummary[];
  activeEmbedding: ActiveEmbeddingInfo | null;
  selectedKbId: string | null;
  loadingKbs: boolean;
  reindexingKbIds: Record<string, boolean>;

  documents: KbDocumentSummary[];
  loadingDocs: boolean;
  docActionMap: Record<string, 'toggling' | 'reparsing' | 'deleting' | undefined>;

  uploadQueue: UploadQueueItem[];
  isProcessingQueue: boolean;
  activeConflict: UploadConflictState | null;

  preview: PreviewDrawerState;
  search: SearchPanelState;

  notice: string | null;
  error: string | null;

  reset: () => void;
  clearNotice: () => void;
  clearError: () => void;

  loadKnowledgeBases: (apiClient: LocalCoreApiClient) => Promise<KnowledgeBaseListResponse>;
  selectKnowledgeBase: (kbId: string) => void;
  createKnowledgeBase: (
    apiClient: LocalCoreApiClient,
    payload: CreateKnowledgeBaseRequest,
  ) => Promise<KnowledgeBaseSummary>;
  updateKnowledgeBase: (
    apiClient: LocalCoreApiClient,
    kbId: string,
    payload: UpdateKnowledgeBaseRequest,
  ) => Promise<KnowledgeBaseSummary>;
  deleteKnowledgeBase: (
    apiClient: LocalCoreApiClient,
    kbId: string,
  ) => Promise<DeleteKnowledgeBaseResponse>;
  reindexKnowledgeBase: (
    apiClient: LocalCoreApiClient,
    kbId: string,
  ) => Promise<ReindexKnowledgeBaseResponse>;

  loadDocuments: (
    apiClient: LocalCoreApiClient,
    kbId: string,
  ) => Promise<KbDocumentSummary[]>;
  enqueueAndUploadFiles: (
    apiClient: LocalCoreApiClient,
    kbId: string,
    files: File[],
  ) => Promise<void>;
  resolveUploadConflict: (
    apiClient: LocalCoreApiClient,
    choice: 'overwrite' | 'keep_new_version' | 'cancel',
  ) => Promise<KbDocumentUploadResponse | null>;
  clearFinishedUploads: () => void;

  toggleDocumentEnabled: (
    apiClient: LocalCoreApiClient,
    docId: string,
    enabled: boolean,
  ) => Promise<KbDocumentSummary>;
  reparseDocument: (
    apiClient: LocalCoreApiClient,
    docId: string,
  ) => Promise<KbDocumentSummary>;
  deleteDocument: (
    apiClient: LocalCoreApiClient,
    docId: string,
  ) => Promise<DeleteKbDocumentResponse>;

  openDocumentPreview: (
    apiClient: LocalCoreApiClient,
    docId: string,
    highlightChunkId?: string | null,
  ) => Promise<KbDocumentPreviewResponse | null>;
  setPreviewHighlightChunk: (chunkId: string | null) => void;
  closeDocumentPreview: () => void;

  setSearchQuery: (query: string) => void;
  setSearchMeetingTopic: (topic: string) => void;
  setSearchTermsInput: (termsInput: string) => void;
  setSearchSelectedKbIds: (kbIds: string[]) => void;
  toggleSearchKbId: (kbId: string) => void;
  setSearchTopK: (topK: number) => void;
  runSearch: (apiClient: LocalCoreApiClient) => Promise<KbSearchResponse | null>;
}

export const useKbStore = create<KbStoreState>((set, get) => {
  const applyUploadedDoc = (kbId: string, uploaded: KbDocumentUploadResponse) => {
    set((state) => {
      const isSelected = state.selectedKbId === kbId;
      let docDelta = 1;
      let chunkDelta = uploaded.chunk_count;
      let nextDocs = state.documents;

      if (isSelected) {
        const merged = upsertDocumentList(state.documents, uploaded);
        nextDocs = merged.nextDocs;
        docDelta = merged.docDelta;
        chunkDelta = merged.chunkDelta;
      }

      const nextKbs = state.kbs.map((kb) =>
        kb.id === kbId
          ? {
              ...kb,
              doc_count: Math.max(0, kb.doc_count + docDelta),
              chunk_count: Math.max(0, kb.chunk_count + chunkDelta),
              updated_at: uploaded.updated_at || kb.updated_at,
            }
          : kb,
      );

      return {
        documents: nextDocs,
        kbs: nextKbs,
      };
    });
  };

  const uploadSingleQueueItem = async (
    apiClient: LocalCoreApiClient,
    item: UploadQueueItem,
    policy: UploadConflictPolicy,
  ): Promise<{ outcome: 'done' | 'conflict' | 'failed'; doc?: KbDocumentUploadResponse }> => {
    set((state) => ({
      uploadQueue: state.uploadQueue.map((q) =>
        q.id === item.id
          ? {
              ...q,
              status: 'uploading',
              progress: 35,
              error: undefined,
              errorCode: undefined,
            }
          : q,
      ),
    }));

    try {
      const uploaded = await apiClient.uploadKbDocument(item.kbId, item.file, policy);
      set((state) => ({
        uploadQueue: state.uploadQueue.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: 'done',
                progress: 100,
                resultDoc: uploaded,
                error: undefined,
                errorCode: undefined,
              }
            : q,
        ),
        notice: `文档「${uploaded.filename}」已导入（共 ${uploaded.chunk_count} 个分块）`,
      }));
      applyUploadedDoc(item.kbId, uploaded);
      return { outcome: 'done', doc: uploaded };
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 409 && err.code === 'DOC_CONFLICT') {
        const existingDocId = extractExistingDocId(err);
        set((state) => ({
          uploadQueue: state.uploadQueue.map((q) =>
            q.id === item.id
              ? {
                  ...q,
                  status: 'conflict',
                  progress: 50,
                  error: err.message,
                  errorCode: err.code,
                  existingDocId,
                }
              : q,
          ),
          activeConflict: {
            queueItemId: item.id,
            kbId: item.kbId,
            file: item.file,
            filename: item.filename,
            existingDocId,
            message: err.message,
          },
        }));
        return { outcome: 'conflict' };
      }

      const errorCode = err instanceof ApiClientError ? err.code : 'UPLOAD_FAILED';
      const errorMessage = formatKbParseOrUploadError(err);
      set((state) => ({
        uploadQueue: state.uploadQueue.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: 'failed',
                progress: 0,
                error: errorMessage,
                errorCode,
              }
            : q,
        ),
        error: errorMessage,
      }));
      return { outcome: 'failed' };
    }
  };

  const drainUploadQueueLoop = async (apiClient: LocalCoreApiClient) => {
    while (true) {
      if (get().activeConflict !== null) {
        return;
      }
      const nextQueued = get().uploadQueue.find((q) => q.status === 'queued');
      if (!nextQueued) {
        return;
      }
      const res = await uploadSingleQueueItem(apiClient, nextQueued, 'ask');
      if (res.outcome === 'conflict') {
        // Pause queue until user chooses overwrite / keep_new_version / cancel
        return;
      }
    }
  };

  const processRemainingQueue = async (apiClient: LocalCoreApiClient) => {
    // Single-flight re-entrancy guard: prevents parallel drain loops from overwriting activeConflict
    if (get().isProcessingQueue || get().activeConflict !== null) {
      return;
    }
    set({ isProcessingQueue: true });
    try {
      await drainUploadQueueLoop(apiClient);
    } finally {
      set({ isProcessingQueue: false });
    }
  };

  return {
    kbs: [],
    activeEmbedding: null,
    selectedKbId: null,
    loadingKbs: false,
    reindexingKbIds: {},

    documents: [],
    loadingDocs: false,
    docActionMap: {},

    uploadQueue: [],
    isProcessingQueue: false,
    activeConflict: null,

    preview: createInitialPreviewState(),
    search: createInitialSearchState(),

    notice: null,
    error: null,

    reset: () => {
      docLoadSeq += 1;
      set({
        kbs: [],
        activeEmbedding: null,
        selectedKbId: null,
        loadingKbs: false,
        reindexingKbIds: {},
        documents: [],
        loadingDocs: false,
        docActionMap: {},
        uploadQueue: [],
        isProcessingQueue: false,
        activeConflict: null,
        preview: createInitialPreviewState(),
        search: createInitialSearchState(),
        notice: null,
        error: null,
      });
    },

    clearNotice: () => set({ notice: null }),
    clearError: () => set({ error: null }),

    loadKnowledgeBases: async (apiClient) => {
      set({ loadingKbs: true, error: null });
      try {
        const res = await apiClient.listKnowledgeBases();
        set((state) => {
          const prevExists =
            state.selectedKbId !== null &&
            res.items.some((kb) => kb.id === state.selectedKbId);
          const defaultKb = res.items.find((kb) => kb.id === 'default');
          const nextSelectedId = prevExists
            ? state.selectedKbId
            : (defaultKb?.id ?? res.items[0]?.id ?? null);

          return {
            kbs: res.items,
            activeEmbedding: res.active_embedding,
            selectedKbId: nextSelectedId,
            loadingKbs: false,
            error: null,
          };
        });
        return res;
      } catch (err) {
        const message = formatError(err);
        set({ loadingKbs: false, error: message });
        throw err;
      }
    },

    selectKnowledgeBase: (kbId) =>
      set((state) => {
        if (state.selectedKbId !== kbId) {
          docLoadSeq += 1;
        }
        return {
          selectedKbId: kbId,
          documents: state.selectedKbId === kbId ? state.documents : [],
          loadingDocs: state.selectedKbId === kbId ? state.loadingDocs : false,
          error: null,
        };
      }),

    createKnowledgeBase: async (apiClient, payload) => {
      set({ error: null, notice: null });
      try {
        const created = await apiClient.createKnowledgeBase(payload);
        docLoadSeq += 1;
        set((state) => ({
          kbs: [...state.kbs, created],
          selectedKbId: created.id,
          documents: [],
          loadingDocs: false,
          notice: `已新建知识库「${created.name}」`,
        }));
        return created;
      } catch (err) {
        const message = formatError(err);
        set({ error: message });
        throw err;
      }
    },

    updateKnowledgeBase: async (apiClient, kbId, payload) => {
      set({ error: null, notice: null });
      try {
        const updated = await apiClient.updateKnowledgeBase(kbId, payload);
        set((state) => ({
          kbs: state.kbs.map((kb) => (kb.id === kbId ? updated : kb)),
          notice: `知识库「${updated.name}」已更新`,
        }));
        return updated;
      } catch (err) {
        const message = formatError(err);
        set({ error: message });
        throw err;
      }
    },

    deleteKnowledgeBase: async (apiClient, kbId) => {
      if (kbId === 'default') {
        const err = new Error('默认知识库 (default) 受系统保护，不可删除');
        set({ error: err.message });
        throw err;
      }
      set({ error: null, notice: null });
      try {
        const res = await apiClient.deleteKnowledgeBase(kbId);
        set((state) => {
          const deletingSelected = state.selectedKbId === kbId;
          if (deletingSelected) {
            docLoadSeq += 1;
          }
          const nextKbs = state.kbs.filter((kb) => kb.id !== kbId);
          const nextSelected = deletingSelected
            ? (nextKbs.find((kb) => kb.id === 'default')?.id ?? nextKbs[0]?.id ?? null)
            : state.selectedKbId;
          const nextSearchKbIds = state.search.selectedKbIds.filter((id) => id !== kbId);
          return {
            kbs: nextKbs,
            selectedKbId: nextSelected,
            documents: deletingSelected ? [] : state.documents,
            loadingDocs: deletingSelected ? false : state.loadingDocs,
            search: {
              ...state.search,
              selectedKbIds: nextSearchKbIds,
            },
            notice: '知识库已删除',
          };
        });
        return res;
      } catch (err) {
        const message = formatError(err);
        set({ error: message });
        throw err;
      }
    },

    reindexKnowledgeBase: async (apiClient, kbId) => {
      set((state) => ({
        reindexingKbIds: { ...state.reindexingKbIds, [kbId]: true },
        error: null,
        notice: null,
      }));
      try {
        const res = await apiClient.reindexKnowledgeBase(kbId);
        set((state) => {
          const activeEmb = state.activeEmbedding;
          const nextKbs = state.kbs.map((kb) =>
            kb.id === kbId
              ? {
                  ...kb,
                  needs_reindex: false,
                  embedding_dim: res.embedding_dim,
                  chunk_count: res.reindexed_chunks,
                  ...(activeEmb
                    ? {
                        embedding_provider: activeEmb.provider,
                        embedding_model: activeEmb.model,
                      }
                    : {}),
                }
              : kb,
          );
          const stillNeedsReindex = nextKbs.some((kb) => kb.needs_reindex);
          return {
            kbs: nextKbs,
            reindexingKbIds: { ...state.reindexingKbIds, [kbId]: false },
            search:
              state.search.reindexRequiredKbId === kbId || !stillNeedsReindex
                ? {
                    ...state.search,
                    reindexRequired: false,
                    reindexRequiredKbId: null,
                    error: null,
                  }
                : state.search,
            notice: `索引重建完成：已处理 ${res.reindexed_docs} 篇文档、${res.reindexed_chunks} 个分块（维度 ${res.embedding_dim}${res.is_mock ? '，模拟模式' : ''}）`,
          };
        });
        return res;
      } catch (err) {
        const message = formatKbParseOrUploadError(err);
        set((state) => ({
          reindexingKbIds: { ...state.reindexingKbIds, [kbId]: false },
          error: message,
        }));
        throw err;
      }
    },

    loadDocuments: async (apiClient, kbId) => {
      const reqId = ++docLoadSeq;
      set({ loadingDocs: true, error: null });
      try {
        const docs = await apiClient.listKbDocuments(kbId);
        // Only apply if this request is still the latest and target KB is still selected
        if (docLoadSeq === reqId) {
          set((state) => ({
            documents:
              state.selectedKbId === null || state.selectedKbId === kbId
                ? docs
                : state.documents,
            loadingDocs: false,
          }));
        }
        return docs;
      } catch (err) {
        if (docLoadSeq === reqId) {
          const message = formatError(err);
          set({ loadingDocs: false, error: message });
        }
        throw err;
      }
    },

    enqueueAndUploadFiles: async (apiClient, kbId, files) => {
      if (files.length === 0) {
        return;
      }

      const newItems: UploadQueueItem[] = files.map((file) => {
        const validation = validateKbUploadFile(file);
        if (!validation.valid) {
          return {
            id: nextUploadId(),
            kbId,
            file,
            filename: file.name,
            fileSize: file.size,
            status: 'failed',
            progress: 0,
            error: validation.message,
            errorCode: validation.code,
          };
        }
        return {
          id: nextUploadId(),
          kbId,
          file,
          filename: file.name,
          fileSize: file.size,
          status: 'queued',
          progress: 0,
        };
      });

      const firstInvalid = newItems.find((item) => item.status === 'failed');
      set((state) => ({
        uploadQueue: [...state.uploadQueue, ...newItems],
        error: firstInvalid?.error ?? state.error,
      }));

      await processRemainingQueue(apiClient);
    },

    resolveUploadConflict: async (apiClient, choice) => {
      const conflict = get().activeConflict;
      if (!conflict || get().isProcessingQueue) {
        return null;
      }

      if (choice === 'cancel') {
        set((state) => ({
          activeConflict: null,
          uploadQueue: state.uploadQueue.map((q) =>
            q.id === conflict.queueItemId
              ? {
                  ...q,
                  status: 'cancelled',
                  progress: 0,
                  error: '已取消上传',
                }
              : q,
          ),
        }));
        await processRemainingQueue(apiClient);
        return null;
      }

      const queueItem = get().uploadQueue.find((q) => q.id === conflict.queueItemId);
      // Hold single-flight lock continuously across conflict retry + remaining queue drain
      set({ isProcessingQueue: true, activeConflict: null });
      let resolvedDoc: KbDocumentUploadResponse | null = null;
      try {
        if (queueItem) {
          const res = await uploadSingleQueueItem(apiClient, queueItem, choice);
          resolvedDoc = res.doc ?? null;
        }
        await drainUploadQueueLoop(apiClient);
      } finally {
        set({ isProcessingQueue: false });
      }
      return resolvedDoc;
    },

    clearFinishedUploads: () =>
      set((state) => ({
        uploadQueue: state.uploadQueue.filter(
          (item) =>
            item.status === 'queued' ||
            item.status === 'uploading' ||
            item.status === 'conflict',
        ),
      })),

    toggleDocumentEnabled: async (apiClient, docId, enabled) => {
      set((state) => ({
        docActionMap: { ...state.docActionMap, [docId]: 'toggling' },
        error: null,
      }));
      try {
        const updated = await apiClient.updateKbDocument(docId, { enabled });
        set((state) => ({
          documents: state.documents.map((d) => (d.id === docId ? updated : d)),
          docActionMap: { ...state.docActionMap, [docId]: undefined },
          preview:
            state.preview.data && state.preview.docId === docId
              ? {
                  ...state.preview,
                  data: { ...state.preview.data, document: updated },
                }
              : state.preview,
        }));
        return updated;
      } catch (err) {
        const message = formatKbParseOrUploadError(err);
        set((state) => ({
          docActionMap: { ...state.docActionMap, [docId]: undefined },
          error: message,
        }));
        throw err;
      }
    },

    reparseDocument: async (apiClient, docId) => {
      set((state) => ({
        docActionMap: { ...state.docActionMap, [docId]: 'reparsing' },
        error: null,
        notice: null,
      }));
      try {
        const updated = await apiClient.reparseKbDocument(docId);
        set((state) => {
          const prevDoc = state.documents.find((d) => d.id === docId);
          const chunkDelta = prevDoc ? updated.chunk_count - prevDoc.chunk_count : 0;
          return {
            documents: state.documents.map((d) => (d.id === docId ? updated : d)),
            kbs: state.kbs.map((kb) =>
              kb.id === updated.kb_id
                ? { ...kb, chunk_count: Math.max(0, kb.chunk_count + chunkDelta) }
                : kb,
            ),
            docActionMap: { ...state.docActionMap, [docId]: undefined },
            notice: `文档「${updated.filename}」重新解析完成（${updated.chunk_count} 个分块）`,
          };
        });
        return updated;
      } catch (err) {
        const message = formatKbParseOrUploadError(err);
        set((state) => ({
          docActionMap: { ...state.docActionMap, [docId]: undefined },
          error: message,
        }));
        throw err;
      }
    },

    deleteDocument: async (apiClient, docId) => {
      set((state) => ({
        docActionMap: { ...state.docActionMap, [docId]: 'deleting' },
        error: null,
        notice: null,
      }));
      try {
        const res = await apiClient.deleteKbDocument(docId);
        set((state) => {
          const removed = state.documents.find((d) => d.id === docId);
          const nextDocs = state.documents.filter((d) => d.id !== docId);
          const nextKbs = removed
            ? state.kbs.map((kb) =>
                kb.id === removed.kb_id
                  ? {
                      ...kb,
                      doc_count: Math.max(0, kb.doc_count - 1),
                      chunk_count: Math.max(0, kb.chunk_count - removed.chunk_count),
                    }
                  : kb,
              )
            : state.kbs;
          const shouldClosePreview = state.preview.docId === docId;
          return {
            documents: nextDocs,
            kbs: nextKbs,
            docActionMap: { ...state.docActionMap, [docId]: undefined },
            preview: shouldClosePreview ? createInitialPreviewState() : state.preview,
            notice: removed ? `已删除文档「${removed.filename}」` : '文档已删除',
          };
        });
        return res;
      } catch (err) {
        const message = formatKbParseOrUploadError(err);
        set((state) => ({
          docActionMap: { ...state.docActionMap, [docId]: undefined },
          error: message,
        }));
        throw err;
      }
    },

    openDocumentPreview: async (apiClient, docId, highlightChunkId = null) => {
      set({
        preview: {
          open: true,
          loading: true,
          docId,
          highlightChunkId,
          data: null,
          error: null,
        },
      });
      try {
        const data = await apiClient.getKbDocumentPreview(docId);
        set((state) =>
          state.preview.docId === docId
            ? {
                preview: {
                  ...state.preview,
                  loading: false,
                  data,
                  error: null,
                },
              }
            : state,
        );
        return data;
      } catch (err) {
        const message = formatError(err);
        set((state) =>
          state.preview.docId === docId
            ? {
                preview: {
                  ...state.preview,
                  loading: false,
                  error: message,
                },
              }
            : state,
        );
        return null;
      }
    },

    setPreviewHighlightChunk: (chunkId) =>
      set((state) => ({
        preview: {
          ...state.preview,
          highlightChunkId: chunkId,
        },
      })),

    closeDocumentPreview: () => set({ preview: createInitialPreviewState() }),

    setSearchQuery: (query) =>
      set((state) => ({ search: { ...state.search, query } })),

    setSearchMeetingTopic: (meetingTopic) =>
      set((state) => ({ search: { ...state.search, meetingTopic } })),

    setSearchTermsInput: (termsInput) =>
      set((state) => ({ search: { ...state.search, termsInput } })),

    setSearchSelectedKbIds: (selectedKbIds) =>
      set((state) => ({ search: { ...state.search, selectedKbIds } })),

    toggleSearchKbId: (kbId) =>
      set((state) => {
        const exists = state.search.selectedKbIds.includes(kbId);
        const nextIds = exists
          ? state.search.selectedKbIds.filter((id) => id !== kbId)
          : [...state.search.selectedKbIds, kbId];
        return { search: { ...state.search, selectedKbIds: nextIds } };
      }),

    setSearchTopK: (topK) =>
      set((state) => ({
        search: {
          ...state.search,
          topK: Math.min(20, Math.max(1, Math.round(topK))),
        },
      })),

    runSearch: async (apiClient) => {
      const { query, meetingTopic, termsInput, selectedKbIds, topK } = get().search;
      const trimmedQuery = query.trim();
      if (!trimmedQuery) {
        set((state) => ({
          search: {
            ...state.search,
            error: '请输入检索问题或关键词',
            reindexRequired: false,
            reindexRequiredKbId: null,
          },
        }));
        return null;
      }

      set((state) => ({
        search: {
          ...state.search,
          loading: true,
          error: null,
          reindexRequired: false,
          reindexRequiredKbId: null,
        },
      }));

      try {
        const terms = parseSearchTerms(termsInput);
        const result = await apiClient.searchKnowledgeBase({
          query: trimmedQuery,
          kb_ids: selectedKbIds.length > 0 ? selectedKbIds : undefined,
          top_k: topK,
          meeting_topic: meetingTopic.trim() || undefined,
          terms: terms.length > 0 ? terms : undefined,
        });
        set((state) => ({
          search: {
            ...state.search,
            loading: false,
            result,
            error: null,
            reindexRequired: false,
            reindexRequiredKbId: null,
          },
        }));
        return result;
      } catch (err) {
        if (err instanceof ApiClientError && err.code === 'KB_REINDEX_REQUIRED') {
          const detailKbId =
            extractDetailKbId(err) ??
            selectedKbIds[0] ??
            get().kbs.find((kb) => kb.needs_reindex)?.id ??
            get().selectedKbId ??
            'default';

          set((state) => ({
            kbs: state.kbs.map((kb) =>
              kb.id === detailKbId ? { ...kb, needs_reindex: true } : kb,
            ),
            search: {
              ...state.search,
              loading: false,
              error: err.message || '当前 Embedding 模型维度与知识库索引不一致，请先重建索引',
              reindexRequired: true,
              reindexRequiredKbId: detailKbId,
            },
          }));
          return null;
        }

        const message = formatError(err);
        set((state) => ({
          search: {
            ...state.search,
            loading: false,
            error: message,
            reindexRequired: false,
            reindexRequiredKbId: null,
          },
        }));
        return null;
      }
    },
  };
});
