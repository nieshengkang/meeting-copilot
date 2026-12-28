import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MarkdownChunkRenderer } from '../src/components/kb/MarkdownChunkRenderer';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';
import { ApiClientError, type LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import type {
  KbDocumentPreviewResponse,
  KbDocumentSummary,
  KbSearchResponse,
  KnowledgeBaseListResponse,
} from '../src/types/contract';

function createSampleKbList(needsReindex = false): KnowledgeBaseListResponse {
  return {
    items: [
      {
        id: 'default',
        name: '默认知识库',
        description: '全局默认需求库',
        enabled: true,
        doc_count: 1,
        chunk_count: 2,
        embedding_provider: 'mock',
        embedding_model: 'mock-embed',
        embedding_dim: 64,
        needs_reindex: needsReindex,
        created_at: '2026-11-20T10:00:00Z',
        updated_at: '2026-11-20T10:00:00Z',
      },
      {
        id: 'kb_points',
        name: '积分项目',
        description: '积分与会员中心',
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
    ],
    active_embedding: {
      provider: 'mock',
      model: 'mock-embed',
      is_mock: true,
    },
  };
}

const sampleDocs: KbDocumentSummary[] = [
  {
    id: 'doc_points_v2',
    kb_id: 'default',
    filename: '积分体系PRD-V2.docx',
    version: 'V2',
    file_ext: '.docx',
    file_size: 4096,
    status: 'ready',
    error_message: '',
    chunk_count: 2,
    enabled: true,
    created_at: '2026-11-20T10:05:00Z',
    updated_at: '2026-11-20T10:05:00Z',
  },
];

const samplePreview: KbDocumentPreviewResponse = {
  document: sampleDocs[0],
  content_md: '# 积分体系 V2\n\n## 3.2 过期策略\n\n| 会员等级 | 有效期 |\n| --- | --- |\n| 普通 | 12个月 |',
  chunks: [
    {
      id: 'chk_1',
      chunk_index: 0,
      heading_path: '积分体系 V2 › 1. 背景',
      content: '会员积分体系用于提升复购与留存。',
      char_count: 17,
    },
    {
      id: 'chk_2',
      chunk_index: 1,
      heading_path: '积分体系 V2 › 3. 规则 › 3.2 过期策略',
      content:
        '积分按**滚动12个月**清零。\n\n| 会员等级 | 有效期 |\n| --- | --- |\n| 普通会员 | 滚动12个月 |\n| VIP | 滚动24个月 |',
      char_count: 64,
    },
  ],
};

const sampleSearchResult: KbSearchResponse = {
  query: '积分过期是自然年清零还是滚动12个月',
  effective_query: '积分过期是自然年清零还是滚动12个月 会员积分 V3 评审 滚动12个月',
  latency_ms: 18,
  is_mock: true,
  embedding_provider: 'mock',
  embedding_model: 'mock-embed',
  hits: [
    {
      chunk_id: 'chk_2',
      doc_id: 'doc_points_v2',
      kb_id: 'default',
      doc_name: '积分体系PRD-V2.docx',
      version: 'V2',
      heading_path: '积分体系 V2 › 3. 规则 › 3.2 过期策略',
      content: '积分按滚动12个月清零。普通会员12个月，VIP24个月。',
      score: 0.0325,
      vector_score: 0.88,
      bm25_score: 6.42,
    },
  ],
};

describe('KnowledgeBasePage — workspace, conflict modal, preview highlight & search test', () => {
  beforeEach(() => {
    useKbStore.getState().reset();
    useConnectionStore.setState({ apiClient: null });
  });

  it('renders KB workspace, protects default KB, shows MockModeBadge and triggers one-click reindex banner', async () => {
    const reindexSpy = vi.fn(async () => ({
      kb_id: 'default',
      reindexed_docs: 1,
      reindexed_chunks: 2,
      embedding_dim: 64,
      is_mock: true,
    }));

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(true)),
      listKbDocuments: vi.fn(async () => sampleDocs),
      reindexKnowledgeBase: reindexSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    // Wait for KBs & docs to load
    await waitFor(() => {
      expect(screen.getByTestId('doc-row-doc_points_v2')).toBeInTheDocument();
    });

    // MockModeBadge must be prominently visible for mock embedding
    expect(screen.getAllByTestId('mock-mode-badge').length).toBeGreaterThan(0);
    expect(
      screen.getAllByText('模拟模式（非真实云端 Embedding）').length,
    ).toBeGreaterThan(0);

    // Default KB dropdown protects default KB from deletion; custom KB dropdown exposes delete
    const defaultMenuTrigger = screen.getByTestId('kb-menu-trigger-default');
    fireEvent.keyDown(defaultMenuTrigger, { key: 'Enter' });
    const protectedItem = await screen.findByLabelText('默认知识库不可删除');
    expect(protectedItem).toBeInTheDocument();
    expect(protectedItem).toHaveAttribute('aria-disabled', 'true');
    expect(screen.queryByLabelText('删除 默认知识库')).not.toBeInTheDocument();
    fireEvent.keyDown(protectedItem, { key: 'Escape' });

    const customMenuTrigger = screen.getByTestId('kb-menu-trigger-kb_points');
    fireEvent.keyDown(customMenuTrigger, { key: 'Enter' });
    const deleteCustomItem = await screen.findByLabelText('删除 积分项目');
    expect(deleteCustomItem).toBeInTheDocument();
    fireEvent.keyDown(deleteCustomItem, { key: 'Escape' });

    // needs_reindex banner shown -> click one-click reindex -> banner disappears
    const banner = screen.getByTestId('kb-needs-reindex-banner');
    expect(banner).toBeInTheDocument();

    fireEvent.click(within(banner).getByRole('button', { name: /一键重建索引/ }));

    await waitFor(() => {
      expect(reindexSpy).toHaveBeenCalledWith('default');
      expect(screen.queryByTestId('kb-needs-reindex-banner')).not.toBeInTheDocument();
    });
  });

  it('shows 409 DOC_CONFLICT modal on duplicate upload and resolves via overwrite', async () => {
    const uploadSpy = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError('该知识库中已存在同名文档', 409, 'DOC_CONFLICT', {
          existing_doc_id: 'doc_points_v2',
        }),
      )
      .mockResolvedValueOnce({
        ...sampleDocs[0],
        chunk_count: 5,
        is_mock: true,
      });

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(false)),
      listKbDocuments: vi.fn(async () => sampleDocs),
      uploadKbDocument: uploadSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await waitFor(() => {
      expect(screen.getByTestId('doc-row-doc_points_v2')).toBeInTheDocument();
    });

    const fileInput = screen.getByTestId('kb-file-input');
    const dupFile = new File(['# 更新后的积分PRD'], '积分体系PRD-V2.docx');
    fireEvent.change(fileInput, { target: { files: [dupFile] } });

    // Conflict modal appears with existing_doc_id and decision buttons
    const modal = await screen.findByTestId('upload-conflict-modal');
    expect(within(modal).getByText(/doc_points_v2/)).toBeInTheDocument();
    expect(within(modal).getByRole('button', { name: /覆盖旧文档/ })).toBeInTheDocument();
    expect(within(modal).getByRole('button', { name: /作为新版本保留/ })).toBeInTheDocument();

    // Click "覆盖旧文档"
    fireEvent.click(within(modal).getByRole('button', { name: /覆盖旧文档/ }));

    await waitFor(() => {
      expect(uploadSpy).toHaveBeenNthCalledWith(2, 'default', dupFile, 'overwrite');
      expect(screen.queryByTestId('upload-conflict-modal')).not.toBeInTheDocument();
    });
  });

  it('opens the initial document once and respects closing the preview', async () => {
    const preview = vi.fn(async () => samplePreview);
    useConnectionStore.setState({ apiClient: {
      listKnowledgeBases: async () => createSampleKbList(false),
      listKbDocuments: async () => sampleDocs,
      getKbDocumentPreview: preview,
    } as unknown as LocalCoreApiClient });
    render(<KnowledgeBasePage />);
    const drawer = await screen.findByTestId('document-preview-drawer');
    expect(preview).toHaveBeenCalledWith('doc_points_v2');
    fireEvent.click(within(drawer).getByLabelText('关闭预览'));
    fireEvent.click(screen.getByTestId('kb-tab-search'));
    fireEvent.click(screen.getByTestId('kb-tab-documents'));
    expect(screen.queryByTestId('document-preview-drawer')).not.toBeInTheDocument();
    expect(preview).toHaveBeenCalledTimes(1);
  });

  it('runs hybrid search, shows scores + citation + MockModeBadge, and opens highlighted preview drawer with Markdown table on hit click', async () => {
    const scrollIntoViewMock = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoViewMock;

    const searchSpy = vi.fn(async () => sampleSearchResult);
    const previewSpy = vi.fn(async () => samplePreview);

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(false)),
      listKbDocuments: vi.fn(async () => sampleDocs),
      searchKnowledgeBase: searchSpy,
      getKbDocumentPreview: previewSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await waitFor(() => {
      expect(screen.getByTestId('kb-item-default')).toBeInTheDocument();
    });

    // The scope and Top-K stay adjustable without pushing search hits below the fold.
    fireEvent.click(screen.getByRole('tab', { name: /检索测试/ }));
    const filters = screen.getByTestId('kb-search-topk-trigger').closest('details');
    expect(filters).not.toHaveAttribute('open');
    fireEvent.click(screen.getByText(/高级筛选/));
    expect(filters).toHaveAttribute('open');
    expect(screen.getByRole('button', { name: '全部已启用知识库' })).toBeVisible();
    fireEvent.click(screen.getByText(/高级筛选/));
    expect(filters).not.toHaveAttribute('open');

    fireEvent.change(screen.getByTestId('kb-search-query-input'), {
      target: { value: '积分过期是自然年清零还是滚动12个月' },
    });
    fireEvent.change(screen.getByLabelText(/会议主题/), {
      target: { value: '会员积分 V3 评审' },
    });
    fireEvent.change(screen.getByLabelText(/业务术语/), {
      target: { value: '滚动12个月, 自然年清零' },
    });

    fireEvent.click(screen.getByRole('button', { name: /发起检索/ }));

    const resultsBox = await screen.findByTestId('kb-search-results');
    expect(searchSpy).toHaveBeenCalledWith({
      query: '积分过期是自然年清零还是滚动12个月',
      top_k: 5,
      meeting_topic: '会员积分 V3 评审',
      terms: ['滚动12个月', '自然年清零'],
    });

    // Latency, scores, citation, and MockModeBadge rendered
    expect(within(resultsBox).getByText(/18 ms/)).toBeInTheDocument();
    expect(within(resultsBox).getByText(/综合 0.0325/)).toBeInTheDocument();
    expect(within(resultsBox).getByText(/向量 0.880/)).toBeInTheDocument();
    expect(within(resultsBox).getByText(/BM25 6.42/)).toBeInTheDocument();
    expect(
      within(resultsBox).getByText(/积分体系PRD-V2.docx \(V2\) › 积分体系 V2 › 3. 规则 › 3.2 过期策略/),
    ).toBeInTheDocument();
    expect(within(resultsBox).getByTestId('mock-mode-badge')).toBeInTheDocument();

    // Click hit card -> opens DocumentPreviewDrawer & highlights chk_2 with Markdown table rendered
    fireEvent.click(screen.getByTestId('search-hit-chk_2'));

    const drawer = await screen.findByTestId('document-preview-drawer');
    expect(previewSpy).toHaveBeenCalledWith('doc_points_v2');

    const highlightedChunk = await within(drawer).findByTestId('preview-chunk-chk_2');
    expect(highlightedChunk).toHaveAttribute('data-highlighted', 'true');
    expect(within(highlightedChunk).getByTestId('highlighted-chunk-badge')).toHaveTextContent(
      '命中片段',
    );
    expect(within(highlightedChunk).getByRole('table')).toBeInTheDocument();
    expect(within(highlightedChunk).getByText('VIP')).toBeInTheDocument();
    expect(scrollIntoViewMock).toHaveBeenCalled();

    const otherChunk = within(drawer).getByTestId('preview-chunk-chk_1');
    expect(otherChunk).toHaveAttribute('data-highlighted', 'false');

    fireEvent.click(within(drawer).getByRole('button', { name: '展开宽屏预览' }));
    const wide = await screen.findByTestId('document-preview-drawer');
    fireEvent.click(within(wide).getByText('完整原文'));
    const outline = within(wide).getByRole('navigation', { name: '文档目录' });
    fireEvent.click(within(outline).getByRole('button', { name: '3.2 过期策略' }));
    expect(scrollIntoViewMock).toHaveBeenCalledWith({ block: 'start', behavior: 'auto' });
    expect(within(wide).getByRole('table')).toHaveTextContent('12个月');
    fireEvent.click(within(wide).getByText('按片段查看'));
    fireEvent.click(within(wide).getByRole('button', { name: '还原为右侧分栏预览' }));
    expect(await screen.findByTestId('preview-chunk-chk_2')).toHaveAttribute('data-highlighted', 'true');
  });

  it('displays 409 KB_REINDEX_REQUIRED alert in search tab and triggers reindex on button click', async () => {
    const reindexSpy = vi.fn(async () => ({
      kb_id: 'default',
      reindexed_docs: 1,
      reindexed_chunks: 2,
      embedding_dim: 1536,
      is_mock: false,
    }));

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(false)),
      listKbDocuments: vi.fn(async () => sampleDocs),
      searchKnowledgeBase: vi.fn(async () => {
        throw new ApiClientError('模型维度不匹配', 409, 'KB_REINDEX_REQUIRED', {
          kb_id: 'default',
        });
      }),
      reindexKnowledgeBase: reindexSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await waitFor(() => {
      expect(screen.getByTestId('kb-item-default')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('tab', { name: /检索测试/ }));
    fireEvent.change(screen.getByTestId('kb-search-query-input'), {
      target: { value: '测试检索' },
    });
    fireEvent.click(screen.getByRole('button', { name: /发起检索/ }));

    const alertBanner = await screen.findByTestId('search-reindex-required-banner');
    expect(alertBanner).toBeInTheDocument();

    fireEvent.click(within(alertBanner).getByRole('button', { name: /一键重建索引/ }));

    await waitFor(() => {
      expect(reindexSpy).toHaveBeenCalledWith('default');
      expect(
        screen.queryByTestId('search-reindex-required-banner'),
      ).not.toBeInTheDocument();
    });
  });

  it('supports creating KB, client-side rejecting unsupported files, toggling enabled, reparsing, and deleting documents', async () => {
    const createKbSpy = vi.fn(async () => ({
      id: 'kb_new',
      name: '风控项目',
      description: '风控规则库',
      enabled: true,
      doc_count: 0,
      chunk_count: 0,
      embedding_provider: 'mock',
      embedding_model: 'mock-embed',
      embedding_dim: 64,
      needs_reindex: false,
      created_at: '2026-11-20T10:15:00Z',
      updated_at: '2026-11-20T10:15:00Z',
    }));
    const uploadSpy = vi.fn();
    const updateDocSpy = vi.fn(async () => ({ ...sampleDocs[0], enabled: false }));
    const reparseDocSpy = vi.fn(async () => ({ ...sampleDocs[0], chunk_count: 3 }));
    const deleteDocSpy = vi.fn(async () => ({ deleted: true, doc_id: 'doc_points_v2' }));

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(false)),
      listKbDocuments: vi.fn(async (kbId: string) => (kbId === 'default' ? sampleDocs : [])),
      createKnowledgeBase: createKbSpy,
      uploadKbDocument: uploadSpy,
      updateKbDocument: updateDocSpy,
      reparseKbDocument: reparseDocSpy,
      deleteKbDocument: deleteDocSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    const docRow = await screen.findByTestId('doc-row-doc_points_v2');

    // Client-side validation rejects legacy .doc with Word/WPS conversion hint without calling upload API
    const badFile = new File(['legacy doc'], 'unsupported.doc', { type: 'application/msword' });
    fireEvent.change(screen.getByTestId('kb-file-input'), {
      target: { files: [badFile] },
    });
    expect(uploadSpy).not.toHaveBeenCalled();
    expect(await screen.findByTestId('kb-error-banner')).toHaveTextContent(/暂不支持旧版 \.doc/);

    // Verify format badge and expanded accept attribute
    expect(screen.getByTestId('doc-format-badge-doc_points_v2')).toHaveTextContent('Word');
    expect(screen.getByTestId('kb-file-input')).toHaveAttribute(
      'accept',
      '.docx,.md,.pdf,.xlsx,.xls,.csv,.txt',
    );

    // Toggle document enabled
    fireEvent.click(within(docRow).getByLabelText('启用文档 积分体系PRD-V2.docx'));
    await waitFor(() => {
      expect(updateDocSpy).toHaveBeenCalledWith('doc_points_v2', { enabled: false });
    });

    // Reparse document
    fireEvent.keyDown(within(docRow).getByTestId('doc-menu-doc_points_v2'), { key: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /重解析/ }));
    await waitFor(() => {
      expect(reparseDocSpy).toHaveBeenCalledWith('doc_points_v2');
    });

    // Delete document via Radix Dialog confirmation
    fireEvent.keyDown(within(docRow).getByTestId('doc-menu-doc_points_v2'), { key: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /删除/ }));
    const deleteDocDialog = await screen.findByTestId('delete-doc-dialog');
    fireEvent.click(within(deleteDocDialog).getByRole('button', { name: '确认删除' }));
    await waitFor(() => {
      expect(deleteDocSpy).toHaveBeenCalledWith('doc_points_v2');
      expect(screen.queryByTestId('doc-row-doc_points_v2')).not.toBeInTheDocument();
    });

    // Create a new knowledge base via sidebar
    fireEvent.click(screen.getByRole('button', { name: /新建/ }));
    fireEvent.change(screen.getByLabelText('新知识库名称'), {
      target: { value: '风控项目' },
    });
    fireEvent.change(screen.getByLabelText('新知识库简介'), {
      target: { value: '风控规则库' },
    });
    fireEvent.click(screen.getByRole('button', { name: '确认新建' }));

    await waitFor(() => {
      expect(createKbSpy).toHaveBeenCalledWith({
        name: '风控项目',
        description: '风控规则库',
      });
      expect(screen.getByTestId('kb-item-kb_new')).toBeInTheDocument();
    });
  });

  it('renders Markdown table cells containing escaped pipes (\\|) without shifting columns', () => {
    const markdownWithEscapedPipes = [
      '| 字段 | 枚举值 | 说明 |',
      '| --- | --- | --- |',
      '| 审批状态 | 待审核 \\| 已通过 \\| 已驳回 | 支持多态 \\| 兜底 |',
      '| 逻辑表达式 | A \\| B | 命中任一条件 |',
    ].join('\n');

    render(<MarkdownChunkRenderer content={markdownWithEscapedPipes} />);

    const table = screen.getByRole('table');
    const headers = within(table).getAllByRole('columnheader');
    expect(headers.map((el) => el.textContent)).toEqual(['字段', '枚举值', '说明']);

    const rows = within(table).getAllByRole('row');
    // 1 header row + 2 body rows
    expect(rows).toHaveLength(3);

    const row1Cells = within(rows[1]).getAllByRole('cell');
    expect(row1Cells.map((el) => el.textContent)).toEqual([
      '审批状态',
      '待审核 | 已通过 | 已驳回',
      '支持多态 | 兜底',
    ]);

    const row2Cells = within(rows[2]).getAllByRole('cell');
    expect(row2Cells.map((el) => el.textContent)).toEqual([
      '逻辑表达式',
      'A | B',
      '命中任一条件',
    ]);
  });

  it('renders distinct format badges for PDF, Excel, CSV, Markdown, and TXT documents', async () => {
    const multiFormatDocs: KbDocumentSummary[] = [
      { ...sampleDocs[0], id: 'd_pdf', filename: '需求书.pdf', file_ext: '.pdf' },
      { ...sampleDocs[0], id: 'd_xlsx', filename: '接口字典.xlsx', file_ext: '.xlsx' },
      { ...sampleDocs[0], id: 'd_csv', filename: '错误码.csv', file_ext: '.csv' },
      { ...sampleDocs[0], id: 'd_md', filename: '说明.md', file_ext: '.md' },
      { ...sampleDocs[0], id: 'd_txt', filename: '补充.txt', file_ext: '.txt' },
    ];
    const mockApi = {
      listKnowledgeBases: vi.fn(async () => createSampleKbList(false)),
      listKbDocuments: vi.fn(async () => multiFormatDocs),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await waitFor(() => {
      expect(screen.getByTestId('doc-format-badge-d_pdf')).toHaveTextContent('PDF');
    });
    expect(screen.getByTestId('doc-format-badge-d_xlsx')).toHaveTextContent('Excel');
    expect(screen.getByTestId('doc-format-badge-d_csv')).toHaveTextContent('CSV');
    expect(screen.getByTestId('doc-format-badge-d_md')).toHaveTextContent('Markdown');
    expect(screen.getByTestId('doc-format-badge-d_txt')).toHaveTextContent('TXT');
  });
});
