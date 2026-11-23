import { describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('LocalCoreApiClient — Contract 02 (Knowledge Base & Hybrid Search)', () => {
  const token = 'k'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('calls KB management endpoints with X-MC-Token', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse({
          items: [
            {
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
            },
          ],
          active_embedding: {
            provider: 'mock',
            model: 'mock-embed',
            is_mock: true,
          },
        }),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            id: 'kb_points',
            name: '积分项目',
            description: '会员积分 PRD',
            enabled: true,
            doc_count: 0,
            chunk_count: 0,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-20T10:01:00Z',
            updated_at: '2026-11-20T10:01:00Z',
          },
          201,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({
          id: 'kb_points',
          name: '积分体系',
          description: '会员积分 PRD',
          enabled: false,
          doc_count: 0,
          chunk_count: 0,
          embedding_provider: 'mock',
          embedding_model: 'mock-embed',
          embedding_dim: 64,
          needs_reindex: false,
          created_at: '2026-11-20T10:01:00Z',
          updated_at: '2026-11-20T10:02:00Z',
        }),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({
          kb_id: 'kb_points',
          reindexed_docs: 2,
          reindexed_chunks: 18,
          embedding_dim: 64,
          is_mock: true,
        }),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({ deleted: true, kb_id: 'kb_points' }),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const listRes = await client.listKnowledgeBases();
    expect(listRes.items).toHaveLength(1);
    expect(listRes.active_embedding.is_mock).toBe(true);

    const created = await client.createKnowledgeBase({
      name: '积分项目',
      description: '会员积分 PRD',
    });
    expect(created.id).toBe('kb_points');

    const updated = await client.updateKnowledgeBase('kb_points', {
      name: '积分体系',
      enabled: false,
    });
    expect(updated.enabled).toBe(false);

    const reindexed = await client.reindexKnowledgeBase('kb_points');
    expect(reindexed.reindexed_chunks).toBe(18);
    expect(reindexed.is_mock).toBe(true);

    const deleted = await client.deleteKnowledgeBase('kb_points');
    expect(deleted.deleted).toBe(true);

    expect(fetchMock).toHaveBeenCalledTimes(5);
    const methods = fetchMock.mock.calls.map((c) => (c[1] as RequestInit).method);
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(methods).toEqual(['GET', 'POST', 'PATCH', 'POST', 'DELETE']);
    expect(urls).toEqual([
      `${baseUrl}/api/v1/kbs`,
      `${baseUrl}/api/v1/kbs`,
      `${baseUrl}/api/v1/kbs/kb_points`,
      `${baseUrl}/api/v1/kbs/kb_points/reindex`,
      `${baseUrl}/api/v1/kbs/kb_points`,
    ]);
    for (const call of fetchMock.mock.calls) {
      const headers = (call[1] as RequestInit).headers as Record<string, string>;
      expect(headers['X-MC-Token']).toBe(token);
    }
  });

  it('uploads document via multipart FormData with X-MC-Token and without manual Content-Type header', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse(
        {
          id: 'doc_1',
          kb_id: 'default',
          filename: '积分体系PRD-V2.md',
          version: 'V2',
          file_ext: '.md',
          file_size: 128,
          status: 'ready',
          error_message: '',
          chunk_count: 3,
          enabled: true,
          created_at: '2026-11-20T10:10:00Z',
          updated_at: '2026-11-20T10:10:00Z',
          is_mock: true,
        },
        201,
      ),
    );
    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const file = new File(['# 积分体系 V2\n规则内容'], '积分体系PRD-V2.md', {
      type: 'text/markdown',
    });

    const doc = await client.uploadKbDocument('default', file, 'overwrite');
    expect(doc.id).toBe('doc_1');
    expect(doc.is_mock).toBe(true);

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/kbs/default/documents/upload`);
    expect(init.method).toBe('POST');

    const headers = init.headers as Record<string, string>;
    expect(headers['X-MC-Token']).toBe(token);
    // CRITICAL: Content-Type must NOT be manually set for FormData
    expect(headers['Content-Type']).toBeUndefined();
    expect(headers['content-type']).toBeUndefined();

    expect(init.body).toBeInstanceOf(FormData);
    const formData = init.body as FormData;
    expect(formData.get('conflict_policy')).toBe('overwrite');
    const uploadedFile = formData.get('file') as File;
    expect(uploadedFile).toBeInstanceOf(File);
    expect(uploadedFile.name).toBe('积分体系PRD-V2.md');
  });

  it('parses 409 DOC_CONFLICT with details.existing_doc_id and 409 KB_REINDEX_REQUIRED', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'DOC_CONFLICT',
              message: 'Document with same filename already exists',
              details: { existing_doc_id: 'doc_existing_99', filename: 'dup.docx' },
            },
          },
          409,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'KB_REINDEX_REQUIRED',
              message: 'Embedding dimension mismatch, reindex required',
              details: { kb_id: 'default', expected_dim: 1536, actual_dim: 64 },
            },
          },
          409,
        ),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const dupFile = new File(['dummy'], 'dup.docx');

    try {
      await client.uploadKbDocument('default', dupFile, 'ask');
      expect.fail('Expected DOC_CONFLICT error');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      const apiErr = err as ApiClientError;
      expect(apiErr.status).toBe(409);
      expect(apiErr.code).toBe('DOC_CONFLICT');
      expect(apiErr.details?.existing_doc_id).toBe('doc_existing_99');
    }

    try {
      await client.searchKnowledgeBase({ query: '积分过期' });
      expect.fail('Expected KB_REINDEX_REQUIRED error');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      const apiErr = err as ApiClientError;
      expect(apiErr.status).toBe(409);
      expect(apiErr.code).toBe('KB_REINDEX_REQUIRED');
      expect(apiErr.details?.kb_id).toBe('default');
    }
  });

  it('normalizes GET /api/v1/kbs/{kb_id}/documents for both { items } and raw array responses', async () => {
    const sampleDoc = {
      id: 'doc_a',
      kb_id: 'default',
      filename: 'a.md',
      version: 'V1',
      file_ext: '.md',
      file_size: 42,
      status: 'ready',
      error_message: '',
      chunk_count: 1,
      enabled: true,
      created_at: '2026-11-20T10:00:00Z',
      updated_at: '2026-11-20T10:00:00Z',
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockJsonResponse({ items: [sampleDoc] }))
      .mockResolvedValueOnce(mockJsonResponse([sampleDoc]));

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const fromObj = await client.listKbDocuments('default');
    const fromArr = await client.listKbDocuments('default');

    expect(fromObj).toHaveLength(1);
    expect(fromObj[0].id).toBe('doc_a');
    expect(fromArr).toHaveLength(1);
    expect(fromArr[0].id).toBe('doc_a');
  });

  it('calls document preview, patch, reparse, delete and hybrid search endpoints per Contract 02', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse({
          document: {
            id: 'doc_1',
            kb_id: 'default',
            filename: '积分体系.md',
            version: 'V2',
            file_ext: '.md',
            file_size: 200,
            status: 'ready',
            error_message: '',
            chunk_count: 1,
            enabled: true,
            created_at: '2026-11-20T10:00:00Z',
            updated_at: '2026-11-20T10:00:00Z',
          },
          content_md: '# 积分体系\n内容',
          chunks: [
            {
              id: 'chk_1',
              chunk_index: 0,
              heading_path: '积分体系 › 过期策略',
              content: '滚动12个月失效',
              char_count: 8,
            },
          ],
        }),
      )
      .mockResolvedValueOnce(mockJsonResponse({ id: 'doc_1', enabled: false }))
      .mockResolvedValueOnce(mockJsonResponse({ id: 'doc_1', chunk_count: 2 }))
      .mockResolvedValueOnce(mockJsonResponse({ deleted: true, doc_id: 'doc_1' }))
      .mockResolvedValueOnce(
        mockJsonResponse({
          query: '积分过期',
          effective_query: '积分过期 会员积分 V3 评审 滚动12个月',
          latency_ms: 14,
          is_mock: true,
          embedding_provider: 'mock',
          embedding_model: 'mock-embed',
          hits: [
            {
              chunk_id: 'chk_1',
              doc_id: 'doc_1',
              kb_id: 'default',
              doc_name: '积分体系.md',
              version: 'V2',
              heading_path: '积分体系 › 过期策略',
              content: '滚动12个月失效',
              score: 0.0325,
              vector_score: 0.88,
              bm25_score: 6.42,
            },
          ],
        }),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const preview = await client.getKbDocumentPreview('doc_1');
    expect(preview.chunks[0].id).toBe('chk_1');

    await client.updateKbDocument('doc_1', { enabled: false });
    await client.reparseKbDocument('doc_1');
    const delRes = await client.deleteKbDocument('doc_1');
    expect(delRes.deleted).toBe(true);

    const searchRes = await client.searchKnowledgeBase({
      query: '积分过期',
      kb_ids: ['default'],
      top_k: 5,
      meeting_topic: '会员积分 V3 评审',
      terms: ['滚动12个月'],
    });
    expect(searchRes.is_mock).toBe(true);
    expect(searchRes.hits[0].chunk_id).toBe('chk_1');

    const [searchUrl, searchInit] = fetchMock.mock.calls[4] as unknown as [
      string,
      RequestInit,
    ];
    expect(searchUrl).toBe(`${baseUrl}/api/v1/kb/search`);
    expect(JSON.parse(String(searchInit.body))).toEqual({
      query: '积分过期',
      kb_ids: ['default'],
      top_k: 5,
      meeting_topic: '会员积分 V3 评审',
      terms: ['滚动12个月'],
    });
  });

  it('falls back to generic NOT_FOUND and CONFLICT codes for non-JSON 404/409 responses', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
      .mockResolvedValueOnce(new Response('Conflict', { status: 409 }));

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await expect(client.getKbDocumentPreview('doc_missing')).rejects.toMatchObject({
      status: 404,
      code: 'NOT_FOUND',
    });

    await expect(client.reindexKnowledgeBase('default')).rejects.toMatchObject({
      status: 409,
      code: 'CONFLICT',
    });
  });
});
