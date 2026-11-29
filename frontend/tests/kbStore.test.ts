import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiClientError, type LocalCoreApiClient } from '../src/services/apiClient';
import {
  parseSearchTerms,
  useKbStore,
  validateKbUploadFile,
} from '../src/stores/kbStore';
import {
  KB_MAX_FILE_SIZE_BYTES,
  type KbDocumentSummary,
  type KbDocumentUploadResponse,
  type KnowledgeBaseSummary,
} from '../src/types/contract';

function makeKb(overrides: Partial<KnowledgeBaseSummary> = {}): KnowledgeBaseSummary {
  return {
    id: 'default',
    name: '默认知识库',
    description: '',
    enabled: true,
    doc_count: 1,
    chunk_count: 5,
    embedding_provider: 'mock',
    embedding_model: 'mock-embed',
    embedding_dim: 64,
    needs_reindex: false,
    created_at: '2026-11-20T10:00:00Z',
    updated_at: '2026-11-20T10:00:00Z',
    ...overrides,
  };
}

function makeDoc(overrides: Partial<KbDocumentSummary> = {}): KbDocumentUploadResponse {
  return {
    id: 'doc_1',
    kb_id: 'default',
    filename: '积分体系PRD-V2.docx',
    version: 'V2',
    file_ext: '.docx',
    file_size: 2048,
    status: 'ready',
    error_message: '',
    chunk_count: 4,
    enabled: true,
    created_at: '2026-11-20T10:00:00Z',
    updated_at: '2026-11-20T10:00:00Z',
    is_mock: true,
    ...overrides,
  };
}

describe('kbStore — state management, conflict resolution, reindex & search', () => {
  beforeEach(() => {
    useKbStore.getState().reset();
  });

  it('validates all 7 upload file extensions (.docx/.md/.pdf/.xlsx/.xls/.csv/.txt), .doc hint, and 50MB size limit', () => {
    for (const validName of [
      'PRD-V2.DOCX',
      'spec.md',
      '需求规格书-V2.PDF',
      '接口字典.XLSX',
      '老版本表.xls',
      'errors.CSV',
      'notes.TXT',
    ]) {
      expect(validateKbUploadFile({ name: validName, size: 1024 }).valid).toBe(true);
    }

    const legacyDoc = validateKbUploadFile({ name: 'legacy.doc', size: 1024 });
    expect(legacyDoc.valid).toBe(false);
    expect(legacyDoc.code).toBe('UNSUPPORTED_FILE_TYPE');
    expect(legacyDoc.message).toContain('Word/WPS');

    const badExt = validateKbUploadFile({ name: 'slides.pptx', size: 1024 });
    expect(badExt.valid).toBe(false);
    expect(badExt.code).toBe('UNSUPPORTED_FILE_TYPE');
    expect(badExt.message).toContain('.pdf');

    const tooLarge = validateKbUploadFile({
      name: 'huge.xlsx',
      size: KB_MAX_FILE_SIZE_BYTES + 1,
    });
    expect(tooLarge.valid).toBe(false);
    expect(tooLarge.code).toBe('FILE_TOO_LARGE');
  });

  it('maps server-side DOC_PARSE_FAILED reasons and legacy .doc hint to clear Chinese guidance', async () => {
    useKbStore.setState({
      kbs: [makeKb({ doc_count: 1, chunk_count: 4 })],
      selectedKbId: 'default',
    });

    const uploadMock = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError('encrypted pdf', 422, 'DOC_PARSE_FAILED', {
          reason: 'pdf_encrypted',
        }),
      )
      .mockRejectedValueOnce(
        new ApiClientError('image only pdf', 422, 'DOC_PARSE_FAILED', {
          reason: 'pdf_image_only',
        }),
      )
      .mockRejectedValueOnce(
        new ApiClientError('too many rows', 422, 'DOC_PARSE_FAILED', {
          reason: 'table_too_many_rows',
          max_rows: 10000,
        }),
      );

    const mockApi = {
      uploadKbDocument: uploadMock,
    } as unknown as LocalCoreApiClient;

    await useKbStore
      .getState()
      .enqueueAndUploadFiles(mockApi, 'default', [
        new File(['%PDF'], 'locked.pdf'),
        new File(['%PDF'], 'scan.pdf'),
        new File(['a,b'], 'huge.csv'),
      ]);

    const q = useKbStore.getState().uploadQueue;
    expect(q[0].error).toContain('移除密码');
    expect(q[1].error).toContain('扫描图片版');
    expect(q[2].error).toContain('10000 行上限');
  });

  it('parses search terms from Chinese/English separators and deduplicates', () => {
    expect(parseSearchTerms('滚动12个月，自然年清零; 滚动12个月\n积分冻结')).toEqual([
      '滚动12个月',
      '自然年清零',
      '积分冻结',
    ]);
  });

  it('manages multi-KB creation, update, deletion, and protects default KB from deletion', async () => {
    const newKb = makeKb({ id: 'kb_crm', name: 'CRM 项目', doc_count: 0, chunk_count: 0 });
    const mockApi = {
      listKnowledgeBases: vi.fn(async () => ({
        items: [makeKb()],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
      createKnowledgeBase: vi.fn(async () => newKb),
      updateKnowledgeBase: vi.fn(async () => ({ ...newKb, name: 'CRM 2.0', enabled: false })),
      deleteKnowledgeBase: vi.fn(async () => ({ deleted: true, kb_id: 'kb_crm' })),
    } as unknown as LocalCoreApiClient;

    await useKbStore.getState().loadKnowledgeBases(mockApi);
    expect(useKbStore.getState().selectedKbId).toBe('default');
    expect(useKbStore.getState().activeEmbedding?.is_mock).toBe(true);

    await useKbStore.getState().createKnowledgeBase(mockApi, { name: 'CRM 项目' });
    expect(useKbStore.getState().kbs).toHaveLength(2);
    expect(useKbStore.getState().selectedKbId).toBe('kb_crm');

    await useKbStore
      .getState()
      .updateKnowledgeBase(mockApi, 'kb_crm', { name: 'CRM 2.0', enabled: false });
    expect(useKbStore.getState().kbs.find((k) => k.id === 'kb_crm')?.enabled).toBe(false);

    // default KB is strictly protected
    await expect(
      useKbStore.getState().deleteKnowledgeBase(mockApi, 'default'),
    ).rejects.toThrow(/不可删除/);
    expect(mockApi.deleteKnowledgeBase).not.toHaveBeenCalled();

    // Non-default KB deletes cleanly and falls back selection to default
    await useKbStore.getState().deleteKnowledgeBase(mockApi, 'kb_crm');
    expect(useKbStore.getState().kbs.map((k) => k.id)).toEqual(['default']);
    expect(useKbStore.getState().selectedKbId).toBe('default');
  });

  it('handles 409 DOC_CONFLICT with overwrite and keep_new_version and resumes queued files', async () => {
    useKbStore.setState({
      kbs: [makeKb({ doc_count: 1, chunk_count: 4 })],
      selectedKbId: 'default',
      documents: [makeDoc({ id: 'doc_old', filename: 'dup.md', chunk_count: 4 })],
    });

    const uploadMock = vi
      .fn()
      // 1st file hits 409 DOC_CONFLICT
      .mockRejectedValueOnce(
        new ApiClientError('同名文件已存在', 409, 'DOC_CONFLICT', {
          existing_doc_id: 'doc_old',
        }),
      )
      // Overwrite succeeds
      .mockResolvedValueOnce(
        makeDoc({ id: 'doc_old', filename: 'dup.md', chunk_count: 6 }),
      )
      // 2nd queued file hits 409 DOC_CONFLICT
      .mockRejectedValueOnce(
        new ApiClientError('同名文件已存在', 409, 'DOC_CONFLICT', {
          existing_doc_id: 'doc_second_old',
        }),
      )
      // Keep new version succeeds
      .mockResolvedValueOnce(
        makeDoc({ id: 'doc_second_v2', filename: 'second (2).md', chunk_count: 3 }),
      );

    const mockApi = {
      uploadKbDocument: uploadMock,
    } as unknown as LocalCoreApiClient;

    const f1 = new File(['# V2'], 'dup.md');
    const f2 = new File(['# Second'], 'second.md');
    const invalidFile = new File(['PPTX'], 'bad.pptx');

    await useKbStore
      .getState()
      .enqueueAndUploadFiles(mockApi, 'default', [f1, f2, invalidFile]);

    // Invalid PPTX failed locally without hitting API; queue paused at f1 conflict
    expect(uploadMock).toHaveBeenCalledTimes(1);
    expect(useKbStore.getState().activeConflict?.filename).toBe('dup.md');
    expect(useKbStore.getState().activeConflict?.existingDocId).toBe('doc_old');
    expect(
      useKbStore.getState().uploadQueue.find((q) => q.filename === 'bad.pptx')?.errorCode,
    ).toBe('UNSUPPORTED_FILE_TYPE');

    // User selects overwrite for f1 -> resumes f2 -> pauses at f2 conflict
    const overwritten = await useKbStore
      .getState()
      .resolveUploadConflict(mockApi, 'overwrite');
    expect(overwritten?.id).toBe('doc_old');
    expect(uploadMock).toHaveBeenNthCalledWith(2, 'default', f1, 'overwrite');
    expect(useKbStore.getState().activeConflict?.filename).toBe('second.md');
    expect(useKbStore.getState().activeConflict?.existingDocId).toBe('doc_second_old');

    // User selects keep_new_version for f2
    const kept = await useKbStore
      .getState()
      .resolveUploadConflict(mockApi, 'keep_new_version');
    expect(kept?.id).toBe('doc_second_v2');
    expect(uploadMock).toHaveBeenNthCalledWith(4, 'default', f2, 'keep_new_version');
    expect(useKbStore.getState().activeConflict).toBeNull();
    expect(useKbStore.getState().documents.map((d) => d.id)).toContain('doc_second_v2');
    expect(useKbStore.getState().documents.find((d) => d.id === 'doc_old')?.chunk_count).toBe(6);
  });

  it('handles 409 KB_REINDEX_REQUIRED during search, clears flags after reindex, and opens highlighted preview', async () => {
    useKbStore.setState({
      kbs: [makeKb({ id: 'default', needs_reindex: false, embedding_dim: 64 })],
      activeEmbedding: { provider: 'openai', model: 'text-embedding-3-small', is_mock: false },
      selectedKbId: 'default',
    });

    const mockApi = {
      searchKnowledgeBase: vi
        .fn()
        .mockRejectedValueOnce(
          new ApiClientError('向量维度不一致', 409, 'KB_REINDEX_REQUIRED', {
            kb_id: 'default',
          }),
        )
        .mockResolvedValueOnce({
          query: '积分过期',
          effective_query: '积分过期 会员积分 V3',
          latency_ms: 12,
          is_mock: true,
          embedding_provider: 'mock',
          embedding_model: 'mock-embed',
          hits: [
            {
              chunk_id: 'chk_target',
              doc_id: 'doc_1',
              kb_id: 'default',
              doc_name: '积分体系.md',
              version: 'V2',
              heading_path: '3.2 过期策略',
              content: '积分滚动12个月失效',
              score: 0.032,
              vector_score: 0.91,
              bm25_score: 5.5,
            },
          ],
        }),
      reindexKnowledgeBase: vi.fn(async () => ({
        kb_id: 'default',
        reindexed_docs: 2,
        reindexed_chunks: 10,
        embedding_dim: 1536,
        is_mock: false,
      })),
      getKbDocumentPreview: vi.fn(async () => ({
        document: makeDoc(),
        content_md: '# 积分体系\n积分滚动12个月失效',
        chunks: [
          {
            id: 'chk_target',
            chunk_index: 0,
            heading_path: '3.2 过期策略',
            content: '积分滚动12个月失效',
            char_count: 10,
          },
        ],
      })),
    } as unknown as LocalCoreApiClient;

    useKbStore.getState().setSearchQuery('积分过期');
    useKbStore.getState().setSearchMeetingTopic('会员积分 V3');

    // First search returns 409 KB_REINDEX_REQUIRED
    const firstRes = await useKbStore.getState().runSearch(mockApi);
    expect(firstRes).toBeNull();
    expect(useKbStore.getState().search.reindexRequired).toBe(true);
    expect(useKbStore.getState().search.reindexRequiredKbId).toBe('default');
    expect(useKbStore.getState().kbs[0].needs_reindex).toBe(true);

    // Reindex clears flags
    await useKbStore.getState().reindexKnowledgeBase(mockApi, 'default');
    expect(useKbStore.getState().kbs[0].needs_reindex).toBe(false);
    expect(useKbStore.getState().kbs[0].embedding_dim).toBe(1536);
    expect(useKbStore.getState().search.reindexRequired).toBe(false);

    // Second search succeeds & clicking hit opens preview drawer with highlightChunkId
    const secondRes = await useKbStore.getState().runSearch(mockApi);
    expect(secondRes?.hits).toHaveLength(1);

    await useKbStore.getState().openDocumentPreview(mockApi, 'doc_1', 'chk_target');
    expect(useKbStore.getState().preview.open).toBe(true);
    expect(useKbStore.getState().preview.highlightChunkId).toBe('chk_target');
    expect(useKbStore.getState().preview.data?.chunks[0].id).toBe('chk_target');
  });

  it('enforces single-flight upload queue so concurrent enqueue calls never re-enter or clobber activeConflict', async () => {
    useKbStore.setState({
      kbs: [makeKb({ doc_count: 1, chunk_count: 4 })],
      selectedKbId: 'default',
    });

    let rejectFirstUpload!: (err: unknown) => void;
    const firstUploadPromise = new Promise<KbDocumentUploadResponse>((_resolve, reject) => {
      rejectFirstUpload = reject;
    });

    const uploadMock = vi
      .fn()
      // 1st file stays in-flight until manually rejected with 409
      .mockReturnValueOnce(firstUploadPromise)
      // Overwrite 1st file succeeds
      .mockResolvedValueOnce(makeDoc({ id: 'doc_f1', filename: 'f1.md', chunk_count: 2 }))
      // 2nd file (appended while 1st was in-flight) then hits 409
      .mockRejectedValueOnce(
        new ApiClientError('f2 同名冲突', 409, 'DOC_CONFLICT', {
          existing_doc_id: 'doc_f2_old',
        }),
      )
      // Keep new version for 2nd file succeeds
      .mockResolvedValueOnce(
        makeDoc({ id: 'doc_f2_v2', filename: 'f2 (2).md', chunk_count: 3 }),
      );

    const mockApi = {
      uploadKbDocument: uploadMock,
    } as unknown as LocalCoreApiClient;

    const f1 = new File(['# F1'], 'f1.md');
    const f2 = new File(['# F2'], 'f2.md');

    // Start 1st batch (stays in-flight)
    const batch1Promise = useKbStore
      .getState()
      .enqueueAndUploadFiles(mockApi, 'default', [f1]);

    expect(useKbStore.getState().isProcessingQueue).toBe(true);
    expect(uploadMock).toHaveBeenCalledTimes(1);

    // User drags a 2nd file while 1st upload is still in-flight -> must NOT start a parallel upload
    await useKbStore.getState().enqueueAndUploadFiles(mockApi, 'default', [f2]);
    expect(uploadMock).toHaveBeenCalledTimes(1);
    expect(useKbStore.getState().uploadQueue.find((q) => q.filename === 'f2.md')?.status).toBe(
      'queued',
    );

    // Now 1st upload hits 409 DOC_CONFLICT -> activeConflict belongs strictly to f1, f2 still queued
    rejectFirstUpload(
      new ApiClientError('f1 同名冲突', 409, 'DOC_CONFLICT', {
        existing_doc_id: 'doc_f1_old',
      }),
    );
    await batch1Promise;

    expect(useKbStore.getState().isProcessingQueue).toBe(false);
    expect(useKbStore.getState().activeConflict?.filename).toBe('f1.md');
    expect(useKbStore.getState().activeConflict?.existingDocId).toBe('doc_f1_old');
    expect(uploadMock).toHaveBeenCalledTimes(1);

    // Resolving f1 automatically drains f2 and surfaces f2's conflict cleanly
    await useKbStore.getState().resolveUploadConflict(mockApi, 'overwrite');
    expect(useKbStore.getState().activeConflict?.filename).toBe('f2.md');
    expect(useKbStore.getState().activeConflict?.existingDocId).toBe('doc_f2_old');

    // Resolving f2 finishes the entire queue
    await useKbStore.getState().resolveUploadConflict(mockApi, 'keep_new_version');
    expect(useKbStore.getState().activeConflict).toBeNull();
    expect(useKbStore.getState().isProcessingQueue).toBe(false);
    expect(uploadMock).toHaveBeenCalledTimes(4);
  });
});
